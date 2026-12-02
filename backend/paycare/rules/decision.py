"""Stage 10 — decision. Deterministic: policy severities over check results. Explanations are
templated from the check results (no AI)."""

from __future__ import annotations

from decimal import Decimal

from paycare.domain.canonical import CanonicalInvoice
from paycare.policy import CHECK_CATALOG, Policy
from paycare.rules.common import inr, stage
from paycare.rules.types import Check, Decision, LineMatchResult, ReservationRequest, StageResult

ROUTING_ORDER = ("ap_executive", "finance_manager")
PROCUREMENT_STAGES = {"vendor", "po", "lines", "receipt"}

ACTIONS = {
    "DUPLICATE_EXACT_FILE": "Do not process. This exact file was already submitted.",
    "DUPLICATE_INVOICE_NUMBER": "Do not pay. Confirm with the vendor that this is a re-sent copy and close it.",
    "VENDOR_BLOCKED": "Do not pay. Refer to procurement/compliance; the vendor is blocked.",
    "PO_CLOSED": "Do not pay against a closed PO. Ask procurement whether a new PO is required.",
    "PO_VENDOR_MISMATCH": "Check the PO reference with the vendor; the PO belongs to another supplier.",
    "CURRENCY_MISMATCH": "Return to vendor: invoice currency must match the PO.",
    "CRITICAL_FIELD_MISSING": "Obtain the missing information from the vendor (or a legible copy) before processing.",
    "CRITICAL_FIELD_UNVERIFIED": "Compare the highlighted scan regions with the extracted values and confirm or correct them.",
    "PO_INFERRED": "Confirm the inferred PO with procurement, then reprocess.",
    "PO_AMBIGUOUS": "Select the correct PO from the candidates, then reprocess.",
    "PO_NOT_FOUND": "Ask the vendor for the PO number or ask procurement to raise/identify the PO.",
    "VENDOR_UNKNOWN": "Ask procurement to identify or onboard the vendor before processing.",
    "VENDOR_INACTIVE": "Ask procurement whether the vendor should be reactivated.",
    "QTY_EXCEEDS_AVAILABLE": "Approve only the received, un-invoiced quantity or reject and request a revised invoice / credit note.",
    "QTY_EXCEEDS_ORDERED": "Request a credit note for the quantity above the PO, or ask procurement to amend the PO.",
    "GRN_MISSING": "Hold until the warehouse records the goods receipt, then reprocess.",
    "PRICE_OVER_TOLERANCE": "Confirm the price with procurement; if not agreed, request a credit note for the difference.",
    "LINE_UNMATCHED": "Confirm the extra charge with procurement; reject the line or amend the PO.",
    "LINE_MATCH_AMBIGUOUS": "Confirm which PO line each invoice line belongs to.",
    "UOM_MISMATCH": "Confirm the unit of measure conversion with the vendor.",
    "GST_TYPE_BY_STATE": "Return to vendor for a corrected tax invoice with the right GST type.",
    "GST_AMOUNTS": "Return to vendor: the GST amounts are calculated incorrectly.",
    "TOTAL_MISMATCH": "Return to vendor: the invoice total does not add up.",
    "INTERNALLY_CONSISTENT": "Return to vendor: the line arithmetic on the invoice is wrong.",
    "GSTIN_FORMAT": "Verify the vendor's GSTIN with the vendor; the printed number is malformed.",
    "GSTIN_CHECKSUM": "Verify the vendor's GSTIN with the vendor; the printed number fails the checksum.",
    "GSTIN_MATCHES_VENDOR_MASTER": "Confirm the GSTIN with the vendor and the vendor master.",
    "GST_REGISTRATION": "Ask Procurement to resolve the vendor's GST registration (re-check the GST portal and "
                        "contact the vendor); do not pay a cancelled, suspended or unregistered GSTIN.",
    "DUPLICATE_SUSPECTED": "Compare with the referenced invoice; reject if it is the same supply billed twice.",
    "CREDIT_NOTE": "Route to the credit-note process.",
    "FIELD_FORMAT_INVALID": "Correct the invalid fields and reprocess.",
}

_STAGE_ORDER = ["intake", "document", "evidence", "vendor", "po", "lines", "receipt", "tax_duplicates", "decision"]


def _amount(inv: CanonicalInvoice) -> Decimal | None:
    return inv.total


