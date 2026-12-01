"""In-process background worker (asyncio loop + worker thread per job, heartbeat thread).

Restart-safe by construction (docs §3): jobs live in Postgres; a crash leaves the job 'running'
with a lease that expires; the reaper (startup + periodic) interrupts that run and requeues it as
a NEW run, or gives up and sends the invoice to human review.
"""

from __future__ import annotations

import asyncio
import logging
import threading

from sqlalchemy.orm import sessionmaker

from paycare.config import get_settings
from paycare.workflow import jobs
from paycare.workflow.orchestrator import process_job

log = logging.getLogger("paycare.worker")


def run_one(sf: sessionmaker, use_ocr: bool | None = None) -> int | None:
    """Claim and process a single job synchronously (used by the loop and by tests)."""
    with sf() as db:
        job = jobs.claim(db)
        if job is None:
            return None
        job_id = job.id
    stop = threading.Event()
    interval = get_settings().job_heartbeat_seconds

    def beat():
        while not stop.wait(interval):
            with sf() as db:
                jobs.heartbeat(db, job_id)

    t = threading.Thread(target=beat, name=f"heartbeat-{job_id}", daemon=True)
    t.start()
    try:
        return process_job(sf, job_id, use_ocr=use_ocr)
    finally:
        stop.set()
        t.join(timeout=2)


def reap_once(sf: sessionmaker) -> list[int]:
    with sf() as db, db.begin():
        return jobs.reap(db)


class Worker:
    def __init__(self, sf: sessionmaker):
        self.sf = sf
        self._task: asyncio.Task | None = None
        self._stopping = asyncio.Event()

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="paycare-worker")

    async def stop(self) -> None:
        self._stopping.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=30)
            except asyncio.TimeoutError:
                log.warning("worker did not stop in time; the reaper will recover its job")

    async def _loop(self) -> None:
        s = get_settings()
        loop = asyncio.get_running_loop()
        last_reap = 0.0
        while not self._stopping.is_set():
            try:
                if loop.time() - last_reap >= s.job_reaper_interval_seconds or last_reap == 0.0:
                    reaped = await asyncio.to_thread(reap_once, self.sf)
                    if reaped:
                        log.warning("reaped interrupted jobs: %s", reaped)
                    last_reap = loop.time()
                processed = await asyncio.to_thread(run_one, self.sf)
                if processed is None:
                    try:
                        await asyncio.wait_for(self._stopping.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        pass
            except Exception:  # noqa: BLE001 — keep the loop alive; failures are recorded per run
                log.exception("worker loop error")
                await asyncio.sleep(2)
