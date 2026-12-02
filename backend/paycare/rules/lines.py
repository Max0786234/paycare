"""Stage 7 — line matching (price, UOM, ordered quantity) and Stage 8 — receipt check (GRN)."""

from __future__ import annotations

from decimal import Decimal

from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.money import q2
from paycare.policy import Policy
from paycare.rules.common import inr, mk, qty, stage
from paycare.rules.matching import assign, effective_unit_price, norm_uom
from paycare.rules.repository import Repository
from paycare.rules.types import Check, LineMatchResult, PORecord, POLineRecord, StageResult

ZERO = Decimal("0")


def price_allowance(policy: Policy, po_price: Decimal) -> Decimal:
    pct_amt = po_price * policy.price_tolerance.pct / 100
    return min(pct_amt, policy.price_tolerance.abs) if policy.price_tolerance.abs is not None else pct_amt


def qty_allowance(policy: Policy, reference: Decimal) -> Decimal:
    """Extra quantity tolerated: the stricter of pct and the absolute cap (same rule as price)."""
    pct_amt = reference * policy.qty_tolerance.pct / 100
    cap = policy.qty_tolerance.abs
    return min(pct_amt, cap) if cap is not None else pct_amt


def run_lines(inv: CanonicalInvoice, po: PORecord | None, repo: Repository, policy: Policy,
              invoice_id: int | None) -> tuple[StageResult, list[LineMatchResult]]:
    if po is None:
        return stage("lines", "Line matching", [], "Skipped: no purchase order to match against.", skipped=True), []

    checks: list[Check] = []
    matches: list[LineMatchResult] = []
    plan = assign(inv, po.lines)
    for ln, a in zip(inv.lines, plan):
        pl = a.po_line
        if pl is None:
            amount = ln.taxable_value or ln.line_total
            checks.append(mk(policy, "LINE_UNMATCHED", "FAIL",
                             f"Line {ln.line_no} '{ln.description}' ({inr(amount)}) does not correspond to any line on "
                             f"{po.po_number}.", line_no=ln.line_no, evidence={"best_score": round(a.score, 1)}))
            matches.append(LineMatchResult(ln.line_no, None, None, "unmatched", Decimal(str(round(a.score, 2))),
                                           effective_unit_price(inv, ln, None), None, ln.qty, None))
            continue

        eff = effective_unit_price(inv, ln, pl.tax_rate)
        variance_pct = None
        if a.ambiguous_with is not None:
            checks.append(mk(policy, "LINE_MATCH_AMBIGUOUS", "FAIL",
                             f"Line {ln.line_no} matches PO line {pl.line_no} and PO line {a.ambiguous_with.line_no} almost "
                             "equally well; confirm the mapping.", line_no=ln.line_no))
        # price
        if eff is not None:
            diff = eff - pl.unit_price
            variance_pct = q2(diff / pl.unit_price * 100) if pl.unit_price else None
            allowed = price_allowance(policy, pl.unit_price)
            ev = {"invoice_unit_price": str(eff), "po_unit_price": str(pl.unit_price), "allowed_per_unit": str(q2(allowed)),
                  "price_basis": "converted from tax-inclusive price" if inv.prices_include_tax else "as printed"}
            if diff > allowed:
                extra = q2(diff * (ln.qty or 0))
                checks.append(mk(policy, "PRICE_OVER_TOLERANCE", "FAIL",
                                 f"Line {ln.line_no}: billed {inr(eff)} per unit vs PO price {inr(pl.unit_price)} "
                                 f"(+{variance_pct}%, {inr(q2(diff))}/unit; allowed {inr(q2(allowed))}). "
                                 f"Over-billing on this line: {inr(extra)}.",
                                 expected=str(pl.unit_price), actual=str(eff), variance=f"{variance_pct}%",
                                 line_no=ln.line_no, evidence=ev | {"excess_amount": str(extra)}))
            elif diff != 0:
                direction = "above" if diff > 0 else "below"
                checks.append(mk(policy, "PRICE_WITHIN_TOLERANCE", "WARN",
                                 f"Line {ln.line_no}: unit price {inr(eff)} is {abs(variance_pct)}% {direction} the PO price "
                                 f"{inr(pl.unit_price)} — within tolerance.",
                                 expected=str(pl.unit_price), actual=str(eff), variance=f"{variance_pct}%",
                                 line_no=ln.line_no, evidence=ev))
        # UOM
        if ln.uom and norm_uom(ln.uom) != norm_uom(pl.uom):
            checks.append(mk(policy, "UOM_MISMATCH", "FAIL",
                             f"Line {ln.line_no} is billed in '{ln.uom}' but the PO line is in '{pl.uom}'.",
                             expected=pl.uom, actual=ln.uom, line_no=ln.line_no))
        # ordered quantity (receipt-based lines are checked in stage 8)
        remaining = None
        if ln.qty is not None and not _grn_required(policy, pl):
            pos = repo.line_position(pl.id, invoice_id)
            remaining = pos.ordered - pos.consumed - pos.reserved_by_others
            if ln.qty > remaining + qty_allowance(policy, pos.ordered):
                checks.append(mk(policy, "QTY_EXCEEDS_ORDERED", "FAIL",
                                 f"Line {ln.line_no}: billed {qty(ln.qty)} but only {qty(remaining)} of {qty(pos.ordered)} "
                                 f"ordered remain un-invoiced on {po.po_number}.",
                                 expected=qty(remaining), actual=qty(ln.qty), line_no=ln.line_no,
                                 evidence={"ordered": str(pos.ordered), "consumed": str(pos.consumed),
                                           "reserved_by_other_invoices": str(pos.reserved_by_others)}))
        matches.append(LineMatchResult(ln.line_no, pl.id, pl.line_no, a.method, Decimal(str(round(a.score, 2))),
                                       eff, pl.unit_price, ln.qty, variance_pct, qty_available=remaining))

    matched = sum(1 for m in matches if m.po_line_id)
    if not any(c.is_issue for c in checks):
        checks.append(mk(policy, "LINE_UNMATCHED", "PASS",
                         f"All {matched} invoice line(s) matched to {po.po_number} at the agreed price."))
    return stage("lines", "Line matching", checks, f"{matched}/{len(inv.lines)} line(s) matched to {po.po_number}.",
                 output={"matches": [{"invoice_line": m.invoice_line_no, "po_line": m.po_line_no, "method": m.method,
                                      "score": str(m.score)} for m in matches]}), matches


