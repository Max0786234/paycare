"""Restart-safe job queue in Postgres (docs §3): atomic claim with SKIP LOCKED, leases,
heartbeats, and a reaper that interrupts runs whose worker disappeared."""

from __future__ import annotations

import os
import socket
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from paycare.config import get_settings
from paycare.db import models as m
from paycare.workflow.audit import audit

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(db: Session, invoice_id: int, trigger: str) -> m.Job:
    """Queue processing. At most one active job per invoice (partial unique index)."""
    active = db.scalars(select(m.Job).where(m.Job.invoice_id == invoice_id, m.Job.status.in_(("queued", "running")))).first()
    if active is not None:
        return active
    job = m.Job(invoice_id=invoice_id, trigger=trigger, status="queued", max_attempts=get_settings().job_max_attempts)
    db.add(job)
    db.flush()
    return job


def claim(db: Session, worker_id: str = WORKER_ID) -> m.Job | None:
    lease = get_settings().job_lease_seconds
    row = db.execute(text(
        """
        UPDATE jobs SET status = 'running', locked_by = :wid, locked_at = now(), heartbeat_at = now(),
               lease_expires_at = now() + make_interval(secs => :lease), attempts = attempts + 1, updated_at = now()
        WHERE id = (SELECT id FROM jobs WHERE status = 'queued' AND run_after <= now()
                    ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING id
        """), {"wid": worker_id, "lease": lease}).first()
    db.commit()
    return db.get(m.Job, row.id) if row else None


def heartbeat(db: Session, job_id: int, worker_id: str = WORKER_ID) -> bool:
    lease = get_settings().job_lease_seconds
    res = db.execute(text(
        "UPDATE jobs SET heartbeat_at = now(), lease_expires_at = now() + make_interval(secs => :lease) "
        "WHERE id = :id AND status = 'running' AND locked_by = :wid"), {"id": job_id, "lease": lease, "wid": worker_id})
    db.commit()
    return res.rowcount == 1


def finish(db: Session, job: m.Job, status: str, error: str | None = None) -> None:
    job.status = status
    job.last_error = error
    job.lease_expires_at = None
    db.flush()


def reap(db: Session) -> list[int]:
    """Interrupt runs whose job lease expired; requeue with backoff or give up (dead → human review)."""
    expired = db.scalars(select(m.Job).where(m.Job.status == "running", m.Job.lease_expires_at < now())
                         .with_for_update(skip_locked=True)).all()
    reaped = []
    for job in expired:
        if job.current_run_id is not None:
            run = db.get(m.ProcessingRun, job.current_run_id)
            if run is not None and run.status in ("queued", "running"):
                for step in db.scalars(select(m.ProcessingStep).where(m.ProcessingStep.run_id == run.id,
                                                                     m.ProcessingStep.status == "running")):
                    step.status, step.finished_at = "interrupted", now()
                    step.error = "Worker stopped before this stage finished."
                run.status, run.finished_at = "interrupted", now()
                run.error = "Worker lost before completion (lease expired)."
        invoice = db.get(m.Invoice, job.invoice_id)
        if job.attempts < job.max_attempts:
            job.status, job.run_after = "queued", now() + timedelta(seconds=15 * job.attempts)
            job.locked_by = None
            audit(db, "system:reaper", "job", job.id, "requeued_after_interruption",
                  after={"attempts": job.attempts, "run_id": job.current_run_id})
        else:
            job.status = "dead"
            job.last_error = f"Gave up after {job.attempts} interrupted attempts."
            if invoice is not None and invoice.status not in ("APPROVED", "REJECTED", "VOIDED"):
                invoice.status = "NEEDS_REVIEW"
                if job.current_run_id is not None:
                    db.add(m.ReviewItem(invoice_id=invoice.id, run_id=job.current_run_id, kind="exception",
                                        category="PROCESSING_ERROR", priority="high", assigned_role="ap_executive"))
            audit(db, "system:reaper", "job", job.id, "dead_after_max_attempts", after={"attempts": job.attempts})
        reaped.append(job.id)
    db.flush()
    return reaped
