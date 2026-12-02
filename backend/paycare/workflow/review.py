"""Human decisions. Authority is enforced here (server side), never only in the UI."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.policy import Policy
from paycare.workflow import jobs
from paycare.workflow.audit import audit
from paycare.workflow.stages import TERMINAL_INVOICE_STATUSES

REVIEWER_ROLES = {"ap_executive", "procurement", "finance_manager"}


class ReviewError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def user_for_role(db: Session, role: str) -> m.User:
    u = db.scalars(select(m.User).where(m.User.role == role, m.User.active).order_by(m.User.id)).first()
    if u is None:
        raise ReviewError(f"No active user with role '{role}'", 401)
    return u


def active_policy(db: Session) -> tuple[m.PolicyVersion, Policy]:
    row = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.is_active)).one()
    return row, Policy.model_validate(row.config)


def approval_limit(db: Session, user: m.User) -> Decimal | None:
    """min(policy limit for the role, the user's personal limit if set). None = no authority."""
    _, policy = active_policy(db)
    role_limit = getattr(policy.approval_limits, user.role, None)
    if role_limit is None:
        return None
    return min(role_limit, user.approval_limit) if user.approval_limit is not None else role_limit


def _invoice(db: Session, invoice_id: int) -> m.Invoice:
    inv = db.get(m.Invoice, invoice_id, with_for_update=True)
    if inv is None:
        raise ReviewError("Invoice not found", 404)
    return inv


def _resolve_items(db: Session, invoice_id: int, note: str) -> None:
    for item in db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == invoice_id,
                                                      m.ReviewItem.status.in_(("open", "info_requested")))):
        item.status, item.resolved_at, item.resolution_note = "resolved", _now(), note


def _close_reservations(db: Session, invoice_id: int, user: m.User, state: str, reason: str | None) -> list[dict]:
    changed = []
    for r in db.scalars(select(m.POLineReservation).where(m.POLineReservation.invoice_id == invoice_id,
                                                         m.POLineReservation.state == "RESERVED")):
        r.state, r.release_reason, r.closed_by_user_id = state, reason, user.id
        changed.append({"reservation_id": r.id, "po_line_id": r.po_line_id, "qty": str(r.qty), "state": state})
    return changed


def approve(db: Session, invoice_id: int, user: m.User, comment: str | None) -> m.Invoice:
    inv = _invoice(db, invoice_id)
    if inv.status == "BLOCKED":
        raise ReviewError("Blocked invoices cannot be approved. Reject it, or correct the data and reprocess.")
    if inv.status not in ("AWAITING_AUTHORISATION", "NEEDS_REVIEW"):
        raise ReviewError(f"Invoice is {inv.status.replace('_', ' ').lower()} and cannot be approved.")
    if inv.status == "NEEDS_REVIEW" and (user.role != "finance_manager" or not (comment or "").strip()):
        raise ReviewError("Approving an invoice that still has open issues requires a Finance Manager and a "
                          "written justification.", 403)
    limit = approval_limit(db, user)
    if limit is None:
        raise ReviewError(f"Role {user.role.replace('_', ' ')} has no approval authority.", 403)
    if inv.total is None:
        raise ReviewError("The invoice total is unknown; correct it before approval.")
    if inv.total > limit:
        raise ReviewError(f"Amount INR {inv.total:,.2f} exceeds your approval limit of INR {limit:,.2f}. "
                          "Escalate to a Finance Manager.", 403)
    consumed = _close_reservations(db, invoice_id, user, "CONSUMED", None)
    db.add(m.Approval(invoice_id=invoice_id, run_id=inv.latest_run_id, user_id=user.id, action="approve",
                      amount=inv.total, comment=comment))
    before = inv.status
    inv.status = "APPROVED"
    _resolve_items(db, invoice_id, f"Approved by {user.name}")
    audit(db, user, "invoice", invoice_id, "approved", before={"status": before},
          after={"status": "APPROVED", "amount": str(inv.total), "limit": str(limit), "reservations": consumed,
                 "comment": comment}, run_id=inv.latest_run_id)
    db.flush()
    return inv


def reject(db: Session, invoice_id: int, user: m.User, comment: str | None) -> m.Invoice:
    inv = _invoice(db, invoice_id)
    if user.role not in REVIEWER_ROLES:
        raise ReviewError(f"Role {user.role} cannot reject invoices.", 403)
    if not (comment or "").strip():
        raise ReviewError("A reason is required to reject an invoice.")
    if inv.status in TERMINAL_INVOICE_STATUSES or inv.status in ("RECEIVED", "PROCESSING"):
        raise ReviewError(f"Invoice is {inv.status.replace('_', ' ').lower()} and cannot be rejected now.")
    released = _close_reservations(db, invoice_id, user, "RELEASED", "rejected")
    db.add(m.Approval(invoice_id=invoice_id, run_id=inv.latest_run_id, user_id=user.id, action="reject", comment=comment))
    before = inv.status
    inv.status = "REJECTED"
    _resolve_items(db, invoice_id, f"Rejected by {user.name}: {comment}")
    audit(db, user, "invoice", invoice_id, "rejected", before={"status": before},
          after={"status": "REJECTED", "reservations_released": released, "comment": comment}, run_id=inv.latest_run_id)
    db.flush()
    return inv


