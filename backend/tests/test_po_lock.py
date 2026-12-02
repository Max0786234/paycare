"""Concurrency: two invoices against the same PO processed at the same time (docs §5.4).

PO-2026-0102 has 10 received laptops. E1a bills 6 and E1b bills 5 (11 in total). Both jobs run
simultaneously in two workers; the first transaction's commit is delayed so the second evaluates
while the first still holds the PO lock.

- With pg_advisory_xact_lock(po_id): the second waits, then sees the first's reservation → exactly
  one invoice is flagged QTY_EXCEEDS_AVAILABLE.
- Without the lock (sanity check that the race is real): both read "10 available" and both pass.
"""

import threading
import time

import pytest
from sqlalchemy import select

from paycare.db import models as m
from paycare.workflow import orchestrator, worker
from tests.wf_support import setup_world, submit, teardown_world

DELAY_S = 2.0


@pytest.fixture
def world(engine):
    sf, _ = setup_world(engine)
    yield sf
    teardown_world(engine)


def run_concurrently(sf, monkeypatch, lock_sql: str) -> list[str]:
    monkeypatch.setattr(orchestrator, "PO_LOCK_SQL", lock_sql)
    original = orchestrator._persist

    def slow_persist(*args, **kwargs):
        time.sleep(DELAY_S)  # hold the transaction (and the lock, if taken) open
        return original(*args, **kwargs)

    monkeypatch.setattr(orchestrator, "_persist", slow_persist)
    a = submit(sf, "E1a", process=False)
    b = submit(sf, "E1b", process=False)
    barrier = threading.Barrier(2)

    def work():
        barrier.wait()
        worker.run_one(sf, use_ocr=False)

    threads = [threading.Thread(target=work) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    with sf() as db:
        outcomes = []
        for iid in (a, b):
            run = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == iid)).one()
            assert run.status == "completed", run.error
            outcomes.append(run.outcome)
        return outcomes


def test_po_lock_prevents_double_allocation(world, monkeypatch):
    outcomes = run_concurrently(world, monkeypatch, "SELECT pg_advisory_xact_lock(:k)")
    assert sorted(outcomes) == ["APPROVED_FOR_AUTHORISATION", "REVIEW_REQUIRED"], outcomes
    with world() as db:
        flagged = db.scalars(select(m.CheckResult.check_code).where(
            m.CheckResult.check_code == "QTY_EXCEEDS_AVAILABLE", m.CheckResult.status == "FAIL")).all()
        assert len(flagged) == 1


def test_without_the_lock_both_invoices_pass(world, monkeypatch):
    """Demonstrates the race the lock exists to prevent (11 units allocated against 10 received)."""
    outcomes = run_concurrently(world, monkeypatch, "SELECT :k")
    assert outcomes == ["APPROVED_FOR_AUTHORISATION", "APPROVED_FOR_AUTHORISATION"], outcomes
