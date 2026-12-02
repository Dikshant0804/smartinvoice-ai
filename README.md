# SmartInvoice AI: invoice PDF → reasoned payment decision

SmartInvoice AI takes a vendor invoice (a digital PDF, a scanned PDF or a phone photo) and produces one of three outcomes: **Approve**, **Hold for review** or **Reject**. Each outcome comes with the reasons, the next actions and, when the vendor has to fix something, a draft email to them. Every stage is shown live while it runs, and each run is kept as an audit record.

> Case study PS-1 (Finance / AP).
> Live app: `<your deployed URL>` · Demo video: `<your Loom link>`

---

## The process

```mermaid
flowchart LR
  A[Invoice PDF / scan / photo] --> B[1 Receive<br/>SHA-256, open, sanity]
  B --> C[2 Read text layer<br/>PyMuPDF, per page]
  C -->|page has no text| D[3 OCR<br/>PaddleOCR models]
  C -->|text found| E
  D --> E[4 AI extraction<br/>Gemini → strict JSON<br/>+ grounding check]
  E --> F[5 Validate<br/>fields, arithmetic, dates]
  F --> G[6 Match<br/>vendor master, PO,<br/>tolerance, PO balance]
  G --> H[7 Duplicates<br/>file, number, look-alike]
  H --> I{8 Decision}
  I -->|all checks pass| J[Approve → bill PO]
  I -->|any review issue| K[Hold → human decides]
  I -->|any blocking issue| L[Reject]
```

| # | Stage | What it does | Tech |
|---|---|---|---|
| 1 | Receive | Fingerprints the file (SHA-256) and rejects unreadable, password-protected or non-invoice files with a message to the vendor | PyMuPDF |
| 2 | Read text layer | Reads selectable text **page by page** and rebuilds reading-order lines so table columns survive | PyMuPDF |
| 3 | OCR | Runs **only on pages with no text layer**, so hybrid PDFs work too. Reports a confidence score | RapidOCR (PaddleOCR PP-OCR models on ONNX Runtime) |
| 4 | AI extraction | Converts the text to strict JSON using a response schema, then **checks every critical value against the source text** to catch misreads and hallucinations | Gemini (`gemini-flash-latest`), with a rule-based fallback |
| 5 | Validate | Checks required fields, qty × price = amount, lines = subtotal, subtotal + tax = total, tax vs stated rate, and that dates are plausible | Python |
| 6 | Match | Fuzzy-matches the vendor master, checks vendor status and tax ID, resolves the PO (explicit or inferred), checks PO ownership and status, and applies the **tolerance to the cumulative amount billed on the PO** | Python |
| 7 | Duplicates | Looks for the same file, the same vendor + normalised invoice number, or the same vendor + amount within 14 days | Python + DB |
| 8 | Decision | Combines all checks into a single outcome, with reasons, next actions and a vendor email draft. Approved invoices draw down the PO balance | Python |

### Decision rules

Each rule produces a **check** with a result (pass / info / warn / fail) and a severity:

- **Blocks payment → Rejected**: duplicate invoice, blocked vendor, PO issued to a different vendor, unreadable file.
- **Needs human → Held for review**: missing invoice number or date, arithmetic that doesn't reconcile, amount over the PO beyond tolerance, unknown vendor, tax ID mismatch, no PO or several possible POs, closed PO, low OCR confidence, AI value not found in the document, possible duplicate.
- **Noted only → still auto-approved**: amount over the PO but within tolerance, PO inferred because exactly one open PO fits, invoice not itemised.

The tolerance is the lower of **2% of the PO or $250**; both are configurable. A held invoice can be approved or rejected in the UI with a note. That decision is written to the audit trail, and an approval draws down the PO.

---

## Edge cases (prepared, one click each)

