"""Manual GST-portal verification endpoints (official route; no external API is called)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from paycare.api.deps import current_user, db_session, http_error
from paycare.db import models as m
from paycare.workflow import gst_verification as gv
from paycare.workflow.review import ReviewError

router = APIRouter(prefix="/api", tags=["gst"])


class VerificationIn(BaseModel):
    result: str
    legal_name_seen: str | None = None
    note: str | None = None
    corrects_id: int | None = None


class RequestIn(BaseModel):
    note: str | None = None


@router.get("/vendors/{vendor_id}/gst-verifications")
def vendor_verifications(vendor_id: int, db: Session = Depends(db_session)) -> dict:
    vendor = db.get(m.Vendor, vendor_id)
    if vendor is None:
        raise HTTPException(404, "Vendor not found")
    return {"summary": gv.summary(db, vendor), "history": gv.history(db, vendor_id)}


@router.post("/vendors/{vendor_id}/gst-verifications")
def record_verification(vendor_id: int, body: VerificationIn, db: Session = Depends(db_session),
                        user: m.User = Depends(current_user)) -> dict:
    try:
        gv.record(db, user, vendor_id, body.result, body.legal_name_seen, body.note, body.corrects_id)
        db.commit()
    except ReviewError as exc:
        db.rollback()
        raise http_error(exc) from exc
    return vendor_verifications(vendor_id, db)


@router.post("/invoices/{invoice_id}/gst-verification-request")
def request_verification(invoice_id: int, body: RequestIn, db: Session = Depends(db_session),
                         user: m.User = Depends(current_user)) -> dict:
    try:
        item = gv.request(db, user, invoice_id, body.note)
        db.commit()
    except ReviewError as exc:
        db.rollback()
        raise http_error(exc) from exc
    return {"review_item_id": item.id, "assigned_role": item.assigned_role, "status": item.status}
