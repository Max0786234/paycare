"""Durable workflow against Postgres: persistence of every stage, failure handling, restart-safe
jobs, reprocessing as new runs, reservations, human decisions with server-side authority."""

import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from paycare.db import models as m
from paycare.workflow import jobs, policy_service, review, worker
from paycare.workflow.orchestrator import start_run
from paycare.workflow.review import ReviewError
from tests.wf_support import drain, setup_world, submit, teardown_world


@pytest.fixture
def world(engine):
    sf, factory = setup_world(engine)
    yield sf, factory
    teardown_world(engine)


def latest_run(db, invoice_id) -> m.ProcessingRun:
    return db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == invoice_id)
                      .order_by(m.ProcessingRun.run_no.desc())).first()


def user(db, role) -> m.User:
    return review.user_for_role(db, role)


def test_happy_path_persists_every_stage(world):
    sf, _ = world
    iid = submit(sf, "H1")
    with sf() as db:
        inv = db.get(m.Invoice, iid)
        run = latest_run(db, iid)
        steps = db.scalars(select(m.ProcessingStep).where(m.ProcessingStep.run_id == run.id).order_by(m.ProcessingStep.seq)).all()
        assert inv.status == "AWAITING_AUTHORISATION" and inv.internal_ref.startswith("PC-2026-")
        assert run.status == "completed" and run.outcome == "APPROVED_FOR_AUTHORISATION" and run.routed_to_role == "finance_manager"
        assert [s.stage_key for s in steps] == ["intake", "document", "extraction", "evidence", "vendor", "po", "lines",
                                               "receipt", "tax_duplicates", "decision"]
        assert all(s.status in ("ok", "warn") and s.finished_at for s in steps)
        levels = set(db.scalars(select(m.FieldEvidence.verification_level).join(m.Extraction)
                                .where(m.Extraction.run_id == run.id)))
        assert levels <= {"TEXT_LAYER_MATCH", "NOT_FOUND"}
        res = db.scalars(select(m.POLineReservation).where(m.POLineReservation.invoice_id == iid)).all()
        assert {(r.state, r.qty) for r in res} == {("RESERVED", Decimal(10))} and len(res) == 2
        item = db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == iid)).one()
        assert item.kind == "authorisation" and item.assigned_role == "finance_manager"
        assert inv.vendor_id is not None and inv.total == Decimal("690300.00")
        assert db.scalar(select(func.count()).select_from(m.CheckResult).where(m.CheckResult.run_id == run.id)) > 10


def test_exact_duplicate_file_short_circuits(world):
    sf, factory = world
    submit(sf, "H1")
    calls = factory.calls
    dup = submit(sf, "H1")
    with sf() as db:
        run = latest_run(db, dup)
        steps = {s.stage_key: s.status for s in db.scalars(select(m.ProcessingStep).where(m.ProcessingStep.run_id == run.id))}
        assert run.outcome == "BLOCKED" and db.get(m.Invoice, dup).status == "BLOCKED"
        assert steps["intake"] == "fail" and steps["extraction"] == "skipped" and steps["decision"] == "fail"
        assert factory.calls == calls  # no model call spent on a duplicate
        assert not db.scalars(select(m.POLineReservation).where(m.POLineReservation.invoice_id == dup)).all()


def test_extraction_failure_is_visible_and_routed_to_review(world):
    sf, factory = world
    factory.fail_with = "LLM provider returned HTTP 503: unavailable"
    iid = submit(sf, "H1")
    with sf() as db:
        run = latest_run(db, iid)
        assert run.status == "failed" and "503" in run.error
        step = db.scalars(select(m.ProcessingStep).where(m.ProcessingStep.run_id == run.id,
                                                         m.ProcessingStep.stage_key == "extraction")).one()
        assert step.status == "fail" and "503" in step.error
        assert db.get(m.Invoice, iid).status == "NEEDS_REVIEW"
        assert db.scalars(select(m.ReviewItem.category).where(m.ReviewItem.invoice_id == iid)).one() == "PROCESSING_ERROR"
        assert db.scalars(select(m.Job.status).where(m.Job.invoice_id == iid)).one() == "failed"


def test_reprocess_reuses_cached_extraction_and_appends_run(world):
    sf, factory = world
    iid = submit(sf, "E4a")
    with sf() as db, db.begin():
        policy_service.create_version(db, user(db, "admin"), {"price_tolerance": {"pct": "3.5", "abs": "1000"}}, "Q4 window")
        review.reprocess(db, iid, user(db, "admin"), trigger="policy_change")
    drain(sf)
    with sf() as db:
        runs = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == iid).order_by(m.ProcessingRun.run_no)).all()
        assert [(r.run_no, r.outcome, r.trigger) for r in runs] == [
            (1, "REVIEW_REQUIRED", "upload"), (2, "APPROVED_FOR_AUTHORISATION", "policy_change")]
        assert runs[0].policy_version_id != runs[1].policy_version_id
        exts = db.scalars(select(m.Extraction).where(m.Extraction.invoice_id == iid).order_by(m.Extraction.id)).all()
        assert [e.from_cache for e in exts] == [False, True] and factory.calls == 1
        r1_codes = set(db.scalars(select(m.CheckResult.check_code).where(m.CheckResult.run_id == runs[0].id,
                                                                         m.CheckResult.status == "FAIL")))
        assert "PRICE_OVER_TOLERANCE" in r1_codes  # run 1 evidence intact
        states = sorted((r.state, r.release_reason) for r in db.scalars(
            select(m.POLineReservation).where(m.POLineReservation.invoice_id == iid)))
        assert states.count(("RELEASED", "superseded")) == 2 and states.count(("RESERVED", None)) == 2


