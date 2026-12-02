"""Document intelligence, tested offline (no live model): analysis, parsing, evidence, LLM client
behaviour (mocked HTTP), and the full parse → evidence → rules path via a test-only oracle."""

import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from paycare.config import REPO_ROOT
from paycare.docintel import pipeline
from paycare.docintel.analyze import analyze_pdf
from paycare.docintel.evidence import build_evidence, verification_map
from paycare.docintel.extract import extract
from paycare.docintel.llm import LLMError, LLMResponse, OpenAICompatibleClient
from paycare.docintel.parse import parse_amount, parse_date, parse_rate
from paycare.domain.canonical import CanonicalInvoice
from paycare.policy import DEFAULT_POLICY
from paycare.rules.engine import evaluate
from paycare.rules.repository import InMemoryRepository
from paycare.synth.specs import build_canonical, build_specs
from tests.oracle import OracleClient, verbatim_json

DATA = REPO_ROOT / "data"
SPECS = {s.id: s for s in build_specs()}
DIGITAL = [s for s in SPECS.values() if not s.scan]
SCANNED = [s for s in SPECS.values() if s.scan]


def pdf(spec) -> bytes:
    return (DATA / "invoices" / spec.filename).read_bytes()


# --- analysis ------------------------------------------------------------------------------
def test_text_layer_detection():
    assert analyze_pdf(pdf(SPECS["H1"])).method == "text"
    a = analyze_pdf(pdf(SPECS["E2a"]))
    assert a.method == "vision" and a.is_scanned and a.pages[0].png.startswith(b"\x89PNG")


def test_unreadable_pdf_reports_error():
    a = analyze_pdf(b"not a pdf at all")
    assert a.error and a.page_count == 0


def test_words_are_normalised():
    a = analyze_pdf(pdf(SPECS["H1"]))
    assert all(0 <= w.x0 < w.x1 <= 1000 and 0 <= w.y0 < w.y1 <= 1000 for w in a.pages[0].words)


# --- deterministic parsing -------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    ("6,90,300.00", Decimal("690300.00")), ("₹ 1,23,456.5", Decimal("123456.5")), ("INR 500", Decimal("500")),
    ("Rs. 85,000/-", Decimal("85000")), ("(250.00)", Decimal("-250.00")), ("12,000.00", Decimal("12000.00")),
    ("abc", None), ("", None), (None, None), ("1.2.3", None),
])
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("03-Nov-2026", date(2026, 11, 3)), ("02/11/2026", date(2026, 11, 2)), ("2026-11-05", date(2026, 11, 5)),
    ("November 5, 2026", date(2026, 11, 5)), ("31/02/2026", None), ("next Tuesday", None),
])
def test_parse_date_day_first(raw, expected):
    assert parse_date(raw) == expected


def test_parse_rate_rejects_out_of_range():
    assert parse_rate("18%") == Decimal("18") and parse_rate("180") is None


# --- evidence -------------------------------------------------------------------------------
@pytest.mark.parametrize("spec", DIGITAL, ids=[s.id for s in DIGITAL])
def test_every_digital_critical_field_found_in_text_layer(spec):
    ev = build_evidence(build_canonical(spec), analyze_pdf(pdf(spec)))
    levels = {p: e.level for p, e in ev.items() if e.level != "NOT_FOUND"}
    assert set(levels.values()) == {"TEXT_LAYER_MATCH"}, levels
    assert all(e.bbox and e.crop_png for e in ev.values() if e.level == "TEXT_LAYER_MATCH")


def test_misread_value_on_digital_pdf_is_not_verified():
    inv = build_canonical(SPECS["H1"])
    tampered = inv.model_copy(update={"total": inv.total + 1000})
    ev = build_evidence(tampered, analyze_pdf(pdf(SPECS["H1"])))
    assert ev["total"].level == "PAGE_ONLY" and "Not found verbatim" in ev["total"].notes


def _scan_case():
    spec = SPECS["X10"]
    return build_canonical(spec), analyze_pdf(pdf(spec))


