"""Generate realistic test invoices (PDF) + a manifest describing each scenario.

Different vendors use different layouts, label wording and date formats on purpose - the
extraction step must not depend on one template. One invoice is a degraded scan (image only).

Run:  python backend/scripts/generate_samples.py
"""
from __future__ import annotations

import io
import json
import random
from pathlib import Path

import pymupdf as fitz  # PyMuPDF
from PIL import Image, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "samples"
W, H = 612, 792  # US Letter

BILL_TO = ["Meridian Retail Group", "Attn: Accounts Payable", "410 Commerce Way, Suite 200", "Columbus, OH 43215"]


def T(page, x, y, s, size=10, font="helv", color=(0.1, 0.1, 0.12), align="left"):
    if align == "right":
        x -= fitz.get_text_length(s, fontname=font, fontsize=size)
    elif align == "center":
        x -= fitz.get_text_length(s, fontname=font, fontsize=size) / 2
    page.insert_text((x, y), s, fontsize=size, fontname=font, color=color)


def m(v):
    return f"${v:,.2f}"


def totals(inv):
    rows = [(d, q, u, round(q * u, 2)) for d, q, u in inv["lines"]]
    sub = round(sum(r[3] for r in rows), 2)
    tax = round(sub * inv.get("tax_rate", 0) / 100, 2)
    return rows, sub, tax, round(sub + tax, 2)


def table(page, rows, y, x0=50, x1=562, font="helv", bold="hebo", head_fill=(0.93, 0.94, 0.96),
          cols=("Description", "Qty", "Unit Price", "Amount")):
    page.draw_rect(fitz.Rect(x0, y - 13, x1, y + 6), color=None, fill=head_fill)
    T(page, x0 + 8, y, cols[0], 9, bold)
    T(page, 372, y, cols[1], 9, bold, align="right")
    T(page, 466, y, cols[2], 9, bold, align="right")
    T(page, x1 - 8, y, cols[3], 9, bold, align="right")
    y += 24
    for d, q, u, a in rows:
        T(page, x0 + 8, y, d, 9.5, font)
        T(page, 372, y, f"{q:g}", 9.5, font, align="right")
        T(page, 466, y, m(u), 9.5, font, align="right")
        T(page, x1 - 8, y, m(a), 9.5, font, align="right")
        page.draw_line((x0, y + 8), (x1, y + 8), color=(0.88, 0.88, 0.9), width=0.5)
        y += 22
    return y


def totals_block(page, inv, y, sub, tax, tot, font="helv", bold="hebo", x_label=400, x_val=554):
    T(page, x_label, y, "Subtotal", 10, font)
    T(page, x_val, y, m(sub), 10, font, align="right")
    y += 18
    if inv.get("tax_label"):
        T(page, x_label, y, inv["tax_label"], 10, font)
        T(page, x_val, y, m(tax), 10, font, align="right")
        y += 18
    elif inv.get("tax_note"):
        T(page, x_label, y, inv["tax_note"], 9, font, color=(0.4, 0.4, 0.45))
        y += 18
    page.draw_line((x_label, y - 8), (x_val, y - 8), color=(0.2, 0.2, 0.25), width=0.8)
    T(page, x_label, y + 6, inv.get("total_label", "Total Due"), 11.5, bold)
    T(page, x_val, y + 6, m(tot), 11.5, bold, align="right")
    return y + 30


def classic(inv) -> fitz.Document:
    """Vendor block top-left, INVOICE + meta top-right."""
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    rows, sub, tax, tot = totals(inv)
    accent = inv.get("accent", (0.12, 0.3, 0.6))
    T(page, 50, 64, inv["vendor"], 17, "hebo", color=accent)
    y = 82
    for line in inv["address"]:
        T(page, 50, y, line, 9, color=(0.35, 0.35, 0.4))
        y += 12
    T(page, 562, 64, inv.get("title", "INVOICE"), 22, "hebo", color=(0.2, 0.2, 0.25), align="right")
    y = 96
    for label, value in inv["meta"]:
        T(page, 380, y, label, 9, "hebo")
        T(page, 562, y, value, 9, align="right")
        y += 14
    page.draw_line((50, 178), (562, 178), color=accent, width=1.2)
    T(page, 50, 200, "Bill To", 9, "hebo", color=accent)
    y = 214
    for line in BILL_TO:
        T(page, 50, y, line, 9.5)
        y += 13
    y = table(page, rows, 290)
    y = totals_block(page, inv, y + 16, sub, tax, tot)
    for i, note in enumerate(inv.get("notes", [])):
        T(page, 50, 700 + i * 13, note, 8.5, color=(0.4, 0.4, 0.45))
    return doc


