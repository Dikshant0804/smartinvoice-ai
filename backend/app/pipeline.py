"""The invoice process. Each stage records what it did into the run document as it executes,
so the UI can stream it live and the run remains a complete audit record afterwards."""
from __future__ import annotations

import logging
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config, extraction, matching, structuring, validation
from .checks import make_check, money
from .decision import decide

log = logging.getLogger("pipeline")

STAGES = [
    ("ingest", "Receive document", "Open the file, fingerprint it (SHA-256) and check it is a readable PDF."),
    ("extract_text", "Read text layer", "PyMuPDF reads selectable text page by page and flags pages with no text layer."),
    ("ocr", "OCR scanned pages", "Pages without a text layer are rendered at 200 DPI and read with OCR (PaddleOCR models via RapidOCR)."),
    ("structure", "AI field extraction", "Gemini converts the text into strict JSON; every critical value is then grounded against the source."),
    ("validate", "Validate fields & arithmetic", "Required fields, qty x price, lines vs subtotal, subtotal + tax vs total, date sanity."),
    ("match", "Vendor & PO match", "Vendor master lookup, PO resolution (explicit or inferred), tolerance and split-billing balance."),
    ("duplicates", "Duplicate detection", "Same file, same vendor + invoice number, or same vendor + amount within 14 days."),
    ("decision", "Decision", "Combine all checks into approve / review / reject with reasons and next actions."),
]

DECISION_LOCK = threading.Lock()  # duplicate + PO-balance checks and the commit must be atomic


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class DocumentProblem(Exception):
    """The file itself is unusable (wrong type, encrypted, corrupt)."""


def new_run(filename: str, data: bytes, source: str, sample_id: str | None = None) -> dict:
    run_id = uuid.uuid4().hex[:8]
    path = config.UPLOAD_DIR / f"{run_id}{Path(filename).suffix.lower() or '.pdf'}"
    path.write_bytes(data)
    return {
        "id": run_id, "created_at": now(), "updated_at": now(), "version": 0,
        "filename": filename, "source": source, "sample_id": sample_id,
        "file_path": str(path), "file_hash": extraction.sha256(data), "size_bytes": len(data),
        "status": "queued", "error": None, "duration_ms": None,
        "stages": [{"id": s, "label": l, "description": d, "status": "pending", "summary": None,
                    "details": {}, "started_at": None, "duration_ms": None} for s, l, d in STAGES],
        "checks": [], "extraction": {}, "fields": None, "derived": {}, "vendor": None, "po_match": {},
        "decision": None, "final_status": None, "review": None, "raw_text": "",
        "audit": [{"at": now(), "actor": "system", "event": f"Invoice received via {source}: {filename}"}],
        # denormalised for dashboard queries and duplicate lookups
        "vendor_id": None, "vendor_name": None, "invoice_number": None, "invoice_number_norm": None,
        "invoice_date": None, "po_number": None, "total": None, "currency": None,
    }


def load_file(store, run: dict) -> bytes | None:
    """The original invoice: from local disk if present, else from the DB (cloud disks are ephemeral)."""
    p = Path(run["file_path"])
    if p.exists():
        return p.read_bytes()
    return store.get_file(run["id"])


class Recorder:
    def __init__(self, store, run: dict):
        self.store, self.run = store, run

    def save(self):
        self.run["version"] += 1
        self.run["updated_at"] = now()
        self.store.save_run(self.run)

    def audit(self, event: str, actor: str = "system"):
        self.run["audit"].append({"at": now(), "actor": actor, "event": event})

    def stage_doc(self, sid):
        return next(s for s in self.run["stages"] if s["id"] == sid)

    def add_checks(self, checks):
        self.run["checks"].extend(checks)

    @contextmanager
    def stage(self, sid):
        st = self.stage_doc(sid)
        st.update(status="running", started_at=now())
        self.save()
        t0 = time.perf_counter()
        ctx = {"status": None, "summary": None, "details": {}}
        try:
            yield ctx
        except Exception as e:
            st.update(status="failed" if isinstance(e, DocumentProblem) else "error", summary=str(e),
                      duration_ms=round((time.perf_counter() - t0) * 1000))
            self.save()
            raise
        elapsed = time.perf_counter() - t0
        self.run["compute_ms"] = round(self.run.get("compute_ms", 0) + elapsed * 1000, 1)
        if elapsed < config.STAGE_DELAY:
            time.sleep(config.STAGE_DELAY - elapsed)  # pacing so the live view is followable
        if ctx["status"] is None:
            own = [c for c in self.run["checks"] if c["stage"] == sid]
            ctx["status"] = "failed" if any(c["result"] == "fail" for c in own) else \
                "warning" if any(c["result"] == "warn" for c in own) else "passed"
        st.update(status=ctx["status"], summary=ctx["summary"], details=ctx["details"],
                  duration_ms=round(elapsed * 1000, 1))  # real work only, excludes display pacing
        self.save()


