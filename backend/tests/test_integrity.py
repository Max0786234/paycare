"""Database-enforced integrity: immutable history, reservation lifecycle, single active policy,
one active job per invoice, and the PO line position view (docs §3, §5, §7)."""

from decimal import Decimal

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from paycare.db import models as m


def expect_db_error(db, fn, match: str | None = None):
    """Run fn inside a savepoint and assert the database rejects it."""
    with pytest.raises(DBAPIError) as exc:
        with db.begin_nested():
            fn()
            db.flush()
    if match:
        assert match in str(exc.value)
    db.expire_all()


# --- runs ---------------------------------------------------------------------------
def test_running_run_can_be_finalised_but_then_is_immutable(db, graph):
    inv = graph.invoice()
    run = graph.run(inv)
    run.status, run.outcome = "completed", "REVIEW_REQUIRED"
    db.flush()

    def mutate():
        db.execute(update(m.ProcessingRun).where(m.ProcessingRun.id == run.id).values(outcome="BLOCKED"))

    expect_db_error(db, mutate, "immutable")


def test_runs_cannot_be_deleted(db, graph):
    run = graph.run(graph.invoice())
    expect_db_error(db, lambda: db.execute(delete(m.ProcessingRun).where(m.ProcessingRun.id == run.id)),
                    "cannot be deleted")


def test_completed_run_requires_outcome(db, graph):
    inv = graph.invoice()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            graph.run(inv, status="completed")


def test_interrupted_run_is_immutable(db, graph):
    run = graph.run(graph.invoice())
    run.status, run.error = "interrupted", "worker lost before completion"
    db.flush()
    expect_db_error(
        db,
        lambda: db.execute(update(m.ProcessingRun).where(m.ProcessingRun.id == run.id).values(status="running")),
        "immutable",
    )


def test_reprocessing_adds_a_run_and_never_reuses_run_no(db, graph):
    inv = graph.invoice()
    r1 = graph.run(inv, run_no=1)
    r1.status, r1.outcome, r1.reasons = "completed", "REVIEW_REQUIRED", ["price over tolerance"]
    db.flush()
    r2 = graph.run(inv, run_no=2)
    r2.status, r2.outcome = "completed", "APPROVED_FOR_AUTHORISATION"
    db.flush()

    runs = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == inv.id)
                      .order_by(m.ProcessingRun.run_no)).all()
    assert [(r.run_no, r.outcome) for r in runs] == [
        (1, "REVIEW_REQUIRED"), (2, "APPROVED_FOR_AUTHORISATION")]
    assert runs[0].reasons == ["price over tolerance"]

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            graph.run(inv, run_no=2)


# --- steps --------------------------------------------------------------------------
def test_step_transitions_once_from_running(db, graph):
    run = graph.run(graph.invoice())
    step = m.ProcessingStep(run_id=run.id, seq=1, stage_key="intake", status="running")
    db.add(step)
    db.flush()
    step.status = "ok"
    db.flush()

    expect_db_error(
        db,
        lambda: db.execute(update(m.ProcessingStep).where(m.ProcessingStep.id == step.id).values(status="fail")),
        "immutable",
    )


# --- append-only tables -------------------------------------------------------------
def test_check_results_are_append_only(db, graph):
    run = graph.run(graph.invoice())
    cr = m.CheckResult(run_id=run.id, check_code="PRICE_OVER_TOLERANCE", status="FAIL",
                       severity="review", message="3.0% over PO price")
    db.add(cr)
    db.flush()
    expect_db_error(db, lambda: db.execute(update(m.CheckResult).where(m.CheckResult.id == cr.id)
                                           .values(status="PASS")), "append-only")
    expect_db_error(db, lambda: db.execute(delete(m.CheckResult).where(m.CheckResult.id == cr.id)),
                    "append-only")


def test_invoice_lines_and_audit_log_are_append_only(db, graph):
    inv = graph.invoice()
    line = graph.invoice_line(inv, graph.run(inv))
    expect_db_error(db, lambda: db.execute(update(m.InvoiceLine).where(m.InvoiceLine.id == line.id)
                                           .values(qty=Decimal("1"))), "append-only")
    entry = m.AuditLog(actor_label="system:test", entity_type="invoice", entity_id=inv.id, action="created")
    db.add(entry)
    db.flush()
    expect_db_error(db, lambda: db.execute(delete(m.AuditLog).where(m.AuditLog.id == entry.id)), "append-only")


