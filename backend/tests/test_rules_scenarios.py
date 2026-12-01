"""Every scenario in the manifest produces the expected outcome, flags, vendor, PO and routing
from ground-truth extractions — and the reservation ledger follows docs §5.3."""

import json
from decimal import Decimal

import pytest

from paycare.config import REPO_ROOT
from paycare.policy import DEFAULT_POLICY
from paycare.rules.engine import uniform_verification
from paycare.rules.scenario_runner import load_truth, run_scenario
from paycare.rules.simulator import Simulator

MANIFEST = json.loads((REPO_ROOT / "data" / "scenarios" / "manifest.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("scenario", MANIFEST["scenarios"], ids=[s["key"] for s in MANIFEST["scenarios"]])
def test_scenario_matches_expectations(scenario):
    outcomes = run_scenario(scenario)
    assert outcomes, "scenario produced no evaluated steps"
    failures = [(o.invoice, o.problems) for o in outcomes if not o.ok]
    assert not failures, failures


def _submit(sim, inv_id):
    inv, _, scanned = load_truth(inv_id)
    return sim.submit(inv, uniform_verification(inv, "CROSS_CHECKED" if scanned else "TEXT_LAYER_MATCH"))


def _states(sim, invoice_id):
    return sorted((r.state, r.release_reason, r.qty) for r in sim.repo.reservations if r.invoice_id == invoice_id)


def test_reservation_lifecycle_edge_case_1():
    sim = Simulator(DEFAULT_POLICY)
    a = _submit(sim, "E1a")
    assert _states(sim, a.invoice_id) == [("RESERVED", None, Decimal(6))]
    sim.approve(a.invoice_id)
    assert _states(sim, a.invoice_id) == [("CONSUMED", None, Decimal(6))]
    b = _submit(sim, "E1b")  # over-claim is reserved in full (conservative)
    assert b.status == "NEEDS_REVIEW" and _states(sim, b.invoice_id) == [("RESERVED", None, Decimal(5))]
    sim.reject(b.invoice_id)
    assert _states(sim, b.invoice_id) == [("RELEASED", "rejected", Decimal(5))]
    c = _submit(sim, "E1c")
    assert c.status == "AWAITING_AUTHORISATION"


def test_quantities_held_by_invoices_under_review_count_against_availability():
    """Invoice A is still awaiting authorisation (not approved) — its 6 units are reserved, so B
    (5 units) only sees 4 available. Without reservations both would pass."""
    sim = Simulator(DEFAULT_POLICY)
    _submit(sim, "E1a")  # reserved, not approved
    b = _submit(sim, "E1b")
    assert "QTY_EXCEEDS_AVAILABLE" in b.runs[-1].flagged_codes()
    msg = next(c.message for c in b.runs[-1].checks if c.code == "QTY_EXCEEDS_AVAILABLE" and c.is_issue)
    assert "held by other invoices under review 6" in msg


def test_blocked_runs_reserve_nothing():
    sim = Simulator(DEFAULT_POLICY)
    a = _submit(sim, "E3a")
    sim.approve(a.invoice_id)
    dup = _submit(sim, "E3b")
    assert dup.status == "BLOCKED" and _states(sim, dup.invoice_id) == []


def test_reprocess_appends_a_run_and_supersedes_reservations():
    sim = Simulator(DEFAULT_POLICY)
    inv = _submit(sim, "E4a")
    first = inv.runs[0]
    assert first.decision.outcome == "REVIEW_REQUIRED"
    relaxed = DEFAULT_POLICY.model_copy(update={"price_tolerance": DEFAULT_POLICY.price_tolerance.model_copy(
        update={"pct": Decimal("3.5"), "abs": Decimal("1000")})})
    second = sim.reprocess(inv.invoice_id, relaxed)
    assert len(inv.runs) == 2 and inv.runs[0] is first  # run 1 untouched
    assert first.decision.outcome == "REVIEW_REQUIRED" and second.decision.outcome == "APPROVED_FOR_AUTHORISATION"
    states = _states(sim, inv.invoice_id)
    assert states.count(("RELEASED", "superseded", Decimal(20))) == 1
    assert sum(1 for s in states if s[0] == "RESERVED") == 2  # one per matched line from run 2
    # reprocessing does not count the invoice's own earlier reservation against itself
    assert "QTY_EXCEEDS_AVAILABLE" not in second.flagged_codes()
