# 5-minute demo video: plan and script

Goal: show the process **running live** on the happy path plus the 4 edge cases, and explain the *why* behind the design. No slides. Just the app.

---

## Before you record (10 minutes of prep)

1. **Start the app:** `./start.ps1` from the project root (or open your deployed URL).
2. **Decide on Gemini.** If you have a key, put `GEMINI_API_KEY=...` in `.env` and restart. The sidebar should say *AI extraction: Gemini*. Rehearse all 5 runs with the key on at least once. If anything looks off, remove the key; the rule-based fallback is fully tested.
3. **Click "Reset demo data"** in the sidebar. The history is now empty and every PO balance is full. *Always do this right before recording.* The duplicate scenario depends on the happy path being run first.
4. Browser: Chrome, zoom **110%**, window maximised, bookmarks bar hidden, notifications off (Windows Focus Assist on).
5. Open two tabs: **Process invoice** (`/`) and **Dashboard** (`/dashboard`).
6. Recorder: **Loom** (free), *Screen + Camera* (small bubble, bottom-left), 1080p. Do one 20-second test recording to check the mic level.
7. Rehearse twice with a timer. Don't read the script word for word: know the beats and say them naturally.

---

## The script (≈ 5:00)

### 0:00–0:25 · The problem and what you built
*Screen: Process invoice page.*

> "Hi, I'm [your name]. For PS-1 I built SmartInvoice AI. It takes a vendor invoice PDF and makes the call an AP clerk makes today: approve it, hold it for review, or reject it. It explains why, and shows every step while it happens.
> The inputs are realistic test invoices in different vendor layouts, a purchase-order spreadsheet and an approved-vendor master."

### 0:25–0:45 · The process in one breath
*Point at the 8-step strip.*

> "Eight stages. PyMuPDF reads the text layer, and OCR runs only on pages that are scanned. Gemini turns the text into strict JSON. Then Python does everything that has to be right: validation, vendor and PO matching, duplicate detection and the decision. The AI reads; deterministic code decides. That's what makes every decision auditable."

### 0:45–1:45 · Happy path, live
*Click **Run** on "Clean invoice, exact PO match". Narrate while the stages tick.*

> "This is a clean digital invoice from Northwind. You can see each stage as it executes. It found a text layer, so OCR is skipped.
> AI extraction: and note this check, *extracted values found in document*. Every critical value the model returns is verified against the source text, so a hallucinated number can't slip through.
> Validation: quantity times price, lines add up to the subtotal, subtotal plus tax equals the total.
> Matching: the vendor is in the master, the tax ID matches, it cites PO-4501, and that PO belongs to this vendor.
> No duplicates. **Approved for payment.**"

*Click the **Extracted data** tab (show the ✓ verified badges), then the **PO match** tab.*

> "Here's the PO match. This invoice exactly consumes PO-4501, so the PO is now fully billed. That matters for the next case."

### 1:45–2:25 · Edge case 1: duplicate
*Back to Process → Run "Duplicate - re-sent as a payment reminder".*

> "A week later, the vendor's collections system re-sends the same invoice as a reminder. It's a different file with a different layout, and the number is printed without the INV prefix. A file-hash check would miss it.
> The process normalises invoice numbers and matches vendor plus number, so it's **rejected as a duplicate**. And the PO-balance check independently flags it, because the PO is already fully billed. That's two layers of protection.
> It even drafts the reply to the vendor."

### 2:25–3:05 · Edge case 2: missing information
*Run "Missing invoice number and date".*

> "This freight bill has no invoice number and no date, only a service period. The dangerous behaviour is for the AI to invent one. The prompt forbids it and the grounding check enforces it.
> So it's **held**. It can't do an exact duplicate check without a number, so it falls back to an amount-and-date check. It also drafts an email to the vendor asking for exactly the two missing fields."

*Click **Show** on the draft message for two seconds.*

### 3:05–3:50 · Edge case 3: amount mismatch + human in the loop
*Run "Amount exceeds PO beyond tolerance".*

> "Crestline's PO was 40 seats at $200. They billed $212 a seat plus a support add-on nobody ordered. I compare the **pre-tax** amount, because POs are raised net of tax. It's $960 over, 12%, against a tolerance of 2% capped at $250. So it's held, and the next action names the buyer and asks for a change order."

*Type your name and the note "Buyer approved change order CO-17", then click **Approve for payment**.*

> "A human makes the final call. The decision and the note go into the audit trail, and the PO balance is updated."

*(Optional, 3 seconds: click the **Audit trail** tab.)*

### 3:50–4:25 · Edge case 4: scanned invoice
*Run "Scanned paper invoice (image only)".*

> "Last one: a photocopied invoice. No text layer, slightly rotated, noisy. Stage 2 detects that the page has no text and routes it to OCR, using PaddleOCR's models. That's the only stage that takes a few seconds.
> OCR confidence is 98%. The PO is written as a bare '4504', which the matcher resolves to PO-4504. **Approved.** If OCR confidence were low, it would be held for a human instead of guessing."

*Click the **Raw text** tab for two seconds to show the OCR output.*

### 4:25–4:50 · Dashboard
*Switch to the Dashboard tab.*

> "The dashboard shows every run with its outcome and reason: the straight-through rate, value on hold, value blocked, and *why* invoices were held or rejected. That's how an AP lead would see where the process, or the vendors, need attention."

### 4:50–5:00 · Close

> "So: AI for reading messy documents, deterministic rules for money decisions, and a human for anything that's genuinely a judgement call. Thanks for watching."

---

## If something goes wrong while recording
- Keep talking and re-run the scenario. Loom lets you trim the start and end only, so it's often faster to just restart the take.
- If you see a duplicate where you didn't expect one, you forgot to **Reset demo data**.
- If Gemini is slow or errors, the stage falls back to the rule-based parser on its own and says so. You can mention it as a feature.

## Bonus material for the live interview (not in the 5 minutes)
- **Split PO** (Ironclad parts 1 and 2): part 2 is fine on its own but over-bills the PO cumulatively. Show the **Purchase orders** page before and after.
- **Fraud signal** (Quickship): a blocked vendor quoting another vendor's PO, with two blocking controls.
- Upload your own PDF or a **phone photo** of an invoice by drag-and-drop.

## Likely interview questions, with short answers
- **Why not let the LLM decide?** Payment decisions must be reproducible and explainable. The LLM only extracts. Every number it gives is grounded against the document and re-computed in Python.
- **What if Gemini is down?** The stage falls back to a deterministic parser, so the process never blocks. Gemini improves messy and unusual layouts; the rules handle the standard ones.
- **Why RapidOCR instead of PaddleOCR?** It runs the same PaddleOCR models on ONNX Runtime: a ~60 MB install instead of the full PaddlePaddle framework, and it fits a small container. For scanned pages Gemini also gets the image to correct OCR errors.
- **How are duplicates caught?** Three signals: file hash, normalised vendor + invoice number (both block), and vendor + same amount within 14 days (holds).
- **How does tolerance work?** The lower of 2% of the PO or $250, applied to the *cumulative* amount billed on the PO, which is what catches split invoices.
- **What would you build next?** Email inbox ingestion, a line-level 3-way match with goods receipts, bank-detail-change detection, learning tolerances from reviewer overrides, and ERP posting.
- **How would it scale to hundreds a month?** Text PDFs take milliseconds of compute; OCR takes about 5 s a page. Put the workers behind a queue. The bottleneck is Gemini rate limits, not the pipeline.