def test_scan_without_ocr_or_region_is_page_only():
    inv, a = _scan_case()
    assert build_evidence(inv, a)["total"].level == "PAGE_ONLY"


def test_scan_region_without_ocr_is_vision_only():
    inv, a = _scan_case()
    ev = build_evidence(inv, a, regions={"total": {"page": 1, "bbox": [800, 380, 960, 400], "text": "83,544.00"}})
    assert ev["total"].level == "VISION_ONLY" and ev["total"].crop_png


def test_scan_region_cross_checked_or_conflict_by_independent_read():
    inv, a = _scan_case()
    region = {"total": {"page": 1, "bbox": [800, 380, 960, 400], "text": "83,544.00"}}
    agree = build_evidence(inv, a, regions=region, crop_reader=lambda png, bbox, kind: "83,544.00")
    disagree = build_evidence(inv, a, regions=region, crop_reader=lambda png, bbox, kind: "88,544.00")
    assert agree["total"].level == "CROSS_CHECKED"
    assert disagree["total"].level == "CONFLICT" and "88,544.00" in disagree["total"].notes


def test_invalid_region_bbox_is_rejected():
    inv, a = _scan_case()
    ev = build_evidence(inv, a, regions={"total": {"page": 1, "bbox": [900, 10, 100, 5]}},
                        crop_reader=lambda *a: "83,544.00")
    assert ev["total"].level == "PAGE_ONLY"


# --- LLM client (mocked HTTP) ----------------------------------------------------------------
def _client(handler, **kw):
    return OpenAICompatibleClient("gsk_test", "test/model", transport=httpx.MockTransport(handler), sleep=lambda s: None, **kw)


def _ok(content="{}"):
    return httpx.Response(200, json={"model": "test/model", "choices": [{"message": {"content": content}}],
                                     "usage": {"total_tokens": 10}})


def test_client_success_sends_auth_and_schema():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return _ok('{"a": 1}')

    r = _client(handler).complete([{"role": "user", "content": "x"}], {"type": "object"})
    assert seen["auth"] == "Bearer gsk_test" and seen["body"]["response_format"]["type"] == "json_schema"
    assert seen["body"]["temperature"] == 0 and r.content == '{"a": 1}' and r.structured


def test_client_retries_rate_limit_then_succeeds():
    calls = iter([httpx.Response(429, text="slow down"), _ok()])
    assert _client(lambda req: next(calls)).complete([], None).content == "{}"


def test_client_honours_provider_wait_on_rate_limit():
    waits = []
    calls = iter([httpx.Response(429, text='{"error":{"message":"Rate limit reached ... Please try again in 15.6s."}}'),
                  httpx.Response(429, headers={"retry-after": "3"}, text="slow"), _ok()])
    c = OpenAICompatibleClient("k", "m", transport=httpx.MockTransport(lambda req: next(calls)), sleep=waits.append)
    c.complete([], None)
    assert waits == [16.1, 3.5]


def test_client_falls_back_when_structured_output_unsupported():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        if bodies[-1].get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, text="response_format json_schema is not supported by this provider")
        return _ok()

    r = _client(handler).complete([], {"type": "object"})
    assert not r.structured and bodies[-1]["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in bodies[-1]["messages"][-1]["content"]


def test_client_falls_back_when_constrained_decoding_fails():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        if bodies[-1]["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": {"code": "json_validate_failed",
                                                       "message": "Failed to generate JSON."}})
        return _ok('{"invoice_number": "X"}')

    r = _client(handler).complete([{"role": "user", "content": "x"}], {"type": "object"})
    assert r.content == '{"invoice_number": "X"}' and not r.structured and len(bodies) == 2


def test_client_gives_up_with_llm_error():
    with pytest.raises(LLMError, match="HTTP 503"):
        _client(lambda req: httpx.Response(503, text="down"), max_retries=2).complete([], None)


