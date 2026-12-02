"""End-to-end test: runs every sample through the real pipeline in demo order and checks the decision.

Uses an isolated temporary store so it never touches your demo data.
Run:  python backend/scripts/smoke_test.py   (add --verbose to print extracted fields and checks)
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("STAGE_DELAY", "0")
os.environ["MONGO_URI"] = ""
os.environ["DATA_DIR_SANDBOX"] = "1"

from app import config, pipeline, reference  # noqa: E402
from app.store import JsonStore  # noqa: E402

verbose = "--verbose" in sys.argv
tmp = Path(tempfile.mkdtemp())
config.UPLOAD_DIR = tmp
store = JsonStore(tmp / "store.json")
store.replace_pos(reference.seed_purchase_orders())

manifest = json.loads((config.SAMPLES_DIR / "manifest.json").read_text())
failures = 0
for s in manifest:
    data = (config.SAMPLES_DIR / s["file"]).read_bytes()
    run = pipeline.new_run(s["file"], data, "sample", s["id"])
    store.insert_run(run)
    pipeline.execute(store, run["id"])
    run = store.get_run(run["id"])
    d = run["decision"]
    ok = d["status"] == s["expected"]
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {s['file']:<36} expected {s['expected']:<12} got {d['status']:<12} "
          f"[{run['extraction'].get('path')}, {run['duration_ms']} ms]")
    print(f"      {d['headline']}")
    if verbose or not ok:
        f = run["fields"] or {}
        print("      fields:", {k: v for k, v in f.items() if k != "line_items"})
        print("      lines:", len(f.get("line_items") or []))
        for c in run["checks"]:
            print(f"        [{c['result']:<4}|{c['severity']:<6}] {c['label']}: {c['message']}")
        if run.get("error"):
            print("      ERROR", run["error"], run["decision"].get("trace"))
print(f"\n{len(manifest) - failures}/{len(manifest)} scenarios behaved as expected")
sys.exit(1 if failures else 0)
