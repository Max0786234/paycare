"""PayCare relational schema.

Conventions
- Money: NUMERIC(18,2). Quantities: NUMERIC(14,3). Never floats.
- Enumerations are TEXT + CHECK constraints (readable in SQL, easy to extend via migration).
- History tables are insert-only; this is enforced by Postgres triggers (see alembic 0002),
  not just by application convention.
- Invoice line items are *per-run snapshots*: every processing run inserts its own lines, so
  reservations and line matches always reference exactly the lines that run decided on.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

Money = Numeric(18, 2)
Qty = Numeric(14, 3)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def enum_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=name)


def pk() -> Mapped[int]:
    return mapped_column(BigInteger, primary_key=True, autoincrement=True)


def created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ---------------------------------------------------------------------------
# Enumerations (single source of truth, reused by API/domain code)
# ---------------------------------------------------------------------------
USER_ROLES = ("ap_executive", "procurement", "finance_manager", "admin")
VENDOR_STATUSES = ("active", "inactive", "blocked")
PO_STATUSES = ("open", "closed", "cancelled")
DOC_SOURCES = ("upload", "sample", "email", "api")
INVOICE_STATUSES = (
    "RECEIVED",
    "PROCESSING",
    "AWAITING_AUTHORISATION",
    "NEEDS_REVIEW",
    "BLOCKED",
    "APPROVED",
    "REJECTED",
    "VOIDED",
)
RUN_TRIGGERS = ("upload", "retry", "reprocess", "correction", "policy_change")
RUN_STATUSES = ("queued", "running", "completed", "failed", "interrupted")
RUN_OUTCOMES = ("APPROVED_FOR_AUTHORISATION", "REVIEW_REQUIRED", "BLOCKED")
STEP_STATUSES = ("running", "ok", "warn", "fail", "skipped", "interrupted")
CHECK_STATUSES = ("PASS", "WARN", "FAIL", "SKIP")
SEVERITIES = ("info", "review", "block")
EXTRACTION_METHODS = ("text", "vision")
VERIFICATION_LEVELS = (
    "TEXT_LAYER_MATCH",
    "CROSS_CHECKED",
    "HUMAN_CONFIRMED",
    "VISION_ONLY",
    "CONFLICT",
    "PAGE_ONLY",
    "NOT_FOUND",
)
MATCH_METHODS = ("item_code", "fuzzy", "ai_suggested", "manual", "unmatched")
RESERVATION_STATES = ("RESERVED", "CONSUMED", "RELEASED")
RELEASE_REASONS = ("superseded", "rejected", "blocked", "voided")
REVIEW_KINDS = ("authorisation", "exception")
REVIEW_STATUSES = ("open", "info_requested", "resolved", "waived", "superseded")
PRIORITIES = ("low", "medium", "high", "critical")
APPROVAL_ACTIONS = ("approve", "reject", "escalate", "request_info")
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "dead")
# No API verifies GST registration. The MANUAL_* values record what a Procurement user saw on the
# official GST portal (Search Taxpayer); the prefix keeps that provenance visible in the data.
GST_REGISTRATION_STATUSES = ("NOT_VERIFIED", "MANUAL_ACTIVE", "MANUAL_CANCELLED", "MANUAL_SUSPENDED",
                             "MANUAL_NOT_FOUND")
GSTIN_PORTAL_RESULTS = ("ACTIVE", "CANCELLED", "SUSPENDED", "NOT_FOUND")


# ---------------------------------------------------------------------------
# Master data
# ---------------------------------------------------------------------------
class Company(Base):
    """The buyer entity (single row in this deployment)."""

    __tablename__ = "company"
    id: Mapped[int] = pk()
    legal_name: Mapped[str] = mapped_column(String(200))
    gstin: Mapped[str] = mapped_column(String(15))
    state_code: Mapped[str] = mapped_column(String(2))
    address: Mapped[str | None] = mapped_column(Text)
    base_currency: Mapped[str] = mapped_column(String(3), default="INR")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (enum_check("role", USER_ROLES, "ck_users_role"),)
    id: Mapped[int] = pk()
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    role: Mapped[str] = mapped_column(String(30))
    # NULL = no approval authority (e.g. admins: segregation of duties).
    approval_limit: Mapped[Decimal | None] = mapped_column(Money)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = created_at()


class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = (enum_check("status", VENDOR_STATUSES, "ck_vendors_status"),)
    id: Mapped[int] = pk()
    vendor_code: Mapped[str] = mapped_column(String(20), unique=True)
    legal_name: Mapped[str] = mapped_column(String(200))
    normalized_name: Mapped[str] = mapped_column(String(200), index=True)
    gstin: Mapped[str | None] = mapped_column(String(15), unique=True)
    state_code: Mapped[str | None] = mapped_column(String(2))
    address: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="active")
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    created_at: Mapped[datetime] = created_at()

    aliases: Mapped[list[VendorAlias]] = relationship(back_populates="vendor")


class VendorAlias(Base):
    __tablename__ = "vendor_aliases"
    __table_args__ = (UniqueConstraint("vendor_id", "normalized_alias"),)
    id: Mapped[int] = pk()
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id", ondelete="CASCADE"))
    alias: Mapped[str] = mapped_column(String(200))
    normalized_alias: Mapped[str] = mapped_column(String(200), index=True)

    vendor: Mapped[Vendor] = relationship(back_populates="aliases")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (enum_check("status", PO_STATUSES, "ck_po_status"),)
    id: Mapped[int] = pk()
    po_number: Mapped[str] = mapped_column(String(30), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    po_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(10), default="open")
    requires_grn: Mapped[bool] = mapped_column(Boolean, default=True)
    subtotal: Mapped[Decimal] = mapped_column(Money)
    tax_total: Mapped[Decimal] = mapped_column(Money)
    total: Mapped[Decimal] = mapped_column(Money)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()

    lines: Mapped[list[POLine]] = relationship(back_populates="po", order_by="POLine.line_no")


class POLine(Base):
    __tablename__ = "po_lines"
    __table_args__ = (
        UniqueConstraint("po_id", "line_no"),
        CheckConstraint("qty_ordered > 0", name="ck_po_lines_qty_positive"),
        CheckConstraint("unit_price >= 0", name="ck_po_lines_price_nonneg"),
    )
    id: Mapped[int] = pk()
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_code: Mapped[str | None] = mapped_column(String(40), index=True)
    description: Mapped[str] = mapped_column(Text)
    hsn_sac: Mapped[str | None] = mapped_column(String(10))
    uom: Mapped[str] = mapped_column(String(10), default="EA")
    qty_ordered: Mapped[Decimal] = mapped_column(Qty)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    # NULL = inherit purchase_orders.requires_grn
    requires_grn: Mapped[bool | None] = mapped_column(Boolean)

    po: Mapped[PurchaseOrder] = relationship(back_populates="lines")


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"
    id: Mapped[int] = pk()
    grn_number: Mapped[str] = mapped_column(String(30), unique=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    received_date: Mapped[date] = mapped_column(Date)
    received_by: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()

    lines: Mapped[list[GRNLine]] = relationship(back_populates="grn")


class GRNLine(Base):
    __tablename__ = "grn_lines"
    __table_args__ = (
        UniqueConstraint("grn_id", "po_line_id"),
        CheckConstraint("qty_received >= 0 AND qty_rejected >= 0", name="ck_grn_lines_nonneg"),
        CheckConstraint("qty_rejected <= qty_received", name="ck_grn_lines_rejected_le_received"),
    )
    id: Mapped[int] = pk()
    grn_id: Mapped[int] = mapped_column(ForeignKey("goods_receipts.id", ondelete="CASCADE"))
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"), index=True)
    qty_received: Mapped[Decimal] = mapped_column(Qty)
    qty_rejected: Mapped[Decimal] = mapped_column(Qty, default=Decimal("0"))

    grn: Mapped[GoodsReceipt] = relationship(back_populates="lines")


# ---------------------------------------------------------------------------
# Documents & invoices
# ---------------------------------------------------------------------------
class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (enum_check("source", DOC_SOURCES, "ck_documents_source"),)
    id: Mapped[int] = pk()
    sha256: Mapped[str] = mapped_column(String(64), index=True)  # not unique: resubmissions are recorded
    filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    has_text_layer: Mapped[bool | None] = mapped_column(Boolean)
    storage_backend: Mapped[str] = mapped_column(String(10), default="db")
    content: Mapped[bytes | None] = mapped_column(LargeBinary)
    storage_key: Mapped[str | None] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(10))
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    received_at: Mapped[datetime] = created_at()


class DocumentPage(Base):
    """Page-level evidence: rendered image + text layer per page."""

    __tablename__ = "document_pages"
    __table_args__ = (UniqueConstraint("document_id", "page_no"),)
    id: Mapped[int] = pk()
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    page_no: Mapped[int] = mapped_column(Integer)  # 1-based
    has_text_layer: Mapped[bool] = mapped_column(Boolean)
    width_pt: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    height_pt: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    image_png: Mapped[bytes | None] = mapped_column(LargeBinary)
    image_dpi: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str | None] = mapped_column(Text)


class Invoice(Base):
    """The business object. Header fields are a denormalised copy of the latest completed
    run's snapshot (for listing/search); the authoritative history lives on the runs."""

    __tablename__ = "invoices"
    __table_args__ = (
        enum_check("status", INVOICE_STATUSES, "ck_invoices_status"),
        enum_check(
            "gst_registration_status", GST_REGISTRATION_STATUSES, "ck_invoices_gst_reg_status"
        ),
        Index("ix_invoices_vendor_invno", "vendor_id", "invoice_number_norm"),
        Index("ix_invoices_status", "status"),
    )
    id: Mapped[int] = pk()
    internal_ref: Mapped[str] = mapped_column(String(20), unique=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    status: Mapped[str] = mapped_column(String(30), default="RECEIVED")
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    po_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id"))
    vendor_name_raw: Mapped[str | None] = mapped_column(String(200))
    vendor_gstin_raw: Mapped[str | None] = mapped_column(String(20))
    po_reference_raw: Mapped[str | None] = mapped_column(String(60))
    invoice_number: Mapped[str | None] = mapped_column(String(60))
    invoice_number_norm: Mapped[str | None] = mapped_column(String(60))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str | None] = mapped_column(String(3))
    subtotal: Mapped[Decimal | None] = mapped_column(Money)
    tax_total: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    # Set from the latest *manual* GST-portal verification of the vendor (MANUAL_*), else NOT_VERIFIED.
    # Offline GSTIN checks never change it (see docs §6).
    gst_registration_status: Mapped[str] = mapped_column(
        String(20), default="NOT_VERIFIED", server_default="NOT_VERIFIED"
    )
    latest_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("processing_runs.id", use_alter=True, name="fk_invoices_latest_run")
    )
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PolicyVersion(Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        Index(
            "uq_policy_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )
    id: Mapped[int] = pk()
    version: Mapped[int] = mapped_column(Integer, unique=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at()


class Job(Base):
    """Restart-safe background job with a lease (docs §3)."""

    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("status", JOB_STATUSES, "ck_jobs_status"),
        Index("ix_jobs_claim", "status", "run_after"),
        # At most one active job per invoice.
        Index(
            "uq_jobs_one_active_per_invoice",
            "invoice_id",
            unique=True,
            postgresql_where=text("status IN ('queued','running')"),
        ),
    )
    id: Mapped[int] = pk()
    kind: Mapped[str] = mapped_column(String(30), default="process_invoice")
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    trigger: Mapped[str] = mapped_column(String(20), default="upload")
    status: Mapped[str] = mapped_column(String(10), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_by: Mapped[str | None] = mapped_column(String(120))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("processing_runs.id", use_alter=True, name="fk_jobs_current_run")
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# ---------------------------------------------------------------------------
# Execution history (immutable once terminal)
# ---------------------------------------------------------------------------
class ProcessingRun(Base):
    __tablename__ = "processing_runs"
    __table_args__ = (
        UniqueConstraint("invoice_id", "run_no"),
        enum_check("trigger", RUN_TRIGGERS, "ck_runs_trigger"),
        enum_check("status", RUN_STATUSES, "ck_runs_status"),
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('APPROVED_FOR_AUTHORISATION','REVIEW_REQUIRED','BLOCKED')",
            name="ck_runs_outcome",
        ),
        CheckConstraint(
            "status <> 'completed' OR outcome IS NOT NULL", name="ck_runs_completed_has_outcome"
        ),
    )
    id: Mapped[int] = pk()
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    run_no: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String(20))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    policy_version_id: Mapped[int] = mapped_column(ForeignKey("policy_versions.id"))
    status: Mapped[str] = mapped_column(String(12), default="queued")
    outcome: Mapped[str | None] = mapped_column(String(30))
    reasons: Mapped[list[Any] | None] = mapped_column(JSONB)
    recommended_action: Mapped[str | None] = mapped_column(Text)
    routed_to_role: Mapped[str | None] = mapped_column(String(30))
    invoice_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class ProcessingStep(Base):
    __tablename__ = "processing_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "seq"),
        enum_check("status", STEP_STATUSES, "ck_steps_status"),
    )
    id: Mapped[int] = pk()
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    stage_key: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(12))
    input_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    warnings: Mapped[list[Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InvoiceLine(Base):
    """Per-run snapshot of the invoice's line items (insert-only)."""

    __tablename__ = "invoice_lines"
    __table_args__ = (UniqueConstraint("run_id", "line_no"),)
    id: Mapped[int] = pk()
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    item_code: Mapped[str | None] = mapped_column(String(40))
    hsn_sac: Mapped[str | None] = mapped_column(String(10))
    qty: Mapped[Decimal | None] = mapped_column(Qty)
    uom: Mapped[str | None] = mapped_column(String(10))
    unit_price: Mapped[Decimal | None] = mapped_column(Money)
    discount: Mapped[Decimal | None] = mapped_column(Money)
    taxable_value: Mapped[Decimal | None] = mapped_column(Money)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    cgst_amount: Mapped[Decimal | None] = mapped_column(Money)
    sgst_amount: Mapped[Decimal | None] = mapped_column(Money)
    igst_amount: Mapped[Decimal | None] = mapped_column(Money)
    line_total: Mapped[Decimal | None] = mapped_column(Money)
    # The PO-line match lives in line_matches, keeping this table strictly insert-only.


class Extraction(Base):
    __tablename__ = "extractions"
    __table_args__ = (enum_check("method", EXTRACTION_METHODS, "ck_extractions_method"),)
    id: Mapped[int] = pk()
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"), index=True)
    method: Mapped[str] = mapped_column(String(10))
    provider: Mapped[str | None] = mapped_column(String(60))
    model_id: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str] = mapped_column(String(20))
    cache_key: Mapped[str] = mapped_column(String(64), index=True)
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_text: Mapped[str | None] = mapped_column(Text)
    raw_output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    canonical: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()


class FieldEvidence(Base):
    """Region-level evidence for one extracted field (docs §4)."""

    __tablename__ = "field_evidence"
    __table_args__ = (
        UniqueConstraint("extraction_id", "field_path"),
        enum_check("verification_level", VERIFICATION_LEVELS, "ck_field_evidence_level"),
    )
    id: Mapped[int] = pk()
    extraction_id: Mapped[int] = mapped_column(ForeignKey("extractions.id"), index=True)
    field_path: Mapped[str] = mapped_column(String(80))  # e.g. "total", "lines[2].qty"
    value: Mapped[str | None] = mapped_column(Text)
    page_no: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list[Any] | None] = mapped_column(JSONB)  # [x0,y0,x1,y1] normalised 0-1000
    source_snippet: Mapped[str | None] = mapped_column(Text)
    crop_png: Mapped[bytes | None] = mapped_column(LargeBinary)
    primary_read: Mapped[str | None] = mapped_column(Text)  # VLM / text-layer transcription
    secondary_read: Mapped[str | None] = mapped_column(Text)  # independent OCR of the crop
    verification_level: Mapped[str] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)


