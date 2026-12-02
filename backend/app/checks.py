"""A check is one auditable rule outcome. The decision engine only ever looks at checks.

result:   pass | info | warn | fail
severity: block  -> invoice is rejected
          review -> a human must decide
          none   -> informational, does not stop auto-approval
"""
from __future__ import annotations


def make_check(id: str, stage: str, label: str, result: str, message: str, severity: str = "none",
               action: str | None = None, vendor_ask: str | None = None, data: dict | None = None) -> dict:
    return {"id": id, "stage": stage, "label": label, "result": result, "severity": severity,
            "message": message, "action": action, "vendor_ask": vendor_ask, "data": data or {}}


def money(v: float | None, cur: str | None = "USD") -> str:
    if v is None:
        return "-"
    sym = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹"}.get((cur or "USD").upper(), "")
    return f"{sym}{v:,.2f}" if sym else f"{v:,.2f} {cur}"
