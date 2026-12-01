"""Deterministic normalisation used for matching (vendor names, invoice numbers, PO refs)."""

from __future__ import annotations

import re

_LEGAL_SUFFIXES = {
    "pvt", "private", "ltd", "limited", "llp", "co", "company", "inc", "corp", "corporation",
    "and", "the", "india", "m/s", "ms",
}


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    s = name.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    tokens = [t for t in s.split() if t not in _LEGAL_SUFFIXES]
    return " ".join(tokens)


def normalize_invoice_number(raw: str | None) -> str | None:
    """'INV-2026-0042', 'INV/2026/42', 'inv 2026 042' -> 'INV202642'.

    Alphanumeric groups are kept in order; leading zeros are stripped from purely numeric
    groups so zero-padding differences between re-issued copies do not hide a duplicate.
    """
    if not raw:
        return None
    groups = re.findall(r"[A-Za-z]+|\d+", raw.upper())
    if not groups:
        return None
    out = [(g.lstrip("0") or "0") if g.isdigit() else g for g in groups]
    return "".join(out)


_PO_RE = re.compile(
    r"\bP\.?\s*O\.?\s*(?:NO\.?|NUMBER|#)?\s*[:#\-/ ]*\s*(\d{4})\s*[\-/ ]\s*(\d{1,6})\b", re.IGNORECASE
)


def normalize_po_reference(raw: str | None) -> str | None:
    """Extract a PO identifier in our format: 'PO/2026/101', 'PO No: PO-2026-0101' -> 'PO-2026-0101'.

    Returns None when no PO-shaped identifier is present (an *implied* reference such as
    "your order dated 14-Oct" is handled by PO inference, never guessed here).
    """
    if not raw:
        return None
    m = _PO_RE.search(raw)
    if not m:
        return None
    year, num = m.group(1), int(m.group(2))
    return f"PO-{year}-{num:04d}"
