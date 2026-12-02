"""Manual GST-portal verification of vendor GSTINs (official route; no API, no third party).

Accountability:
- Procurement maintains the vendor master, so ONLY Procurement records verifications. AP, who pays
  vendors, cannot mark them verified (segregation of duties).
- AP Executive / Finance Manager can REQUEST a verification; the request becomes a Procurement task.
- Records are append-only. A mistake is corrected by a NEW record that points to the old one; both
  stay visible and the latest applies.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.workflow.audit import audit
from paycare.workflow.orchestrator import GST_REQUEST_CATEGORY
from paycare.workflow.review import ReviewError, active_policy

PORTAL_URL = "https://services.gst.gov.in/services/searchtp"
RECORDER_ROLES = {"procurement"}
REQUESTER_ROLES = {"ap_executive", "finance_manager"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _vendor(db: Session, vendor_id: int) -> m.Vendor:
    v = db.get(m.Vendor, vendor_id)
    if v is None:
        raise ReviewError("Vendor not found", 404)
    if not v.gstin:
        raise ReviewError("This vendor has no GSTIN in the master, so there is nothing to verify.")
    return v


def record(db: Session, user: m.User, vendor_id: int, result: str, legal_name_seen: str | None,
           note: str | None, corrects_id: int | None = None) -> m.GstinVerification:
    if user.role not in RECORDER_ROLES:
        raise ReviewError("Only Procurement records GST-portal verifications (they maintain the vendor master).", 403)
    v = _vendor(db, vendor_id)
    if result not in m.GSTIN_PORTAL_RESULTS:
        raise ReviewError(f"Result must be one of {', '.join(m.GSTIN_PORTAL_RESULTS)}.")
    legal_name_seen = (legal_name_seen or "").strip() or None
    if result == "ACTIVE" and not legal_name_seen:
        raise ReviewError("Enter the legal name exactly as the GST portal shows it.")
    if corrects_id is not None:
        old = db.get(m.GstinVerification, corrects_id)
        if old is None or old.gstin != v.gstin:
            raise ReviewError("The record being corrected does not belong to this vendor's GSTIN.")
        if not (note or "").strip():
            raise ReviewError("Explain what is being corrected.")
    row = m.GstinVerification(vendor_id=v.id, gstin=v.gstin, result=result, legal_name_seen=legal_name_seen,
                              note=(note or "").strip() or None, checked_by_user_id=user.id, corrects_id=corrects_id)
    db.add(row)
    db.flush()
    resolved = []
    for item, inv in db.execute(select(m.ReviewItem, m.Invoice).join(m.Invoice)
                                .where(m.Invoice.vendor_id == v.id, m.ReviewItem.category == GST_REQUEST_CATEGORY,
                                       m.ReviewItem.status.in_(("open", "info_requested")))):
        item.status, item.resolved_at = "resolved", _now()
        item.resolution_note = f"GST portal check recorded by {user.name}: {result}"
        resolved.append(inv.internal_ref)
    audit(db, user, "vendor", v.id, "gstin_verified_on_portal",
          after={"gstin": v.gstin, "result": result, "legal_name_seen": legal_name_seen, "note": row.note,
                 "corrects_id": corrects_id, "source": "GST portal (manual)", "requests_resolved": resolved})
    db.flush()
    return row


def request(db: Session, user: m.User, invoice_id: int, note: str | None) -> m.ReviewItem:
    if user.role not in REQUESTER_ROLES:
        raise ReviewError("Only AP Executive or Finance Manager can request a GST verification.", 403)
    inv = db.get(m.Invoice, invoice_id)
    if inv is None:
        raise ReviewError("Invoice not found", 404)
    if inv.vendor_id is None or inv.latest_run_id is None:
        raise ReviewError("The vendor of this invoice has not been identified yet.")
    _vendor(db, inv.vendor_id)
    existing = db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == invoice_id,
                                                     m.ReviewItem.category == GST_REQUEST_CATEGORY,
                                                     m.ReviewItem.status.in_(("open", "info_requested")))).first()
    if existing is not None:
        return existing
    item = m.ReviewItem(invoice_id=invoice_id, run_id=inv.latest_run_id, kind="exception",
                        category=GST_REQUEST_CATEGORY, priority="medium", assigned_role="procurement",
                        resolution_note=None)
    db.add(item)
    db.flush()
    audit(db, user, "invoice", invoice_id, "gst_verification_requested",
          after={"vendor_id": inv.vendor_id, "note": (note or "").strip() or None, "review_item_id": item.id})
    return item


def history(db: Session, vendor_id: int) -> list[dict]:
    rows = db.execute(select(m.GstinVerification, m.User).join(m.User, m.User.id == m.GstinVerification.checked_by_user_id)
                      .where(m.GstinVerification.vendor_id == vendor_id)
                      .order_by(m.GstinVerification.checked_at.desc(), m.GstinVerification.id.desc())).all()
    return [{"id": v.id, "gstin": v.gstin, "result": v.result, "legal_name_seen": v.legal_name_seen, "note": v.note,
             "checked_by": {"name": u.name, "role": u.role}, "checked_at": v.checked_at.isoformat(),
             "corrects_id": v.corrects_id, "source": "GST portal (manual check)"} for v, u in rows]


def summary(db: Session, vendor: m.Vendor | None) -> dict | None:
    """Current state for display: latest record and whether it is still within the policy window."""
    if vendor is None:
        return None
    _, policy = active_policy(db)
    hist = history(db, vendor.id) if vendor.gstin else []
    latest = hist[0] if hist else None
    age = (_now() - datetime.fromisoformat(latest["checked_at"])).days if latest else None
    open_requests = db.scalar(select(m.ReviewItem.id).join(m.Invoice).where(
        m.Invoice.vendor_id == vendor.id, m.ReviewItem.category == GST_REQUEST_CATEGORY,
        m.ReviewItem.status.in_(("open", "info_requested"))).limit(1)) is not None
    return {"vendor_id": vendor.id, "gstin": vendor.gstin, "legal_name": vendor.legal_name, "latest": latest,
            "age_days": age, "max_age_days": policy.gst_verification_max_age_days,
            "expired": age is not None and age > policy.gst_verification_max_age_days,
            "request_open": open_requests, "portal_url": PORTAL_URL, "history_count": len(hist)}
