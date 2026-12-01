"""Stage 2 — document analysis: per-page text-layer detection, word boxes, page rendering."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import pymupdf

TEXT_LAYER_MIN_CHARS = 20
RENDER_DPI = 200


@dataclass(frozen=True)
class Word:
    text: str
    page_no: int
    x0: float  # normalised 0-1000
    y0: float
    x1: float
    y1: float
    line_key: tuple = ()  # groups words on the same printed line

    @property
    def bbox(self) -> list[float]:
        return [round(self.x0, 1), round(self.y0, 1), round(self.x1, 1), round(self.y1, 1)]


@dataclass
class PageInfo:
    page_no: int
    width_pt: float
    height_pt: float
    has_text_layer: bool
    text: str
    words: list[Word]
    png: bytes
    dpi: int


@dataclass
class DocumentAnalysis:
    sha256: str
    page_count: int
    pages: list[PageInfo] = field(default_factory=list)
    error: str | None = None

    @property
    def has_text_layer(self) -> bool:
        return bool(self.pages) and all(p.has_text_layer for p in self.pages)

    @property
    def is_scanned(self) -> bool:
        return bool(self.pages) and not any(p.has_text_layer for p in self.pages)

    @property
    def method(self) -> str:
        return "text" if self.has_text_layer else "vision"


def analyze_pdf(data: bytes, dpi: int = RENDER_DPI) -> DocumentAnalysis:
    sha = hashlib.sha256(data).hexdigest()
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # corrupt / not a PDF
        return DocumentAnalysis(sha, 0, error=f"Unreadable PDF: {exc.__class__.__name__}")
    if doc.needs_pass:
        return DocumentAnalysis(sha, doc.page_count, error="PDF is password-protected")
    pages = []
    with doc:
        for page in doc:
            w, h = page.rect.width, page.rect.height
            text = page.get_text("text", sort=True)
            words = [
                Word(t, page.number + 1, x0 / w * 1000, y0 / h * 1000, x1 / w * 1000, y1 / h * 1000, (b, ln))
                for (x0, y0, x1, y1, t, b, ln, _wn) in page.get_text("words", sort=True)
            ]
            png = page.get_pixmap(dpi=dpi).tobytes("png")
            pages.append(PageInfo(page.number + 1, w, h, len(text.strip()) >= TEXT_LAYER_MIN_CHARS, text, words, png, dpi))
    return DocumentAnalysis(sha, len(pages), pages)