def band(inv) -> fitz.Document:
    """Coloured letterhead band, meta laid out as a row of label/value pairs."""
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    rows, sub, tax, tot = totals(inv)
    c = inv.get("accent", (0.08, 0.42, 0.36))
    page.draw_rect(fitz.Rect(0, 0, W, 96), color=None, fill=c)
    T(page, 50, 46, inv["vendor"], 18, "hebo", color=(1, 1, 1))
    T(page, 50, 66, " · ".join(inv["address"]), 8.5, color=(0.9, 0.95, 0.95))
    T(page, 562, 46, inv.get("title", "INVOICE"), 16, "hebo", color=(1, 1, 1), align="right")
    if inv.get("banner"):
        page.draw_rect(fitz.Rect(50, 108, 562, 130), color=None, fill=(1, 0.95, 0.85))
        T(page, 60, 123, inv["banner"], 9.5, "hebo", color=(0.6, 0.3, 0.0))
    y = 156
    for label, value in inv["meta"]:
        T(page, 50, y, label + ":", 9.5, "hebo")
        T(page, 170, y, value, 9.5)
        y += 15
    y0 = 156
    T(page, 380, y0, "Bill To", 9.5, "hebo", color=c)
    for i, line in enumerate(BILL_TO):
        T(page, 380, y0 + 15 * (i + 1), line, 9.5)
    y = table(page, rows, max(y, 240) + 30, head_fill=(0.9, 0.95, 0.94))
    y = totals_block(page, inv, y + 16, sub, tax, tot)
    for i, note in enumerate(inv.get("notes", [])):
        T(page, 50, 700 + i * 13, note, 8.5, color=(0.4, 0.4, 0.45))
    return doc


def minimal(inv) -> fitz.Document:
    """Serif, centred header - a different typographic style."""
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    rows, sub, tax, tot = totals(inv)
    T(page, W / 2, 70, inv["vendor"].upper(), 16, "tibo", align="center")
    T(page, W / 2, 88, " | ".join(inv["address"]), 8.5, "tiro", color=(0.35, 0.35, 0.4), align="center")
    page.draw_line((50, 102), (562, 102), color=(0, 0, 0), width=0.6)
    T(page, 50, 132, inv.get("title", "Invoice"), 20, "tibo")
    y = 160
    for label, value in inv["meta"]:
        T(page, 50, y, label, 10, "tibo")
        T(page, 160, y, value, 10, "tiro")
        y += 15
    T(page, 380, 160, "Billed to", 10, "tibo")
    for i, line in enumerate(BILL_TO):
        T(page, 380, 175 + 14 * i, line, 10, "tiro")
    y = table(page, rows, max(y, 240) + 26, font="tiro", bold="tibo", head_fill=(0.95, 0.95, 0.95))
    y = totals_block(page, inv, y + 16, sub, tax, tot, font="tiro", bold="tibo")
    for i, note in enumerate(inv.get("notes", [])):
        T(page, 50, 700 + i * 13, note, 9, "tiro", color=(0.4, 0.4, 0.45))
    return doc


