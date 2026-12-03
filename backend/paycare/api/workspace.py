"""Review queue, procurement data, policy, audit log, dashboard."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from statistics import median

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from paycare.api.deps import current_user, db_session, http_error, ser, user_dict
from paycare.api.views import age_hours, invoice_row
from paycare.db import models as m
from paycare.policy import CHECK_CATALOG, Policy
from paycare.workflow import gst_verification, policy_service, review
from paycare.workflow.orchestrator import GST_REQUEST_CATEGORY
from paycare.workflow.review import ReviewError

router = APIRouter(prefix="/api", tags=["workspace"])

TABS = {"authorisation": ("AWAITING_AUTHORISATION",), "review": ("NEEDS_REVIEW",), "blocked": ("BLOCKED",)}


# --- review queue -------------------------------------------------------------------------
@router.get("/review-queue")
def review_queue(tab: str = "authorisation", db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    if tab not in TABS:
        raise HTTPException(400, "tab must be authorisation | review | blocked")
    rows = db.execute(
        select(m.Invoice, m.Document, m.Vendor, m.ProcessingRun)
        .join(m.Document, m.Document.id == m.Invoice.document_id)
        .outerjoin(m.Vendor, m.Vendor.id == m.Invoice.vendor_id)
        .outerjoin(m.ProcessingRun, m.ProcessingRun.id == m.Invoice.latest_run_id)
        .where(m.Invoice.status.in_(TABS[tab])).order_by(m.Invoice.id)).all()
    items = []
    for inv, doc, vendor, run in rows:
        open_items = db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == inv.id,
                                                           m.ReviewItem.status.in_(("open", "info_requested")))
                                .order_by(m.ReviewItem.id.desc())).all()
        item = next((i for i in open_items if i.category != GST_REQUEST_CATEGORY), None)
        gst_requested = any(i.category == GST_REQUEST_CATEGORY for i in open_items)
        comment_count = db.scalar(select(func.count()).select_from(m.ReviewComment).where(
            m.ReviewComment.review_item_id.in_([i.id for i in open_items]))) if open_items else 0
        oldest_res = db.scalar(select(func.min(m.POLineReservation.created_at)).where(
            m.POLineReservation.invoice_id == inv.id, m.POLineReservation.state == "RESERVED"))
        codes = [c for c in db.scalars(select(m.CheckResult.check_code).where(
            m.CheckResult.run_id == inv.latest_run_id, m.CheckResult.status.in_(("FAIL", "WARN")),
            m.CheckResult.severity.in_(("review", "block"))))] if inv.latest_run_id else []
        items.append(invoice_row(inv, doc, vendor, run) | {
            "review_item": None if not item else {"id": item.id, "category": item.category, "priority": item.priority,
                                                   "assigned_role": item.assigned_role, "status": item.status},
            "issue_codes": sorted(set(codes)), "age_hours": age_hours(doc.received_at),
            "reservation_age_hours": age_hours(oldest_res), "assigned_to_me": bool(item and item.assigned_role == user.role),
            "gst_verification_requested": gst_requested, "comment_count": comment_count, "gst_registration_status": inv.gst_registration_status})
    counts = {k: db.scalar(select(func.count()).select_from(m.Invoice).where(m.Invoice.status.in_(v))) for k, v in TABS.items()}
    return {"tab": tab, "counts": counts, "items": items}


# --- procurement --------------------------------------------------------------------------
@router.get("/procurement/vendors")
def vendors(db: Session = Depends(db_session)) -> list[dict]:
    po_counts = dict(db.execute(select(m.PurchaseOrder.vendor_id, func.count()).group_by(m.PurchaseOrder.vendor_id)).all())
    inv_counts = dict(db.execute(select(m.Invoice.vendor_id, func.count()).group_by(m.Invoice.vendor_id)).all())
    out = []
    for v in db.scalars(select(m.Vendor).options(selectinload(m.Vendor.aliases)).order_by(m.Vendor.vendor_code)):
        gst = gst_verification.summary(db, v)
        out.append({"id": v.id, "code": v.vendor_code, "legal_name": v.legal_name, "gstin": v.gstin,
                    "gstin_note": "Format/checksum valid (offline). Registration: see GST portal checks.",
                    "gst": gst,
                    "state_code": v.state_code, "status": v.status, "aliases": [a.alias for a in v.aliases],
                    "payment_terms_days": v.payment_terms_days, "email": v.email,
                    "po_count": po_counts.get(v.id, 0), "invoice_count": inv_counts.get(v.id, 0)})
    return out


def _positions(db: Session, po_id: int) -> dict[int, dict]:
    rows = db.execute(text("SELECT * FROM po_line_position WHERE po_id = :id"), {"id": po_id}).mappings().all()
    return {r["po_line_id"]: {k: ser(v) for k, v in r.items()} for r in rows}


@router.get("/procurement/purchase-orders")
def purchase_orders(q: str | None = None, status: str | None = None, vendor: str | None = None,
                    db: Session = Depends(db_session)) -> list[dict]:
    stmt = select(m.PurchaseOrder, m.Vendor).join(m.Vendor)
    if status:
        stmt = stmt.where(m.PurchaseOrder.status == status)
    if vendor:
        stmt = stmt.where(m.Vendor.vendor_code == vendor)
    if q:
        stmt = stmt.where(m.PurchaseOrder.po_number.ilike(f"%{q}%") | m.Vendor.legal_name.ilike(f"%{q}%"))
    agg = {r.po_id: r for r in db.execute(text(
        "SELECT po_id, sum(qty_ordered) ordered, sum(qty_received) received, sum(qty_consumed) consumed, "
        "sum(qty_reserved) reserved FROM po_line_position GROUP BY po_id")).all()}
    out = []
    for po, v in db.execute(stmt.order_by(m.PurchaseOrder.po_number.desc())).all():
        a = agg.get(po.id)
        out.append({"po_number": po.po_number, "vendor_code": v.vendor_code, "vendor_name": v.legal_name,
                    "po_date": ser(po.po_date), "status": po.status, "requires_grn": po.requires_grn,
                    "total": ser(po.total), "qty_ordered": ser(a.ordered) if a else None,
                    "qty_received": ser(a.received) if a else None, "qty_invoiced": ser(a.consumed) if a else None,
                    "qty_reserved": ser(a.reserved) if a else None})
    return out


@router.get("/procurement/purchase-orders/{po_number}")
def purchase_order(po_number: str, db: Session = Depends(db_session)) -> dict:
    po = db.scalars(select(m.PurchaseOrder).options(selectinload(m.PurchaseOrder.lines))
                    .where(m.PurchaseOrder.po_number == po_number)).first()
    if po is None:
        raise HTTPException(404, "PO not found")
    vendor = db.get(m.Vendor, po.vendor_id)
    pos = _positions(db, po.id)
    grns = db.scalars(select(m.GoodsReceipt).options(selectinload(m.GoodsReceipt.lines)).where(m.GoodsReceipt.po_id == po.id)
                      .order_by(m.GoodsReceipt.received_date)).all()
    line_no = {ln.id: ln.line_no for ln in po.lines}
    invoices = db.execute(select(m.Invoice, m.Document, m.Vendor, m.ProcessingRun)
                          .join(m.Document, m.Document.id == m.Invoice.document_id)
                          .outerjoin(m.Vendor, m.Vendor.id == m.Invoice.vendor_id)
                          .outerjoin(m.ProcessingRun, m.ProcessingRun.id == m.Invoice.latest_run_id)
                          .where(m.Invoice.po_id == po.id).order_by(m.Invoice.id)).all()
    return {"po_number": po.po_number, "vendor": {"code": vendor.vendor_code, "name": vendor.legal_name},
            "po_date": ser(po.po_date), "status": po.status, "requires_grn": po.requires_grn, "notes": po.notes,
            "subtotal": ser(po.subtotal), "tax_total": ser(po.tax_total), "total": ser(po.total),
            "lines": [{"line_no": ln.line_no, "item_code": ln.item_code, "description": ln.description, "uom": ln.uom,
                       "unit_price": ser(ln.unit_price), "tax_rate": ser(ln.tax_rate)} | pos.get(ln.id, {}) for ln in po.lines],
            "goods_receipts": [{"grn_number": g.grn_number, "received_date": ser(g.received_date),
                                "lines": [{"po_line_no": line_no[gl.po_line_id], "qty_received": ser(gl.qty_received),
                                           "qty_rejected": ser(gl.qty_rejected)} for gl in g.lines]} for g in grns],
            "invoices": [invoice_row(i, d, v, r) for i, d, v, r in invoices]}


@router.get("/procurement/goods-receipts")
def goods_receipts(db: Session = Depends(db_session)) -> list[dict]:
    # Explicit ON clauses: with three entities SQLAlchemy cannot infer which side Vendor joins from
    # (this raised InvalidRequestError and the tab showed an empty table).
    rows = db.execute(select(m.GoodsReceipt, m.PurchaseOrder, m.Vendor)
                      .join(m.PurchaseOrder, m.PurchaseOrder.id == m.GoodsReceipt.po_id)
                      .join(m.Vendor, m.Vendor.id == m.PurchaseOrder.vendor_id)
                      .order_by(m.GoodsReceipt.received_date.desc(), m.GoodsReceipt.grn_number)).all()
    totals = {gid: (rec, rej) for gid, rec, rej in db.execute(
        select(m.GRNLine.grn_id, func.sum(m.GRNLine.qty_received), func.sum(m.GRNLine.qty_rejected))
        .group_by(m.GRNLine.grn_id)).all()}
    return [{"grn_number": g.grn_number, "po_number": po.po_number, "vendor_name": v.legal_name,
             "received_date": ser(g.received_date), "qty_received": ser(totals.get(g.id, (None, None))[0]),
             "qty_rejected": ser(totals.get(g.id, (None, None))[1])} for g, po, v in rows]


# --- policy -----------------------------------------------------------------------------------
class PolicyChange(BaseModel):
    changes: dict
    note: str | None = None


def _policy_view(row: m.PolicyVersion, db: Session) -> dict:
    by = db.get(m.User, row.created_by_user_id) if row.created_by_user_id else None
    return {"version": row.version, "is_active": row.is_active, "note": row.note, "created_at": ser(row.created_at),
            "created_by": user_dict(by), "config": Policy.model_validate(row.config).model_dump(mode="json")}


@router.get("/policy/active")
def active_policy(db: Session = Depends(db_session)) -> dict:
    row = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.is_active)).first()
    if row is None:
        from paycare.policy import DEFAULT_POLICY
        return {"version": None, "source": "built-in default", "config": DEFAULT_POLICY.model_dump(mode="json")}
    return _policy_view(row, db) | {"source": "database"}


@router.get("/policy/versions")
def policy_versions(db: Session = Depends(db_session)) -> list[dict]:
    return [_policy_view(r, db) for r in db.scalars(select(m.PolicyVersion).order_by(m.PolicyVersion.version.desc()))]


@router.get("/policy/catalog")
def policy_catalog() -> list[dict]:
    return [c.model_dump() for c in CHECK_CATALOG.values()]


@router.post("/policy/versions")
def create_policy(body: PolicyChange, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    try:
        row = policy_service.create_version(db, user, body.changes, body.note)
        db.commit()
    except ReviewError as exc:
        db.rollback()
        raise http_error(exc) from exc
    return _policy_view(row, db)


@router.post("/policy/versions/{version}/activate")
def activate_policy(version: int, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    try:
        row = policy_service.activate(db, user, version)
        db.commit()
    except ReviewError as exc:
        db.rollback()
        raise http_error(exc) from exc
    return _policy_view(row, db)


# --- audit ------------------------------------------------------------------------------------
@router.get("/audit")
def audit_log(entity_type: str | None = None, entity_id: int | None = None, action: str | None = None,
              limit: int = Query(200, le=1000), offset: int = 0, db: Session = Depends(db_session)) -> dict:
    stmt = select(m.AuditLog)
    if entity_type:
        stmt = stmt.where(m.AuditLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(m.AuditLog.entity_id == entity_id)
    if action:
        stmt = stmt.where(m.AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(m.AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [{"id": a.id, "at": ser(a.at), "actor": a.actor_label, "entity_type": a.entity_type,
                                       "entity_id": a.entity_id, "action": a.action, "before": a.before, "after": a.after,
                                       "run_id": a.run_id} for a in rows]}


# --- dashboard --------------------------------------------------------------------------------
@router.get("/dashboard")
def dashboard(db: Session = Depends(db_session)) -> dict:
    status_counts = dict(db.execute(select(m.Invoice.status, func.count()).group_by(m.Invoice.status)).all())
    total_invoices = sum(status_counts.values())
    awaiting_value = db.scalar(select(func.coalesce(func.sum(m.Invoice.total), 0))
                               .where(m.Invoice.status == "AWAITING_AUTHORISATION"))
    review_value = db.scalar(select(func.coalesce(func.sum(m.Invoice.total), 0))
                             .where(m.Invoice.status.in_(("NEEDS_REVIEW", "BLOCKED"))))
    runs = db.scalars(select(m.ProcessingRun).where(m.ProcessingRun.status.in_(("completed", "failed", "interrupted")))).all()
    durations = [(r.finished_at - r.started_at).total_seconds() for r in runs
                 if r.status == "completed" and r.started_at and r.finished_at]
    # touchless: first completed run approved-for-authorisation and no human corrections
    first_runs: dict[int, m.ProcessingRun] = {}
    for r in sorted(runs, key=lambda r: (r.invoice_id, r.run_no)):
        if r.status == "completed" and r.invoice_id not in first_runs:
            first_runs[r.invoice_id] = r
    corrected = set(db.scalars(select(m.FieldCorrection.invoice_id).distinct()))
    touchless = sum(1 for iid, r in first_runs.items() if r.outcome == "APPROVED_FOR_AUTHORISATION" and iid not in corrected)
    # issues on latest runs
    latest_ids = [i for i in db.scalars(select(m.Invoice.latest_run_id).where(m.Invoice.latest_run_id.isnot(None)))]
    issue_rows = db.execute(select(m.CheckResult.check_code, m.Invoice.vendor_id).join(
        m.Invoice, m.Invoice.latest_run_id == m.CheckResult.run_id).where(
        m.CheckResult.run_id.in_(latest_ids), m.CheckResult.status.in_(("FAIL", "WARN")),
        m.CheckResult.severity.in_(("review", "block"))).distinct()).all() if latest_ids else []
    by_code = Counter(code for code, _ in issue_rows)
    vendor_names = dict(db.execute(select(m.Vendor.id, m.Vendor.legal_name)).all())
    by_vendor = Counter(vendor_names.get(v, "Unidentified vendor") for _, v in issue_rows)
    daily = db.execute(text(
        "SELECT date_trunc('day', r.finished_at)::date d, r.outcome, count(*) FROM processing_runs r "
        "WHERE r.status = 'completed' GROUP BY 1, 2 ORDER BY 1")).all()
    recent = db.execute(select(m.ProcessingRun, m.Invoice).join(m.Invoice, m.Invoice.id == m.ProcessingRun.invoice_id)
                        .order_by(m.ProcessingRun.id.desc()).limit(12)).all()
    priority = db.execute(select(m.ReviewItem, m.Invoice).join(m.Invoice).where(
        m.ReviewItem.status.in_(("open", "info_requested")), m.ReviewItem.kind == "exception")
        .order_by(m.ReviewItem.priority.desc(), m.ReviewItem.id).limit(8)).all()
    return {
        "kpis": {
            "invoices_total": total_invoices,
            "processed": len(first_runs),
            "awaiting_authorisation": status_counts.get("AWAITING_AUTHORISATION", 0),
            "needs_review": status_counts.get("NEEDS_REVIEW", 0),
            "blocked": status_counts.get("BLOCKED", 0),
            "approved": status_counts.get("APPROVED", 0),
            "rejected": status_counts.get("REJECTED", 0),
            "in_progress": status_counts.get("PROCESSING", 0) + status_counts.get("RECEIVED", 0),
            "value_awaiting_authorisation": ser(Decimal(awaiting_value)),
            "value_under_review": ser(Decimal(review_value)),
            "touchless_rate": round(touchless / len(first_runs), 3) if first_runs else None,
            "touchless_count": touchless,
            "median_processing_seconds": round(median(durations), 1) if durations else None,
            "runs_total": len(runs),
        },
        "status_counts": status_counts,
        "outcomes_by_day": [{"day": ser(d), "outcome": o, "count": c} for d, o, c in daily],
        "top_issues": [{"code": c, "description": CHECK_CATALOG[c].description, "count": n} for c, n in by_code.most_common(8)],
        "issues_by_vendor": [{"vendor": v, "count": n} for v, n in by_vendor.most_common(8)],
        "recent_runs": [{"run_id": r.id, "invoice_id": i.id, "internal_ref": i.internal_ref, "run_no": r.run_no,
                         "trigger": r.trigger, "status": r.status, "outcome": r.outcome, "finished_at": ser(r.finished_at),
                         "vendor": i.vendor_name_raw, "total": ser(i.total)} for r, i in recent],
        "priority_actions": [{"invoice_id": i.id, "internal_ref": i.internal_ref, "category": it.category,
                              "priority": it.priority, "assigned_role": it.assigned_role, "status": it.status,
                              "total": ser(i.total)} for it, i in priority],
    }


@router.get("/users")
def users(db: Session = Depends(db_session)) -> list[dict]:
    out = []
    for u in db.scalars(select(m.User).order_by(m.User.id)):
        limit = review.approval_limit(db, u)
        out.append(user_dict(u) | {"email": u.email, "approval_limit": ser(limit)})
    return out


@router.get("/me")
def me(user: m.User = Depends(current_user), db: Session = Depends(db_session)) -> dict:
    return user_dict(user) | {"approval_limit": ser(review.approval_limit(db, user))}
