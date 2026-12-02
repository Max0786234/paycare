"""SQL implementation of the rules Repository (same semantics as InMemoryRepository)."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from paycare.db import models as m
from paycare.domain.gst import normalize_gstin
from paycare.rules.types import (
    CompanyRecord,
    GstinVerificationRecord,
    LinePosition,
    POLineRecord,
    PORecord,
    PriorInvoice,
    UomConversionRecord,
    VendorRecord,
)

ZERO = Decimal("0")


def _vendor(v: m.Vendor) -> VendorRecord:
    return VendorRecord(v.id, v.vendor_code, v.legal_name, v.normalized_name,
                        tuple(a.normalized_alias for a in v.aliases), normalize_gstin(v.gstin), v.state_code, v.status)


def _po(p: m.PurchaseOrder) -> PORecord:
    return PORecord(
        p.id, p.po_number, p.vendor_id, p.po_date, p.status, p.currency, p.requires_grn,
        tuple(POLineRecord(ln.id, ln.line_no, ln.item_code, ln.description, ln.uom, ln.qty_ordered, ln.unit_price,
                           ln.tax_rate, p.requires_grn if ln.requires_grn is None else ln.requires_grn)
              for ln in p.lines))


class SqlRepository:
    def __init__(self, db: Session):
        self.db = db
        self._vendors: list[VendorRecord] | None = None

    def company(self) -> CompanyRecord:
        c = self.db.scalars(select(m.Company)).one()
        return CompanyRecord(c.legal_name, c.gstin, c.state_code)

    def vendors(self) -> list[VendorRecord]:
        if self._vendors is None:
            rows = self.db.scalars(select(m.Vendor).options(selectinload(m.Vendor.aliases)).order_by(m.Vendor.id))
            self._vendors = [_vendor(v) for v in rows]
        return self._vendors

    def vendor_by_id(self, vendor_id: int) -> VendorRecord | None:
        return next((v for v in self.vendors() if v.id == vendor_id), None)

    def po_by_number(self, po_number: str) -> PORecord | None:
        p = self.db.scalars(select(m.PurchaseOrder).options(selectinload(m.PurchaseOrder.lines))
                            .where(m.PurchaseOrder.po_number == po_number)).first()
        return _po(p) if p else None

    def open_pos_for_vendor(self, vendor_id: int) -> list[PORecord]:
        rows = self.db.scalars(select(m.PurchaseOrder).options(selectinload(m.PurchaseOrder.lines))
                               .where(m.PurchaseOrder.vendor_id == vendor_id, m.PurchaseOrder.status == "open")
                               .order_by(m.PurchaseOrder.po_number))
        return [_po(p) for p in rows]

    def line_position(self, po_line_id: int, exclude_invoice_id: int | None) -> LinePosition:
        ordered = self.db.scalar(select(m.POLine.qty_ordered).where(m.POLine.id == po_line_id))
        received = self.db.scalar(select(func.coalesce(func.sum(m.GRNLine.qty_received - m.GRNLine.qty_rejected), 0))
                                  .where(m.GRNLine.po_line_id == po_line_id))
        grns = tuple(self.db.scalars(select(m.GoodsReceipt.grn_number).join(m.GRNLine)
                                     .where(m.GRNLine.po_line_id == po_line_id).order_by(m.GoodsReceipt.grn_number)))
        R = m.POLineReservation
        consumed = self.db.scalar(select(func.coalesce(func.sum(R.qty), 0))
                                  .where(R.po_line_id == po_line_id, R.state == "CONSUMED"))
        q = select(func.coalesce(func.sum(R.qty), 0)).where(R.po_line_id == po_line_id, R.state == "RESERVED")
        if exclude_invoice_id is not None:
            q = q.where(R.invoice_id != exclude_invoice_id)
        reserved = self.db.scalar(q)
        return LinePosition(Decimal(ordered), Decimal(received), Decimal(consumed), Decimal(reserved), grns)

    def prior_invoices_for_vendor(self, vendor_id: int, exclude_invoice_id: int | None) -> list[PriorInvoice]:
        q = select(m.Invoice).where(m.Invoice.vendor_id == vendor_id)
        if exclude_invoice_id is not None:
            q = q.where(m.Invoice.id != exclude_invoice_id)
        return [PriorInvoice(i.id, i.internal_ref, i.vendor_id, i.invoice_number, i.invoice_number_norm,
                             i.invoice_date, i.total if i.total is not None else i.subtotal, i.status)
                for i in self.db.scalars(q)]

    def uom_conversions(self, item_code: str | None) -> list[UomConversionRecord]:
        rows = self.db.scalars(select(m.UomConversion).where(
            (m.UomConversion.item_code.is_(None)) | (m.UomConversion.item_code == item_code)))
        return [UomConversionRecord(r.item_code, r.from_uom, r.to_uom, r.factor, r.note) for r in rows]

    def latest_gstin_verification(self, gstin: str) -> GstinVerificationRecord | None:
        row = self.db.execute(
            select(m.GstinVerification, m.User.name).join(m.User, m.User.id == m.GstinVerification.checked_by_user_id)
            .where(m.GstinVerification.gstin == gstin)
            .order_by(m.GstinVerification.checked_at.desc(), m.GstinVerification.id.desc())).first()
        if row is None:
            return None
        v, name = row
        return GstinVerificationRecord(v.gstin, v.result, v.legal_name_seen, name, v.checked_at)
