"""Demo reset retries on lock conflicts (bug seen on Azure 2026-12-03: TRUNCATE deadlocked with the
worker's reads) and reports "busy" instead of a 500 if conflicts persist."""

import pytest
from psycopg import errors as pg_errors
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from paycare.db import models as m
from paycare.seed import loader
from tests.wf_support import setup_world, submit, teardown_world


@pytest.fixture
def world(engine):
    sf, _ = setup_world(engine)
    yield sf
    teardown_world(engine)


def deadlock() -> OperationalError:
    return OperationalError("TRUNCATE …", {}, pg_errors.DeadlockDetected("deadlock detected"))


def test_reset_retries_after_deadlock_and_succeeds(world, monkeypatch):
    submit(world, "H1")  # something to wipe
    real = loader.reset_and_seed
    calls = {"n": 0}

    def flaky(db, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise deadlock()
        return real(db, **kw)

    monkeypatch.setattr(loader, "reset_and_seed", flaky)
    waits = []
    with world() as db:
        summary = loader.reset_with_retry(db, actor_label="test", sleep=waits.append)
    assert calls["n"] == 2 and waits == [0.5] and summary["vendors"] == 25
    with world() as db:
        assert db.scalar(select(func.count()).select_from(m.Invoice)) == 0


def test_reset_gives_up_with_busy_after_repeated_deadlocks(world, monkeypatch):
    monkeypatch.setattr(loader, "reset_and_seed", lambda db, **kw: (_ for _ in ()).throw(deadlock()))
    with world() as db, pytest.raises(loader.ResetBusy):
        loader.reset_with_retry(db, actor_label="test", attempts=3, sleep=lambda s: None)


def test_other_database_errors_are_not_retried(world, monkeypatch):
    calls = {"n": 0}

    def broken(db, **kw):
        calls["n"] += 1
        raise OperationalError("SELECT 1", {}, Exception("connection lost"))

    monkeypatch.setattr(loader, "reset_and_seed", broken)
    with world() as db, pytest.raises(OperationalError):
        loader.reset_with_retry(db, actor_label="test", sleep=lambda s: None)
    assert calls["n"] == 1


@pytest.mark.parametrize("reader_delay,reset_is_victim", [(0.3, True), (1.5, False)])
def test_reset_completes_through_a_real_deadlock(world, engine, reader_delay, reset_is_victim):
    """Recreate the Azure scenario with real Postgres locks: a reader holds a lock on a table late in
    the TRUNCATE list, then reaches for one the TRUNCATE has already locked. Postgres runs its
    deadlock check deadlock_timeout (1 s) after a session starts waiting:
    - reader collides at 0.3 s → the reset's check finds the cycle → the RESET is aborted (the Azure
      failure) → reset_with_retry retries and succeeds;
    - reader collides at 1.5 s → the reader's check finds it → the reader is aborted."""
    import threading
    import time

    from sqlalchemy import text

    submit(world, "H1")
    reader_holds_lock = threading.Event()
    outcome = {}

    def reader():
        with engine.connect() as conn:
            tx = conn.begin()
            conn.execute(text("SELECT count(*) FROM vendors"))  # AccessShare on vendors (late in list)
            reader_holds_lock.set()
            time.sleep(reader_delay)  # the TRUNCATE locks the early tables and blocks on vendors
            try:
                conn.execute(text("SELECT count(*) FROM audit_log"))  # early in list → cycle
                outcome["reader"] = "ok"
            except Exception as exc:  # deadlock victim
                outcome["reader"] = type(getattr(exc, "orig", exc)).__name__
            tx.rollback()

    t = threading.Thread(target=reader)
    t.start()
    reader_holds_lock.wait(5)
    retries = []
    with world() as db:
        summary = loader.reset_with_retry(db, actor_label="test", sleep=retries.append)
    t.join(10)
    assert summary["vendors"] == 25
    if reset_is_victim:
        assert retries == [0.5] and outcome["reader"] == "ok"
    else:
        assert retries == [] and outcome["reader"] == "DeadlockDetected"
    with world() as db:
        assert db.scalar(select(func.count()).select_from(m.Invoice)) == 0


def test_reset_endpoint_returns_503_when_busy(world, monkeypatch):
    from fastapi.testclient import TestClient

    from paycare.db.session import get_session
    from paycare.main import create_app

    monkeypatch.setattr("paycare.api.demo.reset_with_retry",
                        lambda *a, **k: (_ for _ in ()).throw(loader.ResetBusy("busy")))
    app = create_app(start_worker=False)

    def session_override():
        with world() as s:
            yield s

    app.dependency_overrides[get_session] = session_override
    r = TestClient(app).post("/api/admin/reset", json={"confirm": "RESET"}, headers={"X-Demo-Role": "admin"})
    assert r.status_code == 503 and "try the reset again" in r.json()["detail"]
