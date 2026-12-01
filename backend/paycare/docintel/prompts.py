"""Extraction prompt and output schema. The model TRANSCRIBES; it never calculates or infers."""

from __future__ import annotations

PROMPT_VERSION = "2026.12.3"

SYSTEM_PROMPT = """You are a meticulous accounts-payable data-entry clerk. You transcribe supplier invoices into JSON.

Rules — follow all of them:
1. Copy every value EXACTLY as printed (same digits, commas, separators, date format). Example: if the page shows "6,90,300.00" return "6,90,300.00"; if it shows "03-Nov-2026" return "03-Nov-2026".
2. If a value is not printed on the document, return null. NEVER calculate, infer, guess or fill in a value — not even a total that could be added up.
3. "vendor" is the party that ISSUED the invoice (seller). "buyer" is the bill-to party.
4. po_reference: only an explicit purchase-order identifier as printed (e.g. "PO-2026-0101", "PO/2026/0102"). If the document only refers to an order in words (e.g. "your order dated 14-Oct"), set po_reference to null and copy that wording into reference_notes.
5. Line items: one object per printed row, in order. qty is the number only; uom is the unit printed next to it (e.g. "EA", "REAM"), or null. unit_price is the printed rate per unit. taxable_value is the printed pre-tax amount for the row; line_total is the printed row total INCLUDING tax. If a row has a single "Amount" column and tax is only shown in a summary below the table, that amount is the pre-tax taxable_value and line_total is null. Leave any column that is not printed in the row as null (do not copy summary values into rows).
6. tax_rate is the GST % printed IN THE ROW (e.g. "18"). If the rate appears only in a summary line (e.g. "CGST @ 9%"), set the row's tax_rate to null.
7. prices_include_tax is true only if the document states that prices/rates are inclusive of GST.
8. Totals: subtotal = printed taxable value / subtotal; cgst_total, sgst_total, igst_total = printed tax totals; round_off = printed round-off; total = printed grand total / amount payable. null when not printed.
9. document_type is "credit_note" only if the document is titled as a credit note.
Return only the JSON object."""

VISION_ADDENDUM = """
10. For each of these fields, also report WHERE it is printed, in "regions": invoice_number, invoice_date, vendor_gstin, po_reference, total, and for each line i: "lines[i].qty", "lines[i].unit_price" (i starts at 0).
    Each region is {"page": <1-based page number>, "bbox": [x0, y0, x1, y1], "text": "<exactly what you read there>"} with coordinates normalised to 0-1000 relative to the page image width and height (x0,y0 = top-left).
    Omit a region if the field is not printed."""

_STR = {"type": ["string", "null"]}

LINE_SCHEMA = {
    "type": "object",
    "properties": {k: _STR for k in ("description", "item_code", "hsn_sac", "qty", "uom", "unit_price",
                                     "taxable_value", "tax_rate", "cgst_amount", "sgst_amount", "igst_amount",
                                     "line_total")},
    "additionalProperties": False,
}
# Every key is required (value may be null): models in structured-output mode otherwise omit
# optional keys entirely instead of transcribing them.
LINE_SCHEMA["required"] = list(LINE_SCHEMA["properties"])

HEADER_FIELDS = ("invoice_number", "invoice_date", "vendor_name", "vendor_gstin", "buyer_name", "buyer_gstin",
                 "po_reference", "reference_notes", "place_of_supply", "currency", "subtotal", "cgst_total",
                 "sgst_total", "igst_total", "round_off", "total")


def output_schema(vision: bool) -> dict:
    props: dict = {k: _STR for k in HEADER_FIELDS}
    props["document_type"] = {"type": "string", "enum": ["invoice", "credit_note", "unknown"]}
    props["prices_include_tax"] = {"type": "boolean"}
    props["lines"] = {"type": "array", "items": LINE_SCHEMA}
    if vision:
        props["regions"] = {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "properties": {"page": {"type": "integer"}, "bbox": {"type": "array", "items": {"type": "number"},
                                                                      "minItems": 4, "maxItems": 4},
                               "text": {"type": "string"}},
                "required": ["bbox"],
            },
        }
    required = [k for k in props if k != "regions"]
    if vision:
        required.append("regions")
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}