def test_client_requires_token():
    with pytest.raises(LLMError, match="API key is not configured"):
        OpenAICompatibleClient("", "m")


# --- extraction parse path ------------------------------------------------------------------
def _compare(extracted: CanonicalInvoice, truth: CanonicalInvoice):
    a = extracted.model_dump(exclude={"tax_total", "vendor_address"})
    b = truth.model_dump(exclude={"tax_total", "vendor_address"})
    assert a == b


@pytest.mark.parametrize("spec", DIGITAL, ids=[s.id for s in DIGITAL])
def test_verbatim_transcription_parses_to_ground_truth(spec):
    out = extract(analyze_pdf(pdf(spec)), OracleClient(verbatim_json(spec)))
    assert out.method == "text" and not out.parse_notes
    _compare(out.canonical, build_canonical(spec))


def test_fenced_json_is_accepted():
    out = extract(analyze_pdf(pdf(SPECS["H1"])), OracleClient(verbatim_json(SPECS["H1"]), wrap_in_fence=True))
    assert out.canonical.invoice_number == "TW/2026-27/0458"


def test_invalid_json_triggers_one_repair():
    class Flaky:
        model = "flaky"

        def __init__(self):
            self.n = 0

        def complete(self, messages, schema):
            self.n += 1
            body = "{not json" if self.n == 1 else json.dumps(verbatim_json(SPECS["H1"]))
            return LLMResponse(body, "flaky", "test", 1)

    c = Flaky()
    out = extract(analyze_pdf(pdf(SPECS["H1"])), c)
    assert c.n == 2 and out.attempts == 2 and out.canonical.total == Decimal("690300.00")


def test_unparseable_value_becomes_missing_with_note():
    out = extract(analyze_pdf(pdf(SPECS["H1"])), OracleClient(verbatim_json(SPECS["H1"], total="six lakh")))
    assert out.canonical.total is None and any("total" in n for n in out.parse_notes)


# --- full offline path: transcription → evidence → rules ----------------------------------------
STANDALONE = ["H1", "E4a", "E4b", "X1", "X2", "X3", "X4", "X5", "X6", "X8", "X9"]


@pytest.mark.parametrize("inv_id", STANDALONE)
def test_pipeline_with_perfect_transcription_reaches_expected_outcome(inv_id):
    spec = SPECS[inv_id]
    res = pipeline.run(pdf(spec), OracleClient(verbatim_json(spec)), use_ocr=False)
    assert set(res.verification.values()) == {"TEXT_LAYER_MATCH"}
    out = evaluate(res.extraction.canonical, res.verification, InMemoryRepository.from_seed(), DEFAULT_POLICY,
                   invoice_id=1, today=date(2026, 12, 1))
    assert out.decision.outcome == spec.expected["outcome"]


def test_hallucinated_total_is_caught_by_evidence_layer():
    spec = SPECS["H1"]
    res = pipeline.run(pdf(spec), OracleClient(verbatim_json(spec, total="6,95,300.00")), use_ocr=False)
    assert res.verification["total"] == "PAGE_ONLY"
    out = evaluate(res.extraction.canonical, res.verification, InMemoryRepository.from_seed(), DEFAULT_POLICY,
                   invoice_id=1, today=date(2026, 12, 1))
    assert out.decision.outcome == "REVIEW_REQUIRED"
    assert {"CRITICAL_FIELD_UNVERIFIED", "TOTAL_MISMATCH"} <= out.flagged_codes()


def test_scan_without_ocr_never_auto_approves():
    spec = SPECS["X10"]  # clean scan that otherwise fully matches
    res = pipeline.run(pdf(spec), OracleClient(verbatim_json(spec)), use_ocr=False)
    out = evaluate(res.extraction.canonical, res.verification, InMemoryRepository.from_seed(), DEFAULT_POLICY,
                   invoice_id=1, today=date(2026, 12, 1))
    assert out.decision.outcome == "REVIEW_REQUIRED" and "CRITICAL_FIELD_UNVERIFIED" in out.flagged_codes()