def test_reaper_interrupts_lost_run_and_retry_creates_new_run(world):
    sf, _ = world
    iid = submit(sf, "H1", process=False)
    with sf() as db:
        job = jobs.claim(db, worker_id="crashed-worker")
    run_id, _ = start_run(sf, job.id)
    with sf() as db, db.begin():
        db.add(m.ProcessingStep(run_id=run_id, seq=1, stage_key="intake", status="running"))
        db.get(m.Job, job.id).lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    assert worker.reap_once(sf) == [job.id]
    with sf() as db:
        run = db.get(m.ProcessingRun, run_id)
        assert run.status == "interrupted" and "lease expired" in run.error
        step = db.scalars(select(m.ProcessingStep).where(m.ProcessingStep.run_id == run_id)).one()
        assert step.status == "interrupted"
        j = db.get(m.Job, job.id)
        assert j.status == "queued" and j.attempts == 1
        j.run_after = datetime.now(timezone.utc)
        db.commit()
    drain(sf)
    with sf() as db:
        runs = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == iid).order_by(m.ProcessingRun.run_no)).all()
        assert [(r.status, r.trigger) for r in runs] == [("interrupted", "upload"), ("completed", "retry")]
        assert db.get(m.Invoice, iid).status == "AWAITING_AUTHORISATION"


def test_reaper_gives_up_after_max_attempts(world):
    sf, _ = world
    iid = submit(sf, "H1", process=False)
    with sf() as db, db.begin():
        job = db.scalars(select(m.Job).where(m.Job.invoice_id == iid)).one()
        job.max_attempts = 1
    with sf() as db:
        job = jobs.claim(db, worker_id="crashed-worker")
    start_run(sf, job.id)
    with sf() as db, db.begin():
        db.get(m.Job, job.id).lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    worker.reap_once(sf)
    with sf() as db:
        assert db.get(m.Job, job.id).status == "dead"
        assert db.get(m.Invoice, iid).status == "NEEDS_REVIEW"
        assert "PROCESSING_ERROR" in db.scalars(select(m.ReviewItem.category).where(m.ReviewItem.invoice_id == iid)).all()


def test_concurrent_claims_have_a_single_winner(world):
    sf, _ = world
    submit(sf, "H1", process=False)
    barrier, results = threading.Barrier(4), []

    def grab(n):
        barrier.wait()
        with sf() as db:
            j = jobs.claim(db, worker_id=f"w{n}")
            results.append(j.id if j else None)

    threads = [threading.Thread(target=grab, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(r is not None for r in results) == 1


def test_approval_authority_is_enforced_server_side(world):
    sf, _ = world
    iid = submit(sf, "H1")  # INR 6,90,300
    with sf() as db:
        for role, msg in [("ap_executive", "exceeds your approval limit"), ("admin", "no approval authority"),
                          ("procurement", "no approval authority")]:
            with pytest.raises(ReviewError, match=msg):
                review.approve(db, iid, user(db, role), "ok")
            db.rollback()
        review.approve(db, iid, user(db, "finance_manager"), "Matches PO and GRN.")
        db.commit()
        assert db.get(m.Invoice, iid).status == "APPROVED"
        assert {r.state for r in db.scalars(select(m.POLineReservation).where(m.POLineReservation.invoice_id == iid))} == {"CONSUMED"}
        with pytest.raises(ReviewError):
            review.reprocess(db, iid, user(db, "admin"))  # final decisions are not reprocessed


def test_rejection_releases_quantity_for_other_invoices(world):
    sf, _ = world
    a = submit(sf, "E1a")  # 6 reserved, awaiting authorisation
    b = submit(sf, "E1b")  # 5 > 10-6 → review
    with sf() as db:
        run_b = latest_run(db, b)
        assert run_b.outcome == "REVIEW_REQUIRED"
        # qty_variance = billed − available at decision time = 5 − (10 − 6 held by A) = +1
        assert db.scalars(select(m.LineMatch.qty_variance).where(m.LineMatch.run_id == run_b.id)).one() == Decimal("1")
        review.reject(db, a, user(db, "ap_executive"), "Duplicate of a manual entry")
        review.reprocess(db, b, user(db, "ap_executive"))
        db.commit()
    drain(sf)
    with sf() as db:
        assert latest_run(db, b).outcome == "APPROVED_FOR_AUTHORISATION"
        released = db.scalars(select(m.POLineReservation).where(m.POLineReservation.invoice_id == a)).one()
        assert (released.state, released.release_reason) == ("RELEASED", "rejected")


def test_human_confirmation_resolves_scanned_invoice(world):
    """No OCR here, so scan fields are unverified; a reviewer confirms them and the inferred PO."""
    sf, _ = world
    iid = submit(sf, "E2a")
    with sf() as db:
        run = latest_run(db, iid)
        codes = set(db.scalars(select(m.CheckResult.check_code).where(m.CheckResult.run_id == run.id,
                                                                      m.CheckResult.status == "FAIL")))
        assert run.outcome == "REVIEW_REQUIRED" and {"PO_INFERRED", "CRITICAL_FIELD_UNVERIFIED"} <= codes
        paths = list(run.invoice_snapshot["verification"])
        review.correct(db, iid, user(db, "ap_executive"),
                       [{"field_path": "po_reference", "new_value": "PO-2026-0103", "reason": "Confirmed with procurement"}],
                       [p for p in paths if p != "po_reference"])
        db.commit()
    drain(sf)
    with sf() as db:
        run = latest_run(db, iid)
        assert run.run_no == 2 and run.trigger == "correction"
        assert run.outcome == "APPROVED_FOR_AUTHORISATION", run.reasons
        assert set(run.invoice_snapshot["verification"].values()) == {"HUMAN_CONFIRMED"}
