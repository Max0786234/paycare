from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from paycare.api.deps import current_user, db_session, http_error, ser, user_dict
from paycare.api.views import allowed_actions, invoice_row, run_detail, run_steps, run_summary
from paycare.db import models as m
from paycare.db.session import session_factory
from paycare.workflow import gst_verification, intake, review
from paycare.workflow.review import ReviewError

router = APIRouter(prefix="/api", tags=["invoices"])


@router.post("/invoices")
async def upload(files: list[UploadFile] = File(...), db: Session = Depends(db_session),
                 user: m.User = Depends(current_user)) -> dict:
    accepted, rejected = [], []
    for f in files:
        content = await f.read()
        try:
            r = intake.receive(db, content, f.filename or "upload.pdf", "upload", user)
            accepted.append({"invoice_id": r.invoice_id, "internal_ref": r.internal_ref, "job_id": r.job_id,
                             "filename": f.filename})
        except intake.IntakeError as exc:
            rejected.append({"filename": f.filename, "error": str(exc)})
    db.commit()
    return {"accepted": accepted, "rejected": rejected}


@router.get("/invoices")
def list_invoices(status: str | None = None, q: str | None = None, limit: int = Query(100, le=500), offset: int = 0,
                  db: Session = Depends(db_session)) -> dict:
    stmt = (select(m.Invoice, m.Document, m.Vendor, m.ProcessingRun)
            .join(m.Document, m.Document.id == m.Invoice.document_id)
            .outerjoin(m.Vendor, m.Vendor.id == m.Invoice.vendor_id)
            .outerjoin(m.ProcessingRun, m.ProcessingRun.id == m.Invoice.latest_run_id))
    if status:
        stmt = stmt.where(m.Invoice.status.in_(status.split(",")))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(m.Invoice.internal_ref.ilike(like), m.Invoice.invoice_number.ilike(like),
                              m.Vendor.legal_name.ilike(like), m.Document.filename.ilike(like),
                              m.Invoice.vendor_name_raw.ilike(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(m.Invoice.id.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [invoice_row(i, d, v, r) for i, d, v, r in rows]}


def _invoice_detail(db: Session, invoice_id: int, user: m.User) -> dict:
    # Read the job FIRST: the decision is committed before the job is marked succeeded, so a finished
    # job guarantees the invoice and run read below are final (no "job succeeded / still processing" mix).
    job = db.scalars(select(m.Job).where(m.Job.invoice_id == invoice_id).order_by(m.Job.id.desc())).first()
    inv = db.get(m.Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    doc = db.get(m.Document, inv.document_id)
    vendor = db.get(m.Vendor, inv.vendor_id) if inv.vendor_id else None
    po = db.get(m.PurchaseOrder, inv.po_id) if inv.po_id else None
    runs = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == invoice_id).order_by(m.ProcessingRun.run_no)).all()
    versions = {pv.id: pv.version for pv in db.scalars(select(m.PolicyVersion))}
    latest = next((r for r in runs if r.id == inv.latest_run_id), runs[-1] if runs else None)
    approvals = db.execute(select(m.Approval, m.User).join(m.User).where(m.Approval.invoice_id == invoice_id)
                           .order_by(m.Approval.id)).all()
    items = db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == invoice_id).order_by(m.ReviewItem.id)).all()
    comments: dict[int, list[dict]] = {}
    for c, u in db.execute(select(m.ReviewComment, m.User).join(m.User)
                           .where(m.ReviewComment.review_item_id.in_([i.id for i in items]))
                           .order_by(m.ReviewComment.id)).all():
        comments.setdefault(c.review_item_id, []).append({"id": c.id, "user": user_dict(u), "body": c.body,
                                                          "at": ser(c.created_at)})
    reservations = db.execute(select(m.POLineReservation, m.POLine, m.PurchaseOrder)
                              .join(m.POLine, m.POLine.id == m.POLineReservation.po_line_id)
                              .join(m.PurchaseOrder, m.PurchaseOrder.id == m.POLine.po_id)
                              .where(m.POLineReservation.invoice_id == invoice_id).order_by(m.POLineReservation.id)).all()
    return {
        "invoice": invoice_row(inv, doc, vendor, latest) | {
            "subtotal": ser(inv.subtotal), "tax_total": ser(inv.tax_total),
            "gst_registration_status": inv.gst_registration_status,
            "gst_registration_note": (
                "GST registration is checked manually by Procurement on the official GST portal; "
                "PayCare calls no registry API." if inv.gst_registration_status != "NOT_VERIFIED" else
                "GST registration not verified — no GST-portal check is recorded for this vendor."),
            "po_number": po.po_number if po else None, "po_reference_raw": inv.po_reference_raw},
        "document": {"filename": doc.filename, "pages": doc.page_count, "has_text_layer": doc.has_text_layer,
                     "source": doc.source, "sha256": doc.sha256, "size_bytes": doc.size_bytes},
        "runs": [run_summary(r, versions.get(r.policy_version_id)) for r in runs],
        "latest_run_id": latest.id if latest else None,
        "job": None if not job else {"id": job.id, "status": job.status, "attempts": job.attempts, "trigger": job.trigger,
                                     "last_error": job.last_error},
        "review_items": [{"id": i.id, "kind": i.kind, "category": i.category, "priority": i.priority,
                          "assigned_role": i.assigned_role, "status": i.status, "run_id": i.run_id,
                          "created_at": ser(i.created_at), "resolution_note": i.resolution_note,
                          "comments": comments.get(i.id, [])} for i in items],
        "approvals": [{"action": a.action, "user": user_dict(u), "comment": a.comment, "amount": ser(a.amount),
                       "run_id": a.run_id, "at": ser(a.created_at)} for a, u in approvals],
        "reservations": [{"id": r.id, "po_number": po_.po_number, "po_line_no": pl.line_no, "description": pl.description,
                          "qty": ser(r.qty), "amount": ser(r.amount), "state": r.state, "release_reason": r.release_reason,
                          "run_id": r.run_id, "created_at": ser(r.created_at), "closed_at": ser(r.closed_at)}
                         for r, pl, po_ in reservations],
        "actions": allowed_actions(db, inv, user),
        "gst": _gst_block(db, vendor, user),
    }