def escalate(db: Session, invoice_id: int, user: m.User, comment: str | None) -> m.Invoice:
    inv = _invoice(db, invoice_id)
    if inv.status not in ("AWAITING_AUTHORISATION", "NEEDS_REVIEW", "BLOCKED"):
        raise ReviewError("Only invoices awaiting a decision can be escalated.")
    for item in db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == invoice_id,
                                                      m.ReviewItem.status.in_(("open", "info_requested")))):
        item.assigned_role, item.priority = "finance_manager", "high"
    db.add(m.Approval(invoice_id=invoice_id, run_id=inv.latest_run_id, user_id=user.id, action="escalate", comment=comment))
    audit(db, user, "invoice", invoice_id, "escalated", after={"to": "finance_manager", "comment": comment})
    db.flush()
    return inv


def request_info(db: Session, invoice_id: int, user: m.User, comment: str | None) -> m.Invoice:
    inv = _invoice(db, invoice_id)
    if not (comment or "").strip():
        raise ReviewError("Describe what information is needed from the vendor.")
    for item in db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == invoice_id, m.ReviewItem.status == "open")):
        item.status = "info_requested"
    db.add(m.Approval(invoice_id=invoice_id, run_id=inv.latest_run_id, user_id=user.id, action="request_info",
                      comment=comment))
    audit(db, user, "invoice", invoice_id, "info_requested", after={"comment": comment})
    db.flush()
    return inv


def correct(db: Session, invoice_id: int, user: m.User, corrections: list[dict], confirmations: list[str]) -> m.Job:
    """Record human-confirmed values (docs §4) and queue a NEW run that uses them."""
    inv = _invoice(db, invoice_id)
    if user.role not in REVIEWER_ROLES:
        raise ReviewError(f"Role {user.role} cannot correct invoice data.", 403)
    if inv.status in TERMINAL_INVOICE_STATUSES or inv.status in ("RECEIVED", "PROCESSING"):
        raise ReviewError(f"Invoice is {inv.status.replace('_', ' ').lower()}; corrections are not possible now.")
    if not corrections and not confirmations:
        raise ReviewError("Nothing to correct or confirm.")
    run = db.get(m.ProcessingRun, inv.latest_run_id) if inv.latest_run_id else None
    canonical = (run.invoice_snapshot or {}).get("canonical", {}) if run else {}

    def current(path: str):
        if path.startswith("lines["):
            idx, leaf = int(path[6:path.index("]")]), path.split(".", 1)[1]
            lines = canonical.get("lines", [])
            return lines[idx].get(leaf) if idx < len(lines) else None
        return canonical.get(path)

    for c in corrections:
        old = current(c["field_path"])
        db.add(m.FieldCorrection(invoice_id=invoice_id, based_on_run_id=inv.latest_run_id, field_path=c["field_path"],
                                 old_value=None if old is None else str(old), new_value=c["new_value"],
                                 user_id=user.id, reason=c.get("reason")))
    for path in confirmations:
        old = current(path)
        db.add(m.FieldCorrection(invoice_id=invoice_id, based_on_run_id=inv.latest_run_id, field_path=path,
                                 old_value=None if old is None else str(old), new_value=None if old is None else str(old),
                                 user_id=user.id, reason="Confirmed against the document"))
    audit(db, user, "invoice", invoice_id, "fields_corrected",
          after={"corrections": corrections, "confirmations": confirmations})
    job = jobs.enqueue(db, invoice_id, "correction")
    db.flush()
    return job


def reprocess(db: Session, invoice_id: int, user: m.User | str, trigger: str = "reprocess") -> m.Job:
    inv = _invoice(db, invoice_id)
    if inv.status in TERMINAL_INVOICE_STATUSES:
        raise ReviewError(f"Invoice is {inv.status.lower()}; final decisions are not reprocessed.")
    job = jobs.enqueue(db, invoice_id, trigger)
    audit(db, user, "invoice", invoice_id, "reprocess_requested", after={"trigger": trigger, "job_id": job.id})
    db.flush()
    return job


COMMENT_MAX_CHARS = 2000


def comment(db: Session, item_id: int, user: m.User, body: str | None) -> m.ReviewComment:
    """Add a note to an open review item, e.g. AP asking Procurement about a PO. Comments are
    append-only (DB trigger): they cannot be edited or deleted, only followed by another comment."""
    item = db.get(m.ReviewItem, item_id)
    if item is None:
        raise ReviewError("Review item not found", 404)
    if user.role not in REVIEWER_ROLES:
        raise ReviewError("Only AP, Procurement and Finance users can comment on review items.", 403)
    text = (body or "").strip()
    if not text:
        raise ReviewError("Write a comment first.")
    if len(text) > COMMENT_MAX_CHARS:
        raise ReviewError(f"Comments are limited to {COMMENT_MAX_CHARS} characters.")
    if item.status not in ("open", "info_requested"):
        raise ReviewError("This review item is closed; comments can only be added to open items.", 409)
    row = m.ReviewComment(review_item_id=item.id, user_id=user.id, body=text)
    db.add(row)
    db.flush()
    audit(db, user, "invoice", item.invoice_id, "review_comment_added",
          after={"review_item_id": item.id, "category": item.category, "comment_id": row.id})
    return row
