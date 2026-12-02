"""Decision engine: turns the list of checks into APPROVED / NEEDS_REVIEW / REJECTED with an explanation
an AP clerk (or auditor) can read, the next actions, and - when the vendor must fix something - a draft
message to the vendor."""
from __future__ import annotations

from .checks import money

LABELS = {
    "APPROVED": "Approved for payment",
    "NEEDS_REVIEW": "Held for AP review",
    "REJECTED": "Rejected",
}


ISSUES = {
    "missing_vendor": "vendor name missing", "missing_invoice_number": "invoice number missing",
    "missing_invoice_date": "invoice date missing", "missing_total": "amount payable not stated",
    "line_math": "line items don't multiply out", "subtotal_math": "line items don't add up to the subtotal",
    "total_math": "subtotal + tax doesn't equal the total", "tax_rate": "tax doesn't match the stated rate",
    "future_date": "invoice is future-dated", "stale_invoice": "invoice is unusually old",
    "due_before_issue": "due date precedes invoice date", "ocr_confidence": "low OCR confidence",
    "grounding": "AI-extracted values not found in the document", "vendor_unknown": "vendor not in the approved master",
    "vendor_fuzzy": "vendor identity uncertain", "vendor_blocked": "vendor is blocked",
    "tax_id_mismatch": "tax ID differs from the vendor master", "po_not_found": "cited PO does not exist",
    "po_ambiguous": "no PO number and several POs could fit", "po_missing": "no purchase order",
    "po_vendor_mismatch": "PO belongs to a different vendor", "po_closed": "PO is closed",
    "currency_mismatch": "currency differs from the PO", "amount_unknown": "amount could not be determined",
    "dup_same_file": "identical file already processed", "dup_invoice_number": "duplicate invoice number",
    "dup_fuzzy": "possible duplicate (same vendor and amount)",
}


def issue_phrase(c: dict, cur: str) -> str:
    if c["id"] == "amount_over_po" and c.get("data"):
        return f"amount exceeds the PO by {money(c['data']['over'], cur)} ({c['data']['pct']:.1%})"
    return ISSUES.get(c["id"], c["label"].lower())


def decide(checks: list[dict], f: dict, derived: dict, vendor: dict | None, po_info: dict,
           extraction: dict) -> dict:
    blocking = [c for c in checks if c["result"] == "fail" and c["severity"] == "block"]
    review = [c for c in checks if c["result"] in ("fail", "warn") and c["severity"] == "review"]
    notes = [c for c in checks if c["result"] in ("warn", "info") and c["severity"] == "none"]
    passed = [c for c in checks if c["result"] == "pass"]
    cur = f.get("currency") or "USD"
    po = po_info.get("po")

    if blocking:
        status = "REJECTED"
        headline = blocking[0]["message"] if len(blocking) == 1 else \
            "Rejected: " + "; ".join(issue_phrase(c, cur) for c in blocking) + "."
    elif review:
        status = "NEEDS_REVIEW"
        headline = "Held for review: " + "; ".join(issue_phrase(c, cur) for c in review) + "."
    else:
        status = "APPROVED"
        bits = [f"Matches {po['po_number']}" if po else "Validated"]
        if po_info.get("method") == "inferred":
            bits[0] += " (inferred)"
        headline = f"{bits[0]}; all {len(passed)} checks passed. Ready to schedule {money(derived.get('total'), cur)}."
        if vendor and vendor.get("payment_terms"):
            headline += f" Terms: {vendor['payment_terms']}."

    reasons = [c["message"] for c in blocking + review]
    if status == "APPROVED":
        order = ["vendor_match", "po_found", "po_inferred", "amount_within_po", "amount_within_tolerance",
                 "total_math", "dup_invoice_number"]
        by_id = {c["id"]: c for c in checks}
        reasons = [by_id[i]["message"] for i in order if i in by_id and by_id[i]["result"] in ("pass", "warn")]
    actions = []
    for c in blocking + review:
        if c.get("action") and c["action"] not in actions:
            actions.append(c["action"])
    if status == "APPROVED":
        actions.append(f"Post to ledger and schedule payment"
                       + (f" against {po['po_number']}" if po else "") + ".")

    vendor_asks = [c["vendor_ask"] for c in blocking + review if c.get("vendor_ask")]
    vendor_message = None
    if status != "APPROVED" and (vendor_asks or any(c["id"].startswith("dup_") for c in blocking)):
        vendor_message = draft_vendor_message(status, vendor_asks, f, derived, vendor, blocking)

    # Confidence in the *extraction* (not the decision): lower for OCR and for ungrounded AI values.
    conf = 0.98
    if extraction.get("ocr_confidence") is not None:
        conf = min(conf, extraction["ocr_confidence"])
    if any(not g["grounded"] for g in extraction.get("grounding", [])):
        conf -= 0.2
    if extraction.get("engine", "").startswith("rules"):
        conf -= 0.03

    return {
        "status": status,
        "label": LABELS[status],
        "headline": headline,
        "reasons": reasons,
        "notes": [c["message"] for c in notes],
        "next_actions": actions,
        "vendor_message": vendor_message,
        "counts": {"passed": len(passed), "blocking": len(blocking), "review": len(review), "notes": len(notes)},
        "extraction_confidence": round(max(conf, 0.0), 2),
    }


def draft_vendor_message(status, asks, f, derived, vendor, blocking) -> dict:
    vname = vendor["vendor_name"] if vendor else (f.get("vendor_name") or "Vendor")
    ref = f.get("invoice_number") or (f"dated {f['invoice_date']}" if f.get("invoice_date") else "received")
    amount = money(derived.get("total"), f.get("currency") or "USD")
    if any(c["id"].startswith("dup_") for c in blocking):
        subject = f"Invoice {ref} - already received"
        body = (f"Hello {vname} team,\n\nWe received another copy of invoice {ref} ({amount}). This invoice is "
                f"already in our system and is being processed, so we will not process this copy. There is no "
                f"need to re-send it.\n\nIf this is a new, separate charge, please issue it with a new invoice "
                f"number.\n\nThank you,\nAccounts Payable")
    else:
        lines = "\n".join(f"  - {a}" for a in dict.fromkeys(asks))
        subject = f"Invoice {ref} ({amount}) - information needed before payment"
        body = (f"Hello {vname} team,\n\nThank you for your invoice {ref} for {amount}. Before we can schedule "
                f"payment we need:\n{lines}\n\nPlease reply to this email with the corrected invoice or the "
                f"missing details. Payment terms start from the date we receive a complete invoice.\n\n"
                f"Thank you,\nAccounts Payable")
    return {"to": vendor.get("email") if vendor else None, "subject": subject, "body": body}
