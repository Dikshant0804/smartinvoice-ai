"""Vendor master lookup, PO matching (explicit or inferred), tolerance and split-billing, duplicates."""
from __future__ import annotations

import re
from datetime import date

from . import config, reference
from .checks import make_check, money

ACTIVE = ("APPROVED", "NEEDS_REVIEW")  # invoices that are paid or on their way to being paid


def tolerance_for(po_amount: float) -> float:
    return min(po_amount * config.TOLERANCE_PCT / 100, config.TOLERANCE_ABS)


def norm_invoice_number(s: str | None) -> str | None:
    """'INV-2026-0412', 'inv 2026/412', 'Invoice #2026-0412' -> '2026|412'."""
    if not s:
        return None
    tokens = re.findall(r"[A-Za-z]+|\d+", s.upper())
    while tokens and tokens[0] in {"INV", "INVOICE", "NO", "NUM", "BILL", "IN"}:
        tokens = tokens[1:]
    tokens = [t.lstrip("0") or "0" if t.isdigit() else t for t in tokens]
    return "|".join(tokens) or None


# --- Vendor ----------------------------------------------------------------------------------
def match_vendor(f: dict) -> tuple[list[dict], dict | None]:
    checks = []
    vendor, score = reference.match_vendor(f["vendor_name"])
    if not f["vendor_name"]:
        return checks, None
    if vendor is None or score < 0.70:
        checks.append(make_check("vendor_unknown", "match", "Vendor in approved vendor master", "fail",
                                 f"'{f['vendor_name']}' is not in the approved vendor master.", "review",
                                 action="Route to procurement for vendor onboarding before any payment."))
        return checks, None
    if score < 0.85:
        checks.append(make_check("vendor_fuzzy", "match", "Vendor in approved vendor master", "warn",
                                 f"'{f['vendor_name']}' only loosely matches '{vendor['vendor_name']}' "
                                 f"({score:.0%} similarity).", "review",
                                 action="Confirm the vendor identity (look-alike names are a fraud pattern)."))
    else:
        checks.append(make_check("vendor_match", "match", "Vendor in approved vendor master", "pass",
                                 f"Matched {vendor['vendor_id']} {vendor['vendor_name']} ({score:.0%})."))
    if vendor["status"] != "approved":
        checks.append(make_check("vendor_blocked", "match", "Vendor is active", "fail",
                                 f"{vendor['vendor_name']} is {vendor['status'].upper()} in the vendor master.",
                                 "block", action="Do not pay. Escalate to vendor management."))
    if f.get("vendor_tax_id") and vendor.get("tax_id"):
        a, b = re.sub(r"\D", "", f["vendor_tax_id"]), re.sub(r"\D", "", vendor["tax_id"])
        if a and b and a != b:
            checks.append(make_check("tax_id_mismatch", "match", "Tax ID matches vendor master", "fail",
                                     f"Invoice tax ID {f['vendor_tax_id']} differs from the master record "
                                     f"{vendor['tax_id']}.", "review",
                                     action="Verify the vendor by phone using master-file contact details "
                                            "(possible impersonation)."))
        elif a and b:
            checks.append(make_check("tax_id_match", "match", "Tax ID matches vendor master", "pass",
                                     f"Tax ID {vendor['tax_id']} matches."))
    return checks, vendor