def execute(store, run_id: str) -> None:
    run = store.get_run(run_id)
    rec = Recorder(store, run)
    run["status"] = "running"
    t_start = time.perf_counter()
    data = load_file(store, run) or b""
    try:
        # 1. Ingest ---------------------------------------------------------------------------
        with rec.stage("ingest") as st:
            try:
                doc = extraction.open_document(data, run["filename"])
            except ValueError as e:
                raise DocumentProblem(str(e))
            except Exception:
                raise DocumentProblem("The file is corrupt or not a valid PDF.")
            if doc.needs_pass:
                raise DocumentProblem("The PDF is password-protected and cannot be read.")
            if doc.page_count == 0:
                raise DocumentProblem("The PDF has no pages.")
            st["summary"] = f"{doc.page_count} page(s) · {run['size_bytes'] / 1024:.0f} KB · SHA-256 {run['file_hash'][:12]}…"
            st["details"] = {"pages": doc.page_count, "sha256": run["file_hash"], "bytes": run["size_bytes"],
                             "producer": (doc.metadata or {}).get("producer") or None}

        # 2. Text layer -----------------------------------------------------------------------
        with rec.stage("extract_text") as st:
            doc_text, needs_ocr = extraction.read_document(doc)
            native = [p.number for p in doc_text.pages if p.number not in needs_ocr]
            st["summary"] = (f"Text layer found on all {len(native)} page(s)." if not needs_ocr else
                             f"{len(needs_ocr)} of {doc.page_count} page(s) have no text layer -> scanned, routing to OCR.")
            st["status"] = "passed" if not needs_ocr else "warning"
            st["details"] = {"pages": [{"page": p.number, "characters": p.chars, "has_images": p.has_images,
                                        "scanned": p.number in needs_ocr} for p in doc_text.pages]}

        # 3. OCR ------------------------------------------------------------------------------
        ocr_conf = None
        with rec.stage("ocr") as st:
            if not needs_ocr:
                st["status"] = "skipped"
                st["summary"] = "Skipped - every page has machine-readable text."
            elif not extraction.ocr_available():
                st["status"] = "warning"
                st["summary"] = "OCR engine not installed; relying on Gemini vision for scanned pages."
            else:
                extraction.run_ocr(doc, doc_text, needs_ocr)
                confs = [p.ocr_confidence for p in doc_text.pages if p.ocr_confidence is not None]
                ocr_conf = round(sum(confs) / len(confs), 3) if confs else 0.0
                lines = sum(p.ocr_lines for p in doc_text.pages)
                st["summary"] = f"OCR read {lines} text regions on {len(needs_ocr)} page(s) · mean confidence {ocr_conf:.0%}"
                st["details"] = {"engine": "RapidOCR (PaddleOCR PP-OCR models, ONNX Runtime)",
                                 "mean_confidence": ocr_conf, "text_regions": lines,
                                 "dpi": extraction.ocr_dpi(doc[needs_ocr[0] - 1])}
                if ocr_conf < config.MIN_OCR_CONFIDENCE:
                    rec.add_checks([make_check("ocr_confidence", "ocr", "OCR confidence acceptable", "warn",
                                               f"Mean OCR confidence {ocr_conf:.0%} is below {config.MIN_OCR_CONFIDENCE:.0%}; "
                                               "a human should confirm the key values against the image.", "review",
                                               action="Verify invoice number and amounts against the scanned image.")])
                else:
                    rec.add_checks([make_check("ocr_confidence", "ocr", "OCR confidence acceptable", "pass",
                                               f"Mean OCR confidence {ocr_conf:.0%}.")])
        run["raw_text"] = doc_text.text
        path = "ocr" if needs_ocr and len(needs_ocr) == doc.page_count else ("hybrid" if needs_ocr else "text-layer")

        # 4. Structure (LLM) ---------------------------------------------------------------------
        with rec.stage("structure") as st:
            images = []
            if needs_ocr and structuring.gemini_available():
                images = [extraction.render_page_png(doc[n - 1], dpi=150) for n in needs_ocr]
            res = structuring.structure(doc_text.text, images)
            f = res["fields"]
            run["fields"] = f
            ungrounded = [g for g in res["grounding"] if not g["grounded"]]
            if ungrounded:
                rec.add_checks([make_check("grounding", "structure", "Extracted values found in document", "warn",
                                           "Not found in the document text: " + ", ".join(
                                               f"{g['field']} = {g['value']}" for g in ungrounded)
                                           + ". Possible misread or AI hallucination.", "review",
                                           action="Confirm the flagged values against the PDF.")])
            elif res["grounding"]:
                rec.add_checks([make_check("grounding", "structure", "Extracted values found in document", "pass",
                                           f"{len(res['grounding'])} critical values verified against the source text.")])
            filled = sum(1 for k, v in f.items() if v not in (None, [], ""))
            st["summary"] = (f"{res['engine']} · {filled}/{len(f)} fields · {len(f['line_items'])} line items"
                             + (f" · {res['warnings'][0]}" if res["warnings"] else ""))
            st["details"] = {"engine": res["engine"], "grounding": res["grounding"], "warnings": res["warnings"],
                             "sent_images": len(images)}
            run["extraction"] = {"engine": res["engine"], "path": path, "ocr_confidence": ocr_conf,
                                 "grounding": res["grounding"], "warnings": res["warnings"],
                                 "scanned_pages": needs_ocr, "pages": doc.page_count}

        # 5. Validate -------------------------------------------------------------------------
        with rec.stage("validate") as st:
            vchecks, derived = validation.validate(f)
            rec.add_checks(vchecks)
            run["derived"] = derived
            fails = sum(1 for c in vchecks if c["result"] in ("fail", "warn"))
            st["summary"] = (f"{len(vchecks)} checks · {fails} issue(s)" if fails else f"All {len(vchecks)} checks passed") \
                + (f" · missing: {', '.join(derived['missing_fields'])}" if derived["missing_fields"] else "")

        cur = f.get("currency") or "USD"
        run.update(invoice_number=f["invoice_number"],
                   invoice_number_norm=matching.norm_invoice_number(f["invoice_number"]),
                   invoice_date=f["invoice_date"], total=derived["total"], currency=cur,
                   vendor_name=f["vendor_name"])

        with DECISION_LOCK:
            # 6. Vendor + PO -----------------------------------------------------------------------
            with rec.stage("match") as st:
                vchecks, vendor = matching.match_vendor(f)
                pchecks, po_info = matching.match_po(f, derived, vendor, store)
                rec.add_checks(vchecks + pchecks)
                run["vendor"] = vendor
                run["vendor_id"] = vendor["vendor_id"] if vendor else None
                if vendor:
                    run["vendor_name"] = vendor["vendor_name"]
                run["po_match"] = po_info
                run["po_number"] = po_info["po"]["po_number"] if po_info.get("po") else f["po_number"]
                po = po_info.get("po")
                st["summary"] = ((vendor["vendor_id"] + " " + vendor["vendor_name"]) if vendor else "Vendor not matched") \
                    + (f" · {po['po_number']} ({po_info['method']}) · remaining before this invoice "
                       f"{money(po['remaining'], cur)}" if po else " · no PO matched")
                st["details"] = {"po_method": po_info.get("method"), "candidates": po_info.get("candidates")}

            # 7. Duplicates -------------------------------------------------------------------------
            with rec.stage("duplicates") as st:
                dchecks = matching.check_duplicates(run["id"], f, derived, run["file_hash"], vendor, store)
                rec.add_checks(dchecks)
                hits = [c for c in dchecks if c["result"] in ("fail", "warn")]
                st["summary"] = hits[0]["message"] if hits else "No duplicates found (file hash, invoice number, amount + date)."

            # 8. Decision ---------------------------------------------------------------------------
            with rec.stage("decision") as st:
                d = decide(run["checks"], f, derived, vendor, po_info, run["extraction"])
                run["decision"] = d
                run["final_status"] = d["status"]
                if d["status"] == "APPROVED":
                    commit_to_po(store, run)
                st["status"] = {"APPROVED": "passed", "NEEDS_REVIEW": "warning", "REJECTED": "failed"}[d["status"]]
                st["summary"] = f"{d['label']} - {d['headline']}"
                rec.audit(f"Decision: {d['label']}. {d['headline']}")

        run["status"] = "completed"
    except DocumentProblem as e:
        _skip_rest(run)
        run["decision"] = {
            "status": "REJECTED", "label": "Rejected", "headline": f"Unreadable document: {e}",
            "reasons": [str(e)], "notes": [], "next_actions": ["Return to the vendor and request a standard PDF invoice."],
            "vendor_message": {"to": None, "subject": "Your invoice could not be opened",
                               "body": f"Hello,\n\nWe could not process the invoice you sent: {e} Please re-send it "
                                       "as a standard, unprotected PDF.\n\nThank you,\nAccounts Payable"},
            "counts": {"passed": 0, "blocking": 1, "review": 0, "notes": 0}, "extraction_confidence": 0}
        run["final_status"] = "REJECTED"
        run["status"] = "completed"
        rec.audit(f"Rejected at ingest: {e}")
    except Exception as e:  # unexpected bug: keep the run visible instead of losing it
        log.exception("run %s failed", run_id)
        _skip_rest(run)
        run["status"] = "error"
        run["error"] = f"{type(e).__name__}: {e}"
        run["final_status"] = "NEEDS_REVIEW"
        run["decision"] = {"status": "NEEDS_REVIEW", "label": "Held for AP review",
                           "headline": "The process hit an unexpected error; a human must process this invoice.",
                           "reasons": [run["error"]], "notes": [], "next_actions": ["Process manually."],
                           "vendor_message": None, "counts": {}, "extraction_confidence": 0,
                           "trace": traceback.format_exc()[-1500:]}
        rec.audit(f"Process error: {run['error']}")
    run["duration_ms"] = max(1, round(run.get("compute_ms", 0)))     # processing time (sum of stage work)
    run["wall_ms"] = round((time.perf_counter() - t_start) * 1000)    # includes the live-view pacing
    rec.save()