def _gst_block(db: Session, vendor: m.Vendor | None, user: m.User) -> dict | None:
    s = gst_verification.summary(db, vendor)
    if s is None:
        return None
    return s | {"can_record": user.role in gst_verification.RECORDER_ROLES and bool(vendor.gstin),
                "can_request": user.role in gst_verification.REQUESTER_ROLES and bool(vendor.gstin)
                and not s["request_open"]}


@router.get("/invoices/{invoice_id}")
def invoice_detail(invoice_id: int, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    return _invoice_detail(db, invoice_id, user)


@router.get("/invoices/{invoice_id}/document")
def invoice_document(invoice_id: int, db: Session = Depends(db_session)) -> Response:
    inv = db.get(m.Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404)
    doc = db.get(m.Document, inv.document_id)
    return Response(doc.content, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{doc.filename}"'})


@router.get("/invoices/{invoice_id}/pages/{page_no}")
def invoice_page(invoice_id: int, page_no: int, db: Session = Depends(db_session)) -> Response:
    inv = db.get(m.Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404)
    page = db.scalars(select(m.DocumentPage).where(m.DocumentPage.document_id == inv.document_id,
                                                   m.DocumentPage.page_no == page_no)).first()
    if page is None or page.image_png is None:
        raise HTTPException(404, "Page not rendered yet")
    return Response(page.image_png, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(db_session)) -> dict:
    run = db.get(m.ProcessingRun, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run_detail(db, run)


@router.get("/evidence/{evidence_id}/crop")
def evidence_crop(evidence_id: int, db: Session = Depends(db_session)) -> Response:
    e = db.get(m.FieldEvidence, evidence_id)
    if e is None or e.crop_png is None:
        raise HTTPException(404)
    return Response(e.crop_png, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


# --- live updates (SSE) ----------------------------------------------------------------------
def _live_state(invoice_id: int) -> dict:
    with session_factory()() as db:
        job = db.scalars(select(m.Job).where(m.Job.invoice_id == invoice_id).order_by(m.Job.id.desc())).first()  # first: see _invoice_detail
        inv = db.get(m.Invoice, invoice_id)
        if inv is None:
            return {"missing": True}
        run = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.invoice_id == invoice_id)
                         .order_by(m.ProcessingRun.run_no.desc())).first()
        return {"invoice_id": invoice_id, "status": inv.status,
                "job": None if not job else {"status": job.status, "attempts": job.attempts},
                "run": run_summary(run) if run else None,
                "steps": run_steps(db, run.id, with_checks=False) if run else []}


@router.get("/invoices/{invoice_id}/events")
async def invoice_events(invoice_id: int) -> StreamingResponse:
    """Server-Sent Events: streams the latest run's step-by-step state until processing settles.
    Implemented by polling Postgres, so it works across restarts and multiple replicas."""

    async def gen():
        last = None
        settled_ticks = 0
        for _ in range(1500):  # ~10 minutes max
            state = await asyncio.to_thread(_live_state, invoice_id)
            payload = json.dumps(state, default=str)
            if payload != last:
                yield f"event: state\ndata: {payload}\n\n"
                last = payload
            job_status = (state.get("job") or {}).get("status")
            busy = state.get("status") in ("RECEIVED", "PROCESSING") or job_status in ("queued", "running")
            settled_ticks = 0 if busy else settled_ticks + 1
            # A terminal job means the run and its results are committed: end immediately. (Each poll
            # costs ~1 s against the hosted DB, so waiting for 3 quiet polls delayed "end" by ~3.5 s.)
            job_done = job_status in ("succeeded", "failed", "dead")
            if state.get("missing") or (not busy and (job_done or settled_ticks >= 3)):
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.4)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --- human actions -------------------------------------------------------------------------
class Comment(BaseModel):
    comment: str | None = None


class Correction(BaseModel):
    field_path: str
    new_value: str | None
    reason: str | None = None


class Corrections(BaseModel):
    corrections: list[Correction] = []
    confirm: list[str] = []


def _act(db: Session, fn, *args) -> None:
    try:
        fn(db, *args)
        db.commit()
    except ReviewError as exc:
        db.rollback()
        raise http_error(exc) from exc


@router.post("/invoices/{invoice_id}/approve")
def approve(invoice_id: int, body: Comment, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    _act(db, review.approve, invoice_id, user, body.comment)
    return _invoice_detail(db, invoice_id, user)


@router.post("/invoices/{invoice_id}/reject")
def reject(invoice_id: int, body: Comment, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    _act(db, review.reject, invoice_id, user, body.comment)
    return _invoice_detail(db, invoice_id, user)


@router.post("/invoices/{invoice_id}/escalate")
def escalate(invoice_id: int, body: Comment, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    _act(db, review.escalate, invoice_id, user, body.comment)
    return _invoice_detail(db, invoice_id, user)


@router.post("/invoices/{invoice_id}/request-info")
def request_info(invoice_id: int, body: Comment, db: Session = Depends(db_session),
                 user: m.User = Depends(current_user)) -> dict:
    _act(db, review.request_info, invoice_id, user, body.comment)
    return _invoice_detail(db, invoice_id, user)


class CommentBody(BaseModel):
    body: str


@router.post("/review-items/{item_id}/comments")
def add_review_comment(item_id: int, body: CommentBody, db: Session = Depends(db_session),
                       user: m.User = Depends(current_user)) -> dict:
    item = db.get(m.ReviewItem, item_id)
    if item is None:
        raise HTTPException(404, "Review item not found")
    invoice_id = item.invoice_id
    _act(db, review.comment, item_id, user, body.body)
    return _invoice_detail(db, invoice_id, user)


@router.post("/invoices/{invoice_id}/corrections")
def corrections(invoice_id: int, body: Corrections, db: Session = Depends(db_session),
                user: m.User = Depends(current_user)) -> dict:
    _act(db, review.correct, invoice_id, user, [c.model_dump() for c in body.corrections], body.confirm)
    return _invoice_detail(db, invoice_id, user)


@router.post("/invoices/{invoice_id}/reprocess")
def reprocess(invoice_id: int, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    _act(db, review.reprocess, invoice_id, user)
    return _invoice_detail(db, invoice_id, user)