class LineMatch(Base):
    __tablename__ = "line_matches"
    __table_args__ = (
        UniqueConstraint("run_id", "invoice_line_id"),
        enum_check("method", MATCH_METHODS, "ck_line_matches_method"),
    )
    id: Mapped[int] = pk()
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"), index=True)
    invoice_line_id: Mapped[int] = mapped_column(ForeignKey("invoice_lines.id"))
    po_line_id: Mapped[int | None] = mapped_column(ForeignKey("po_lines.id"))
    method: Mapped[str] = mapped_column(String(15))
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    qty_variance: Mapped[Decimal | None] = mapped_column(Qty)
    price_variance_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class CheckResult(Base):
    __tablename__ = "check_results"
    __table_args__ = (
        enum_check("status", CHECK_STATUSES, "ck_check_results_status"),
        enum_check("severity", SEVERITIES, "ck_check_results_severity"),
    )
    id: Mapped[int] = pk()
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"), index=True)
    step_id: Mapped[int | None] = mapped_column(ForeignKey("processing_steps.id"))
    check_code: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(4))
    severity: Mapped[str] = mapped_column(String(6))
    invoice_line_id: Mapped[int | None] = mapped_column(ForeignKey("invoice_lines.id"))
    field_path: Mapped[str | None] = mapped_column(String(80))
    expected: Mapped[str | None] = mapped_column(Text)
    actual: Mapped[str | None] = mapped_column(Text)
    variance: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()


