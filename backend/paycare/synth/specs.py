"""Synthetic invoice definitions + ground-truth computation.

Each InvoiceSpec describes what a vendor *printed*. `build_canonical` computes the arithmetic
(Decimal, per-line GST, round-off) and then drops every field the chosen layout does not print,
so the ground truth is exactly what is on the page: no more, no less.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from paycare.domain.canonical import CanonicalInvoice, CanonicalLine
from paycare.domain.gst import check_char
from paycare.domain.money import D, q2, round_rupee
from paycare.seed import data

Layout = Literal["classic", "modern", "retail", "services"]

# Which fields each layout physically prints (everything else is None in ground truth).
LAYOUT_LINE_FIELDS: dict[str, set[str]] = {
    "classic": {"description", "hsn_sac", "qty", "uom", "unit_price", "taxable_value", "tax_rate",
                "cgst_amount", "sgst_amount", "igst_amount", "line_total"},
    "modern": {"description", "item_code", "qty", "unit_price", "taxable_value"},
    "retail": {"description", "hsn_sac", "qty", "uom", "unit_price", "tax_rate", "line_total"},
    "services": {"description", "hsn_sac", "qty", "uom", "unit_price", "taxable_value"},
}
LAYOUT_HEADER_FIELDS: dict[str, set[str]] = {
    "classic": {"subtotal", "cgst_total", "sgst_total", "igst_total", "tax_total", "round_off", "total"},
    "modern": {"subtotal", "cgst_total", "sgst_total", "igst_total", "total"},
    "retail": {"subtotal", "cgst_total", "sgst_total", "igst_total", "round_off", "total"},
    "services": {"subtotal", "cgst_total", "sgst_total", "igst_total", "total"},
}
LAYOUT_ROUNDS = {"classic": True, "modern": False, "retail": True, "services": False}


@dataclass
class LineInput:
    item_code: str | None
    qty: Decimal
    unit_price: Decimal  # pre-tax unit price (inclusive price is derived for retail layout)
    description: str | None = None
    hsn_sac: str | None = None
    uom: str | None = None
    rate: Decimal | None = None
    taxable_override: Decimal | None = None  # deliberate arithmetic error on the document


@dataclass
class InvoiceSpec:
    id: str
    slug: str
    scenario: str
    title: str
    vendor_code: str
    invoice_number: str
    invoice_date: date
    layout: Layout
    lines: list[LineInput]
    po_ref_printed: str | None = None  # full text as printed, e.g. "PO No.: PO-2026-0101"
    po_reference: str | None = None  # the identifier token as printed (ground truth)
    reference_notes: str | None = None
    date_format: str = "%d-%b-%Y"
    tax_mode: Literal["auto", "igst", "cgst_sgst"] = "auto"
    scan: Literal["good", "medium", "poor"] | None = None
    stain: bool = False
    omit: set[str] = field(default_factory=set)
    gstin_printed: str | None = None
    vendor_name_printed: str | None = None
    notes: str = ""
    expected: dict = field(default_factory=dict)

    @property
    def filename(self) -> str:
        return f"{self.id}_{self.slug}.pdf"

    @property
    def prices_include_tax(self) -> bool:
        return self.layout == "retail"


def _L(code: str, qty, price=None, **kw) -> LineInput:
    item = data.ITEMS[code]
    return LineInput(code, D(qty), D(price) if price is not None else item.price, **kw)


def _typo_gstin(g: str) -> str:
    """Swap two PAN digits; guarantee the check character no longer matches."""
    for i, j in ((7, 8), (8, 9), (6, 9)):
        t = list(g)
        t[i], t[j] = t[j], t[i]
        cand = "".join(t)
        if cand != g and check_char(cand[:14]) != cand[14]:
            return cand
    raise AssertionError("could not build an invalid-checksum variant")


def build_specs() -> list[InvoiceSpec]:
    gst = data.vendor_gstins()
    S = InvoiceSpec
    Y = 2026
    return [
        # ---- Happy path ---------------------------------------------------------------
        S("H1", "techworld_happy", "happy", "Clean digital invoice, exact PO, full GRN",
          "V001", "TW/2026-27/0458", date(Y, 11, 3), "classic",
          [_L("LAP-5440", 10), _L("DOCK-WD19", 10)],
          po_ref_printed="PO No.: PO-2026-0101", po_reference="PO-2026-0101",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "finance_manager",
                    "vendor_code": "V001", "po_number": "PO-2026-0101", "po_match": "explicit"}),
        # ---- Edge case 1: split invoices -> cumulative over-billing --------------------
        S("E1a", "northstar_split_first", "edge1_split", "First split invoice: 6 of 10 laptops",
          "V002", "NSIT-26-1187", date(Y, 11, 2), "modern", [_L("LAP-T14", 6)],
          po_ref_printed="Your PO: PO/2026/0102", po_reference="PO/2026/0102", date_format="%d/%m/%Y",
          vendor_name_printed="NORTHSTAR IT SOLUTIONS PVT LTD",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "finance_manager",
                    "vendor_code": "V002", "po_number": "PO-2026-0102", "po_match": "explicit"}),
        S("E1b", "northstar_split_overbill", "edge1_split",
          "Second split invoice bills 5 when only 4 received units remain",
          "V002", "NSIT-26-1203", date(Y, 11, 12), "modern", [_L("LAP-T14", 5)],
          po_ref_printed="Your PO: PO/2026/0102", po_reference="PO/2026/0102", date_format="%d/%m/%Y",
          vendor_name_printed="NORTHSTAR IT SOLUTIONS PVT LTD",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["QTY_EXCEEDS_AVAILABLE"],
                    "vendor_code": "V002", "po_number": "PO-2026-0102", "po_match": "explicit",
                    "prerequisites": ["E1a approved"]}),
        S("E1c", "northstar_split_rebill", "edge1_split", "Corrected re-bill for the remaining 4 units",
          "V002", "NSIT-26-1219", date(Y, 11, 19), "modern", [_L("LAP-T14", 4)],
          po_ref_printed="Your PO: PO/2026/0102", po_reference="PO/2026/0102", date_format="%d/%m/%Y",
          vendor_name_printed="NORTHSTAR IT SOLUTIONS PVT LTD",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "finance_manager",
                    "vendor_code": "V002", "po_number": "PO-2026-0102", "po_match": "explicit",
                    "prerequisites": ["E1a approved", "E1b rejected"]}),
        # ---- Edge case 2: scanned invoices ------------------------------------------
        S("E2a", "sharma_scanned_implied_po", "edge2_scanned",
          "Poor scan with no PO number (implied reference) — PO must be inferred",
          "V003", "SOS/412", date(Y, 11, 5), "classic", [_L("CHR-ERG", 12), _L("DSK-1460", 6)],
          reference_notes="Ref: your order dated 14-Oct-2026", scan="poor",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["PO_INFERRED"],
                    "vendor_code": "V003", "po_number": "PO-2026-0103", "po_match": "inferred"}),
        S("E2b", "kaveri_scanned_missing_total", "edge2_scanned",
          "Poor scan, stained, no total printed — critical field missing",
          "V007", "KFS/HK/2026/118", date(Y, 11, 1), "services",
          [_L("SVC-HK", 1, description="Housekeeping services — November 2026 (monthly contract)")],
          po_ref_printed="PO Ref: PO-2026-0107", po_reference="PO-2026-0107",
          scan="poor", stain=True, omit={"total"},
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["CRITICAL_FIELD_MISSING"],
                    "vendor_code": "V007", "po_number": "PO-2026-0107", "po_match": "explicit"}),
        # ---- Edge case 3: near-duplicate ---------------------------------------------
        S("E3a", "mumbai_original", "edge3_duplicate", "Original invoice (approved first)",
          "V004", "INV-2026-0042", date(Y, 11, 4), "modern",
          [_L("MON-27", 8), _L("KB-MK270", 20), _L("HS-H390", 20)],
          po_ref_printed="PO Number: PO-2026-0104", po_reference="PO-2026-0104",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "finance_manager",
                    "vendor_code": "V004", "po_number": "PO-2026-0104", "po_match": "explicit"}),
        S("E3b", "mumbai_resent_copy_scan", "edge3_duplicate",
          "Same invoice re-sent from another template and scanned; number reformatted",
          "V004", "INV/2026/42", date(Y, 11, 4), "classic",
          [_L("MON-27", 8), _L("KB-MK270", 20), _L("HS-H390", 20)],
          po_ref_printed="PO No.: PO-2026-0104", po_reference="PO-2026-0104", scan="medium",
          expected={"outcome": "BLOCKED", "must_flag": ["DUPLICATE_INVOICE_NUMBER"],
                    "vendor_code": "V004", "po_number": "PO-2026-0104", "po_match": "explicit",
                    "prerequisites": ["E3a submitted"]}),
        S("E3c", "mumbai_suspected_duplicate", "edge3_duplicate",
          "Different number, same amount two days later — suspected duplicate",
          "V004", "INV-2026-0057", date(Y, 11, 6), "modern",
          [_L("MON-27", 8), _L("KB-MK270", 20), _L("HS-H390", 20)],
          po_ref_printed="PO Number: PO-2026-0104", po_reference="PO-2026-0104",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["DUPLICATE_SUSPECTED", "QTY_EXCEEDS_AVAILABLE"],
                    "vendor_code": "V004", "po_number": "PO-2026-0104", "po_match": "explicit",
                    "prerequisites": ["E3a approved"]}),
        # ---- Edge case 4: tolerance + GST type -------------------------------------
        S("E4a", "chennai_price_over_tolerance", "edge4_tolerance",
          "Monitors billed 3% above PO price (tolerance 1% / INR 500)",
          "V005", "CCW/26/0931", date(Y, 11, 5), "classic",
          [_L("MON-24", 20, "12360"), _L("CAB-C6", 5)],
          po_ref_printed="Purchase Order: PO-2026-0105", po_reference="PO-2026-0105",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["PRICE_OVER_TOLERANCE"],
                    "vendor_code": "V005", "po_number": "PO-2026-0105", "po_match": "explicit",
                    "after_policy_change": {"price_tolerance": {"pct": "3.5", "abs": "1000"},
                                            "outcome": "APPROVED_FOR_AUTHORISATION"}}),
        S("E4b", "bds_wrong_tax_type", "edge4_gst",
          "Intra-state vendor charges IGST; one price 0.8% over (within tolerance)",
          "V006", "BDS-INV-7781", date(Y, 11, 7), "modern",
          [_L("LAP-5440", 5, "50400"), _L("MON-24", 5)], tax_mode="igst",
          po_ref_printed="PO: PO-2026-0106", po_reference="PO-2026-0106",
          vendor_name_printed="Bangalore Digital Systems Private Limited",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["GST_TYPE_BY_STATE", "PRICE_WITHIN_TOLERANCE"],
                    "must_not_flag": ["PRICE_OVER_TOLERANCE"],
                    "vendor_code": "V006", "po_number": "PO-2026-0106", "po_match": "explicit"}),
        # ---- Coverage set -------------------------------------------------------------
        S("X1", "prime_blocked_vendor", "coverage", "Invoice from a blocked vendor",
          "V020", "PGT/889", date(Y, 11, 8), "retail", [_L("KB-MK270", 10)],
          po_ref_printed="Order Ref: PO-2026-0109", po_reference="PO-2026-0109",
          expected={"outcome": "BLOCKED", "must_flag": ["VENDOR_BLOCKED"], "vendor_code": "V020"}),
        S("X2", "quickfix_unknown_vendor", "coverage", "Vendor not in master; PO reference does not exist",
          "X999", "QF-1021", date(Y, 11, 9), "retail",
          [_L("KB-MK270", 5, "1700")],
          po_ref_printed="PO: PO-2026-0199", po_reference="PO-2026-0199",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["VENDOR_UNKNOWN", "PO_NOT_FOUND"]}),
        S("X3", "pune_arithmetic_error", "coverage", "Line amount does not equal qty x rate",
          "V010", "PFW/2026/208", date(Y, 11, 6), "classic",
          [_L("DSK-1460", 10, taxable_override=D("145000")), _L("CHR-ERG", 10)],
          po_ref_printed="PO No.: PO-2026-0115", po_reference="PO-2026-0115",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["INTERNALLY_CONSISTENT"],
                    "vendor_code": "V010", "po_number": "PO-2026-0115"}),
        S("X4", "cloudnest_services_two_way", "coverage", "Services invoice, two-way match (no GRN)",
          "V008", "CN-2026-00314", date(Y, 11, 2), "services", [_L("SVC-M365", 8)],
          po_ref_printed="PO Reference: PO-2026-0108", po_reference="PO-2026-0108",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "ap_executive",
                    "vendor_code": "V008", "po_number": "PO-2026-0108", "po_match": "explicit"}),
        S("X5", "silverline_tax_inclusive", "coverage", "Retail-style invoice with tax-inclusive prices",
          "V017", "SSM 3391", date(Y, 11, 4), "retail", [_L("PPR-A4", 100), _L("TNR-26A", 6)],
          po_ref_printed="PO#: PO-2026-0114", po_reference="PO-2026-0114",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "ap_executive",
                    "vendor_code": "V017", "po_number": "PO-2026-0114", "po_match": "explicit"}),
        S("X6", "deccan_closed_po", "coverage", "Invoice against a closed PO",
          "V009", "DN/26/552", date(Y, 11, 10), "modern", [_L("SW-24P", 4)],
          po_ref_printed="PO Number: PO-2026-0110", po_reference="PO-2026-0110",
          expected={"outcome": "BLOCKED", "must_flag": ["PO_CLOSED"], "vendor_code": "V009",
                    "po_number": "PO-2026-0110"}),
        S("X7", "apex_no_grn_scan", "coverage", "Good scan; goods not yet received (no GRN)",
          "V016", "APS/26/1045", date(Y, 11, 11), "classic", [_L("UPS-3K", 2)],
          po_ref_printed="PO No.: PO-2026-0113", po_reference="PO-2026-0113", scan="good",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["GRN_MISSING"], "vendor_code": "V016",
                    "po_number": "PO-2026-0113"}),
        S("X8", "orbit_gstin_typo", "coverage", "Vendor GSTIN printed with a typo (checksum fails)",
          "V014", "OSS-26-0412", date(Y, 11, 8), "modern", [_L("CCTV-DOME", 16), _L("NVR-16", 1)],
          po_ref_printed="PO Number: PO-2026-0116", po_reference="PO-2026-0116",
          gstin_printed=_typo_gstin(gst["V014"]),
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["GSTIN_CHECKSUM"], "vendor_code": "V014",
                    "po_number": "PO-2026-0116"}),
        S("X9", "matrix_unmatched_line", "coverage", "Extra charge line not on the PO",
          "V022", "MPC/AMC/77", date(Y, 11, 3), "services",
          [_L("SVC-AMC", 1), _L("TNR-26A", 4),
           LineInput(None, D(1), D("2500"), description="On-site installation & calibration charges",
                     hsn_sac="998713", uom="EA", rate=D("18"))],
          po_ref_printed="PO Reference: PO-2026-0117", po_reference="PO-2026-0117",
          expected={"outcome": "REVIEW_REQUIRED", "must_flag": ["LINE_UNMATCHED"], "vendor_code": "V022",
                    "po_number": "PO-2026-0117"}),
        S("X10", "horizon_clean_scan", "coverage", "Good-quality scan that matches fully",
          "V021", "HOI-2026-061", date(Y, 11, 7), "classic", [_L("CAB-STL", 6)],
          po_ref_printed="PO No.: PO-2026-0118", po_reference="PO-2026-0118", scan="good",
          expected={"outcome": "APPROVED_FOR_AUTHORISATION", "routed_to": "ap_executive",
                    "vendor_code": "V021", "po_number": "PO-2026-0118", "po_match": "explicit",
                    "note": "Approval requires critical fields CROSS_CHECKED on the scan (docs §4)"}),
    ]


def is_intra_state(spec: InvoiceSpec) -> bool:
    vendor_state = data.vendor_by_code()[spec.vendor_code].state_code
    return vendor_state == data.COMPANY["state_code"]


def build_canonical(spec: InvoiceSpec) -> CanonicalInvoice:
    """Ground truth: exactly what is printed on the document."""
    return apply_layout_visibility(compute_full(spec), spec)


def compute_full(spec: InvoiceSpec) -> CanonicalInvoice:
    """The complete computed invoice (all fields) that the renderer draws from."""
    vendor = data.vendor_by_code()[spec.vendor_code]
    gstins = data.vendor_gstins()
    intra = {"auto": is_intra_state(spec), "igst": False, "cgst_sgst": True}[spec.tax_mode]

    lines: list[CanonicalLine] = []
    for n, li in enumerate(spec.lines, start=1):
        item = data.ITEMS.get(li.item_code) if li.item_code else None
        rate = li.rate if li.rate is not None else item.rate
        if spec.prices_include_tax:
            unit_printed = q2(li.unit_price * (100 + rate) / 100)
            gross = q2(li.qty * unit_printed)
            taxable = q2(gross * 100 / (100 + rate))
            tax = gross - taxable
            cgst = q2(tax / 2) if intra else None
            sgst = (tax - cgst) if intra else None
            igst = None if intra else tax
            line_total = gross
        else:
            unit_printed = li.unit_price
            taxable = li.taxable_override if li.taxable_override is not None else q2(li.qty * li.unit_price)
            cgst = q2(taxable * rate / 200) if intra else None
            sgst = cgst if intra else None
            igst = None if intra else q2(taxable * rate / 100)
            line_total = taxable + (cgst or 0) + (sgst or 0) + (igst or 0)
        lines.append(CanonicalLine(
            line_no=n, description=li.description or (item.description if item else None),
            item_code=li.item_code, hsn_sac=li.hsn_sac or (item.hsn_sac if item else None),
            qty=li.qty, uom=li.uom or (item.uom if item else None), unit_price=unit_printed,
            taxable_value=taxable, tax_rate=rate, cgst_amount=cgst, sgst_amount=sgst,
            igst_amount=igst, line_total=line_total,
        ))

    subtotal = sum((ln.taxable_value for ln in lines), Decimal("0"))
    cgst_t = sum((ln.cgst_amount or Decimal("0") for ln in lines), Decimal("0")) if intra else None
    sgst_t = sum((ln.sgst_amount or Decimal("0") for ln in lines), Decimal("0")) if intra else None
    igst_t = None if intra else sum((ln.igst_amount or Decimal("0") for ln in lines), Decimal("0"))
    tax_total = (cgst_t or 0) + (sgst_t or 0) + (igst_t or 0)
    pre = subtotal + tax_total
    if LAYOUT_ROUNDS[spec.layout]:
        total = round_rupee(pre)
        round_off = q2(total - pre)
    else:
        total, round_off = pre, None

    inv = CanonicalInvoice(
        invoice_number=spec.invoice_number, invoice_date=spec.invoice_date,
        vendor_name=spec.vendor_name_printed or vendor.legal_name,
        vendor_gstin=spec.gstin_printed or gstins[spec.vendor_code],
        vendor_address=None,  # filled by renderer-independent address below
        buyer_name=data.COMPANY["legal_name"], buyer_gstin=data.COMPANY["gstin"],
        po_reference=spec.po_reference, reference_notes=spec.reference_notes,
        place_of_supply="Karnataka (29)", currency="INR", prices_include_tax=spec.prices_include_tax,
        lines=lines, subtotal=subtotal, cgst_total=cgst_t, sgst_total=sgst_t, igst_total=igst_t,
        tax_total=tax_total, round_off=round_off, total=total,
    )
    from paycare.seed.loader import vendor_address  # local import avoids a cycle at module load
    inv.vendor_address = vendor_address(vendor)
    return inv


def apply_layout_visibility(inv: CanonicalInvoice, spec: InvoiceSpec) -> CanonicalInvoice:
    """Null out every field the layout does not print (and anything explicitly omitted)."""
    line_fields = LAYOUT_LINE_FIELDS[spec.layout]
    header_fields = LAYOUT_HEADER_FIELDS[spec.layout]
    new_lines = []
    for ln in inv.lines:
        d = ln.model_dump()
        for k in list(d):
            if k != "line_no" and k not in line_fields:
                d[k] = None
        new_lines.append(CanonicalLine(**d))
    d = inv.model_dump()
    d["lines"] = new_lines
    for k in ("subtotal", "cgst_total", "sgst_total", "igst_total", "tax_total", "round_off", "total"):
        if k not in header_fields or k in spec.omit:
            d[k] = None
    if "total" in spec.omit:
        d["round_off"] = None
    # vendor_address is never part of the ground truth we score (layouts wrap it differently)
    d["vendor_address"] = None
    return CanonicalInvoice(**d)
