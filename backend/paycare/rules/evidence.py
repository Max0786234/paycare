"""Stage 4 — evidence verification: presence, verification level, formats, offline GSTIN,
line-level internal consistency (consistency only; never proof of a correct reading)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from paycare.domain.canonical import CRITICAL_HEADER_FIELDS, CRITICAL_LINE_FIELDS, CanonicalInvoice
from paycare.domain.gst import validate_gstin
from paycare.domain.money import q2
from paycare.policy import Policy
from paycare.rules.common import inr, mk, stage
from paycare.rules.types import VERIFIED_LEVELS, Check, StageResult

LINE_ARITH_TOLERANCE = Decimal("1.00")

FIELD_LABELS = {
    "invoice_number": "invoice number", "invoice_date": "invoice date", "vendor_gstin": "vendor GSTIN",
    "total": "invoice total", "qty": "quantity", "unit_price": "unit price",
}


def critical_paths(inv: CanonicalInvoice) -> list[str]:
    paths = list(CRITICAL_HEADER_FIELDS)
    for i, _ in enumerate(inv.lines):
        paths += [f"lines[{i}].{f}" for f in CRITICAL_LINE_FIELDS]
    return paths


def get_path(inv: CanonicalInvoice, path: str):
    if path.startswith("lines["):
        idx = int(path[6:path.index("]")])
        return getattr(inv.lines[idx], path.split(".", 1)[1])
    return getattr(inv, path)


def label(path: str) -> str:
    if path.startswith("lines["):
        idx = int(path[6:path.index("]")])
        return f"line {idx + 1} {FIELD_LABELS.get(path.split('.', 1)[1], path.split('.', 1)[1])}"
    return FIELD_LABELS.get(path, path)


def run(inv: CanonicalInvoice, verification: dict[str, str], policy: Policy, today: date) -> StageResult:
    checks: list[Check] = []

    # --- presence ----------------------------------------------------------------------
    missing = [p for p in critical_paths(inv) if get_path(inv, p) is None]
    if not inv.lines:
        missing.append("lines")
    for i, ln in enumerate(inv.lines):
        if ln.taxable_value is None and ln.line_total is None:
            missing.append(f"lines[{i}].amount")
    for p in missing:
        checks.append(mk(policy, "CRITICAL_FIELD_MISSING", "FAIL",
                         f"The {label(p) if p != 'lines' else 'line items'} could not be found on the document. "
                         "PayCare never guesses missing values; a reviewer must supply it.", field_path=p))
    if not missing:
        checks.append(mk(policy, "CRITICAL_FIELD_MISSING", "PASS", "All critical fields are present."))

    # --- verification level ------------------------------------------------------------
    unverified = []
    for p in critical_paths(inv):
        if get_path(inv, p) is None:
            continue
        level = verification.get(p, "VISION_ONLY")
        if level not in VERIFIED_LEVELS:
            unverified.append((p, level))
    level_text = {
        "VISION_ONLY": "was read only by the AI model with no independent confirmation",
        "CONFLICT": "was read differently by the independent OCR check",
        "PAGE_ONLY": "could not be located on the page to confirm it",
    }
    for p, level in unverified:
        checks.append(mk(policy, "CRITICAL_FIELD_UNVERIFIED", "FAIL",
                         f"The {label(p)} {level_text.get(level, f'has evidence level {level}')}. "
                         "A reviewer must confirm it against the document before payment.",
                         field_path=p, actual=level, evidence={"verification_level": level}))
    if not unverified:
        levels = sorted({verification.get(p, "?") for p in critical_paths(inv) if get_path(inv, p) is not None})
        checks.append(mk(policy, "CRITICAL_FIELD_UNVERIFIED", "PASS",
                         f"Every critical field has verified evidence ({', '.join(levels) or 'n/a'}).",
                         evidence={"levels": levels}))

    # --- formats -----------------------------------------------------------------------
    fmt_problems = []
    for ln in inv.lines:
        if ln.qty is not None and ln.qty <= 0:
            fmt_problems.append(f"line {ln.line_no} quantity {ln.qty} is not positive")
        if ln.unit_price is not None and ln.unit_price < 0:
            fmt_problems.append(f"line {ln.line_no} unit price is negative")
    if inv.currency is not None and (len(inv.currency) != 3 or not inv.currency.isalpha()):
        fmt_problems.append(f"currency '{inv.currency}' is not an ISO code")
    checks.append(mk(policy, "FIELD_FORMAT_INVALID", "FAIL" if fmt_problems else "PASS",
                     "; ".join(fmt_problems).capitalize() if fmt_problems else "Field formats are valid."))

    if inv.invoice_date is not None and inv.invoice_date > today + timedelta(days=1):
        checks.append(mk(policy, "INVOICE_DATE_SUSPICIOUS", "WARN",
                         f"Invoice date {inv.invoice_date:%d-%b-%Y} is in the future.", field_path="invoice_date"))

    # --- GSTIN (offline only) ----------------------------------------------------------
    if inv.vendor_gstin:
        g = validate_gstin(inv.vendor_gstin)
        checks.append(mk(policy, "GSTIN_FORMAT", "PASS" if g.format_valid else "FAIL",
                         ("GSTIN format valid — offline check." if g.format_valid else g.message),
                         actual=g.value, field_path="vendor_gstin"))
        if g.format_valid:
            checks.append(mk(policy, "GSTIN_CHECKSUM", "PASS" if g.checksum_valid else "FAIL",
                             ("GSTIN checksum valid — offline check. GST registration not verified "
                              "(no authoritative registry consulted)." if g.checksum_valid else g.message),
                             actual=g.value, field_path="vendor_gstin"))

    # --- credit note -------------------------------------------------------------------
    if inv.document_type == "credit_note" or (inv.total is not None and inv.total < 0):
        checks.append(mk(policy, "CREDIT_NOTE", "FAIL",
                         "This document looks like a credit note; credit notes are handled manually."))

    # --- line-level internal consistency -------------------------------------------------
    problems = []
    sum_taxable = Decimal("0")
    can_sum = True
    for ln in inv.lines:
        if ln.qty is None or ln.unit_price is None:
            can_sum = False
            continue
        gross = q2(ln.qty * ln.unit_price)
        if inv.prices_include_tax:
            if ln.line_total is not None and abs(gross - ln.line_total) > LINE_ARITH_TOLERANCE:
                problems.append(f"line {ln.line_no}: {ln.qty} × {ln.unit_price} = {inr(gross)} but amount printed is {inr(ln.line_total)}")
            rate = ln.tax_rate
            taxable = ln.taxable_value if ln.taxable_value is not None else (
                q2((ln.line_total or gross) * 100 / (100 + rate)) if rate is not None else None)
        else:
            taxable = ln.taxable_value
            if taxable is not None and abs(gross - taxable) > LINE_ARITH_TOLERANCE:
                problems.append(f"line {ln.line_no}: {ln.qty} × {inr(ln.unit_price)} = {inr(gross)} but taxable value printed is {inr(taxable)}")
            if taxable is None:
                taxable = gross
        if taxable is None:
            can_sum = False
        else:
            sum_taxable += taxable
    if can_sum and inv.subtotal is not None and inv.lines and abs(sum_taxable - inv.subtotal) > LINE_ARITH_TOLERANCE:
        problems.append(f"line amounts add up to {inr(sum_taxable)} but subtotal printed is {inr(inv.subtotal)}")
    checks.append(mk(policy, "INTERNALLY_CONSISTENT", "FAIL" if problems else "PASS",
                     ("Arithmetic on the document does not add up: " + "; ".join(problems)) if problems else
                     "Line arithmetic and subtotal reconcile (internal consistency only — this does not prove the "
                     "values were read correctly).", evidence={"problems": problems}))

    n_issues = sum(1 for c in checks if c.is_issue and c.severity != "info")
    return stage("evidence", "Evidence verification", checks,
                 "All critical fields present and verified." if n_issues == 0 else
                 f"{n_issues} evidence issue(s) need attention.",
                 output={"missing": missing, "unverified": [p for p, _ in unverified]})