class FieldCorrection(Base):
    __tablename__ = "field_corrections"
    id: Mapped[int] = pk()
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    based_on_run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"))
    field_path: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


# ---------------------------------------------------------------------------
# Quantity reservations (docs §5)
# ---------------------------------------------------------------------------
class POLineReservation(Base):
    __tablename__ = "po_line_reservations"
    __table_args__ = (
        enum_check("state", RESERVATION_STATES, "ck_reservations_state"),
        CheckConstraint(
            "release_reason IS NULL OR release_reason IN ('superseded','rejected','blocked','voided')",
            name="ck_reservations_release_reason",
        ),
        CheckConstraint(
            "(state = 'RELEASED') = (release_reason IS NOT NULL)",
            name="ck_reservations_reason_iff_released",
        ),
        CheckConstraint("qty > 0", name="ck_reservations_qty_positive"),
        Index("ix_reservations_line_state", "po_line_id", "state"),
        Index("ix_reservations_invoice_state", "invoice_id", "state"),
    )
    id: Mapped[int] = pk()
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    invoice_line_id: Mapped[int] = mapped_column(ForeignKey("invoice_lines.id"))
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"))
    qty: Mapped[Decimal] = mapped_column(Qty)
    amount: Mapped[Decimal] = mapped_column(Money)
    state: Mapped[str] = mapped_column(String(10), default="RESERVED")
    release_reason: Mapped[str | None] = mapped_column(String(12))
    created_at: Mapped[datetime] = created_at()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


