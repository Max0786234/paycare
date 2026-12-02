"""CSV export of approved invoices, in a flat layout an ERP or accounting system can import.

This is a file export, not an ERP integration: nothing is posted anywhere and no invoice state
changes. Exporting is read-only and repeatable; `paycare_ref` is the stable key an importing
system should use to avoid posting the same invoice twice. Every export is written to the audit log.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.workflow.audit import audit
from paycare.workflow.review import ReviewError

EXPORT_ROLES = {"ap_executive", "finance_manager"}

COLUMNS = [
    "paycare_ref", "vendor_code", "vendor_legal_name", "vendor_gstin", "invoice_number", "invoice_date",
    "po_number", "currency", "subtotal", "tax_total", "total", "payment_due_date",
    "approved_by", "approved_role", "approved_at", "approval_comment", "run_id", "policy_version",
]

# Text that a spreadsheet would execute as a formula (CSV injection). Vendor names and invoice
# numbers come from supplier PDFs, so they are untrusted.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return f"{v:.2f}"
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(v, date):
        return v.isoformat()
    s = str(v)
    return "'" + s if s.startswith(_FORMULA_START) else s


def approved_rows(db: Session) -> list[list[str]]:
    invoices = db.scalars(
        select(m.Invoice).where(m.Invoice.status == "APPROVED").order_by(m.Invoice.internal_ref)
    ).all()
    rows: list[list[str]] = []
    for inv in invoices:
        appr = db.scalars(
            select(m.Approval)
            .where(m.Approval.invoice_id == inv.id, m.Approval.action == "approve")
            .order_by(m.Approval.created_at.desc(), m.Approval.id.desc())
        ).first()
        vendor = db.get(m.Vendor, inv.vendor_id) if inv.vendor_id else None
        po = db.get(m.PurchaseOrder, inv.po_id) if inv.po_id else None
        user = db.get(m.User, appr.user_id) if appr else None
        run = db.get(m.ProcessingRun, appr.run_id) if appr else None
        policy = db.get(m.PolicyVersion, run.policy_version_id) if run else None
        due = None
        if inv.invoice_date and vendor:
            due = date.fromordinal(inv.invoice_date.toordinal() + vendor.payment_terms_days)
        rows.append([_cell(x) for x in [
            inv.internal_ref,
            vendor.vendor_code if vendor else None,
            vendor.legal_name if vendor else inv.vendor_name_raw,
            vendor.gstin if vendor else inv.vendor_gstin_raw,
            inv.invoice_number, inv.invoice_date,
            po.po_number if po else None,
            # Printed currency, else the matched PO's (master data; CURRENCY_MISMATCH guards conflicts)
            inv.currency or (po.currency if po else None), inv.subtotal, inv.tax_total, inv.total, due,
            user.name if user else None, user.role if user else None,
            appr.created_at if appr else None, appr.comment if appr else None,
            appr.run_id if appr else None, policy.version if policy else None,
        ]])
    return rows


def export_approved_csv(db: Session, user: m.User) -> tuple[str, int]:
    if user.role not in EXPORT_ROLES:
        raise ReviewError("Only AP Executives and Finance Managers can export approved invoices.", 403)
    rows = approved_rows(db)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(COLUMNS)
    w.writerows(rows)
    audit(db, user, "export", None, "approved_invoices_exported",
          after={"format": "csv", "rows": len(rows), "refs": [r[0] for r in rows]})
    return buf.getvalue(), len(rows)