def _grn_required(policy: Policy, pl: POLineRecord) -> bool:
    return {"always": True, "never": False}.get(policy.grn_required, pl.requires_grn)


def run_receipt(inv: CanonicalInvoice, po: PORecord | None, matches: list[LineMatchResult], repo: Repository,
                policy: Policy, invoice_id: int | None) -> StageResult:
    if po is None:
        return stage("receipt", "Receipt check (GRN)", [], "Skipped: no purchase order.", skipped=True)
    lines_by_id = {pl.id: pl for pl in po.lines}
    checks: list[Check] = []
    ledger = []
    for m in matches:
        if m.po_line_id is None or m.qty is None:
            continue
        pl = lines_by_id[m.po_line_id]
        if not _grn_required(policy, pl):
            continue
        pos = repo.line_position(pl.id, invoice_id)
        available = pos.received - pos.consumed - pos.reserved_by_others
        m.qty_available = available
        row = {"invoice_line": m.invoice_line_no, "po_line": pl.line_no, "description": pl.description,
               "ordered": str(pos.ordered), "received": str(pos.received), "already_invoiced": str(pos.consumed),
               "reserved_by_other_invoices": str(pos.reserved_by_others), "available": str(available),
               "billed": str(m.qty), "grns": list(pos.grns)}
        ledger.append(row)
        if pos.received == 0:
            checks.append(mk(policy, "GRN_MISSING", "FAIL",
                             f"Line {m.invoice_line_no}: no goods receipt recorded for '{pl.description}' on {po.po_number}; "
                             "goods must be received before the invoice can be paid.", line_no=m.invoice_line_no, evidence=row))
        elif m.qty > available + qty_allowance(policy, pos.received):
            excess = m.qty - available
            checks.append(mk(policy, "QTY_EXCEEDS_AVAILABLE", "FAIL",
                             f"Line {m.invoice_line_no}: billed {qty(m.qty)} but only {qty(available)} received unit(s) remain "
                             f"un-invoiced (received {qty(pos.received)} via {', '.join(pos.grns) or 'no GRN'}; "
                             f"already invoiced {qty(pos.consumed)}; held by other invoices under review "
                             f"{qty(pos.reserved_by_others)}). Excess: {qty(excess)}.",
                             expected=qty(available), actual=qty(m.qty), variance=qty(excess),
                             line_no=m.invoice_line_no, evidence=row))
    if not ledger:
        return stage("receipt", "Receipt check (GRN)",
                     [mk(policy, "GRN_MISSING", "SKIP", "Two-way match: no goods receipt is required for these lines "
                         "(services or policy).")],
                     "Two-way match (no GRN required).", output={"mode": "two_way"})
    if not any(c.is_issue for c in checks):
        checks.append(mk(policy, "QTY_EXCEEDS_AVAILABLE", "PASS",
                         "Billed quantities are covered by received, not-yet-invoiced goods."))
    return stage("receipt", "Receipt check (GRN)", checks,
                 "Three-way match passed." if not any(c.is_issue for c in checks) else "Receipt discrepancies found.",
                 output={"mode": "three_way", "ledger": ledger})
