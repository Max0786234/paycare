"""Stage 9 — GST type by state, GST amounts, header total reconciliation, duplicate detection."""

from __future__ import annotations

from decimal import Decimal

from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.gst import STATE_CODES, normalize_gstin
from paycare.domain.money import q2
from paycare.domain.normalize import normalize_invoice_number
from paycare.policy import Policy
from paycare.rules.common import inr, mk, stage
from paycare.rules.repository import Repository
from paycare.rules.types import Check, LineMatchResult, PORecord, StageResult, VendorRecord

ZERO = Decimal("0")
EXCLUDED_DUP_STATUSES = {"REJECTED", "VOIDED"}


def _taxable_and_rate(inv: CanonicalInvoice, po: PORecord | None, matches: list[LineMatchResult]):
    rates = {}
    if po is not None:
        by_id = {pl.id: pl for pl in po.lines}
        rates = {m.invoice_line_no: by_id[m.po_line_id].tax_rate for m in matches if m.po_line_id}
    out = []
    for ln in inv.lines:
        # The PO's agreed rate is authoritative for a matched line; the printed rate is used only
        # when there is no PO line (a transcribed rate can be a CGST half-rate from a summary).
        rate = rates.get(ln.line_no) if rates.get(ln.line_no) is not None else ln.tax_rate
        if inv.prices_include_tax:
            gross = ln.line_total if ln.line_total is not None else (
                q2(ln.qty * ln.unit_price) if ln.qty is not None and ln.unit_price is not None else None)
            taxable = ln.taxable_value if ln.taxable_value is not None else (
                q2(gross * 100 / (100 + rate)) if gross is not None and rate is not None else None)
        else:
            taxable = ln.taxable_value if ln.taxable_value is not None else (
                q2(ln.qty * ln.unit_price) if ln.qty is not None and ln.unit_price is not None else None)
        out.append((ln, taxable, rate))
    return out


def _charged(inv: CanonicalInvoice) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    def tot(header, attr):
        if header is not None:
            return header
        vals = [getattr(ln, attr) for ln in inv.lines if getattr(ln, attr) is not None]
        return sum(vals, ZERO) if vals else None
    return tot(inv.cgst_total, "cgst_amount"), tot(inv.sgst_total, "sgst_amount"), tot(inv.igst_total, "igst_amount")