| Scenario | Why it's hard | What the process does | Outcome |
|---|---|---|---|
| **Happy path**: Northwind, digital PDF | — | Explicit PO-4501. Lines, tax and total reconcile, and the amount exactly consumes the PO | ✅ Approved |
| **1 · Duplicate**: the same invoice re-sent as a "payment reminder" | It's a *different file* (so the hash differs), with a different layout, and the number is printed as `2026-0412` instead of `INV-2026-0412` | Normalises invoice numbers (prefixes and leading zeros ignored, so `INV-2026-0412` = `2026-0412`) and matches on vendor + number. The PO-balance check *also* fires, which gives defence in depth | ⛔ Rejected, with a vendor reply drafted |
| **2 · Missing information**: BluePeak freight bill with no invoice number or date | The easy failure is for the AI to *invent* a number or a date from "Service period: November 2026" | The prompt forbids inference, and the grounding check verifies that values exist in the source. The invoice is held, and the exact-duplicate check is skipped in favour of an amount + date look-alike check | ⚠️ Held, with a vendor email listing exactly what's missing |
| **3 · Amount mismatch**: Crestline bills $212/seat plus an un-ordered add-on | Must separate a small variance (fine) from a real overcharge, and compare **net of tax** because POs are raised pre-tax | Over by $960 (12%) against a tolerance of $160, so it's held. The next action names the buyer and asks for a change order | ⚠️ Held |
| **4 · Scanned invoice**: Harbor, photocopy, rotated, noisy | No text layer. OCR drops spaces, adds stray punctuation ("24."), and the PO is a bare `4504` | Per-page scan detection → OCR (98% confidence) → normalisation that tolerates spacing → PO `4504` resolves to `PO-4504` | ✅ Approved |
| Bonus · **Split PO** (parts 1 & 2): Ironclad | Part 2 *on its own* is under the $20k PO | Tracks the **cumulative amount billed per PO**: $12,000 + $9,500 = $21,500, over by 7.5% | Part 1 ✅ · Part 2 ⚠️ |
| Bonus · **Fraud signal**: Quickship | A blocked vendor quotes another vendor's real PO | Two blocking controls: vendor status and PO ownership | ⛔ Rejected |

Also handled outside the prepared set: corrupt files, password-protected PDFs, non-PDF uploads, phone photos (PNG/JPG), and re-uploading the exact same file. These were tested in `scripts/smoke_test.py` and in ad-hoc runs.

---

## Design decisions

1. **The LLM reads; Python decides.** Gemini only turns text into JSON. All arithmetic, matching and decisions are deterministic Python, so every decision can be explained and reproduced.
2. **Grounding check against hallucination.** After extraction, the invoice number, PO, subtotal and total must appear in the document text. If any don't, the invoice is held for a human to confirm.
3. **The process never stops because a service is down.** Without a Gemini key, or if the API call fails, a deterministic rule-based parser takes over, and the stage says so. Without MongoDB, runs are stored in a local JSON file. Both fallbacks are shown in the sidebar.
4. **OCR per page, not per document.** A scanned page inside a digital PDF still gets OCR, and digital pages never pay the OCR cost.
5. **RapidOCR instead of the full PaddleOCR install.** RapidOCR runs the same PaddleOCR detection and recognition models on ONNX Runtime. It is about a 60 MB pip install instead of the PaddlePaddle framework, works cleanly on Windows and fits in a small cloud container. For scanned pages, Gemini also receives the page image so it can correct OCR errors.
6. **Cumulative PO accounting.** POs live in the database with a billed amount, so split invoices and over-billing across invoices are caught.
7. **Defence in depth on duplicates.** Three independent signals are used: file hash, normalised vendor + invoice number, and vendor + amount + date proximity. The first two block; the third holds.
8. **Honest live view.** The UI streams each stage over Server-Sent Events. A 0.45 s pause per stage (`STAGE_DELAY`) makes the run watchable; the reported processing times exclude that pause.
9. **Race safety.** The duplicate check, PO-balance check and PO commit run under one lock, so two copies uploaded at the same moment cannot both be approved.

