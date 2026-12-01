"""Deterministic parsing of verbatim strings transcribed by the model.

The model is asked to copy values exactly as printed ("6,90,300.00", "03-Nov-2026"); this module
converts them. Arithmetic and format interpretation never happen inside the LLM.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

DATE_FORMATS = (
    "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%B %d, %Y",
    "%b %d, %Y", "%d-%B-%Y", "%d/%m/%y", "%d-%b-%y",
)
_CURRENCY = re.compile(r"(₹|INR|Rs\.?|/-)", re.IGNORECASE)


def parse_amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    s = _CURRENCY.sub("", str(raw)).strip()
    negative = s.startswith("(") and s.endswith(")") or s.endswith("-") or s.startswith("-")
    s = s.strip("()-+ ").replace(",", "").replace(" ", "")
    if s.endswith("%"):
        s = s[:-1]
    if not re.fullmatch(r"\d+(\.\d+)?", s):
        return None
    try:
        v = Decimal(s)
    except InvalidOperation:
        return None
    return -v if negative else v


def parse_rate(raw: str | None) -> Decimal | None:
    v = parse_amount(raw)
    return v if v is None or v <= 100 else None


def parse_date(raw: str | None) -> date | None:
    """Day-first (Indian convention). Returns None rather than guessing on unknown formats."""
    if not raw:
        return None
    s = re.sub(r"\s+", " ", str(raw).strip())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def date_variants(d: date) -> set[str]:
    """Printed forms of a date used to locate it in a text layer / OCR tokens."""
    out = set()
    for fmt in DATE_FORMATS:
        out.add(d.strftime(fmt))
    out.add(f"{d.day}-{d.strftime('%b')}-{d.year}")
    out.add(f"{d.day}/{d.month}/{d.year}")
    return {re.sub(r"\s+", "", v).lower() for v in out}


def clean_str(raw: str | None) -> str | None:
    if raw is None:
        return None
    s = re.sub(r"\s+", " ", str(raw)).strip()
    return s or None
