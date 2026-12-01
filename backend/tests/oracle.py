"""TEST-ONLY: an 'oracle transcriber' that returns exactly what is printed on a synthetic invoice,
formatted the way it is printed. It lets the parse → evidence → rules path be tested offline.
It is never used by the application."""

from __future__ import annotations

import json

from paycare.docintel.llm import LLMResponse
from paycare.domain.money import format_inr
from paycare.synth.specs import InvoiceSpec, build_canonical


def verbatim_json(spec: InvoiceSpec, **overrides) -> dict:
    inv = build_canonical(spec)

    def m(v):
        return None if v is None else format_inr(v)

    def q(v):
        return None if v is None else (f"{v:.0f}" if v == v.to_integral_value() else str(v))

    out = {
        "document_type": "invoice", "invoice_number": inv.invoice_number,
        "invoice_date": spec.invoice_date.strftime(spec.date_format), "vendor_name": inv.vendor_name,
        "vendor_gstin": inv.vendor_gstin, "buyer_name": inv.buyer_name, "buyer_gstin": inv.buyer_gstin,
        "po_reference": inv.po_reference, "reference_notes": inv.reference_notes, "place_of_supply": "Karnataka (29)",
        "currency": "INR", "prices_include_tax": inv.prices_include_tax,
        "lines": [{"description": ln.description, "item_code": ln.item_code, "hsn_sac": ln.hsn_sac, "qty": q(ln.qty),
                   "uom": ln.uom, "unit_price": m(ln.unit_price), "taxable_value": m(ln.taxable_value),
                   "tax_rate": q(ln.tax_rate), "cgst_amount": m(ln.cgst_amount), "sgst_amount": m(ln.sgst_amount),
                   "igst_amount": m(ln.igst_amount), "line_total": m(ln.line_total)} for ln in inv.lines],
        "subtotal": m(inv.subtotal), "cgst_total": m(inv.cgst_total), "sgst_total": m(inv.sgst_total),
        "igst_total": m(inv.igst_total), "round_off": m(inv.round_off), "total": m(inv.total),
    }
    out.update(overrides)
    return out


class OracleClient:
    model = "test-oracle"

    def __init__(self, payload: dict, wrap_in_fence: bool = False):
        self.payload = payload
        self.wrap = wrap_in_fence
        self.calls = 0

    def complete(self, messages, json_schema):
        self.calls += 1
        text = json.dumps(self.payload)
        if self.wrap:
            text = f"Here you go:\n```json\n{text}\n```"
        return LLMResponse(content=text, model=self.model, provider="test", latency_ms=1)
