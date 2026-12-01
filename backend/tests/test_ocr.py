"""Independent OCR cross-check on real scanned samples. Requires Tesseract (Docker image):
  docker run --rm -v ${PWD}:/app -w /app/backend paycare-base python -m pytest tests/test_ocr.py
Skipped automatically where Tesseract is not installed."""

import pytest

from paycare.config import REPO_ROOT
from paycare.docintel import ocr, pipeline
from paycare.synth.specs import build_specs
from tests.oracle import OracleClient, verbatim_json

pytestmark = pytest.mark.skipif(not ocr.tesseract_available(), reason="Tesseract not installed")
SPECS = {s.id: s for s in build_specs()}


def evidence_for(inv_id: str, **overrides):
    spec = SPECS[inv_id]
    pdf = (REPO_ROOT / "data" / "invoices" / spec.filename).read_bytes()
    return pipeline.run(pdf, OracleClient(verbatim_json(spec, **overrides)), use_ocr=True).evidence


@pytest.mark.parametrize("inv_id", ["X7", "X10", "E3b"])
def test_good_and_medium_scans_are_fully_cross_checked(inv_id):
    levels = {p: e.level for p, e in evidence_for(inv_id).items() if e.level != "NOT_FOUND"}
    assert set(levels.values()) == {"CROSS_CHECKED"}, levels


def test_poor_scan_leaves_some_fields_unverified():
    levels = [e.level for e in evidence_for("E2a").values() if e.level != "NOT_FOUND"]
    assert "CROSS_CHECKED" in levels and any(lv != "CROSS_CHECKED" for lv in levels)


def test_model_misreading_on_scan_is_not_confirmed_by_ocr():
    # model "reads" the total wrong; OCR finds the real total, not this one
    ev = evidence_for("X10", total="88,544.00")
    assert ev["total"].level != "CROSS_CHECKED"
