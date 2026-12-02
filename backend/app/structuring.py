"""Turn raw invoice text into structured JSON.

Primary engine: Gemini with a strict response schema (JSON mode). For scanned pages the page
image is sent alongside the OCR text so the model can resolve OCR mistakes.

Fallback engine: a deterministic rule-based parser. It runs when no API key is configured or the
API call fails, so the process never stops because a third-party service is down.

Either way, the LLM is only trusted to *read*. Every critical value it returns is grounded
against the source text afterwards, and all arithmetic / business decisions are made in Python.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from . import config, reference

log = logging.getLogger("structuring")


# --- Schema ----------------------------------------------------------------------
class LineItem(BaseModel):
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


class InvoiceFields(BaseModel):
    vendor_name: Optional[str] = Field(None, description="Legal name of the company that issued the invoice")
    vendor_address: Optional[str] = None
    vendor_tax_id: Optional[str] = None
    bill_to: Optional[str] = None
    invoice_number: Optional[str] = Field(None, description="Invoice number exactly as printed; null if absent")
    invoice_date: Optional[str] = Field(None, description="Issue date as YYYY-MM-DD; null if absent")
    due_date: Optional[str] = Field(None, description="YYYY-MM-DD; null if absent")
    po_number: Optional[str] = Field(None, description="Purchase order reference as printed; null if absent")
    currency: Optional[str] = Field(None, description="ISO 4217 code, e.g. USD")
    payment_terms: Optional[str] = None
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: Optional[float] = Field(None, description="Total before tax")
    tax_rate: Optional[float] = Field(None, description="Tax rate in percent, e.g. 8.25")
    tax_amount: Optional[float] = None
    tax_inclusive: Optional[bool] = Field(None, description="True only if the invoice says prices include tax")
    total: Optional[float] = Field(None, description="Final amount payable")


PROMPT = """You are the data-extraction step of an accounts-payable system.
Extract the invoice fields from the document below into the JSON schema.

Hard rules:
- Use null for any field that is not explicitly present. NEVER invent or infer an invoice number,
  date, PO number or amount. A missing value is useful information for the next step.
- Dates must be ISO format YYYY-MM-DD. Assume US month/day order when ambiguous.
- Amounts are plain numbers: no currency symbols, no thousands separators.
- po_number: copy the purchase-order reference as printed (it may appear as "PO", "P.O.",
  "Purchase Order", "Your order", "Ref"). null if there is none.
- line_items: one entry per billed line; quantity * unit_price should equal amount.
- If the text came from OCR it may contain recognition errors; use the attached page image
  (when present) as the source of truth.

