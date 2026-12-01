"""Locate extracted values among positioned words (PDF text layer or OCR output)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from paycare.docintel.analyze import Word
from paycare.docintel.parse import date_variants, parse_amount

MAX_WINDOW = 4


@dataclass(frozen=True)
class Location:
    page_no: int
    bbox: list[float]  # normalised 0-1000
    text: str  # what was actually found on the page

    @property
    def y_center(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2


def _compact(s: str) -> str:
    return re.sub(r"[\s]", "", s).upper()


def _merge(words: list[Word]) -> tuple[list[float], str]:
    return ([min(w.x0 for w in words), min(w.y0 for w in words), max(w.x1 for w in words), max(w.y1 for w in words)],
            " ".join(w.text for w in words))


class TokenIndex:
    def __init__(self, words: list[Word]):
        self.lines: list[list[Word]] = []
        current: list[Word] = []
        key = None
        for w in words:
            k = (w.page_no, w.line_key)
            if key is not None and k != key and current:
                self.lines.append(current)
                current = []
            key = k
            current.append(w)
        if current:
            self.lines.append(current)

    def _windows(self):
        for line in self.lines:
            for i in range(len(line)):
                for n in range(1, MAX_WINDOW + 1):
                    if i + n <= len(line):
                        yield line[i:i + n]

    def _found(self, ws: list[Word], text_override: str | None = None) -> Location:
        bbox, text = _merge(ws)
        return Location(ws[0].page_no, [round(v, 1) for v in bbox], text_override or text)

    def find_text(self, value: str) -> list[Location]:
        target = _compact(value)
        if not target:
            return []
        hits = []
        for ws in self._windows():
            joined = _compact("".join(w.text for w in ws))
            # allow label punctuation glued to the value, e.g. "No.:PO-2026-0101" or "PO#:"
            if joined == target or joined.rstrip(",.;:") == target or joined.endswith(":" + target):
                hits.append(self._found(ws))
        return _dedupe(hits)

    def find_amount(self, value: Decimal) -> list[Location]:
        hits = []
        for line in self.lines:
            for w in line:
                v = parse_amount(w.text)
                if v is not None and v == value and _looks_numeric(w.text):
                    hits.append(self._found([w]))
        return hits

    def find_date(self, value: date) -> list[Location]:
        variants = date_variants(value)
        hits = []
        for ws in self._windows():
            joined = re.sub(r"\s+", "", " ".join(w.text for w in ws)).lower().rstrip(",.")
            if joined in variants or any(joined.endswith(":" + v) for v in variants):
                hits.append(self._found(ws))
        return _dedupe(hits)

    def find_on_row(self, value: Decimal, row: Location, tolerance: float = 8.0) -> list[Location]:
        """Quantity on the same printed row as another located value (line items). Tolerates a unit
        glued to the number by OCR, e.g. '6EA' or '12EA'."""
        hits = []
        for line in self.lines:
            for w in line:
                m = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)([A-Za-z]{1,5})?", w.text)
                if not m or parse_amount(m.group(1)) != value:
                    continue
                loc = self._found([w])
                if loc.page_no == row.page_no and abs(loc.y_center - row.y_center) <= tolerance:
                    hits.append(loc)
        return hits


def _looks_numeric(s: str) -> bool:
    return bool(re.search(r"\d", s)) and not re.search(r"[A-Za-z]{2,}", s)


def _dedupe(hits: list[Location]) -> list[Location]:
    """Drop windows that merely extend a shorter hit with surrounding words."""
    hits.sort(key=lambda h: (h.page_no, h.bbox[1], h.bbox[0], len(h.text)))
    out: list[Location] = []
    for h in hits:
        if not any(o.page_no == h.page_no and o.bbox[0] >= h.bbox[0] - 0.5 and o.bbox[2] <= h.bbox[2] + 0.5
                   and abs(o.bbox[1] - h.bbox[1]) < 2 for o in out):
            out.append(h)
    return out
