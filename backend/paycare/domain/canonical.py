"""Canonical invoice representation.

Every extractor (text-layer LLM, vision LLM, or a ground-truth fixture in tests) must produce
this shape. Every field is optional: a value that is not on the document is `None`, never
guessed. The rules engine consumes only this schema plus field verification levels.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DocumentType = Literal["invoice", "credit_note", "unknown"]


class CanonicalLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: int
    description: str | None = None
    item_code: str | None = None
    hsn_sac: str | None = None
    qty: Decimal | None = None
    uom: str | None = None
    unit_price: Decimal | None = None  # as printed (may include tax if prices_include_tax)
    discount: Decimal | None = None
    taxable_value: Decimal | None = None
    tax_rate: Decimal | None = None  # total GST rate in percent (e.g. 18)
    cgst_amount: Decimal | None = None
    sgst_amount: Decimal | None = None
    igst_amount: Decimal | None = None
    line_total: Decimal | None = None


class CanonicalInvoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType = "invoice"
    invoice_number: str | None = None
    invoice_date: date | None = None
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    vendor_address: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    po_reference: str | None = None  # an identifier only; free text goes to reference_notes
    reference_notes: str | None = None  # e.g. "Ref: your order dated 14-Oct-2026"
    place_of_supply: str | None = None
    currency: str | None = None
    prices_include_tax: bool = False
    lines: list[CanonicalLine] = Field(default_factory=list)
    subtotal: Decimal | None = None  # total taxable value
    cgst_total: Decimal | None = None
    sgst_total: Decimal | None = None
    igst_total: Decimal | None = None
    tax_total: Decimal | None = None
    round_off: Decimal | None = None
    total: Decimal | None = None


# Critical fields: missing or unverified values on these trigger human review (docs §4).
CRITICAL_HEADER_FIELDS: tuple[str, ...] = ("invoice_number", "invoice_date", "vendor_gstin", "total")
CRITICAL_LINE_FIELDS: tuple[str, ...] = ("qty", "unit_price")  # plus taxable_value OR line_total
