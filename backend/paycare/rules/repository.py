"""Read-only data access contract for the rules engine, plus an in-memory implementation.

The in-memory repository is built from the seed world and keeps its own invoice/reservation
state. It is used by the rules tests and the scenario simulator. The SQL implementation (Phase 5)
must honour the same semantics (docs/01-ARCHITECTURE.md §5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from paycare.domain.gst import normalize_gstin
from paycare.domain.normalize import normalize_name
from paycare.rules.types import (
    CompanyRecord,
    GstinVerificationRecord,
    UomConversionRecord,
    LinePosition,
    POLineRecord,
    PORecord,
    PriorInvoice,
    VendorRecord,
)

ZERO = Decimal("0")


class Repository(Protocol):
    def company(self) -> CompanyRecord: ...
    def vendors(self) -> list[VendorRecord]: ...
    def vendor_by_id(self, vendor_id: int) -> VendorRecord | None: ...
    def po_by_number(self, po_number: str) -> PORecord | None: ...
    def open_pos_for_vendor(self, vendor_id: int) -> list[PORecord]: ...
    def line_position(self, po_line_id: int, exclude_invoice_id: int | None) -> LinePosition: ...
    def prior_invoices_for_vendor(self, vendor_id: int, exclude_invoice_id: int | None) -> list[PriorInvoice]: ...
    def latest_gstin_verification(self, gstin: str) -> GstinVerificationRecord | None: ...
    def uom_conversions(self, item_code: str | None) -> list[UomConversionRecord]: ...


@dataclass
class _Reservation:
    po_line_id: int
    invoice_id: int
    qty: Decimal
    state: str = "RESERVED"
    release_reason: str | None = None


@dataclass
class InMemoryRepository:
    _company: CompanyRecord
    _vendors: dict[int, VendorRecord]
    _pos: dict[str, PORecord]
    _received: dict[int, Decimal]  # po_line_id -> received net of rejections
    _grns: dict[int, tuple[str, ...]]
    invoices: dict[int, PriorInvoice] = field(default_factory=dict)
    reservations: list[_Reservation] = field(default_factory=list)
    gstin_verifications: dict[str, GstinVerificationRecord] = field(default_factory=dict)
    conversions: list[UomConversionRecord] = field(default_factory=list)

    # -- Repository protocol ---------------------------------------------------------
    def company(self) -> CompanyRecord:
        return self._company

    def vendors(self) -> list[VendorRecord]:
        return list(self._vendors.values())

    def vendor_by_id(self, vendor_id: int) -> VendorRecord | None:
        return self._vendors.get(vendor_id)

    def po_by_number(self, po_number: str) -> PORecord | None:
        return self._pos.get(po_number)

    def open_pos_for_vendor(self, vendor_id: int) -> list[PORecord]:
        return sorted((p for p in self._pos.values() if p.vendor_id == vendor_id and p.status == "open"),
                      key=lambda p: p.po_number)

    def line_position(self, po_line_id: int, exclude_invoice_id: int | None) -> LinePosition:
        line = next(ln for p in self._pos.values() for ln in p.lines if ln.id == po_line_id)
        consumed = sum((r.qty for r in self.reservations if r.po_line_id == po_line_id and r.state == "CONSUMED"), ZERO)
        reserved = sum((r.qty for r in self.reservations if r.po_line_id == po_line_id and r.state == "RESERVED"
                        and r.invoice_id != exclude_invoice_id), ZERO)
        return LinePosition(line.qty_ordered, self._received.get(po_line_id, ZERO), consumed, reserved,
                            self._grns.get(po_line_id, ()))

    def prior_invoices_for_vendor(self, vendor_id: int, exclude_invoice_id: int | None) -> list[PriorInvoice]:
        return [i for i in self.invoices.values() if i.vendor_id == vendor_id and i.invoice_id != exclude_invoice_id]

    def latest_gstin_verification(self, gstin: str) -> GstinVerificationRecord | None:
        return self.gstin_verifications.get(gstin)

    def uom_conversions(self, item_code: str | None) -> list[UomConversionRecord]:
        return [c for c in self.conversions if c.item_code is None or c.item_code == item_code]

    # -- construction ----------------------------------------------------------------
    @classmethod
    def from_seed(cls) -> InMemoryRepository:
        from paycare.seed import data

        gstins = data.vendor_gstins()
        vendors: dict[int, VendorRecord] = {}
        code_to_id: dict[str, int] = {}
        for n, spec in enumerate(data.VENDORS, start=1):
            vendors[n] = VendorRecord(
                id=n, code=spec.code, legal_name=spec.legal_name, normalized_name=normalize_name(spec.legal_name),
                aliases=tuple(normalize_name(a) for a in spec.aliases), gstin=normalize_gstin(gstins[spec.code]),
                state_code=spec.state_code, status=spec.status,
            )
            code_to_id[spec.code] = n
        pos: dict[str, PORecord] = {}
        received: dict[int, Decimal] = {}
        grns: dict[int, tuple[str, ...]] = {}
        line_id = 0
        for p_id, spec in enumerate(data.all_pos(), start=1):
            lines = []
            by_no: dict[int, int] = {}
            for ln in spec.lines:
                line_id += 1
                by_no[ln.line_no] = line_id
                lines.append(POLineRecord(
                    id=line_id, line_no=ln.line_no, item_code=ln.item_code, description=ln.item.description,
                    uom=ln.item.uom, qty_ordered=ln.qty, unit_price=ln.unit_price, tax_rate=ln.item.rate,
                    requires_grn=False if ln.item.service else spec.requires_grn,
                ))
            for g in spec.grns:
                for ln_no, qty in g.qty_by_line.items():
                    lid = by_no[ln_no]
                    received[lid] = received.get(lid, ZERO) + qty - g.rejected_by_line.get(ln_no, ZERO)
                    grns[lid] = grns.get(lid, ()) + (g.grn_number,)
            pos[spec.po_number] = PORecord(
                id=p_id, po_number=spec.po_number, vendor_id=code_to_id[spec.vendor_code], po_date=spec.po_date,
                status=spec.status, currency="INR", requires_grn=spec.requires_grn, lines=tuple(lines),
            )
        company = CompanyRecord(data.COMPANY["legal_name"], data.COMPANY["gstin"], data.COMPANY["state_code"])
        conversions = [UomConversionRecord(c["item_code"], c["from_uom"], c["to_uom"], c["factor"], c["note"])
                       for c in data.UOM_CONVERSIONS]
        return cls(company, vendors, pos, received, grns, conversions=conversions)