# ---------------------------------------------------------------------------
# Human workflow & governance
# ---------------------------------------------------------------------------
class ReviewItem(Base):
    __tablename__ = "review_items"
    __table_args__ = (
        enum_check("kind", REVIEW_KINDS, "ck_review_items_kind"),
        enum_check("status", REVIEW_STATUSES, "ck_review_items_status"),
        enum_check("priority", PRIORITIES, "ck_review_items_priority"),
        Index("ix_review_items_open", "status", "assigned_role"),
    )
    id: Mapped[int] = pk()
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"))
    kind: Mapped[str] = mapped_column(String(15))
    category: Mapped[str] = mapped_column(String(50))
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    assigned_role: Mapped[str | None] = mapped_column(String(30))
    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(15), default="open")
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewComment(Base):
    __tablename__ = "review_comments"
    id: Mapped[int] = pk()
    review_item_id: Mapped[int] = mapped_column(ForeignKey("review_items.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (enum_check("action", APPROVAL_ACTIONS, "ck_approvals_action"),)
    id: Mapped[int] = pk()
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("processing_runs.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(15))
    amount: Mapped[Decimal | None] = mapped_column(Money)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"),)
    id: Mapped[int] = pk()
    at: Mapped[datetime] = created_at()
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor_label: Mapped[str] = mapped_column(String(60))  # e.g. "system:worker", "user:priya"
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(60))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    run_id: Mapped[int | None] = mapped_column(BigInteger)


class GstinVerification(Base):
    """A manual check of a vendor's GSTIN on the official GST portal, recorded by Procurement.

    Append-only: a mistaken entry is corrected by a NEW record (``corrects_id`` points to the old
    one); the latest record per GSTIN applies. No API is involved (docs §6).
    """

    __tablename__ = "gstin_verifications"
    __table_args__ = (
        enum_check("result", GSTIN_PORTAL_RESULTS, "ck_gstin_verifications_result"),
        CheckConstraint("source = 'GST_PORTAL_MANUAL'", name="ck_gstin_verifications_source"),
        Index("ix_gstin_verifications_gstin_checked", "gstin", "checked_at"),
    )
    id: Mapped[int] = pk()
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    gstin: Mapped[str] = mapped_column(String(15))
    result: Mapped[str] = mapped_column(String(12))
    legal_name_seen: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="GST_PORTAL_MANUAL",
                                        server_default="GST_PORTAL_MANUAL")
    checked_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    checked_at: Mapped[datetime] = created_at()
    corrects_id: Mapped[int | None] = mapped_column(ForeignKey("gstin_verifications.id"))


class UomConversion(Base):
    """Master data: 1 ``from_uom`` = ``factor`` x ``to_uom``, for one item or (item_code NULL) all items.
    Used only to compare an invoice line billed in another unit with its PO line; never guessed."""

    __tablename__ = "uom_conversions"
    __table_args__ = (
        CheckConstraint("factor > 0", name="ck_uom_conversions_factor_positive"),
        CheckConstraint("from_uom <> to_uom", name="ck_uom_conversions_distinct_units"),
        Index("uq_uom_conversions_rule", text("coalesce(item_code, '')"), "from_uom", "to_uom", unique=True),
    )
    id: Mapped[int] = pk()
    item_code: Mapped[str | None] = mapped_column(String(40))
    from_uom: Mapped[str] = mapped_column(String(10))
    to_uom: Mapped[str] = mapped_column(String(10))
    factor: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class EnvironmentReset(Base):
    """Survives demo resets (never truncated); no FKs so it outlives reseeded rows."""

    __tablename__ = "environment_resets"
    id: Mapped[int] = pk()
    at: Mapped[datetime] = created_at()
    actor_label: Mapped[str] = mapped_column(String(60))
    seed_version: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
