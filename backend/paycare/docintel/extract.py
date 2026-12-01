"""Stage 3 — extraction. The model transcribes verbatim strings; this module validates the JSON
(Pydantic), repairs once if invalid, and converts strings to typed values deterministically."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from paycare.docintel.analyze import DocumentAnalysis
from paycare.docintel.llm import ChatClient, LLMError
from paycare.docintel.parse import clean_str, parse_amount, parse_date, parse_rate
from paycare.docintel.prompts import PROMPT_VERSION, SYSTEM_PROMPT, VISION_ADDENDUM, output_schema
from paycare.domain.canonical import CanonicalInvoice, CanonicalLine


class RawLine(BaseModel):
    model_config = ConfigDict(extra="ignore")
    description: str | None = None
    item_code: str | None = None
    hsn_sac: str | None = None
    qty: str | None = None
    uom: str | None = None
    unit_price: str | None = None
    taxable_value: str | None = None
    tax_rate: str | None = None
    cgst_amount: str | None = None
    sgst_amount: str | None = None
    igst_amount: str | None = None
    line_total: str | None = None


class RawInvoice(BaseModel):
    """What the model returns: verbatim strings only (numbers as printed)."""

    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)
    document_type: str | None = "invoice"
    invoice_number: str | None = None
    invoice_date: str | None = None
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    po_reference: str | None = None
    reference_notes: str | None = None
    place_of_supply: str | None = None
    currency: str | None = None
    prices_include_tax: bool | None = False
    lines: list[RawLine] = []
    subtotal: str | None = None
    cgst_total: str | None = None
    sgst_total: str | None = None
    igst_total: str | None = None
    round_off: str | None = None
    total: str | None = None
    regions: dict[str, dict[str, Any]] | None = None


@dataclass
class ExtractionOutcome:
    method: str
    canonical: CanonicalInvoice
    raw: dict[str, Any]
    regions: dict[str, dict[str, Any]]
    parse_notes: list[str]
    model_id: str
    provider: str
    prompt_version: str
    latency_ms: int
    usage: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1


def cache_key(sha256: str, model: str, method: str) -> str:
    return hashlib.sha256(f"{sha256}|{model}|{method}|{PROMPT_VERSION}".encode()).hexdigest()


def _json_from(content: str) -> dict:
    s = content.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    elif not s.startswith("{"):
        start, end = s.find("{"), s.rfind("}")
        if start >= 0 and end > start:
            s = s[start:end + 1]
    return json.loads(s)


def build_messages(analysis: DocumentAnalysis) -> tuple[list[dict], bool]:
    vision = analysis.method == "vision"
    if not vision:
        pages = "\n\n".join(f"=== Page {p.page_no} ===\n{p.text}" for p in analysis.pages)
        return [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Transcribe this invoice (text layer extracted from a PDF):\n\n{pages}"}], False
    content: list[dict] = [{"type": "text", "text": "Transcribe this scanned invoice. Pages follow in order."}]
    for p in analysis.pages:
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/png;base64," + base64.b64encode(p.png).decode()}})
    return [{"role": "system", "content": SYSTEM_PROMPT + VISION_ADDENDUM}, {"role": "user", "content": content}], True


def to_canonical(raw: RawInvoice) -> tuple[CanonicalInvoice, list[str]]:
    notes: list[str] = []

    def amount(label: str, s: str | None):
        if s is not None and not str(s).strip():
            return None  # empty string = not printed
        v = parse_amount(s)
        if s is not None and v is None:
            notes.append(f"{label}: could not parse '{s}' as an amount; treated as missing")
        return v

    lines = []
    for i, ln in enumerate(raw.lines, start=1):
        rate = parse_rate(ln.tax_rate)
        if ln.tax_rate is not None and rate is None:
            notes.append(f"line {i} tax rate '{ln.tax_rate}' not understood")
        lines.append(CanonicalLine(
            line_no=i, description=clean_str(ln.description), item_code=clean_str(ln.item_code),
            hsn_sac=clean_str(ln.hsn_sac), qty=amount(f"line {i} qty", ln.qty), uom=clean_str(ln.uom),
            unit_price=amount(f"line {i} unit price", ln.unit_price),
            taxable_value=amount(f"line {i} taxable value", ln.taxable_value), tax_rate=rate,
            cgst_amount=amount(f"line {i} CGST", ln.cgst_amount), sgst_amount=amount(f"line {i} SGST", ln.sgst_amount),
            igst_amount=amount(f"line {i} IGST", ln.igst_amount), line_total=amount(f"line {i} total", ln.line_total)))
    inv_date = parse_date(raw.invoice_date)
    if raw.invoice_date and inv_date is None:
        notes.append(f"invoice date '{raw.invoice_date}' not in a recognised format; treated as missing")
    cg, sg, ig = amount("CGST total", raw.cgst_total), amount("SGST total", raw.sgst_total), amount("IGST total", raw.igst_total)
    currency = clean_str(raw.currency)
    if currency and currency.upper() in ("₹", "RS", "RS.", "RUPEES", "INR"):
        currency = "INR"
    doc_type = raw.document_type if raw.document_type in ("invoice", "credit_note") else "unknown"
    return CanonicalInvoice(
        document_type=doc_type, invoice_number=clean_str(raw.invoice_number), invoice_date=inv_date,
        vendor_name=clean_str(raw.vendor_name), vendor_gstin=clean_str(raw.vendor_gstin),
        buyer_name=clean_str(raw.buyer_name), buyer_gstin=clean_str(raw.buyer_gstin),
        po_reference=clean_str(raw.po_reference), reference_notes=clean_str(raw.reference_notes),
        place_of_supply=clean_str(raw.place_of_supply), currency=currency,
        prices_include_tax=bool(raw.prices_include_tax), lines=lines, subtotal=amount("subtotal", raw.subtotal),
        cgst_total=cg, sgst_total=sg, igst_total=ig, tax_total=None,  # derived sums belong to the rules engine
        round_off=amount("round off", raw.round_off), total=amount("total", raw.total),
    ), notes


def extract(analysis: DocumentAnalysis, client: ChatClient) -> ExtractionOutcome:
    messages, vision = build_messages(analysis)
    schema = output_schema(vision)
    resp = client.complete(messages, schema)
    attempts, total_latency = 1, resp.latency_ms
    try:
        raw = RawInvoice.model_validate(_json_from(resp.content))
    except (json.JSONDecodeError, ValidationError) as exc:
        repair = messages + [{"role": "assistant", "content": resp.content[:6000]},
                             {"role": "user", "content": f"That was not valid JSON for the schema ({exc.__class__.__name__}: "
                                                         f"{str(exc)[:400]}). Return ONLY the corrected JSON object."}]
        resp = client.complete(repair, schema)
        attempts, total_latency = 2, total_latency + resp.latency_ms
        try:
            raw = RawInvoice.model_validate(_json_from(resp.content))
        except (json.JSONDecodeError, ValidationError) as exc2:
            raise LLMError(f"Model output failed schema validation after repair: {str(exc2)[:300]}") from exc2
    canonical, notes = to_canonical(raw)
    if not resp.structured:
        notes.append("Provider did not support structured output; JSON validated after the fact.")
    return ExtractionOutcome(
        method="vision" if vision else "text", canonical=canonical, raw=raw.model_dump(exclude={"regions"}),
        regions=raw.regions or {}, parse_notes=notes, model_id=resp.model, provider=resp.provider,
        prompt_version=PROMPT_VERSION, latency_ms=total_latency, usage=resp.usage, attempts=attempts)