# --- reservations -------------------------------------------------------------------
def test_reservation_reserved_to_consumed_then_frozen(db, graph):
    inv = graph.invoice()
    run = graph.run(inv)
    res = graph.reserve(inv, run, graph.invoice_line(inv, run), "6")
    res.state = "CONSUMED"
    db.flush()
    db.refresh(res)
    assert res.closed_at is not None  # stamped by trigger

    expect_db_error(
        db,
        lambda: db.execute(update(m.POLineReservation).where(m.POLineReservation.id == res.id)
                           .values(state="RELEASED", release_reason="rejected")),
        "illegal reservation transition",
    )


def test_reservation_release_requires_reason(db, graph):
    inv = graph.invoice()
    run = graph.run(inv)
    res = graph.reserve(inv, run, graph.invoice_line(inv, run), "6")

    def release_without_reason():
        db.execute(update(m.POLineReservation).where(m.POLineReservation.id == res.id).values(state="RELEASED"))

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            release_without_reason()
    db.expire_all()
    db.execute(update(m.POLineReservation).where(m.POLineReservation.id == res.id)
               .values(state="RELEASED", release_reason="rejected"))
    db.flush()


def test_reservation_qty_immutable_and_undeletable(db, graph):
    inv = graph.invoice()
    run = graph.run(inv)
    res = graph.reserve(inv, run, graph.invoice_line(inv, run), "6")
    expect_db_error(db, lambda: db.execute(update(m.POLineReservation).where(m.POLineReservation.id == res.id)
                                           .values(state="CONSUMED", qty=Decimal("4"))), "immutable")
    expect_db_error(db, lambda: db.execute(delete(m.POLineReservation).where(m.POLineReservation.id == res.id)),
                    "cannot be deleted")


# --- PO line position (worked example from docs §5.5) ------------------------------
def position(db, po_line_id):
    return db.execute(text("SELECT * FROM po_line_position WHERE po_line_id = :id"),
                      {"id": po_line_id}).mappings().one()


def test_po_line_position_follows_edge_case_1(db, graph):
    graph.grn("GRN-A", "6")
    graph.grn("GRN-B", "4")
    p = position(db, graph.po_line.id)
    assert (p["qty_ordered"], p["qty_received"], p["qty_available"]) == (Decimal("10"), Decimal("10"), Decimal("10"))

    # Invoice A bills 6 and is approved -> consumed
    inv_a = graph.invoice()
    run_a = graph.run(inv_a)
    res_a = graph.reserve(inv_a, run_a, graph.invoice_line(inv_a, run_a, "6"), "6")
    res_a.state = "CONSUMED"
    db.flush()
    assert position(db, graph.po_line.id)["qty_available"] == Decimal("4")

    # Invoice B bills 5 -> full claim reserved, availability goes negative (over-commitment visible)
    inv_b = graph.invoice()
    run_b = graph.run(inv_b)
    res_b = graph.reserve(inv_b, run_b, graph.invoice_line(inv_b, run_b, "5"), "5")
    p = position(db, graph.po_line.id)
    assert (p["qty_consumed"], p["qty_reserved"], p["qty_available"]) == (Decimal("6"), Decimal("5"), Decimal("-1"))

    # Reviewer rejects B -> released, availability restored
    res_b.state, res_b.release_reason = "RELEASED", "rejected"
    db.flush()
    assert position(db, graph.po_line.id)["qty_available"] == Decimal("4")


def test_po_line_position_two_way_uses_ordered_qty(db, graph):
    graph.po.requires_grn = False
    db.flush()
    p = position(db, graph.po_line.id)
    assert p["requires_grn"] is False
    assert p["qty_available"] == Decimal("10")  # no GRN needed: ordered quantity is the ceiling


# --- policy versions & jobs ---------------------------------------------------------
def test_policy_config_immutable_but_activation_can_flip(db, graph):
    graph.policy.is_active = False
    db.flush()
    expect_db_error(
        db,
        lambda: db.execute(update(m.PolicyVersion).where(m.PolicyVersion.id == graph.policy.id)
                           .values(config={"tampered": True})),
        "immutable",
    )


def test_only_one_active_policy(db, graph):
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(m.PolicyVersion(version=2, config={}, is_active=True))
            db.flush()


def test_one_active_job_per_invoice(db, graph):
    inv = graph.invoice()
    db.add(m.Job(invoice_id=inv.id, status="running"))
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(m.Job(invoice_id=inv.id, status="queued"))
            db.flush()
    # a finished job does not block a new one (e.g. reprocess)
    db.add(m.Job(invoice_id=inv.id, status="dead"))
    db.flush()


def test_gst_registration_status_cannot_claim_verification(db, graph):
    inv = graph.invoice()
    assert inv.gst_registration_status == "NOT_VERIFIED"

    def claim_verified():
        db.execute(update(m.Invoice).where(m.Invoice.id == inv.id).values(gst_registration_status="VERIFIED"))

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            claim_verified()
