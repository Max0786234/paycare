"""The committed sample PDFs must agree with their ground truth and with the generator."""

import hashlib
import json
from decimal import Decimal

import pymupdf
import pytest

from paycare.config import REPO_ROOT
from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.gst import validate_gstin
from paycare.domain.money import format_inr
from paycare.domain.normalize import normalize_invoice_number, normalize_po_reference
from paycare.policy import CHECK_CATALOG
from paycare.seed import data
from paycare.synth.render import render_pdf
from paycare.synth.specs import build_canonical, build_specs

DATA = REPO_ROOT / "data"
SPECS = build_specs()
IDS = [s.id for s in SPECS]


def gt(inv_id: str) -> dict:
    return json.loads((DATA / "ground_truth" / f"{inv_id}.json").read_text(encoding="utf-8"))


def pdf_text(path) -> str:
    with pymupdf.open(path) as doc:
        return "".join(p.get_text() for p in doc)


def test_dataset_shape():
    assert len(SPECS) == 21
    assert sum(1 for s in SPECS if s.scan) == 5
    assert {s.layout for s in SPECS} == {"classic", "modern", "retail", "services"}


@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_committed_files_match_generator(spec):
    record = gt(spec.id)
    pdf = (DATA / record["file"]).read_bytes()
    assert hashlib.sha256(pdf).hexdigest() == record["sha256"]
    # ground truth on disk == ground truth the code produces today
    assert CanonicalInvoice.model_validate(record["invoice"]) == build_canonical(spec)


@pytest.mark.parametrize("spec", [s for s in SPECS if not s.scan], ids=[s.id for s in SPECS if not s.scan])
def test_digital_pdfs_print_what_ground_truth_says(spec):
    text = pdf_text(DATA / gt(spec.id)["file"])
    inv = build_canonical(spec)
    assert inv.invoice_number in text
    assert inv.vendor_gstin in text
    if inv.total is not None:
        assert format_inr(inv.total) in text
    for ln in inv.lines:
        if ln.unit_price is not None:
            assert format_inr(ln.unit_price) in text


@pytest.mark.parametrize("spec", [s for s in SPECS if s.scan], ids=[s.id for s in SPECS if s.scan])
def test_scanned_pdfs_have_no_text_layer(spec):
    assert pdf_text(DATA / gt(spec.id)["file"]).strip() == ""


def test_digital_render_is_deterministic():
    spec = SPECS[0]
    assert render_pdf(spec) == render_pdf(spec)


@pytest.mark.parametrize("spec", [s for s in SPECS if s.id != "X3"], ids=[s.id for s in SPECS if s.id != "X3"])
def test_ground_truth_arithmetic_is_consistent(spec):
    inv = build_canonical(spec)
    for ln in inv.lines:
        if ln.taxable_value is not None and not inv.prices_include_tax:
            assert ln.taxable_value == ln.qty * ln.unit_price
    if inv.total is not None and inv.subtotal is not None:
        tax = sum(v or Decimal(0) for v in (inv.cgst_total, inv.sgst_total, inv.igst_total))
        assert abs(inv.subtotal + tax + (inv.round_off or 0) - inv.total) < Decimal("0.01")


def test_edge_case_fixtures_have_the_intended_defects():
    by = {s.id: build_canonical(s) for s in SPECS}
    # E2a: implied PO only
    assert by["E2a"].po_reference is None and "14-Oct-2026" in by["E2a"].reference_notes
    # E2b: no total printed
    assert by["E2b"].total is None
    # E3a vs E3b: reformatted number, same vendor, same amount
    assert normalize_invoice_number(by["E3a"].invoice_number) == normalize_invoice_number(by["E3b"].invoice_number)
    assert by["E3a"].subtotal == by["E3b"].subtotal
    # E4a: 3% over PO price on monitors
    assert by["E4a"].lines[0].unit_price == Decimal("12360")
    # E4b: intra-state vendor charging IGST
    assert by["E4b"].igst_total is not None and data.vendor_by_code()["V006"].state_code == "29"
    # X3: printed taxable != qty x rate
    ln = by["X3"].lines[0]
    assert ln.taxable_value != ln.qty * ln.unit_price
    # X8: GSTIN typo fails checksum while every other invoice GSTIN passes
    assert not validate_gstin(by["X8"].vendor_gstin).checksum_valid
    assert all(validate_gstin(i.vendor_gstin).checksum_valid for k, i in by.items() if k != "X8")
    # X5: tax-inclusive prices
    assert by["X5"].prices_include_tax and by["X5"].lines[0].unit_price == Decimal("306.80")


def test_explicit_po_references_normalise_to_expected_po():
    for s in SPECS:
        if s.expected.get("po_match") == "explicit":
            assert normalize_po_reference(s.po_ref_printed) == s.expected["po_number"], s.id


def test_expected_check_codes_are_registered():
    for s in SPECS:
        for code in s.expected.get("must_flag", []) + s.expected.get("must_not_flag", []):
            assert code in CHECK_CATALOG, (s.id, code)
        assert s.expected["outcome"] in ("APPROVED_FOR_AUTHORISATION", "REVIEW_REQUIRED", "BLOCKED")


def test_manifest_references_existing_invoices():
    manifest = json.loads((DATA / "scenarios" / "manifest.json").read_text(encoding="utf-8"))
    for sc in manifest["scenarios"]:
        for step in sc["steps"]:
            if "invoice" in step:
                assert step["invoice"] in manifest["invoices"], (sc["key"], step)
    assert {sc["key"] for sc in manifest["scenarios"]} >= {
        "happy", "edge1_split", "edge2_scanned", "edge3_duplicate", "edge4_tolerance_gst"}
