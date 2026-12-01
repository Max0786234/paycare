"""Stage 6 — PO discovery: normalised explicit reference, otherwise inference from the vendor's
open POs (always flagged for human confirmation; never silently assumed)."""

from __future__ import annotations

from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.normalize import normalize_po_reference
from paycare.policy import Policy
from paycare.rules.common import mk, stage
from paycare.rules.matching import assign
from paycare.rules.repository import Repository
from paycare.rules.types import Check, PORecord, StageResult, VendorRecord


def _infer(inv: CanonicalInvoice, repo: Repository, vendor: VendorRecord) -> tuple[list[PORecord], list[dict]]:
    ranked = []
    for po in repo.open_pos_for_vendor(vendor.id):
        plan = assign(inv, po.lines)
        matched = sum(1 for a in plan if a.po_line is not None)
        qty_ok = all(a.po_line is None or ln.qty is None or ln.qty <= a.po_line.qty_ordered
                     for a, ln in zip(plan, inv.lines))
        ranked.append({"po_number": po.po_number, "matched_lines": matched, "invoice_lines": len(inv.lines),
                       "qty_within_order": qty_ok, "score": round(sum(a.score for a in plan if a.po_line), 1), "_po": po})
    ranked.sort(key=lambda r: (r["matched_lines"], r["score"]), reverse=True)
    qualifying = [r["_po"] for r in ranked if r["matched_lines"] == len(inv.lines) and inv.lines and r["qty_within_order"]]
    public = [{k: v for k, v in r.items() if k != "_po"} for r in ranked]
    return qualifying, public


def run(inv: CanonicalInvoice, repo: Repository, policy: Policy, vendor: VendorRecord | None
        ) -> tuple[StageResult, PORecord | None, str | None]:
    checks: list[Check] = []
    ref_raw = inv.po_reference or inv.reference_notes
    ref = normalize_po_reference(inv.po_reference) or normalize_po_reference(inv.reference_notes)
    po: PORecord | None = None
    how: str | None = None
    explicit_missing = None

    if ref:
        po = repo.po_by_number(ref)
        if po is not None:
            how = "explicit"
            checks.append(mk(policy, "PO_NOT_FOUND", "PASS", f"Invoice references {po.po_number} (printed as '{ref_raw}').",
                             evidence={"printed": ref_raw, "normalised": ref}))
        else:
            explicit_missing = ref

    if po is None and vendor is not None:
        qualifying, ranked = _infer(inv, repo, vendor)
        prefix = (f"Referenced PO {explicit_missing} does not exist. " if explicit_missing else
                  f"No PO number on the invoice{f' (only: “{inv.reference_notes}”)' if inv.reference_notes else ''}. ")
        if len(qualifying) == 1:
            po, how = qualifying[0], "inferred"
            checks.append(mk(policy, "PO_INFERRED", "FAIL",
                             prefix + f"Inferred {po.po_number}: it is the only open PO for {vendor.legal_name} whose lines "
                             "cover every invoice line. A reviewer must confirm before authorisation.",
                             actual=po.po_number, evidence={"candidates": ranked}))
        elif len(qualifying) > 1:
            checks.append(mk(policy, "PO_AMBIGUOUS", "FAIL",
                             prefix + f"{len(qualifying)} open POs fit equally: "
                             + ", ".join(p.po_number for p in qualifying) + ". A reviewer must choose.",
                             evidence={"candidates": ranked}))
        else:
            checks.append(mk(policy, "PO_NOT_FOUND", "FAIL",
                             prefix + f"None of {vendor.legal_name}'s {len(ranked)} open PO(s) covers the invoice lines.",
                             evidence={"candidates": ranked}))
    elif po is None:
        checks.append(mk(policy, "PO_NOT_FOUND", "FAIL",
                         (f"Referenced PO {explicit_missing} does not exist" if explicit_missing else "No PO reference found")
                         + " and the vendor is unknown, so no PO can be inferred."))

    if po is not None:
        if vendor is not None and po.vendor_id != vendor.id:
            checks.append(mk(policy, "PO_VENDOR_MISMATCH", "FAIL",
                             f"{po.po_number} belongs to a different vendor than {vendor.legal_name}."))
        if po.status in ("closed", "cancelled"):
            checks.append(mk(policy, "PO_CLOSED", "FAIL",
                             f"{po.po_number} is {po.status}; no further invoices can be accepted against it."))
        if inv.currency is None:
            checks.append(mk(policy, "CURRENCY_MISMATCH", "SKIP", "Invoice currency not printed; PO currency assumed only for display."))
        elif inv.currency.upper() != po.currency:
            checks.append(mk(policy, "CURRENCY_MISMATCH", "FAIL",
                             f"Invoice is in {inv.currency}, {po.po_number} is in {po.currency}.",
                             expected=po.currency, actual=inv.currency))
        else:
            checks.append(mk(policy, "CURRENCY_MISMATCH", "PASS", f"Currency {po.currency} matches the PO."))
        if inv.invoice_date is not None and inv.invoice_date < po.po_date:
            checks.append(mk(policy, "INVOICE_DATE_SUSPICIOUS", "WARN",
                             f"Invoice date {inv.invoice_date:%d-%b-%Y} is before the PO date {po.po_date:%d-%b-%Y}."))

    summary = (f"{po.po_number} ({how})." if po else "No purchase order matched.")
    return stage("po", "PO discovery", checks, summary,
                 output={"po_number": po.po_number if po else None, "match": how}), po, how