## Assumptions

- The PO "spreadsheet" is `backend/data/purchase_orders.csv` and the vendor master is `backend/data/vendors.csv`. They are seeded into the DB on first start.
- PO amounts are **net of tax**. The invoice's pre-tax amount (subtotal; otherwise total − tax; otherwise total with embedded tax backed out) is what gets compared.
- Ambiguous dates like `03/04/2026` are read as US month/day.
- Duplicate checks only count invoices that are approved or in review. A **rejected** invoice can be re-submitted with the same number, for example after the vendor corrects it.
- One invoice per file. Currency is taken from the invoice, or the PO currency if none is printed. No FX conversion.
- Header-level PO match (2-way). A line-level 3-way match against goods receipts is the next step (see below).

---

## Run locally

Requirements: Python 3.11+ and Node 20.19+.

```powershell
# Windows, one command (installs on first run, then serves on http://localhost:8000)
./start.ps1
```

Or manually:

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python scripts/generate_samples.py               # (re)creates the sample invoices
cd ../frontend && npm install && npm run build
cd ../backend && uvicorn app.main:app --port 8000
```

For frontend development, run `npm run dev` in `frontend/` (port 5173, which proxies `/api` to port 8000).

Optional configuration goes in `.env` at the project root (see `.env.example`). `GEMINI_API_KEY` enables Gemini and `MONGO_URI` enables MongoDB.

**Tests:** `python backend/scripts/smoke_test.py` runs all 8 scenarios through the real pipeline in an isolated store and checks each decision (`--verbose` prints every check).

## Deploy (one container)

The `Dockerfile` builds the UI and serves UI + API from FastAPI. `render.yaml` is a Render Blueprint for it.

- **Render:** Dashboard → **New + → Blueprint** → connect this GitHub repo → fill in `GEMINI_API_KEY` / `MONGO_URI` (both optional) → **Apply**. The health check is `/api/health`, and `$PORT` is honoured.
  - The free plan (0.1 CPU) handles text PDFs fast, but the scanned-invoice OCR stage takes about a minute. **Starter** (0.5 CPU) brings it to about 10 s.
  - Free instances sleep after 15 minutes idle; the first request then takes about a minute to wake. Open the URL before a demo.
- **MongoDB Atlas (free M0):** strongly recommended in the cloud. Container disks are wiped on every restart, so without it the run history and the uploaded PDFs disappear. With `MONGO_URI` set, both are stored in MongoDB.
- **Hugging Face Spaces (Docker)** is an alternative with more free CPU and RAM. Set the env vars as secrets and `app_port: 8000`.

## Project structure

```
backend/app/
  main.py          FastAPI routes, SSE live stream, stats, serves the UI
  pipeline.py      the 8-stage process, run recording, PO commit, human review
  extraction.py    PyMuPDF text layer, scan detection, OCR
  structuring.py   Gemini JSON extraction, rule-based fallback, grounding check
  validation.py    required fields, arithmetic, dates
  matching.py      vendor master, PO resolution, tolerance, cumulative billing, duplicates
  decision.py      outcome, reasons, next actions, vendor email draft
  store.py         MongoDB store and local JSON fallback
backend/data/      vendors.csv, purchase_orders.csv
backend/samples/   generated test invoices + manifest.json
backend/scripts/   generate_samples.py, smoke_test.py
frontend/src/      React UI: Process, live Run view, Dashboard (Recharts), Purchase orders
```

## What I'd build next

- Email ingestion: a watched AP inbox that turns each attachment into a run.
- Line-level 3-way match: PO line ↔ goods receipt ↔ invoice line, with unit-price and quantity variances.
- Detection of changed vendor bank details, the most common real AP fraud vector.
- Learning from reviewer overrides, to tune tolerances per vendor.
- ERP posting (NetSuite / SAP / Tally), roles and approval limits, and SLA tracking for held invoices.