def route_for_amount(policy: Policy, amount: Decimal | None) -> str:
    if amount is None:
        return "finance_manager"
    for role in ROUTING_ORDER:
        limit = getattr(policy.approval_limits, role)
        if limit is not None and amount <= limit:
            return role
    return "finance_manager"


GROUPABLE = {"CRITICAL_FIELD_UNVERIFIED": "{n} critical fields could not be independently confirmed ({fields}). "
                                          "A reviewer must check them against the document before payment.",
             "CRITICAL_FIELD_MISSING": "{n} critical fields are missing from the document ({fields})."}


def _messages(cs: list[Check]) -> list[str]:
    """One line per finding, but many identical field-level findings collapse into one line."""
    from paycare.rules.evidence import label

    out, seen = [], set()
    for c in cs:
        same = [x for x in cs if x.code == c.code]
        template = GROUPABLE.get(c.code)
        if template and len(same) > 2:
            if c.code not in seen:
                seen.add(c.code)
                out.append(template.format(n=len(same), fields=", ".join(label(x.field_path) for x in same if x.field_path)))
            continue
        out.append(c.message)
    return out


def decide(inv: CanonicalInvoice, checks: list[Check], policy: Policy) -> Decision:
    issues = [c for c in checks if c.is_issue]
    blocks = [c for c in issues if c.severity == "block"]
    reviews = [c for c in issues if c.severity == "review"]
    infos = [c for c in issues if c.severity == "info"]
    amount = _amount(inv)

    def order(cs):
        return sorted(cs, key=lambda c: _STAGE_ORDER.index(CHECK_CATALOG[c.code].stage)
                      if CHECK_CATALOG[c.code].stage in _STAGE_ORDER else 99)

    if blocks:
        primary = order(blocks)[0]
        return Decision("BLOCKED", f"Blocked: {CHECK_CATALOG[primary.code].description.lower()}.",
                        _messages(order(blocks)) + _messages(order(reviews)),
                        [c.message for c in infos], ACTIONS.get(primary.code, "Review the blocking issue."),
                        "ap_executive", amount)
    if reviews:
        primary = order(reviews)[0]
        stage_of = CHECK_CATALOG[primary.code].stage
        role = "procurement" if stage_of in PROCUREMENT_STAGES else "ap_executive"
        msgs = _messages(order(reviews))
        n = len(msgs)
        return Decision("REVIEW_REQUIRED",
                        f"Review required: {n} issue{'s need' if n > 1 else ' needs'} a human decision.",
                        msgs, [c.message for c in infos],
                        ACTIONS.get(primary.code, "Review the flagged issues."), role, amount)
    role = route_for_amount(policy, amount)
    limit = getattr(policy.approval_limits, role)
    notes = [c.message for c in infos]
    return Decision(
        "APPROVED_FOR_AUTHORISATION",
        f"All mandatory checks passed. Ready for authorisation by {role.replace('_', ' ').title()}.",
        [f"Invoice total {inr(amount)} is within the {role.replace('_', ' ')} limit of {inr(limit)}."
         if limit is not None and amount is not None and amount <= limit else
         f"Invoice total {inr(amount)} exceeds all configured limits; escalate outside PayCare."],
        notes, f"Authorise payment ({role.replace('_', ' ')}).", role, amount)


def reservations_for(outcome: str, inv: CanonicalInvoice, matches: list[LineMatchResult]) -> list[ReservationRequest]:
    """docs §5.3: reserve the full billed quantity of matched lines unless the run is BLOCKED."""
    if outcome == "BLOCKED":
        return []
    out = []
    for m in matches:
        if m.po_line_id is None or m.qty is None or m.qty <= 0:
            continue
        amount = (m.effective_unit_price or Decimal("0")) * m.qty
        out.append(ReservationRequest(m.invoice_line_no, m.po_line_id, m.qty, amount.quantize(Decimal("0.01"))))
    return out


def stage_result(decision: Decision) -> StageResult:
    s = stage("decision", "Decision", [], decision.headline,
              output={"outcome": decision.outcome, "routed_to_role": decision.routed_to_role,
                      "recommended_action": decision.recommended_action})
    s.status = {"APPROVED_FOR_AUTHORISATION": "ok", "REVIEW_REQUIRED": "warn", "BLOCKED": "fail"}[decision.outcome]
    return s
