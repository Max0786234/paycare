"""Configurable business policy.

Every check emitted by the rules engine has a code registered in CHECK_CATALOG with:
- a default severity (what happens when the check FAILs or WARNs), and
- a *floor*: the lowest severity an administrator may configure. Floors stop a
  configuration change from silently disabling safety-critical controls (e.g. an
  unverified total on a scanned invoice can never be set to "info").

Policies are stored as immutable versions (policy_versions); each run records the version
it used, so a decision can always be explained against the exact rules in force.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Severity = Literal["info", "review", "block"]
_RANK = {"info": 0, "review": 1, "block": 2}
_LEGACY_AUTO_AUTHORISE = "auto_authorise_below"


class CheckDef(BaseModel):
    model_config = ConfigDict(frozen=True)
    code: str
    stage: str
    description: str
    default: Severity
    floor: Severity = "info"


def _c(code: str, stage: str, default: Severity, floor: Severity, description: str) -> CheckDef:
    return CheckDef(code=code, stage=stage, default=default, floor=floor, description=description)


CHECK_CATALOG: dict[str, CheckDef] = {
    c.code: c
    for c in [
        # intake / document
        _c("DUPLICATE_EXACT_FILE", "intake", "block", "review", "Identical file already submitted"),
        _c("DOCUMENT_UNREADABLE", "document", "review", "review", "PDF could not be read"),
        # extraction & evidence
        _c("CRITICAL_FIELD_MISSING", "evidence", "review", "review", "A critical field was not found"),
        _c("CRITICAL_FIELD_UNVERIFIED", "evidence", "review", "review",
           "A critical field lacks verified evidence (text-layer match, cross-check or human confirmation)"),
        _c("FIELD_FORMAT_INVALID", "evidence", "review", "review", "A field failed format validation"),
        _c("INTERNALLY_CONSISTENT", "evidence", "review", "info",
           "Line totals, subtotal, tax and total reconcile (consistency only, not proof of correct reading)"),
        # GST (offline only)
        _c("GSTIN_FORMAT", "evidence", "review", "review", "GSTIN structure valid (offline check)"),
        _c("GSTIN_CHECKSUM", "evidence", "review", "review", "GSTIN check character valid (offline check)"),
        # vendor
        _c("VENDOR_UNKNOWN", "vendor", "review", "review", "Vendor could not be identified"),
        _c("VENDOR_FUZZY_MATCH", "vendor", "info", "info", "Vendor identified by fuzzy name match only"),
        _c("VENDOR_INACTIVE", "vendor", "review", "review", "Vendor is inactive"),
        _c("VENDOR_BLOCKED", "vendor", "block", "block", "Vendor is blocked"),
        _c("GSTIN_MATCHES_VENDOR_MASTER", "vendor", "review", "review",
           "Invoice GSTIN equals the vendor master GSTIN"),
        _c("GST_REGISTRATION", "vendor", "review", "review",
           "Vendor GST registration as recorded by Procurement from a manual check on the GST portal"),
        # PO
        _c("PO_NOT_FOUND", "po", "review", "review", "No purchase order could be matched"),
        _c("PO_INFERRED", "po", "review", "review", "PO inferred (no explicit reference); requires confirmation"),
        _c("PO_AMBIGUOUS", "po", "review", "review", "Several POs are plausible"),
        _c("PO_VENDOR_MISMATCH", "po", "block", "review", "Referenced PO belongs to another vendor"),
        _c("PO_CLOSED", "po", "block", "review", "PO is closed or cancelled"),
        _c("CURRENCY_MISMATCH", "po", "block", "review", "Invoice currency differs from PO currency"),
        # lines
        _c("LINE_UNMATCHED", "lines", "review", "review", "Invoice line has no matching PO line"),
        _c("LINE_MATCH_AMBIGUOUS", "lines", "review", "review",
           "Several PO lines match an invoice line almost equally well; confirm the mapping"),
        _c("PRICE_WITHIN_TOLERANCE", "lines", "info", "info", "Unit price differs but within tolerance"),
        _c("PRICE_OVER_TOLERANCE", "lines", "review", "review", "Unit price exceeds tolerance"),
        _c("QTY_EXCEEDS_ORDERED", "lines", "review", "review", "Billed quantity exceeds remaining ordered quantity"),
        _c("UOM_MISMATCH", "lines", "review", "review",
           "Unit of measure differs from PO and no unit conversion is recorded for the item"),
        _c("UOM_CONVERTED", "lines", "info", "info",
           "Billed in another unit; converted to the PO unit using unit master data"),
        # receipt
        _c("QTY_EXCEEDS_AVAILABLE", "receipt", "review", "review",
           "Billed quantity exceeds received quantity not yet consumed or reserved"),
        _c("GRN_MISSING", "receipt", "review", "review", "Goods receipt required but none recorded"),
        # tax & totals
        _c("GST_TYPE_BY_STATE", "tax", "review", "review", "CGST+SGST vs IGST inconsistent with states"),
        _c("GST_AMOUNTS", "tax", "review", "review", "Tax amounts do not reconcile with rates"),
        _c("TOTAL_MISMATCH", "tax", "review", "review", "Invoice total does not reconcile"),
        # duplicates
        _c("DUPLICATE_INVOICE_NUMBER", "duplicate", "block", "review",
           "Same vendor and normalised invoice number already exists"),
        _c("DUPLICATE_SUSPECTED", "duplicate", "review", "review",
           "Same vendor, similar amount and date to an existing invoice"),
        # misc
        _c("INVOICE_DATE_SUSPICIOUS", "evidence", "info", "info", "Invoice date before PO date or in the future"),
        _c("CREDIT_NOTE", "evidence", "review", "review", "Document appears to be a credit note"),
        _c("PROCESSING_ERROR", "workflow", "review", "review", "Processing failed; human review required"),
    ]
}


class Tolerance(BaseModel):
    pct: Decimal = Field(ge=0, le=100)
    abs: Decimal | None = Field(default=None, ge=0)  # when set, the stricter of pct/abs applies


class DuplicateRules(BaseModel):
    fuzzy_window_days: int = Field(default=30, ge=0, le=365)
    amount_match_pct: Decimal = Field(default=Decimal("0.5"), ge=0, le=10)


class ApprovalLimits(BaseModel):
    """Upper amount (INR, incl. tax) each role may authorise. None = no authority."""

    ap_executive: Decimal | None = Decimal("100000")
    finance_manager: Decimal | None = Decimal("1000000")
    procurement: Decimal | None = None
    admin: Decimal | None = None  # segregation of duties: admins configure, they do not approve


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_tolerance: Tolerance = Tolerance(pct=Decimal("1.0"), abs=Decimal("500"))
    qty_tolerance: Tolerance = Tolerance(pct=Decimal("0"))
    header_total_tolerance_abs: Decimal = Field(default=Decimal("1.00"), ge=0)  # round-off
    grn_required: Literal["always", "never", "per_po_flag"] = "per_po_flag"
    duplicate: DuplicateRules = DuplicateRules()
    vendor_fuzzy_threshold: int = Field(default=88, ge=50, le=100)
    # A manual GST-portal verification older than this is treated as "not verified" (re-check needed)
    gst_verification_max_age_days: int = Field(default=90, ge=1, le=3650)
    approval_limits: ApprovalLimits = ApprovalLimits()
    severity_overrides: dict[str, Severity] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _drop_legacy_keys(cls, data: object) -> object:
        # Versions stored before 3 Dec 2026 contain "auto_authorise_below": null. Policy versions are
        # immutable (DB trigger), so the key is ignored on load instead of rewriting history. A
        # non-null value is refused: a person always authorises payment.
        if isinstance(data, dict) and _LEGACY_AUTO_AUTHORISE in data:
            if data[_LEGACY_AUTO_AUTHORISE] is not None:
                raise ValueError("Automatic authorisation is not supported: a person always authorises payment")
            data = {k: v for k, v in data.items() if k != _LEGACY_AUTO_AUTHORISE}
        return data

    @model_validator(mode="after")
    def _validate_overrides(self) -> Policy:
        for code, sev in self.severity_overrides.items():
            check = CHECK_CATALOG.get(code)
            if check is None:
                raise ValueError(f"Unknown check code in severity_overrides: {code}")
            if _RANK[sev] < _RANK[check.floor]:
                raise ValueError(
                    f"Severity for {code} cannot be '{sev}'; minimum allowed is '{check.floor}'"
                )
        return self

    def severity(self, code: str) -> Severity:
        if code not in CHECK_CATALOG:
            raise KeyError(f"Unregistered check code: {code}")
        return self.severity_overrides.get(code, CHECK_CATALOG[code].default)


DEFAULT_POLICY = Policy()
