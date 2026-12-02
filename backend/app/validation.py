"""Deterministic validation of extracted fields. No AI here - arithmetic is done in Python."""
from __future__ import annotations

from datetime import date

from . import config
from .checks import make_check, money

STAGE = "validate"


def net_amount(f: dict) -> tuple[float | None, str]:
    """Pre-tax amount to compare with the PO (POs are raised net of tax). Returns (amount, how)."""
    lines_sum = round(sum(li["amount"] for li in f["line_items"] if li.get("amount") is not None), 2) \
        if f["line_items"] else None
    if f["subtotal"] is not None:
        return f["subtotal"], "subtotal"
    if f["total"] is not None and f["tax_amount"] is not None:
        return round(f["total"] - f["tax_amount"], 2), "total minus tax"
    if f["total"] is not None and f.get("tax_inclusive") and f["tax_rate"]:
        return round(f["total"] / (1 + f["tax_rate"] / 100), 2), "total with embedded tax backed out"
    if lines_sum:
        return lines_sum, "sum of line items"
    if f["total"] is not None:
        return f["total"], "total (no tax information)"
    return None, "unavailable"


def validate(f: dict, today: date | None = None) -> tuple[list[dict], dict]:
    today = today or date.today()
    checks: list[dict] = []
    cur = f.get("currency") or "USD"

    # 1. Required fields -----------------------------------------------------------------------
    missing = []
    if not f["vendor_name"]:
        missing.append("vendor name")
        checks.append(make_check("missing_vendor", STAGE, "Vendor name present", "fail",
                                 "No vendor name could be read from the invoice.", "review",
                                 action="Identify the vendor from the email sender before processing.",
                                 vendor_ask="your registered company name"))
    if not f["invoice_number"]:
        missing.append("invoice number")
        checks.append(make_check("missing_invoice_number", STAGE, "Invoice number present", "fail",
                                 "Invoice number is missing. It is required to post the invoice and to "
                                 "rule out duplicate payments.", "review",
                                 action="Request the invoice number from the vendor; do not assign one internally.",
                                 vendor_ask="the invoice number"))
    if not f["invoice_date"]:
        missing.append("invoice date")
        checks.append(make_check("missing_invoice_date", STAGE, "Invoice date present", "fail",
                                 "Invoice date is missing, so payment terms and the due date cannot be "
                                 "calculated.", "review",
                                 action="Request the invoice date from the vendor.",
                                 vendor_ask="the invoice issue date"))
    computed_total = None
    if f["total"] is None:
        base = f["subtotal"] if f["subtotal"] is not None else (
            round(sum(li["amount"] or 0 for li in f["line_items"]), 2) if f["line_items"] else None)
        if base is not None:
            computed_total = round(base + (f["tax_amount"] or 0), 2)
            checks.append(make_check("missing_total", STAGE, "Invoice total present", "warn",
                                     f"No total is printed; computed {money(computed_total, cur)} from the lines "
                                     "and tax. A human should confirm the amount payable.", "review",
                                     action="Confirm the amount payable with the vendor.",
                                     vendor_ask="the total amount payable"))
        else:
            missing.append("total")
            checks.append(make_check("missing_total", STAGE, "Invoice total present", "fail",
                                     "No total and no line items could be read.", "review",
                                     vendor_ask="the total amount payable"))
    if not missing and f["total"] is not None:
        checks.append(make_check("required_fields", STAGE, "Required fields present", "pass",
                                 "Vendor, invoice number, invoice date and total are all present."))
    if not f.get("currency"):
        checks.append(make_check("currency_assumed", STAGE, "Currency stated", "info",
                                 "No currency on the invoice; assuming the PO currency."))

    # 2. Arithmetic -----------------------------------------------------------------------------
    bad_lines = []
    for i, li in enumerate(f["line_items"], start=1):
        if None not in (li.get("quantity"), li.get("unit_price"), li.get("amount")):
            expected = round(li["quantity"] * li["unit_price"], 2)
            if abs(expected - li["amount"]) > 0.02:
                bad_lines.append(f"line {i} ({li['description']}): {li['quantity']:g} x "
                                 f"{money(li['unit_price'], cur)} = {money(expected, cur)}, billed {money(li['amount'], cur)}")
    if f["line_items"]:
        if bad_lines:
            checks.append(make_check("line_math", STAGE, "Line items: qty x price = amount", "fail",
                                     "; ".join(bad_lines), "review",
                                     action="Ask the vendor for a corrected invoice.",
                                     vendor_ask="a corrected invoice (line totals do not equal quantity x unit price)"))
        else:
            checks.append(make_check("line_math", STAGE, "Line items: qty x price = amount", "pass",
                                     f"All {len(f['line_items'])} line items reconcile."))
        lines_sum = round(sum(li["amount"] or 0 for li in f["line_items"]), 2)
        if f["subtotal"] is not None:
            if abs(lines_sum - f["subtotal"]) <= 0.05:
                checks.append(make_check("subtotal_math", STAGE, "Lines add up to subtotal", "pass",
                                         f"Line items sum to {money(lines_sum, cur)} = subtotal."))
            else:
                checks.append(make_check("subtotal_math", STAGE, "Lines add up to subtotal", "fail",
                                         f"Line items sum to {money(lines_sum, cur)} but the subtotal says "
                                         f"{money(f['subtotal'], cur)} (difference "
                                         f"{money(abs(lines_sum - f['subtotal']), cur)}).", "review",
                                         vendor_ask="a corrected invoice (line items do not add up to the subtotal)"))
    else:
        checks.append(make_check("line_items", STAGE, "Line items itemised", "info",
                                 "Invoice is not itemised (bundled amount); validating on totals only."))

    if f["total"] is not None and f["subtotal"] is not None:
        if f.get("tax_inclusive"):
            ok = abs(f["total"] - f["subtotal"]) <= 0.05 or (
                f["tax_amount"] is not None and abs(f["subtotal"] + f["tax_amount"] - f["total"]) <= 0.05)
            msg = "Tax is embedded in prices; total equals subtotal." if ok else \
                f"Tax-inclusive invoice but subtotal {money(f['subtotal'], cur)} != total {money(f['total'], cur)}."
        else:
            expected = round(f["subtotal"] + (f["tax_amount"] or 0), 2)
            ok = abs(expected - f["total"]) <= 0.05
            msg = (f"Subtotal {money(f['subtotal'], cur)} + tax {money(f['tax_amount'] or 0, cur)} = "
                   f"{money(expected, cur)}" + (" matches the total." if ok else
                                                f", but the invoice total is {money(f['total'], cur)}."))
        checks.append(make_check("total_math", STAGE, "Subtotal + tax = total", "pass" if ok else "fail", msg,
                                 "none" if ok else "review",
                                 vendor_ask=None if ok else "a corrected invoice (totals do not reconcile)"))

    if f["tax_rate"] and f["subtotal"] and f["tax_amount"] is not None and not f.get("tax_inclusive"):
        expected_tax = round(f["subtotal"] * f["tax_rate"] / 100, 2)
        ok = abs(expected_tax - f["tax_amount"]) <= 0.05
        checks.append(make_check("tax_rate", STAGE, "Tax amount matches stated rate", "pass" if ok else "warn",
                                 f"{f['tax_rate']:g}% of {money(f['subtotal'], cur)} = {money(expected_tax, cur)}; "
                                 f"invoice shows {money(f['tax_amount'], cur)}.", "none" if ok else "review"))

    # 3. Dates ----------------------------------------------------------------------------------
    if f["invoice_date"]:
        d = date.fromisoformat(f["invoice_date"])
        if d > today:
            checks.append(make_check("future_date", STAGE, "Invoice date not in the future", "fail",
                                     f"Invoice is dated {d.isoformat()}, which is in the future.", "review",
                                     vendor_ask="confirmation of the invoice date"))
        elif (today - d).days > config.MAX_INVOICE_AGE_DAYS:
            checks.append(make_check("stale_invoice", STAGE, "Invoice is recent", "warn",
                                     f"Invoice is {(today - d).days} days old (limit {config.MAX_INVOICE_AGE_DAYS}). "
                                     "Old invoices are a common duplicate/fraud pattern.", "review"))
        else:
            checks.append(make_check("date_sanity", STAGE, "Invoice date plausible", "pass",
                                     f"Dated {d.isoformat()} ({(today - d).days} days ago)."))
        if f["due_date"] and f["due_date"] < f["invoice_date"]:
            checks.append(make_check("due_before_issue", STAGE, "Due date after invoice date", "warn",
                                     "Due date is earlier than the invoice date.", "review"))

    net, how = net_amount(f)
    derived = {"net_amount": net, "net_basis": how,
               "total": f["total"] if f["total"] is not None else computed_total,
               "missing_fields": missing}
    return checks, derived