def _skip_rest(run):
    for s in run["stages"]:
        if s["status"] in ("pending", "running"):
            s["status"] = "skipped" if s["status"] == "pending" else "error"


def commit_to_po(store, run) -> None:
    po_info = run.get("po_match") or {}
    po = po_info.get("po")
    net = run.get("derived", {}).get("net_amount")
    if not po or net is None:
        return
    fresh = store.get_po(po["po_number"])
    if not fresh:
        return
    fresh["billed_amount"] = round(fresh["billed_amount"] + net, 2)
    fresh["invoices"].append({"run_id": run["id"], "invoice_number": run.get("invoice_number"),
                              "amount": net, "approved_at": now()})
    store.save_po(fresh)
    run["audit"].append({"at": now(), "actor": "system",
                         "event": f"Billed {money(net, run.get('currency'))} against {fresh['po_number']} "
                                  f"(now {money(fresh['billed_amount'], run.get('currency'))} of "
                                  f"{money(fresh['po_amount'], run.get('currency'))})"})


def apply_review(store, run_id: str, action: str, note: str, reviewer: str) -> dict:
    with DECISION_LOCK:
        run = store.get_run(run_id)
        if not run:
            raise KeyError(run_id)
        if run.get("final_status") != "NEEDS_REVIEW" or run.get("review"):
            raise ValueError("Only invoices that are waiting for review can be reviewed.")
        rec = Recorder(store, run)
        run["review"] = {"action": action, "note": note, "reviewer": reviewer or "AP reviewer", "at": now()}
        if action == "approve":
            run["final_status"] = "APPROVED"
            commit_to_po(store, run)
        else:
            run["final_status"] = "REJECTED"
        rec.audit(f"{'Approved' if action == 'approve' else 'Rejected'} by {run['review']['reviewer']}"
                  + (f": {note}" if note else ""), actor="human")
        rec.save()
        return run
