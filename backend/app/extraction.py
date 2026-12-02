"""Document reading: PyMuPDF text layer + OCR for scanned pages.

Design choice: decide *per page* whether a page has a usable text layer. A page with almost no
selectable text but an embedded image is treated as scanned and OCR'd. Hybrid PDFs (a typed
cover page + a scanned invoice) therefore work too.

OCR engine: RapidOCR runs PaddleOCR's detection/recognition models on ONNX Runtime. Same models
as PaddleOCR, but a ~60MB pip install instead of the full PaddlePaddle framework, so it
installs cleanly on Windows and fits a small cloud container.
"""
from __future__ import annotations

import hashlib
import io
import logging
import threading
from dataclasses import dataclass, field

import pymupdf as fitz  # PyMuPDF

log = logging.getLogger("extraction")

MIN_TEXT_CHARS_PER_PAGE = 40
OCR_DPI = 200


@dataclass
class PageText:
    number: int
    method: str  # "text-layer" | "ocr"
    text: str
    chars: int
    has_images: bool
    ocr_confidence: float | None = None
    ocr_lines: int = 0


@dataclass
class DocumentText:
    pages: list[PageText] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(f"--- page {p.number} ---\n{p.text}" for p in self.pages)

    @property
    def scanned_pages(self) -> list[int]:
        return [p.number for p in self.pages if p.method == "ocr"]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_document(data: bytes, filename: str) -> fitz.Document:
    """Open a PDF, or convert a PNG/JPG photo of an invoice into a one-page PDF."""
    lower = filename.lower()
    if data[:4] == b"%PDF":
        return fitz.open(stream=data, filetype="pdf")
    if lower.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")):
        img = fitz.open(stream=data, filetype=lower.rsplit(".", 1)[-1])
        pdf_bytes = img.convert_to_pdf()
        return fitz.open(stream=pdf_bytes, filetype="pdf")
    raise ValueError("Unsupported file type - expected a PDF (or an image of an invoice)")


def _cluster_lines(items: list[tuple[float, float, float, float, str]]) -> list[str]:
    """Rebuild reading-order lines from positioned text fragments (x0, y0, x1, y1, text).

    Fragments whose vertical centres are close are put on one line; a wide horizontal gap
    between fragments becomes a double space, which preserves table columns for the parser.
    """
    if not items:
        return []
    items = sorted(items, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines: list[list[tuple]] = []
    for it in items:
        yc, h = (it[1] + it[3]) / 2, max(it[3] - it[1], 1)
        if lines:
            last = lines[-1]
            lyc = sum((w[1] + w[3]) / 2 for w in last) / len(last)
            lh = sum(max(w[3] - w[1], 1) for w in last) / len(last)
            if abs(yc - lyc) < 0.5 * max(h, lh):
                last.append(it)
                continue
        lines.append([it])

    out = []
    for line in lines:
        line.sort(key=lambda w: w[0])
        avg_h = sum(max(w[3] - w[1], 1) for w in line) / len(line)
        s = line[0][4]
        for prev, cur in zip(line, line[1:]):
            gap = cur[0] - prev[2]
            s += ("    " if gap > 0.9 * avg_h else " ") + cur[4]
        out.append(s.strip())
    return [l for l in out if l]


def _text_layer(page: fitz.Page) -> str:
    words = page.get_text("words")  # x0, y0, x1, y1, word, block, line, word_no
    return "\n".join(_cluster_lines([(w[0], w[1], w[2], w[3], w[4]) for w in words]))


# --- OCR ------------------------------------------------------------------------
_ocr_engine = None
_ocr_lock = threading.Lock()


def ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _get_ocr():
    global _ocr_engine
    with _ocr_lock:
        if _ocr_engine is None:
            from rapidocr_onnxruntime import RapidOCR

            from . import config

            _ocr_engine = RapidOCR(intra_op_num_threads=config.OCR_THREADS,
                                   inter_op_num_threads=config.OCR_THREADS)
        return _ocr_engine


def ocr_dpi(page: fitz.Page) -> int:
    """Resolution for rendering a page, capped by OCR_MAX_SIDE pixels on the longest side.

    OCR memory grows with image area (a Letter page at 200 DPI peaks at ~610 MB, at 120 DPI at
    ~350 MB), so the cap keeps memory bounded on small cloud instances and for huge photo pages.
    """
    from . import config

    longest_in = max(page.rect.width, page.rect.height) / 72
    return max(10, min(OCR_DPI, int(config.OCR_MAX_SIDE / longest_in)))


def render_page_png(page: fitz.Page, dpi: int | None = None) -> bytes:
    return page.get_pixmap(dpi=min(dpi or OCR_DPI, ocr_dpi(page))).tobytes("png")


def ocr_page(page: fitz.Page) -> tuple[str, float, int]:
    """OCR one page. Returns (text, mean confidence, number of text boxes)."""
    import numpy as np

    pix = page.get_pixmap(dpi=ocr_dpi(page), colorspace=fitz.csRGB, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3).copy()
    del pix
    engine = _get_ocr()
    with _ocr_lock:  # the ONNX session is not guaranteed thread-safe
        result, _ = engine(arr)
    del arr
    if not result:
        return "", 0.0, 0
    items, scores = [], []
    for box, text, score in result:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        items.append((min(xs), min(ys), max(xs), max(ys), text))
        scores.append(float(score))
    text = "\n".join(_cluster_lines(items))
    return text, sum(scores) / len(scores), len(items)


def read_document(doc: fitz.Document, on_page=None) -> tuple[DocumentText, list[int]]:
    """Text-layer pass. Returns the document text and the page numbers that need OCR."""
    out = DocumentText()
    needs_ocr = []
    for i, page in enumerate(doc, start=1):
        text = _text_layer(page)
        chars = len("".join(text.split()))
        has_images = bool(page.get_images())
        if chars < MIN_TEXT_CHARS_PER_PAGE:
            needs_ocr.append(i)
        out.pages.append(PageText(i, "text-layer", text, chars, has_images))
    return out, needs_ocr


def run_ocr(doc: fitz.Document, doc_text: DocumentText, page_numbers: list[int]) -> DocumentText:
    for n in page_numbers:
        page = doc[n - 1]
        text, conf, boxes = ocr_page(page)
        p = doc_text.pages[n - 1]
        p.method, p.text, p.ocr_confidence, p.ocr_lines = "ocr", text, round(conf, 3), boxes
        p.chars = len("".join(text.split()))
    return doc_text