def run(inv: CanonicalInvoice, repo: Repository, policy: Policy, vendor: VendorRecord | None, po: PORecord | None,
        matches: list[LineMatchResult], invoice_id: int | None) -> StageResult:
    checks: list[Check] = []
    company = repo.company()
    supplier_state = (vendor.state_code if vendor else None) or (normalize_gstin(inv.vendor_gstin) or "")[:2] or None
    cgst, sgst, igst = _charged(inv)
    has_cs = any(v is not None and v != 0 for v in (cgst, sgst))
    has_i = igst is not None and igst != 0

    # --- GST type by state ---------------------------------------------------------------
    if supplier_state is None or not (has_cs or has_i):
        checks.append(mk(policy, "GST_TYPE_BY_STATE", "SKIP", "Supplier state or tax amounts unavailable."))
    else:
        intra = supplier_state == company.state_code
        sname, bname = STATE_CODES.get(supplier_state, supplier_state), STATE_CODES.get(company.state_code)
        if intra and has_i:
            checks.append(mk(policy, "GST_TYPE_BY_STATE", "FAIL",
                             f"Supplier ({sname}) and buyer ({bname}) are in the same state, so CGST + SGST is expected, "
                             f"but IGST of {inr(igst)} was charged.", expected="CGST+SGST", actual="IGST"))
        elif not intra and has_cs:
            checks.append(mk(policy, "GST_TYPE_BY_STATE", "FAIL",
                             f"Inter-state supply ({sname} → {bname}) requires IGST, but CGST/SGST was charged.",
                             expected="IGST", actual="CGST+SGST"))
        else:
            checks.append(mk(policy, "GST_TYPE_BY_STATE", "PASS",
                             f"{'Intra' if intra else 'Inter'}-state supply ({sname} → {bname}); "
                             f"{'CGST + SGST' if intra else 'IGST'} correctly applied."))

    # --- GST amounts -----------------------------------------------------------------------
    rows = _taxable_and_rate(inv, po, matches)
    if any(t is None or r is None for _, t, r in rows) or not (has_cs or has_i):
        checks.append(mk(policy, "GST_AMOUNTS", "SKIP", "Not enough information to recompute tax (rate or taxable value unknown)."))
    else:
        expected = sum((q2(t * r / 100) for _, t, r in rows), ZERO)
        charged = (cgst or ZERO) + (sgst or ZERO) + (igst or ZERO)
        tol = Decimal("1.00") * max(1, len(rows))
        problems = []
        if abs(expected - charged) > tol:
            problems.append(f"tax charged {inr(charged)} vs {inr(expected)} recomputed from rates")
        if has_cs and cgst is not None and sgst is not None and abs(cgst - sgst) > tol:
            problems.append(f"CGST {inr(cgst)} ≠ SGST {inr(sgst)}")
        checks.append(mk(policy, "GST_AMOUNTS", "FAIL" if problems else "PASS",
                         ("GST does not reconcile: " + "; ".join(problems)) if problems else
                         f"GST of {inr(charged)} matches the rates applied to the taxable value.",
                         expected=str(expected), actual=str(charged)))

    # --- header total ------------------------------------------------------------------------
    if inv.total is None:
        checks.append(mk(policy, "TOTAL_MISMATCH", "SKIP", "No total on the document (flagged as a missing critical field)."))
    else:
        subtotal = inv.subtotal if inv.subtotal is not None else sum((t for _, t, _ in rows if t is not None), ZERO)
        computed = subtotal + (cgst or ZERO) + (sgst or ZERO) + (igst or ZERO) + (inv.round_off or ZERO)
        diff = inv.total - computed
        if abs(diff) > policy.header_total_tolerance_abs:
            checks.append(mk(policy, "TOTAL_MISMATCH", "FAIL",
                             f"Printed total {inr(inv.total)} ≠ taxable value + tax + round-off = {inr(computed)} "
                             f"(difference {inr(diff)}).", expected=str(computed), actual=str(inv.total), variance=str(diff)))
        else:
            checks.append(mk(policy, "TOTAL_MISMATCH", "PASS", f"Total {inr(inv.total)} reconciles."))

    # --- duplicates --------------------------------------------------------------------------
    if vendor is None:
        checks.append(mk(policy, "DUPLICATE_INVOICE_NUMBER", "SKIP", "Vendor unknown; duplicate check deferred to review."))
    else:
        norm = normalize_invoice_number(inv.invoice_number)
        priors = [p for p in repo.prior_invoices_for_vendor(vendor.id, invoice_id) if p.status not in EXCLUDED_DUP_STATUSES]
        same_no = [p for p in priors if norm and p.invoice_number_norm == norm]
        if same_no:
            p = same_no[0]
            checks.append(mk(policy, "DUPLICATE_INVOICE_NUMBER", "FAIL",
                             f"Duplicate of {p.internal_ref}: same vendor and invoice number "
                             f"('{inv.invoice_number}' ≈ '{p.invoice_number}', both normalise to {norm}); "
                             f"the original is {p.status.replace('_', ' ').lower()}.",
                             expected="unique invoice number", actual=inv.invoice_number,
                             evidence={"original_invoice_id": p.invoice_id, "original_ref": p.internal_ref,
                                       "original_status": p.status, "normalised": norm}))
        else:
            checks.append(mk(policy, "DUPLICATE_INVOICE_NUMBER", "PASS", f"No earlier invoice {inv.invoice_number} from this vendor."))
            amount = inv.total if inv.total is not None else inv.subtotal
            suspects = []
            if amount is not None and inv.invoice_date is not None:
                for p in priors:
                    if p.total is None or p.invoice_date is None:
                        continue
                    close_amount = abs(p.total - amount) <= abs(amount) * policy.duplicate.amount_match_pct / 100
                    close_date = abs((p.invoice_date - inv.invoice_date).days) <= policy.duplicate.fuzzy_window_days
                    if close_amount and close_date:
                        suspects.append(p)
            if suspects:
                p = suspects[0]
                checks.append(mk(policy, "DUPLICATE_SUSPECTED", "FAIL",
                                 f"Possible duplicate of {p.internal_ref} ({p.invoice_number}, {p.invoice_date:%d-%b-%Y}, "
                                 f"{inr(p.total)}): same vendor, amount within {policy.duplicate.amount_match_pct}% and "
                                 f"dates {abs((p.invoice_date - inv.invoice_date).days)} day(s) apart.",
                                 evidence={"original_invoice_id": p.invoice_id, "original_ref": p.internal_ref}))

    issues = [c for c in checks if c.is_issue and c.severity != "info"]
    return stage("tax_duplicates", "Tax, arithmetic & duplicates", checks,
                 "Tax, totals and duplicate checks passed." if not issues else f"{len(issues)} issue(s) found.")