DOCUMENT TEXT:
"""


def gemini_available() -> bool:
    if not config.GEMINI_API_KEY:
        return False
    try:
        from google import genai  # noqa: F401
        return True
    except Exception:
        return False


def extract_with_gemini(text: str, images: list[bytes]) -> dict:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=config.GEMINI_API_KEY,
                          http_options=types.HttpOptions(timeout=config.GEMINI_TIMEOUT_MS))
    contents: list = [PROMPT + text]
    for png in images[:4]:
        contents.append(types.Part.from_bytes(data=png, mime_type="image/png"))
    resp = client.models.generate_content(
        model=config.GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=InvoiceFields,
            temperature=0,
        ),
    )
    if getattr(resp, "parsed", None) is not None:
        parsed = resp.parsed
        return parsed.model_dump() if hasattr(parsed, "model_dump") else dict(parsed)
    return InvoiceFields.model_validate(json.loads(resp.text)).model_dump()


# --- Rule-based fallback parser ---------------------------------------------------------
MONEY_RE = re.compile(r"(?<![\w.])[$S]?\s?(\d{1,3}(?:[,]\d{3})+|\d+)[.,](\d{2})(?![\d%])")
DATE_PATTERNS = [
    r"\d{4}-\d{2}-\d{2}",
    r"\d{1,2}/\d{1,2}/\d{4}",
    r"[A-Z][a-z]{2,8}\.? ?\d{1,2},? ?\d{4}",   # spaces optional: OCR often drops them
    r"\d{1,2} ?[A-Z][a-z]{2,8},? ?\d{4}",
    r"\d{1,2}-[A-Z][a-z]{2}-\d{4}",
]
DATE_RE = "(" + "|".join(DATE_PATTERNS) + ")"
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y",
                "%b. %d, %Y", "%d %B %Y", "%d %b %Y", "%d %B, %Y", "%d-%b-%Y"]


def parse_money(s: str) -> float | None:
    m = MONEY_RE.search(s)
    if not m:
        return None
    return float(m.group(1).replace(",", "") + "." + m.group(2))


def all_money(s: str) -> list[float]:
    return [float(a.replace(",", "") + "." + b) for a, b in MONEY_RE.findall(s)]


def parse_date(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip().rstrip(".,")
    s = re.sub(r"([A-Za-z.])(\d)", r"\1 \2", s)  # "November24,2026" -> "November 24,2026"
    s = re.sub(r"(\d)([A-Za-z])", r"\1 \2", s)   # "24November 2026" -> "24 November 2026"
    s = re.sub(r",(\d)", r", \1", s)               # "24,2026" -> "24, 2026"
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _labelled(text: str, label_re: str, value_re: str) -> str | None:
    m = re.search(label_re + r"\s*[:#.]?\s*" + value_re, text, re.IGNORECASE)
    return m.group(1).strip() if m else None


def extract_with_rules(text: str) -> dict:
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("--- page")]
    f = InvoiceFields().model_dump()

    # Vendor: prefer a known vendor-master name found in the document, else the first header line.
    lowered = reference.norm_name(text).replace(" ", "")  # OCR often drops spaces
    for v in reference.vendors():
        for cand in [v["vendor_name"], *v["aliases"]]:
            key = reference.norm_name(cand).replace(" ", "")
            if key and key in lowered:
                f["vendor_name"] = cand
                break
        if f["vendor_name"]:
            break
    if not f["vendor_name"]:
        for l in lines[:6]:
            first = re.split(r"\s{2,}", l)[0]
            if not re.search(r"invoice|bill|page|\d{3,}", first, re.I) and len(first) > 3:
                f["vendor_name"] = first
                break

    f["invoice_number"] = _labelled(
        text, r"(?:invoice\s*(?:number|num|no\.?|#)|inv\.?\s*(?:no\.?|#))",
        r"(?!date\b)([A-Z0-9][A-Z0-9\-/]{2,}[0-9])")
    f["invoice_date"] = parse_date(_labelled(
        text, r"(?:invoice\s*date|date\s*of\s*issue|issue\s*date|date\s*issued|(?<![a-z] )\bdate)", DATE_RE))
    f["due_date"] = parse_date(_labelled(text, r"(?:due\s*date|payment\s*due|due\s*on|\bdue\b)", DATE_RE))
    f["po_number"] = _labelled(
        text, r"(?:\bP\.?\s?O\.?\s*(?:number|no\.?|#|ref(?:erence)?)?|purchase\s*order(?:\s*(?:no\.?|number|#))?|your\s*(?:PO|order)(?:\s*(?:no\.?|#))?)",
        r"((?:PO[-\s#]?)?\d{3,})")
    tax_id = _labelled(text, r"(?:tax\s*id|EIN|TIN|VAT\s*(?:no\.?|number)?|GSTIN)", r"([A-Z0-9][A-Z0-9\-]{5,})")
    f["vendor_tax_id"] = tax_id
    terms = re.search(r"\b(net\s*\d{1,3}|due\s*(?:up)?on\s*receipt)\b", text, re.I)
    f["payment_terms"] = terms.group(1).title() if terms else None

    if re.search(r"\bUSD\b|\$", text):
        f["currency"] = "USD"
    elif re.search(r"\bEUR\b|€", text):
        f["currency"] = "EUR"
    elif re.search(r"\bINR\b|₹|\bRs\.?", text):
        f["currency"] = "INR"
    elif re.search(r"\bGBP\b|£", text):
        f["currency"] = "GBP"

    items = []
    for l in lines:
        low = l.lower()
        if re.search(r"sub\s*-?\s*total", low) and f["subtotal"] is None:
            vals = all_money(l)
            f["subtotal"] = vals[-1] if vals else None
            continue
        if re.search(r"\b(tax|vat|gst)\b", low) and "total" not in low and not re.search(r"tax\s*id|exempt", low):
            vals = all_money(l)
            if vals:
                f["tax_amount"] = vals[-1]
                rate = re.search(r"(\d+(?:\.\d+)?)\s*%", l)
                f["tax_rate"] = float(rate.group(1)) if rate else None
            continue
        if re.search(r"\b(total|amount|balance)\s*(due|payable)?\b", low) and "sub" not in low:
            vals = all_money(l)
            if vals and re.search(r"total|amount due|balance due", low):
                if f["total"] is None or re.search(r"due|payable|grand", low):
                    f["total"] = vals[-1]
            continue
        # Table row: description  qty  unit price  amount  (columns separated by 2+ spaces)
        cells = [c for c in re.split(r"\s{2,}", l) if c]
        if len(cells) >= 4:
            qty_s, unit_s, amt_s = cells[-3].rstrip(".,"), cells[-2], cells[-1]
            if re.fullmatch(r"\d+(?:\.\d+)?", qty_s.replace(",", "")) and parse_money(unit_s) is not None \
                    and parse_money(amt_s) is not None:
                desc = " ".join(cells[:-3])
                if re.search(r"[A-Za-z]", desc):
                    items.append({"description": desc, "quantity": float(qty_s.replace(",", "")),
                                  "unit_price": parse_money(unit_s), "amount": parse_money(amt_s)})
    f["line_items"] = items
    if re.search(r"(incl\.?|including|inclusive of)\s*(sales\s*)?(tax|vat|gst)", text, re.I):
        f["tax_inclusive"] = True
    return f


# --- Post-processing -------------------------------------------------------------------
def _norm_alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def grounding_report(fields: dict, source_text: str) -> list[dict]:
    """Check that critical values the model returned actually appear in the document."""
    src = _norm_alnum(source_text)
    src_money = set(round(v, 2) for v in all_money(source_text))
    report = []
    for key in ("invoice_number", "po_number"):
        val = fields.get(key)
        if val:
            core = _norm_alnum(str(val))
            digits = reference.po_digits(val) if key == "po_number" else core
            ok = core in src or (digits and digits in src)
            report.append({"field": key, "value": val, "grounded": bool(ok)})
    for key in ("total", "subtotal"):
        val = fields.get(key)
        if val is not None:
            report.append({"field": key, "value": val, "grounded": round(float(val), 2) in src_money})
    return report


def normalise(fields: dict) -> dict:
    f = InvoiceFields.model_validate(fields).model_dump()
    for k in ("invoice_date", "due_date"):
        if f[k] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", f[k]):
            f[k] = parse_date(f[k])
    for k in ("vendor_name", "invoice_number", "po_number"):
        if isinstance(f[k], str):
            f[k] = f[k].strip() or None
    if f["currency"]:
        f["currency"] = f["currency"].upper().strip()
    return f


def structure(text: str, images: list[bytes], force_rules: bool = False) -> dict:
    """Returns {engine, fields, grounding, warnings}."""
    warnings = []
    engine = "rules"
    fields = None
    if gemini_available() and not force_rules:
        try:
            fields = extract_with_gemini(text, images)
            engine = f"gemini ({config.GEMINI_MODEL})"
        except Exception as e:
            log.exception("Gemini extraction failed")
            warnings.append(f"Gemini call failed ({type(e).__name__}: {str(e)[:160]}); used rule-based parser instead")
    elif not force_rules:
        warnings.append("No GEMINI_API_KEY configured - used the deterministic rule-based parser")
    if fields is None:
        fields = extract_with_rules(text)
    fields = normalise(fields)
    return {"engine": engine, "fields": fields, "grounding": grounding_report(fields, text), "warnings": warnings}


def today() -> date:
    return date.today()
