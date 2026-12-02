"""Reference data: the approved-vendor master and the purchase-order spreadsheet.

Vendors are static master data. POs are seeded into the store because they carry state
(how much of each PO has already been billed) that changes as invoices are approved.
"""
from __future__ import annotations

import csv
import re
from difflib import SequenceMatcher
from functools import lru_cache

from . import config

LEGAL_SUFFIXES = {"inc", "llc", "ltd", "limited", "co", "corp", "corporation", "company",
                  "pvt", "plc", "gmbh", "llp", "the"}


def norm_name(name: str | None) -> str:
    if not name:
        return ""
    tokens = re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split()
    return " ".join(t for t in tokens if t not in LEGAL_SUFFIXES)


@lru_cache(maxsize=1)
def vendors() -> list[dict]:
    with open(config.DATA_DIR / "vendors.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["aliases"] = [a for a in (r.get("aliases") or "").split("|") if a]
    return rows


def vendor_by_id(vendor_id: str | None) -> dict | None:
    return next((v for v in vendors() if v["vendor_id"] == vendor_id), None)


def match_vendor(name: str | None) -> tuple[dict | None, float]:
    """Fuzzy-match an extracted vendor name to the vendor master. Returns (vendor, score 0..1)."""
    n = norm_name(name)
    if not n:
        return None, 0.0
    best, best_score = None, 0.0
    for v in vendors():
        for candidate in [v["vendor_name"], *v["aliases"]]:
            c = norm_name(candidate)
            if c.replace(" ", "") == n.replace(" ", ""):  # OCR frequently drops spaces
                score = 1.0
            else:
                score = SequenceMatcher(None, n, c).ratio()
            if c and (c in n or n in c):
                score = max(score, 0.92)
            if score > best_score:
                best, best_score = v, score
    return best, round(best_score, 3)


def seed_purchase_orders() -> list[dict]:
    with open(config.DATA_DIR / "purchase_orders.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    pos = []
    for r in rows:
        pos.append({
            **r,
            "po_amount": float(r["po_amount"]),
            "billed_amount": 0.0,
            "invoices": [],  # [{run_id, invoice_number, amount, approved_at}]
        })
    return pos


def po_digits(value: str | None) -> str:
    """'PO-4501', 'PO#4501', 'P.O. 4501', '4501' -> '4501'."""
    if not value:
        return ""
    m = re.findall(r"\d+", str(value))
    return max(m, key=len).lstrip("0") if m else ""
