"""FastAPI app: REST + Server-Sent Events for the live run view. Also serves the built React UI."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, extraction, pipeline, reference, structuring
from .decision import ISSUES
from .store import make_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")

app = FastAPI(title="SmartInvoice AI", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

store = make_store()
executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="run")

if not store.list_pos():
    store.replace_pos(reference.seed_purchase_orders())


def submit(filename: str, data: bytes, source: str, sample_id: str | None = None) -> dict:
    run = pipeline.new_run(filename, data, source, sample_id)
    store.put_file(run["id"], data)
    store.insert_run(run)
    executor.submit(pipeline.execute, store, run["id"])
    return {"run_id": run["id"]}


def load_manifest() -> list[dict]:
    p = config.SAMPLES_DIR / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


# --- Health / reference data ----------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"ok": True, "store": store.kind, "gemini": structuring.gemini_available(),
            "gemini_model": config.GEMINI_MODEL if structuring.gemini_available() else None,
            "ocr": extraction.ocr_available(), "stage_delay": config.STAGE_DELAY,
            "ocr_threads": config.OCR_THREADS, "ocr_max_side": config.OCR_MAX_SIDE,
            "tolerance": {"pct": config.TOLERANCE_PCT, "abs": config.TOLERANCE_ABS}}


@app.get("/api/purchase-orders")
def purchase_orders():
    out = []
    for p in store.list_pos():
        p["remaining"] = round(p["po_amount"] - p["billed_amount"], 2)
        out.append(p)
    return out


@app.get("/api/vendors")
def vendors():
    return reference.vendors()


@app.get("/api/samples")
def samples():
    return load_manifest()


@app.get("/api/samples/{sample_id}/file")
def sample_file(sample_id: str):
    s = next((s for s in load_manifest() if s["id"] == sample_id), None)
    if not s:
        raise HTTPException(404, "Unknown sample")
    return FileResponse(config.SAMPLES_DIR / s["file"], media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{s["file"]}"'})


# --- Runs -------------------------------------------------------------------------------------
@app.post("/api/runs")
async def create_run(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File larger than {config.MAX_UPLOAD_MB} MB")
    return submit(file.filename or "invoice.pdf", data, "upload")


@app.post("/api/runs/sample/{sample_id}")
def create_sample_run(sample_id: str):
    s = next((s for s in load_manifest() if s["id"] == sample_id), None)
    if not s:
        raise HTTPException(404, "Unknown sample")
    data = (config.SAMPLES_DIR / s["file"]).read_bytes()
    return submit(s["file"], data, "sample", sample_id)


@app.get("/api/runs")
def list_runs(limit: int = 200):
    runs = store.list_runs(limit)
    keep = ("id", "created_at", "filename", "source", "status", "final_status", "vendor_name", "vendor_id",
            "invoice_number", "invoice_date", "po_number", "total", "currency", "duration_ms", "review")
    out = []
    for r in runs:
        item = {k: r.get(k) for k in keep}
        d = r.get("decision") or {}
        item["decision"] = d.get("status")
        item["headline"] = d.get("headline")
        item["path"] = (r.get("extraction") or {}).get("path")
        item["engine"] = (r.get("extraction") or {}).get("engine")
        out.append(item)
    return out


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    run = store.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str, request: Request):
    """Server-Sent Events: pushes the full run snapshot every time a stage changes."""
    async def gen():
        last = None
        while True:
            if await request.is_disconnected():
                break
            run = await run_in_threadpool(store.get_run, run_id)
            if run is None:
                yield "event: missing\ndata: {}\n\n"
                break
            if run["version"] != last:
                last = run["version"]
                yield f"data: {json.dumps(run, default=str)}\n\n"
            if run["status"] in ("completed", "error"):
                yield "event: done\ndata: {}\n\n"
                break
            await asyncio.sleep(0.2)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/runs/{run_id}/file")
def run_file(run_id: str):
    run = store.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    data = pipeline.load_file(store, run)
    if data is None:
        raise HTTPException(404, "File not found")
    ext = Path(run["file_path"]).suffix.lower()
    media = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
             ".jpeg": "image/jpeg"}.get(ext, "application/octet-stream")
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'inline; filename="{run["filename"]}"'})


class ReviewIn(BaseModel):
    action: str  # approve | reject
    note: str = ""
    reviewer: str = ""


@app.post("/api/runs/{run_id}/review")
def review_run(run_id: str, body: ReviewIn):
    if body.action not in ("approve", "reject"):
        raise HTTPException(400, "action must be approve or reject")
    try:
        return pipeline.apply_review(store, run_id, body.action, body.note.strip(), body.reviewer.strip())
    except KeyError:
        raise HTTPException(404, "Run not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


# --- Dashboard stats -----------------------------------------------------------------------------
@app.get("/api/stats")
def stats():
    runs = [r for r in store.list_runs(5000) if r.get("status") in ("completed", "error")]
    by_status = Counter(r.get("final_status") for r in runs)
    auto_approved = sum(1 for r in runs if (r.get("decision") or {}).get("status") == "APPROVED")
    human_resolved = sum(1 for r in runs if r.get("review"))
    days = defaultdict(lambda: {"APPROVED": 0, "NEEDS_REVIEW": 0, "REJECTED": 0})
    for r in runs:
        days[r["created_at"][:10]][r.get("final_status") or "NEEDS_REVIEW"] += 1
    reasons = Counter()
    for r in runs:
        for c in r.get("checks", []):
            if c["result"] in ("fail", "warn") and c["severity"] in ("block", "review"):
                phrase = "amount exceeds the PO" if c["id"] == "amount_over_po" else ISSUES.get(c["id"], c["label"])
                reasons[phrase[0].upper() + phrase[1:]] += 1
    paths = Counter((r.get("extraction") or {}).get("path") or "unreadable" for r in runs)
    durations = [r["duration_ms"] for r in runs if r.get("duration_ms")]
    value_approved = sum((r.get("total") or 0) for r in runs if r.get("final_status") == "APPROVED")
    value_held = sum((r.get("total") or 0) for r in runs if r.get("final_status") == "NEEDS_REVIEW")
    value_blocked = sum((r.get("total") or 0) for r in runs if r.get("final_status") == "REJECTED")
    return {
        "total": len(runs),
        "approved": by_status.get("APPROVED", 0),
        "needs_review": by_status.get("NEEDS_REVIEW", 0),
        "rejected": by_status.get("REJECTED", 0),
        "auto_approved": auto_approved,
        "human_resolved": human_resolved,
        "stp_rate": round(auto_approved / len(runs), 3) if runs else 0,
        "value_approved": round(value_approved, 2),
        "value_held": round(value_held, 2),
        "value_blocked": round(value_blocked, 2),
        "avg_duration_ms": round(sum(durations) / len(durations)) if durations else 0,
        "by_day": [{"day": d, **v} for d, v in sorted(days.items())],
        "top_reasons": [{"reason": k, "count": v} for k, v in reasons.most_common(6)],
        "paths": dict(paths),
    }


@app.post("/api/admin/reset")
def reset():
    """Clear run history and restore PO balances - used to rehearse the demo from a clean slate."""
    store.clear_runs()
    store.replace_pos(reference.seed_purchase_orders())
    for p in config.UPLOAD_DIR.glob("*"):
        try:
            p.unlink()
        except OSError:
            pass
    return {"ok": True}


# --- Serve the React build (single deployable) ----------------------------------------------------
if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        candidate = config.FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(config.FRONTEND_DIST / "index.html")
