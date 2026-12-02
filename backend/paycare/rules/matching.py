"""Invoice-line ↔ PO-line scoring and optimal one-to-one assignment (no AI)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from rapidfuzz import fuzz

from paycare.domain.canonical import CanonicalInvoice, CanonicalLine
from paycare.domain.money import q2
from paycare.rules.types import POLineRecord, UomConversionRecord

MATCH_THRESHOLD = 70.0
AMBIGUITY_MARGIN = 5.0

_UOM_SYNONYMS = {"EA": "EA", "NOS": "EA", "NO": "EA", "PCS": "EA", "PC": "EA", "UNIT": "EA", "UNITS": "EA",
                 "MON": "MON", "MONTH": "MON", "MONTHS": "MON", "BOX": "BOX", "BOXES": "BOX", "REAM": "REAM",
                 "REAMS": "REAM", "DAY": "DAY", "DOZ": "DOZ", "DOZEN": "DOZ", "DZ": "DOZ"}


def norm_uom(u: str | None) -> str | None:
    return None if not u else _UOM_SYNONYMS.get(u.strip().upper().rstrip("."), u.strip().upper())


@dataclass(frozen=True)
class UomConversion:
    """How to express a quantity billed in ``from_uom`` in the PO line's ``to_uom``."""

    rule: UomConversionRecord
    reverse: bool  # True when the master-data rule is stated the other way round (PO unit -> billed unit)

    def qty(self, q: Decimal) -> Decimal:
        return q / self.rule.factor if self.reverse else q * self.rule.factor

    def unit_price(self, p: Decimal) -> Decimal:
        return p * self.rule.factor if self.reverse else p / self.rule.factor

    def text(self) -> str:
        f = self.rule.factor.normalize()
        return f"1 {self.rule.from_uom} = {f:f} {self.rule.to_uom}"


def find_conversion(rules: list[UomConversionRecord], item_code: str | None, billed_uom: str | None,
                    po_uom: str | None) -> UomConversion | None:
    """Master-data conversion between two normalised units; an item-specific rule beats a general one."""
    if not billed_uom or not po_uom:
        return None
    ranked = sorted(rules, key=lambda r: r.item_code is None)  # item-specific first
    for r in ranked:
        if r.item_code not in (None, item_code):
            continue
        if (norm_uom(r.from_uom), norm_uom(r.to_uom)) == (billed_uom, po_uom):
            return UomConversion(r, reverse=False)
        if (norm_uom(r.from_uom), norm_uom(r.to_uom)) == (po_uom, billed_uom):
            return UomConversion(r, reverse=True)
    return None


def norm_text(s: str | None) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower())


def effective_unit_price(inv: CanonicalInvoice, ln: CanonicalLine, po_rate: Decimal | None) -> Decimal | None:
    """Pre-tax unit price (tax-inclusive prices are converted using the line or PO rate)."""
    if ln.unit_price is None:
        return None
    if not inv.prices_include_tax:
        return ln.unit_price
    rate = ln.tax_rate if ln.tax_rate is not None else po_rate
    if rate is None:
        return None
    return q2(ln.unit_price * 100 / (100 + rate))


def score(inv: CanonicalInvoice, ln: CanonicalLine, pl: POLineRecord) -> tuple[float, str]:
    if ln.item_code and pl.item_code and ln.item_code.strip().upper() == pl.item_code.upper():
        return 100.0, "item_code"
    s = float(fuzz.token_set_ratio(norm_text(ln.description), norm_text(pl.description)))
    price = effective_unit_price(inv, ln, pl.tax_rate)
    if price is not None and pl.unit_price > 0 and abs(price - pl.unit_price) / pl.unit_price <= Decimal("0.10"):
        s = min(99.0, s + 5.0)
    return s, "fuzzy"


@dataclass
class Assignment:
    po_line: POLineRecord | None
    score: float
    method: str
    ambiguous_with: POLineRecord | None = None


def assign(inv: CanonicalInvoice, po_lines: tuple[POLineRecord, ...]) -> list[Assignment]:
    """Maximise total score over one-to-one assignments (bitmask DP; PO line counts are small)."""
    n, m = len(inv.lines), len(po_lines)
    scores = [[score(inv, ln, pl) for pl in po_lines] for ln in inv.lines]
    if m > 14:  # pragmatic fallback, never hit with realistic POs
        return _greedy(inv, po_lines, scores)

    from functools import lru_cache

    @lru_cache(maxsize=None)
    def best(i: int, used: int) -> tuple[float, tuple[int, ...]]:
        if i == n:
            return 0.0, ()
        skip_val, skip_plan = best(i + 1, used)
        top = (skip_val, (-1,) + skip_plan)
        for j in range(m):
            if used & (1 << j) or scores[i][j][0] < MATCH_THRESHOLD:
                continue
            v, plan = best(i + 1, used | (1 << j))
            if v + scores[i][j][0] > top[0]:
                top = (v + scores[i][j][0], (j,) + plan)
        return top

    _, plan = best(0, 0)
    out = []
    for i, j in enumerate(plan):
        if j < 0:
            out.append(Assignment(None, max((s for s, _ in scores[i]), default=0.0), "unmatched"))
            continue
        s, method = scores[i][j]
        rival = None
        if method == "fuzzy":
            for k in range(m):
                if k != j and scores[i][k][0] >= MATCH_THRESHOLD and s - scores[i][k][0] < AMBIGUITY_MARGIN:
                    rival = po_lines[k]
                    break
        out.append(Assignment(po_lines[j], s, method, rival))
    return out


def _greedy(inv, po_lines, scores) -> list[Assignment]:
    pairs = sorted(((scores[i][j][0], i, j) for i in range(len(inv.lines)) for j in range(len(po_lines))), reverse=True)
    taken_i, taken_j, chosen = set(), set(), {}
    for s, i, j in pairs:
        if s >= MATCH_THRESHOLD and i not in taken_i and j not in taken_j:
            chosen[i] = j
            taken_i.add(i)
            taken_j.add(j)
    return [Assignment(po_lines[chosen[i]], scores[i][chosen[i]][0], scores[i][chosen[i]][1]) if i in chosen
            else Assignment(None, 0.0, "unmatched") for i in range(len(inv.lines))]
