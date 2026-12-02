"""Unit tests for individual rules, boundaries and policy configurability."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from paycare.domain.canonical import CanonicalInvoice
from paycare.policy import DEFAULT_POLICY, Policy
from paycare.rules.engine import evaluate, uniform_verification
from paycare.rules.lines import price_allowance
from paycare.rules.repository import InMemoryRepository
from paycare.rules.scenario_runner import load_truth

TODAY = date(2026, 12, 1)


def truth(inv_id: str) -> CanonicalInvoice:
    return load_truth(inv_id)[0]


def run(inv: CanonicalInvoice, policy: Policy = DEFAULT_POLICY, repo=None, level="TEXT_LAYER_MATCH", verification=None):
    repo = repo or InMemoryRepository.from_seed()
    return evaluate(inv, verification if verification is not None else uniform_verification(inv, level),
                    repo, policy, invoice_id=999, today=TODAY)


def with_line(inv: CanonicalInvoice, idx: int, **changes) -> CanonicalInvoice:
    lines = list(inv.lines)
    lines[idx] = lines[idx].model_copy(update=changes)
    return inv.model_copy(update={"lines": lines})


def check(result, code):
    return [c for c in result.checks if c.code == code]


# --- evidence (correction 2: consistency is not proof) ---------------------------------
def test_unverified_scan_field_requires_review_even_when_arithmetic_reconciles():
    inv = truth("X10")  # clean scan, fully consistent
    v = uniform_verification(inv, "CROSS_CHECKED")
    v["total"] = "VISION_ONLY"
    r = run(inv, verification=v)
    assert r.decision.outcome == "REVIEW_REQUIRED"
    assert any(c.is_issue and c.field_path == "total" for c in check(r, "CRITICAL_FIELD_UNVERIFIED"))
    consistent = check(r, "INTERNALLY_CONSISTENT")[0]
    assert consistent.status == "PASS" and "does not prove" in consistent.message


@pytest.mark.parametrize("level,outcome", [
    ("CROSS_CHECKED", "APPROVED_FOR_AUTHORISATION"), ("HUMAN_CONFIRMED", "APPROVED_FOR_AUTHORISATION"),
    ("TEXT_LAYER_MATCH", "APPROVED_FOR_AUTHORISATION"), ("VISION_ONLY", "REVIEW_REQUIRED"),
    ("CONFLICT", "REVIEW_REQUIRED"), ("PAGE_ONLY", "REVIEW_REQUIRED"),
])
def test_verification_levels(level, outcome):
    assert run(truth("X10"), level=level).decision.outcome == outcome


def test_missing_invoice_number_is_flagged_never_guessed():
    r = run(truth("H1").model_copy(update={"invoice_number": None}))
    assert r.decision.outcome == "REVIEW_REQUIRED"
    assert any(c.field_path == "invoice_number" for c in check(r, "CRITICAL_FIELD_MISSING") if c.is_issue)


# --- price tolerance boundaries -------------------------------------------------------
def test_price_allowance_is_the_stricter_of_pct_and_abs():
    assert price_allowance(DEFAULT_POLICY, Decimal("12000")) == Decimal("120")  # 1% < 500
    assert price_allowance(DEFAULT_POLICY, Decimal("72000")) == Decimal("500")  # 1% = 720 capped at 500
    no_abs = DEFAULT_POLICY.model_copy(update={"price_tolerance": DEFAULT_POLICY.price_tolerance.model_copy(update={"abs": None})})
    assert price_allowance(no_abs, Decimal("72000")) == Decimal("720")


def _h1_priced(laptop_price: str) -> CanonicalInvoice:
    """H1 with the laptop price changed and amounts recomputed consistently (intra-state 18%)."""
    inv = truth("H1")
    price = Decimal(laptop_price)
    taxable = price * 10
    half = (taxable * Decimal("0.09")).quantize(Decimal("0.01"))
    inv = with_line(inv, 0, unit_price=price, taxable_value=taxable, cgst_amount=half, sgst_amount=half,
                    line_total=taxable + 2 * half)
    sub = taxable + inv.lines[1].taxable_value
    cg = half + inv.lines[1].cgst_amount
    total = sub + 2 * cg
    return inv.model_copy(update={"subtotal": sub, "cgst_total": cg, "sgst_total": cg, "tax_total": 2 * cg,
                                  "round_off": Decimal("0.00"), "total": total})


@pytest.mark.parametrize("price,code,outcome", [
    ("50500", "PRICE_WITHIN_TOLERANCE", "APPROVED_FOR_AUTHORISATION"),  # exactly at allowance (500)
    ("50501", "PRICE_OVER_TOLERANCE", "REVIEW_REQUIRED"),
    ("48000", "PRICE_WITHIN_TOLERANCE", "APPROVED_FOR_AUTHORISATION"),  # below PO price: note only
])
def test_price_tolerance_boundary(price, code, outcome):
    r = run(_h1_priced(price))
    assert any(c.is_issue for c in check(r, code)) and r.decision.outcome == outcome


# --- quantities -------------------------------------------------------------------------
def test_two_way_services_cannot_exceed_ordered_quantity():
    inv = truth("X4")  # 8 licences ordered
    inv = with_line(inv, 0, qty=Decimal(9), taxable_value=Decimal(9) * inv.lines[0].unit_price)
    r = run(inv.model_copy(update={"subtotal": None, "total": None, "cgst_total": None, "sgst_total": None}))
    assert any(c.is_issue for c in check(r, "QTY_EXCEEDS_ORDERED"))


def test_qty_allowance_is_the_stricter_of_pct_and_abs():
    from paycare.rules.lines import qty_allowance
    assert qty_allowance(Policy(qty_tolerance={"pct": "10"}), Decimal("20")) == Decimal("2")
    assert qty_allowance(Policy(qty_tolerance={"pct": "10", "abs": "1"}), Decimal("20")) == Decimal("1")
    assert qty_allowance(DEFAULT_POLICY, Decimal("20")) == Decimal("0")


def test_qty_tolerance_cap_changes_the_outcome():
    """E1b bills 5 when 4 received units remain. 25% of 10 received tolerates it; a cap of 0 does not."""
    from paycare.rules.simulator import Simulator

    def run_e1b(policy):
        sim = Simulator(policy)
        a_inv, _, _ = load_truth("E1a")
        a = sim.submit(a_inv, uniform_verification(a_inv, "TEXT_LAYER_MATCH"))
        sim.approve(a.invoice_id)
        b_inv, _, _ = load_truth("E1b")
        return sim.submit(b_inv, uniform_verification(b_inv, "TEXT_LAYER_MATCH")).runs[-1]

    assert "QTY_EXCEEDS_AVAILABLE" not in run_e1b(Policy(qty_tolerance={"pct": "25"})).flagged_codes()
    assert "QTY_EXCEEDS_AVAILABLE" in run_e1b(Policy(qty_tolerance={"pct": "25", "abs": "0"})).flagged_codes()


def test_line_match_records_quantity_available():
    r = run(truth("E1b"))  # nothing invoiced yet in a fresh repository: 10 received
    assert r.line_matches[0].qty_available == Decimal("10")


def test_grn_policy_never_turns_three_way_into_two_way():
    r = run(truth("X7"), policy=Policy(grn_required="never"))
    assert "GRN_MISSING" not in r.flagged_codes() and r.decision.outcome == "APPROVED_FOR_AUTHORISATION"


# --- GST ----------------------------------------------------------------------------------
def test_inter_state_vendor_charging_cgst_sgst_is_flagged():
    inv = truth("E1a")  # Delhi vendor -> IGST expected
    igst = inv.igst_total
    inv = inv.model_copy(update={"igst_total": None, "cgst_total": igst / 2, "sgst_total": igst / 2})
    assert any(c.is_issue for c in check(run(inv), "GST_TYPE_BY_STATE"))


def test_wrong_gst_amount_is_flagged():
    inv = truth("E1a").model_copy(update={"igst_total": Decimal("60000.00"), "total": Decimal("432000.00")})
    r = run(inv)
    assert any(c.is_issue for c in check(r, "GST_AMOUNTS"))


def test_total_within_round_off_tolerance_passes_and_beyond_fails():
    inv = truth("H1")
    assert check(run(inv.model_copy(update={"total": inv.total + Decimal("0.60")})), "TOTAL_MISMATCH")[0].status == "PASS"
    assert check(run(inv.model_copy(update={"total": inv.total + Decimal("5")})), "TOTAL_MISMATCH")[0].status == "FAIL"


# --- vendor identification ----------------------------------------------------------------
def test_vendor_by_alias_without_gstin():
    inv = truth("E4b").model_copy(update={"vendor_gstin": None, "vendor_name": "BDS"})
    r = run(inv)
    assert r.vendor and r.vendor.code == "V006"


def test_vendor_fuzzy_match_is_informational():
    inv = truth("H1").model_copy(update={"vendor_gstin": None, "vendor_name": "Techworld Pvt Limted"})
    r = run(inv)
    assert r.vendor and r.vendor.code == "V001"
    assert any(c.is_issue and c.severity == "info" for c in check(r, "VENDOR_FUZZY_MATCH"))


def test_po_of_another_vendor_blocks():
    inv = truth("H1").model_copy(update={"po_reference": "PO-2026-0102"})
    r = run(inv)
    assert r.decision.outcome == "BLOCKED" and "PO_VENDOR_MISMATCH" in r.flagged_codes()


def test_ambiguous_po_inference():
    repo = InMemoryRepository.from_seed()
    original = repo.po_by_number("PO-2026-0103")
    twin = replace(original, id=9999, po_number="PO-2026-0199",
                   lines=tuple(replace(ln, id=ln.id + 100000) for ln in original.lines))
    repo._pos[twin.po_number] = twin
    r = run(truth("E2a"), repo=repo, level="CROSS_CHECKED")
    assert "PO_AMBIGUOUS" in r.flagged_codes() and r.po is None


# --- configurability & decision -------------------------------------------------------------
def test_severity_override_changes_outcome():
    strict = Policy(severity_overrides={"DUPLICATE_SUSPECTED": "block"})
    from paycare.rules.simulator import Simulator
    sim = Simulator(strict)
    a_inv, _, _ = load_truth("E3a")
    a = sim.submit(a_inv, uniform_verification(a_inv, "TEXT_LAYER_MATCH"))
    sim.approve(a.invoice_id)
    c_inv, _, _ = load_truth("E3c")
    c = sim.submit(c_inv, uniform_verification(c_inv, "TEXT_LAYER_MATCH"))
    assert c.status == "BLOCKED"


def test_routing_by_amount():
    assert run(truth("X4")).decision.routed_to_role == "ap_executive"        # INR 88,736
    assert run(truth("H1")).decision.routed_to_role == "finance_manager"     # INR 6,90,300
    low = Policy(approval_limits={"ap_executive": "1000", "finance_manager": "5000"})
    d = run(truth("H1"), policy=low).decision
    assert d.routed_to_role == "finance_manager" and "escalate" in d.reasons[0]


def test_engine_is_deterministic_and_does_not_mutate_repository():
    repo = InMemoryRepository.from_seed()
    a = run(truth("E1b"), repo=repo)
    b = run(truth("E1b"), repo=repo)
    assert [(c.code, c.status, c.message) for c in a.checks] == [(c.code, c.status, c.message) for c in b.checks]
    assert repo.reservations == [] and repo.invoices == {}


def test_every_emitted_check_code_is_registered():
    from paycare.policy import CHECK_CATALOG
    for inv_id in ["H1", "E1a", "E2a", "E2b", "E3a", "E4a", "E4b", "X1", "X2", "X3", "X5", "X6", "X7", "X8", "X9"]:
        for c in run(truth(inv_id), level="CROSS_CHECKED").checks:
            assert c.code in CHECK_CATALOG


# --- unit-of-measure conversion (master data only, never guessed) -------------------------------
def test_billed_in_boxes_is_converted_to_reams_with_master_data():
    # X5 bills 100 REAM at 306.80 incl. tax; the same goods billed as 20 BOX at 1534.00 (1 BOX = 5 REAM)
    inv = with_line(truth("X5"), 0, qty=Decimal("20"), uom="BOX", unit_price=Decimal("1534.00"))
    r = run(inv)
    assert r.decision.outcome == run(truth("X5")).decision.outcome == "APPROVED_FOR_AUTHORISATION"
    conv = check(r, "UOM_CONVERTED")
    assert conv and conv[0].status == "WARN" and conv[0].severity == "info"
    assert "20 BOX" in conv[0].message and "100 REAM" in conv[0].message and "1 BOX = 5 REAM" in conv[0].message
    assert not [c for c in check(r, "UOM_MISMATCH") if c.is_issue]
    lm = r.line_matches[0]
    assert lm.qty == Decimal("100") and lm.effective_unit_price == Decimal("260.00")


def test_over_billing_is_still_caught_after_conversion():
    inv = with_line(truth("X5"), 0, qty=Decimal("21"), uom="BOX", unit_price=Decimal("1534.00"))
    r = run(inv)  # 21 BOX = 105 REAM but only 100 received
    assert "QTY_EXCEEDS_AVAILABLE" in r.flagged_codes() and r.decision.outcome == "REVIEW_REQUIRED"


def test_unit_without_a_recorded_conversion_needs_review():
    r = run(with_line(truth("X5"), 1, uom="BOX"))  # toner billed per BOX: no conversion recorded
    mism = [c for c in check(r, "UOM_MISMATCH") if c.is_issue]
    assert mism and "No unit conversion is recorded" in mism[0].message and r.decision.outcome == "REVIEW_REQUIRED"


def test_conversion_giving_a_fractional_quantity_is_not_applied():
    from paycare.rules.types import UomConversionRecord
    repo = InMemoryRepository.from_seed()
    repo.conversions.append(UomConversionRecord("TNR-26A", "EA", "BOX", Decimal("3")))
    r = run(with_line(truth("X5"), 1, qty=Decimal("5"), uom="BOX"), repo=repo)  # 5 BOX = 5/3 EA
    mism = [c for c in check(r, "UOM_MISMATCH") if c.is_issue]
    assert mism and "fractional" in mism[0].message


def test_find_conversion_prefers_item_rule_and_works_in_reverse():
    from paycare.rules.matching import find_conversion
    from paycare.rules.types import UomConversionRecord
    rules = [UomConversionRecord(None, "BOX", "EA", Decimal("10")), UomConversionRecord("PEN-BLU", "EA", "BOX", Decimal("0.02"))]
    c = find_conversion(rules, "PEN-BLU", "BOX", "EA")  # item rule stated EA->BOX, used in reverse
    assert c.rule.item_code == "PEN-BLU" and c.reverse and c.qty(Decimal("2")) == Decimal("100")
    assert c.unit_price(Decimal("250")) == Decimal("5.00")
    g = find_conversion(rules, "OTHER", "BOX", "EA")
    assert g.rule.item_code is None and g.qty(Decimal("2")) == Decimal("20")
    assert find_conversion(rules, "OTHER", "REAM", "EA") is None
