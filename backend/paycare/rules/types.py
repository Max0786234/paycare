from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

CheckStatus = Literal["PASS", "WARN", "FAIL", "SKIP"]
Outcome = Literal["APPROVED_FOR_AUTHORISATION", "REVIEW_REQUIRED", "BLOCKED"]

VERIFIED_LEVELS = frozenset({"TEXT_LAYER_MATCH", "CROSS_CHECKED", "HUMAN_CONFIRMED"})


# ---------------------------------------------------------------------------
# Read models supplied by the repository
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class VendorRecord:
    id: int
    code: str
    legal_name: str
    normalized_name: str
    aliases: tuple[str, ...]  # normalised
    gstin: str | None
    state_code: str | None
    status: str


@dataclass(frozen=True)
class POLineRecord:
    id: int
    line_no: int
    item_code: str | None
    description: str
    uom: str
    qty_ordered: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    requires_grn: bool  # effective (line override or PO flag)


@dataclass(frozen=True)
class PORecord:
    id: int
    po_number: str
    vendor_id: int
    po_date: date
    status: str
    currency: str
    requires_grn: bool
    lines: tuple[POLineRecord, ...]


@dataclass(frozen=True)
class LinePosition:
    ordered: Decimal
    received: Decimal
    consumed: Decimal  # by any invoice (approved)
    reserved_by_others: Decimal  # RESERVED by invoices other than the one being evaluated
    grns: tuple[str, ...] = ()


@dataclass(frozen=True)
class PriorInvoice:
    invoice_id: int
    internal_ref: str
    vendor_id: int | None
    invoice_number: str | None
    invoice_number_norm: str | None
    invoice_date: date | None
    total: Decimal | None
    status: str


@dataclass(frozen=True)
class UomConversionRecord:
    """Master data: 1 ``from_uom`` = ``factor`` x ``to_uom`` (item_code None = every item)."""

    item_code: str | None
    from_uom: str
    to_uom: str
    factor: Decimal
    note: str | None = None


@dataclass(frozen=True)
class GstinVerificationRecord:
    """Latest manual GST-portal check for a GSTIN (recorded by Procurement)."""

    gstin: str
    result: str  # ACTIVE | CANCELLED | SUSPENDED | NOT_FOUND
    legal_name_seen: str | None
    checked_by: str
    checked_at: datetime


@dataclass(frozen=True)
class CompanyRecord:
    legal_name: str
    gstin: str
    state_code: str


# ---------------------------------------------------------------------------
# Engine outputs
# ---------------------------------------------------------------------------
@dataclass
class Check:
    code: str
    status: CheckStatus
    severity: str  # info | review | block  (effective only when status is WARN/FAIL)
    message: str
    expected: str | None = None
    actual: str | None = None
    variance: str | None = None
    line_no: int | None = None
    field_path: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def is_issue(self) -> bool:
        return self.status in ("WARN", "FAIL")


@dataclass
class StageResult:
    key: str
    label: str
    status: Literal["ok", "warn", "fail", "skipped"]
    summary: str
    output: dict[str, Any] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)


@dataclass
class LineMatchResult:
    invoice_line_no: int
    po_line_id: int | None
    po_line_no: int | None
    method: str  # item_code | fuzzy | unmatched
    score: Decimal | None
    effective_unit_price: Decimal | None  # pre-tax
    po_unit_price: Decimal | None
    qty: Decimal | None
    price_variance_pct: Decimal | None
    # quantity still available to invoice on the PO line at decision time (received-based for
    # GRN lines, ordered-based for two-way lines); None when not evaluated
    qty_available: Decimal | None = None


@dataclass
class ReservationRequest:
    invoice_line_no: int
    po_line_id: int
    qty: Decimal
    amount: Decimal


@dataclass
class Decision:
    outcome: Outcome
    headline: str
    reasons: list[str]
    notes: list[str]
    recommended_action: str
    routed_to_role: str | None
    amount: Decimal | None


@dataclass
class EngineResult:
    stages: list[StageResult]
    decision: Decision
    vendor: VendorRecord | None
    po: PORecord | None
    po_match: str | None  # explicit | inferred | None
    line_matches: list[LineMatchResult]
    reservations: list[ReservationRequest]

    @property
    def checks(self) -> list[Check]:
        return [c for s in self.stages for c in s.checks]

    def flagged_codes(self) -> set[str]:
        return {c.code for c in self.checks if c.is_issue}
