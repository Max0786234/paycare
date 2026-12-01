"""Field evidence (docs §4): where each critical value is on the page and how it was verified.

Digital PDFs: the extracted value must be found verbatim in the PDF text layer → TEXT_LAYER_MATCH.
Scanned PDFs: an independent Tesseract read must agree with the model's transcription, either in
the full-page OCR or in the region the model pointed to → CROSS_CHECKED. Otherwise the field is
VISION_ONLY / CONFLICT / PAGE_ONLY and the rules engine sends the invoice to human review.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from PIL import Image

from paycare.docintel.analyze import DocumentAnalysis
from paycare.docintel.parse import parse_amount, parse_date
from paycare.docintel.tokens import Location, TokenIndex, _compact
from paycare.domain.canonical import CanonicalInvoice
from paycare.rules.evidence import critical_paths, get_path

TEXT_FIELDS = {"invoice_number", "vendor_gstin", "po_reference"}
CropReader = Callable[[bytes, list[float], str], str | None]  # (page_png, bbox, kind) -> text


@dataclass
class FieldEvidence:
    field_path: str
    value: str | None
    level: str
    page_no: int | None = None
    bbox: list[float] | None = None
    source_snippet: str | None = None
    primary_read: str | None = None
    secondary_read: str | None = None
    notes: str | None = None
    crop_png: bytes | None = field(default=None, repr=False)


def kind_of(path: str) -> str:
    leaf = path.split(".")[-1]
    if leaf in TEXT_FIELDS:
        return "text"
    if leaf == "invoice_date":
        return "date"
    return "amount"


def crop(png: bytes, bbox: list[float], pad: float = 10.0) -> bytes:
    img = Image.open(io.BytesIO(png))
    w, h = img.size
    x0, y0, x1, y1 = bbox
    box = (max(0, int((x0 - pad) / 1000 * w)), max(0, int((y0 - pad) / 1000 * h)),
           min(w, int((x1 + pad) / 1000 * w)), min(h, int((y1 + pad) / 1000 * h)))
    out = io.BytesIO()
    img.crop(box).save(out, format="PNG")
    return out.getvalue()


def valid_bbox(b) -> bool:
    try:
        x0, y0, x1, y1 = (float(v) for v in b)
    except (TypeError, ValueError):
        return False
    return 0 <= x0 < x1 <= 1000 and 0 <= y0 < y1 <= 1000 and (x1 - x0) * (y1 - y0) < 250_000


def same_value(kind: str, a, b_text: str | None) -> bool:
    if b_text is None:
        return False
    if kind == "amount":
        return parse_amount(b_text) == a
    if kind == "date":
        return parse_date(b_text) == a
    return _compact(str(a)) == _compact(b_text)


def _locate(index: TokenIndex, path: str, value, rows: dict[int, Location]) -> list[Location]:
    kind = kind_of(path)
    if kind == "text":
        return index.find_text(str(value))
    if kind == "date":
        return index.find_date(value)
    if path.startswith("lines[") and path.endswith(".qty"):
        idx = int(path[6:path.index("]")])
        if idx in rows:
            on_row = index.find_on_row(value, rows[idx])
            if on_row:
                return on_row
    return index.find_amount(value)


def _pick(path: str, hits: list[Location]) -> Location:
    # totals sit at the bottom; everything else: first occurrence in reading order
    return max(hits, key=lambda h: (h.page_no, h.bbox[1])) if path == "total" else hits[0]


def build_evidence(inv: CanonicalInvoice, analysis: DocumentAnalysis, *, ocr_words=None,
                   regions: dict | None = None, crop_reader: CropReader | None = None) -> dict[str, FieldEvidence]:
    """ocr_words: list[Word] from full-page OCR (scans). regions: model-reported {path: {page,bbox,text}}."""
    scanned = analysis.is_scanned
    index = TokenIndex(ocr_words or []) if scanned else TokenIndex([w for p in analysis.pages for w in p.words])
    pngs = {p.page_no: p.png for p in analysis.pages}
    regions = regions or {}
    out: dict[str, FieldEvidence] = {}
    rows: dict[int, Location] = {}
    paths = critical_paths(inv) + (["po_reference"] if inv.po_reference else [])
    # unit prices first so quantities can be anchored to the same row
    paths.sort(key=lambda p: 0 if p.endswith(".unit_price") else 1)

    for path in paths:
        value = get_path(inv, path)
        if value is None:
            out[path] = FieldEvidence(path, None, "NOT_FOUND", notes="Not present on the document.")
            continue
        kind = kind_of(path)
        shown = value.isoformat() if isinstance(value, date) else str(value)
        region = regions.get(path) or {}
        primary = region.get("text") if scanned else shown
        hits = _locate(index, path, value, rows) if (not scanned or ocr_words) else []
        if hits:
            loc = _pick(path, hits)
            if path.endswith(".unit_price"):
                rows[int(path[6:path.index("]")])] = loc
            out[path] = FieldEvidence(
                path, shown, "CROSS_CHECKED" if scanned else "TEXT_LAYER_MATCH", loc.page_no, loc.bbox,
                source_snippet=loc.text, primary_read=primary or shown, secondary_read=loc.text,
                notes=("Independent OCR of the page agrees with the model's reading." if scanned
                       else "Value found verbatim in the PDF text layer."),
                crop_png=crop(pngs[loc.page_no], loc.bbox) if loc.page_no in pngs else None)
            continue

        if not scanned:
            out[path] = FieldEvidence(path, shown, "PAGE_ONLY", primary_read=shown,
                                      notes="Not found verbatim in the PDF text layer — possible misreading.")
            continue

        bbox, page = region.get("bbox"), region.get("page") or 1
        if bbox is not None and valid_bbox(bbox) and page in pngs:
            bbox = [float(v) for v in bbox]
            secondary = crop_reader(pngs[page], bbox, kind) if crop_reader else None
            if secondary is None:
                level, note = "VISION_ONLY", "Only the model's reading is available for this region (no OCR)."
            elif same_value(kind, value, secondary):
                level, note = "CROSS_CHECKED", "Independent OCR of the indicated region agrees."
            else:
                level, note = "CONFLICT", f"Independent OCR of the region read '{secondary}'."
            out[path] = FieldEvidence(path, shown, level, page, bbox, primary_read=primary, secondary_read=secondary,
                                      notes=note, crop_png=crop(pngs[page], bbox))
        else:
            out[path] = FieldEvidence(path, shown, "PAGE_ONLY", primary_read=primary,
                                      notes="The model gave no usable region and OCR did not find the value.")
    return out


def verification_map(evidence: dict[str, FieldEvidence]) -> dict[str, str]:
    return {p: e.level for p, e in evidence.items() if e.level != "NOT_FOUND"}


def summarize(evidence: dict[str, FieldEvidence]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for e in evidence.values():
        counts[e.level] = counts.get(e.level, 0) + 1
    return counts
