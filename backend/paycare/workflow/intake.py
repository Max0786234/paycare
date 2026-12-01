"""Stage 1 — intake: store the document, register the invoice, queue processing."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.workflow import jobs
from paycare.workflow.audit import audit

MAX_BYTES = 15 * 1024 * 1024


class IntakeError(ValueError):
    pass


@dataclass
class Received:
    invoice_id: int
    internal_ref: str
    job_id: int
    sha256: str


def receive(db: Session, content: bytes, filename: str, source: str, user: m.User | None) -> Received:
    if not content:
        raise IntakeError(f"{filename}: empty file")
    if len(content) > MAX_BYTES:
        raise IntakeError(f"{filename}: larger than {MAX_BYTES // (1024 * 1024)} MB")
    if not content.lstrip()[:5].startswith(b"%PDF"):
        raise IntakeError(f"{filename}: not a PDF")
    sha = hashlib.sha256(content).hexdigest()
    doc = m.Document(sha256=sha, filename=filename[:255], mime_type="application/pdf", size_bytes=len(content),
                     content=content, storage_backend="db", source=source,
                     uploaded_by_user_id=user.id if user else None)
    db.add(doc)
    db.flush()
    inv = m.Invoice(internal_ref=f"TMP-{doc.id}", document_id=doc.id, status="RECEIVED")
    db.add(inv)
    db.flush()
    inv.internal_ref = f"PC-2026-{inv.id:05d}"
    job = jobs.enqueue(db, inv.id, "upload")
    audit(db, user or "system:intake", "invoice", inv.id, "received",
          after={"filename": filename, "sha256": sha, "source": source, "size": len(content)})
    db.flush()
    return Received(inv.id, inv.internal_ref, job.id, sha)