# --- Purchase order ----------------------------------------------------------------------------
def match_po(f: dict, derived: dict, vendor: dict | None, store) -> tuple[list[dict], dict]:
    checks: list[dict] = []
    info: dict = {"po": None, "method": None, "candidates": []}
    net = derived["net_amount"]
    cur = f.get("currency") or "USD"
    pos = store.list_pos()

    po = None
    if f["po_number"]:
        digits = reference.po_digits(f["po_number"])
        po = next((p for p in pos if reference.po_digits(p["po_number"]) == digits), None)
        if po:
            info["method"] = "explicit"
            implied = not re.match(r"\s*P\.?\s?O", f["po_number"], re.I)
            checks.append(make_check("po_found", "match", "PO reference resolves", "pass",
                                     f"Invoice references '{f['po_number']}' -> {po['po_number']}"
                                     + (" (bare number normalised to PO format)." if implied else ".")))
        else:
            checks.append(make_check("po_not_found", "match", "PO reference resolves", "fail",
                                     f"Invoice cites PO '{f['po_number']}', which does not exist.", "review",
                                     action="Ask the requester which PO this purchase belongs to.",
                                     vendor_ask="a valid purchase order number"))
    elif vendor and net is not None:
        # Implied PO: look for this vendor's open POs whose remaining balance fits the invoice.
        cands = []
        for p in pos:
            if p["vendor_id"] != vendor["vendor_id"] or p["status"] != "open":
                continue
            remaining = round(p["po_amount"] - p["billed_amount"], 2)
            if remaining > 0 and net <= remaining + tolerance_for(p["po_amount"]):
                cands.append((abs(remaining - net), p))
        cands.sort(key=lambda c: c[0])
        info["candidates"] = [c[1]["po_number"] for c in cands]
        exact = [c for c in cands if c[0] <= tolerance_for(c[1]["po_amount"])]
        if len(exact) == 1 or len(cands) == 1:
            po = (exact or cands)[0][1]
            info["method"] = "inferred"
            checks.append(make_check("po_inferred", "match", "PO reference resolves", "warn",
                                     f"No PO number on the invoice. Inferred {po['po_number']} - the only open PO "
                                     f"for this vendor that fits {money(net, cur)}.", "none"))
        elif cands:
            checks.append(make_check("po_ambiguous", "match", "PO reference resolves", "fail",
                                     f"No PO number on the invoice and {len(cands)} open POs could fit: "
                                     f"{', '.join(info['candidates'])}.", "review",
                                     action="Ask the requester to assign the correct PO.",
                                     vendor_ask="the purchase order number this invoice relates to"))
        else:
            checks.append(make_check("po_missing", "match", "PO reference resolves", "fail",
                                     "No PO number on the invoice and no open PO for this vendor fits the "
                                     "amount (non-PO spend).", "review",
                                     action="Get budget-owner approval for non-PO spend.",
                                     vendor_ask="the purchase order number this invoice relates to"))
    else:
        checks.append(make_check("po_missing", "match", "PO reference resolves", "fail",
                                 "No PO reference and not enough information to infer one.", "review",
                                 vendor_ask="the purchase order number this invoice relates to"))

    if not po:
        return checks, info

    remaining = round(po["po_amount"] - po["billed_amount"], 2)
    info["po"] = {**po, "remaining": remaining}

    if vendor and po["vendor_id"] != vendor["vendor_id"]:
        checks.append(make_check("po_vendor_mismatch", "match", "PO was issued to this vendor", "fail",
                                 f"{po['po_number']} was issued to {po['vendor_name']}, not "
                                 f"{vendor['vendor_name']}.", "block",
                                 action="Do not pay. Escalate to the finance controller (possible fraud)."))
    elif vendor:
        checks.append(make_check("po_vendor", "match", "PO was issued to this vendor", "pass",
                                 f"{po['po_number']} belongs to {po['vendor_name']}."))

    if po["status"] != "open":
        checks.append(make_check("po_closed", "match", "PO is open", "fail",
                                 f"{po['po_number']} is {po['status']}.", "review",
                                 action="Ask the buyer whether the PO should be reopened."))

    if f.get("currency") and f["currency"] != po["currency"]:
        checks.append(make_check("currency_mismatch", "match", "Currency matches PO", "fail",
                                 f"Invoice is in {f['currency']} but the PO is in {po['currency']}.", "review"))

    if net is None:
        checks.append(make_check("amount_unknown", "match", "Amount within PO", "fail",
                                 "Could not determine the invoice amount to compare against the PO.", "review"))
        return checks, info

    billed_before = po["billed_amount"]
    cumulative = round(billed_before + net, 2)
    over = round(cumulative - po["po_amount"], 2)
    tol = tolerance_for(po["po_amount"])
    info.update({"net": net, "billed_before": billed_before, "cumulative": cumulative, "over": over,
                 "tolerance": round(tol, 2)})
    prior = f" + {money(billed_before, cur)} already billed on {len(po['invoices'])} earlier invoice(s)" \
        if billed_before > 0 else ""

    if over <= 0.005:
        if cumulative < po["po_amount"] - 0.005:
            checks.append(make_check("amount_within_po", "match", "Amount within PO", "pass",
                                     f"Partial billing: {money(net, cur)}{prior} = {money(cumulative, cur)} of "
                                     f"{money(po['po_amount'], cur)}. {money(po['po_amount'] - cumulative, cur)} "
                                     "will remain open on the PO."))
        else:
            checks.append(make_check("amount_within_po", "match", "Amount within PO", "pass",
                                     f"{money(net, cur)}{prior} exactly consumes {po['po_number']} "
                                     f"({money(po['po_amount'], cur)})."))
    elif over <= tol:
        checks.append(make_check("amount_within_tolerance", "match", "Amount within PO", "warn",
                                 f"Exceeds {po['po_number']} by {money(over, cur)} "
                                 f"({over / po['po_amount']:.1%}) - inside the tolerance of {money(tol, cur)}; "
                                 "auto-accepted and noted.", "none"))
    else:
        pct = over / po["po_amount"]
        if billed_before > 0:
            msg = (f"Cumulative over-billing across split invoices: {money(net, cur)}{prior} = "
                   f"{money(cumulative, cur)} against a PO of {money(po['po_amount'], cur)}. "
                   f"Over by {money(over, cur)} ({pct:.1%}); tolerance is {money(tol, cur)}.")
        else:
            msg = (f"Invoice net {money(net, cur)} exceeds {po['po_number']} ({money(po['po_amount'], cur)}) by "
                   f"{money(over, cur)} ({pct:.1%}). Tolerance is the lower of {config.TOLERANCE_PCT:g}% "
                   f"({money(po['po_amount'] * config.TOLERANCE_PCT / 100, cur)}) and "
                   f"{money(config.TOLERANCE_ABS, cur)}.")
        checks.append(make_check("amount_over_po", "match", "Amount within PO", "fail", msg, "review",
                                 action=f"Ask buyer {po.get('buyer') or ''} to approve a PO change order for "
                                        f"+{money(over, cur)}, or return the invoice to the vendor.".replace("  ", " "),
                                 vendor_ask=f"a corrected invoice or justification: the billed amount exceeds our "
                                            f"purchase order {po['po_number']} by {money(over, cur)}",
                                 data={"over": over, "pct": pct}))
    return checks, info


