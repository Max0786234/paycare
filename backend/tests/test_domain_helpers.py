from decimal import Decimal

import pytest

from paycare.domain.gst import check_char, make_gstin, normalize_gstin, validate_gstin
from paycare.domain.money import D, amount_in_words, format_inr, q2, round_rupee
from paycare.domain.normalize import normalize_invoice_number, normalize_name, normalize_po_reference


# --- GSTIN (offline) -------------------------------------------------------------------
def test_published_sample_gstin_has_valid_checksum():
    r = validate_gstin("27AAPFU0939F1ZV")
    assert r.format_valid and r.checksum_valid and r.state_name == "Maharashtra"
    assert "registration not verified" in r.message


def test_single_character_change_breaks_checksum():
    assert not validate_gstin("27AAPFU0939F1ZX").checksum_valid
    assert not validate_gstin("27AAPFU9039F1ZV").checksum_valid  # transposed digits


def test_make_gstin_round_trips():
    g = make_gstin("29", "AABCA4821K")
    assert len(g) == 15 and validate_gstin(g).checksum_valid and g[14] == check_char(g[:14])


@pytest.mark.parametrize("raw,reason", [
    (None, "not present"), ("", "not present"), ("29ABC", "structure"), ("88AAPFU0939F1ZV", "Unknown GST state"),
])
def test_invalid_gstins(raw, reason):
    r = validate_gstin(raw)
    assert not r.checksum_valid and reason in r.message


def test_gstin_normalisation_strips_spaces_and_case():
    assert normalize_gstin(" 27aapfu 0939-f1zv ") == "27AAPFU0939F1ZV"


# --- money -------------------------------------------------------------------------------
def test_indian_grouping_and_words():
    assert format_inr(D("690300")) == "6,90,300.00"
    assert format_inr(D("12345678.9")) == "1,23,45,678.90"
    assert format_inr(D("999")) == "999.00"
    assert amount_in_words(D("690300")) == "Rupees Six Lakh Ninety Thousand Three Hundred Only"
    assert amount_in_words(D("100.50")) == "Rupees One Hundred and Fifty Paise Only"


def test_rounding_is_half_up_and_floats_rejected():
    assert q2(D("2.345")) == Decimal("2.35")
    assert round_rupee(D("79531.50")) == Decimal("79532")
    with pytest.raises(TypeError):
        D(0.1)


# --- normalisation -----------------------------------------------------------------------
def test_reformatted_invoice_numbers_normalise_identically():
    assert normalize_invoice_number("INV-2026-0042") == normalize_invoice_number("INV/2026/42") == "INV202642"
    assert normalize_invoice_number("INV-2026-0057") != normalize_invoice_number("INV-2026-0042")
    assert normalize_invoice_number("TW/2026-27/0458") == "TW202627458"
    assert normalize_invoice_number(None) is None


@pytest.mark.parametrize("raw,expected", [
    ("PO No.: PO-2026-0101", "PO-2026-0101"),
    ("Your PO: PO/2026/0102", "PO-2026-0102"),
    ("PO#: PO-2026-0114", "PO-2026-0114"),
    ("po 2026/101", "PO-2026-0101"),
    ("Ref: your order dated 14-Oct-2026", None),
    (None, None),
])
def test_po_reference_normalisation(raw, expected):
    assert normalize_po_reference(raw) == expected


def test_vendor_name_normalisation_ignores_legal_suffixes():
    assert normalize_name("Bangalore Digital Systems Private Limited") == normalize_name(
        "Bangalore Digital Systems Pvt. Ltd.") == "bangalore digital systems"
    assert normalize_name("NORTHSTAR IT SOLUTIONS PVT LTD") == normalize_name("Northstar IT Solutions Pvt. Ltd.")
    assert normalize_name("Chennai Cables & Wires") == "chennai cables wires"