def to_scan(doc: fitz.Document, seed=7) -> fitz.Document:
    """Simulate a photocopied/scanned invoice: rasterise, grey, rotate, blur, noise, JPEG. No text layer."""
    random.seed(seed)
    pix = doc[0].get_pixmap(dpi=150)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
    img = img.rotate(0.8, resample=Image.BICUBIC, expand=False, fillcolor=245)
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    px = img.load()
    w, h = img.size
    for _ in range(int(w * h * 0.004)):
        x, y = random.randrange(w), random.randrange(h)
        px[x, y] = random.choice((90, 140, 200))
    img = img.point(lambda v: min(255, int(v * 0.97 + 6)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=62)
    out = fitz.open()
    page = out.new_page(width=W, height=H)
    page.insert_image(page.rect, stream=buf.getvalue())
    return out


NORTHWIND = dict(
    vendor="Northwind Office Supplies Inc.",
    address=["2200 Lakeshore Blvd, Chicago, IL 60616", "billing@northwind-supplies.example", "Tax ID: 84-1234567"],
    lines=[("Copy paper A4, box of 10 reams", 40, 42.50), ("Toner cartridge HP-58X", 12, 135.00),
           ("Anti-fatigue chair mat", 10, 48.00), ("Stationery bundle (notes, pens, clips)", 25, 18.00)],
    tax_rate=8.25, tax_label="Sales Tax (8.25%)",
)

SAMPLES = [
    dict(id="happy-path", file="01_northwind_INV-2026-0412.pdf", template=classic, expected="APPROVED",
         title="Clean invoice, exact PO match", scenario="Happy path",
         description="Digital PDF from an approved vendor. Explicit PO, line items reconcile, tax is correct, "
                     "amount exactly consumes PO-4501.",
         inv={**NORTHWIND, "meta": [("Invoice Number:", "INV-2026-0412"), ("Invoice Date:", "November 24, 2026"),
                                    ("Due Date:", "December 24, 2026"), ("PO Number:", "PO-4501"),
                                    ("Terms:", "Net 30")],
              "notes": ["Thank you for your business. Please reference the invoice number with your payment."]}),
    dict(id="duplicate", file="02_northwind_reminder_copy.pdf", template=band, expected="REJECTED",
         title="Duplicate - re-sent as a payment reminder", scenario="Edge case 1 · Duplicate",
         description="The same invoice re-sent a week later by the vendor's collections system: different layout, "
                     "different file (hash differs) and the number printed without the 'INV-' prefix. Run it after "
                     "the happy path.",
         inv={**NORTHWIND, "title": "PAYMENT REMINDER", "accent": (0.55, 0.15, 0.15),
              "banner": "Second notice: our records show the invoice below is unpaid.",
              "meta": [("Invoice No.", "2026-0412"), ("Invoice Date", "11/24/2026"), ("Customer PO", "PO-4501"),
                       ("Amount Due", "$4,600.62")],
              "notes": ["If you have already sent payment, please disregard this notice."]}),
    dict(id="missing-fields", file="03_bluepeak_missing_fields.pdf", template=classic, expected="NEEDS_REVIEW",
         title="Missing invoice number and date", scenario="Edge case 2 · Missing information",
         description="Freight bill with no invoice number and no issue date - only a service period. The process "
                     "must not invent values: it holds the invoice and drafts a request to the vendor.",
         inv=dict(vendor="BluePeak Logistics LLC",
                  address=["88 Harbor Freight Rd, Gary, IN 46402", "ar@bluepeak.example", "Tax ID: 27-7654321"],
                  title="INVOICE",
                  meta=[("Account:", "MRG-2207"), ("Service period:", "November 2026"), ("PO Number:", "PO-4502"),
                        ("Terms:", "Due upon receipt")],
                  lines=[("Inbound LTL freight, Chicago to Columbus", 14, 310.00), ("Fuel surcharge", 1, 620.00),
                         ("Liftgate delivery", 8, 105.00), ("Detention time (hours)", 10, 100.00)],
                  tax_rate=0, tax_note="Freight services - not taxable", accent=(0.1, 0.35, 0.65))),
    dict(id="amount-mismatch", file="04_crestline_over_po.pdf", template=minimal, expected="NEEDS_REVIEW",
         title="Amount exceeds PO beyond tolerance", scenario="Edge case 3 · Amount mismatch",
         description="PO-4503 was raised for 40 seats at $200. The vendor billed $212/seat plus an un-ordered "
                     "support add-on: +$960 (12%) over the PO, far outside the 2% / $250 tolerance.",
         inv=dict(vendor="Crestline Software Solutions",
                  address=["500 Market St, San Francisco, CA 94105", "accounts@crestline.example", "Tax ID: 61-2468024"],
                  meta=[("Invoice #", "CS-88213"), ("Date of issue", "November 20, 2026"),
                        ("Purchase Order", "PO-4503"), ("Payment terms", "Net 30")],
                  lines=[("Design suite license, annual (per seat)", 40, 212.00), ("Premium support add-on", 1, 480.00)],
                  tax_rate=6, tax_label="Tax (6%)", total_label="Amount Due",
                  notes=["2027 list prices apply to all renewals."])),
    dict(id="scanned", file="05_harbor_scanned.pdf", template=classic, scan=True, expected="APPROVED",
         title="Scanned paper invoice (image only)", scenario="Edge case 4 · Scanned invoice",
         description="A photocopied invoice: no text layer, slightly rotated, noisy. Routed through OCR. The PO is "
                     "written as a bare number ('4504'), which the matcher normalises.",
         inv=dict(vendor="Harbor Facility Services",
                  address=["17 Dockside Ave, Columbus, OH 43219", "invoices@harborfs.example", "Tax ID: 39-1357913"],
                  meta=[("Invoice No.", "HFS-20761"), ("Date", "11/26/2026"), ("Your PO", "4504"),
                        ("Due", "12/11/2026")],
                  lines=[("Quarterly HVAC preventive maintenance", 1, 1450.00), ("Filter replacement MERV-13", 24, 25.00),
                         ("After-hours emergency call-out", 2, 275.00), ("Deep clean, floor 3", 1, 550.00)],
                  tax_rate=7, tax_label="Tax (7%)", accent=(0.15, 0.15, 0.15))),
    dict(id="split-1", file="06_ironclad_partial_1of2.pdf", template=band, expected="APPROVED",
         title="Split PO - shipment 1 of 2", scenario="Bonus · Split billing (part 1)",
         description="The vendor bills PO-4505 ($20,000) in two shipments. Part 1 ($12,000) is a valid partial "
                     "invoice: approved, $8,000 stays open on the PO.",
         inv=dict(vendor="Ironclad Industrial Parts Co.",
                  address=["9 Foundry Lane, Pittsburgh, PA 15201", "ar@ironclad.example", "Tax ID: 52-9081726"],
                  meta=[("Invoice Number", "IIP-5531"), ("Invoice Date", "10-Nov-2026"), ("PO Number", "PO-4505"),
                        ("Shipment", "1 of 2 (partial)"), ("Terms", "Net 60")],
                  lines=[("CNC-machined bracket AL-6061", 400, 18.50), ("Hardened steel shaft 20mm", 150, 30.00),
                         ("Packaging and palletizing", 1, 100.00)],
                  tax_rate=5, tax_label="Sales Tax (5%)", accent=(0.25, 0.25, 0.3))),
    dict(id="split-2", file="07_ironclad_partial_2of2.pdf", template=band, expected="NEEDS_REVIEW",
         title="Split PO - shipment 2 of 2 over-bills", scenario="Bonus · Split billing (part 2)",
         description="Part 2 ($9,500) looks fine on its own (< $20,000 PO) but together with part 1 the vendor "
                     "has billed $21,500. Only cumulative PO tracking catches this. Run after part 1.",
         inv=dict(vendor="Ironclad Industrial Parts Co.",
                  address=["9 Foundry Lane, Pittsburgh, PA 15201", "ar@ironclad.example", "Tax ID: 52-9081726"],
                  meta=[("Invoice Number", "IIP-5602"), ("Invoice Date", "28-Nov-2026"), ("PO Number", "PO-4505"),
                        ("Shipment", "2 of 2 (final)"), ("Terms", "Net 60")],
                  lines=[("CNC-machined bracket AL-6061", 300, 18.50), ("Hardened steel shaft 20mm", 100, 30.00),
                         ("Expedited freight surcharge", 1, 950.00)],
                  tax_rate=5, tax_label="Sales Tax (5%)", accent=(0.25, 0.25, 0.3))),
    dict(id="fraud", file="08_quickship_wrong_po.pdf", template=classic, expected="REJECTED",
         title="Blocked vendor citing another vendor's PO", scenario="Bonus · Fraud signal",
         description="A blocked vendor submits an invoice quoting PO-4502, which belongs to BluePeak Logistics. "
                     "Two blocking controls fire: vendor status and PO ownership.",
         inv=dict(vendor="Quickship Couriers",
                  address=["PO Box 7781, Newark, NJ 07101", "pay@quickship.example", "Tax ID: 11-0000001"],
                  meta=[("Invoice Number:", "QS-1188"), ("Invoice Date:", "November 27, 2026"),
                        ("PO Number:", "PO-4502"), ("Terms:", "Net 30")],
                  lines=[("Same-day courier runs", 12, 85.00), ("Weekend surcharge", 1, 180.00)],
                  tax_rate=0, tax_note="No tax applicable", accent=(0.45, 0.2, 0.55))),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for i, s in enumerate(SAMPLES, start=1):
        doc = s["template"](s["inv"])
        if s.get("scan"):
            doc = to_scan(doc)
        doc.set_metadata({"producer": "SmartInvoice sample generator", "title": s["title"]})
        doc.save(OUT / s["file"], garbage=3, deflate=True)
        manifest.append({"id": s["id"], "order": i, "file": s["file"], "title": s["title"],
                         "scenario": s["scenario"], "expected": s["expected"], "description": s["description"]})
        print("wrote", s["file"])
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