# --- Duplicates -----------------------------------------------------------------------------
def _days_apart(a: str | None, b: str | None) -> int | None:
    if not a or not b:
        return None
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def check_duplicates(run_id: str, f: dict, derived: dict, file_hash: str, vendor: dict | None, store) -> list[dict]:
    checks = []
    cur = f.get("currency") or "USD"

    def active(r):
        return r["id"] != run_id and r.get("status") == "completed" and r.get("final_status") in ACTIVE

    same_file = [r for r in store.find_runs(file_hash=file_hash) if active(r)]
    if same_file:
        r = same_file[0]
        checks.append(make_check("dup_same_file", "duplicates", "Not a re-submitted file", "fail",
                                 f"This exact file was already processed on {r['created_at'][:16].replace('T', ' ')} "
                                 f"(run {r['id']}, {r['final_status'].replace('_', ' ').lower()}).", "block",
                                 action="Do not pay. The same file was forwarded twice.",
                                 data={"duplicate_of": r["id"]}))

    inv_norm = norm_invoice_number(f["invoice_number"])
    if inv_norm and vendor:
        same_no = [r for r in store.find_runs(vendor_id=vendor["vendor_id"], invoice_number_norm=inv_norm)
                   if active(r)]
        rejected_before = [r for r in store.find_runs(vendor_id=vendor["vendor_id"], invoice_number_norm=inv_norm)
                           if r["id"] != run_id and r.get("final_status") == "REJECTED"]
        if same_no:
            r = same_no[0]
            same_bytes = r.get("file_hash") == file_hash
            checks.append(make_check("dup_invoice_number", "duplicates", "Invoice number not already received",
                                     "fail",
                                     f"{vendor['vendor_name']} invoice {r.get('invoice_number')} was already "
                                     f"{'approved' if r['final_status'] == 'APPROVED' else 'received and is in review'} "
                                     f"(run {r['id']}, {money(r.get('total'), cur)})."
                                     + ("" if same_bytes else " The file itself is different (a re-sent copy), so a "
                                                              "file-hash check alone would have missed it."),
                                     "block", action="Do not pay. Reply to the vendor that this invoice is already "
                                                     "being processed.",
                                     data={"duplicate_of": r["id"]}))
        elif rejected_before:
            checks.append(make_check("dup_resubmission", "duplicates", "Invoice number not already received", "info",
                                     f"Invoice {f['invoice_number']} was previously rejected (run "
                                     f"{rejected_before[0]['id']}); treating this as a corrected re-submission."))
        else:
            checks.append(make_check("dup_invoice_number", "duplicates", "Invoice number not already received",
                                     "pass", f"No earlier invoice {f['invoice_number']} from this vendor."))
    elif not inv_norm:
        checks.append(make_check("dup_unverifiable", "duplicates", "Invoice number not already received", "info",
                                 "Exact duplicate check skipped - no invoice number. Falling back to the "
                                 "amount + date check below."))

    total = derived.get("total")
    if vendor and total is not None:
        near = []
        for r in store.find_runs(vendor_id=vendor["vendor_id"]):
            if not active(r) or r.get("total") is None or abs(r["total"] - total) > 0.01:
                continue
            if inv_norm and r.get("invoice_number_norm") == inv_norm:
                continue  # already reported as an exact duplicate
            gap = _days_apart(r.get("invoice_date"), f["invoice_date"])
            if gap is None or gap <= config.FUZZY_DUP_WINDOW_DAYS:
                near.append(r)
        if near:
            r = near[0]
            checks.append(make_check("dup_fuzzy", "duplicates", "No look-alike invoice", "warn",
                                     f"Same vendor and same total ({money(total, cur)}) as invoice "
                                     f"{r.get('invoice_number') or '(no number)'} in run {r['id']}"
                                     + (f" within {config.FUZZY_DUP_WINDOW_DAYS} days." if f["invoice_date"] else "."),
                                     "review", action="Compare both invoices side by side before paying.",
                                     data={"duplicate_of": r["id"]}))
        else:
            checks.append(make_check("dup_fuzzy", "duplicates", "No look-alike invoice", "pass",
                                     f"No other invoice from this vendor for {money(total, cur)} in the window."))
    return checks
