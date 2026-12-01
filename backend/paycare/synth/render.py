"""Render synthetic invoices as PDFs with four distinct vendor layouts (ReportLab).

The renderer draws from the *full* computed invoice but only prints the fields the layout is
declared to print (see specs.LAYOUT_*), so ground truth and document always agree.
"""

from __future__ import annotations

import io
import random
from decimal import Decimal

from reportlab import rl_config
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.gst import STATE_CODES
from paycare.domain.money import amount_in_words, format_inr
from paycare.seed import data
from paycare.synth.specs import InvoiceSpec, compute_full, is_intra_state

rl_config.invariant = 1  # deterministic output
W, H = A4
M = 36  # margin
GREY = HexColor("#555555")
LIGHT = HexColor("#EEEEEE")


def money(v: Decimal | None) -> str:
    return "" if v is None else format_inr(v)


def qty_str(v: Decimal) -> str:
    return f"{v:.0f}" if v == v.to_integral_value() else f"{v.normalize()}"


class Pen:
    def __init__(self, c: Canvas):
        self.c = c

    def text(self, x, y, s, size=9.0, bold=False, color=black, align="left"):
        c = self.c
        c.setFillColor(color)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        if align == "right":
            c.drawRightString(x, y, s)
        elif align == "center":
            c.drawCentredString(x, y, s)
        else:
            c.drawString(x, y, s)
        c.setFillColor(black)

    def wrap(self, x, y, s, width, size=9.0, bold=False, leading=None, color=black) -> float:
        leading = leading or size * 1.25
        for line in simpleSplit(s, "Helvetica-Bold" if bold else "Helvetica", size, width):
            self.text(x, y, line, size, bold, color)
            y -= leading
        return y

    def hline(self, x1, x2, y, width=0.6, color=black):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.line(x1, y, x2, y)
        self.c.setStrokeColor(black)

    def box(self, x, y, w, h, fill=None, stroke=True, color=black):
        c = self.c
        c.setStrokeColor(color)
        if fill is not None:
            c.setFillColor(fill)
        c.rect(x, y, w, h, stroke=1 if stroke else 0, fill=1 if fill is not None else 0)
        c.setFillColor(black)
        c.setStrokeColor(black)


def table(pen: Pen, x: float, y: float, cols: list[tuple[str, float, str]], rows: list[list[str]],
          size=8.0, header_fill=LIGHT, header_color=black, grid=True, pad=3.0) -> float:
    """Draw a table; columns = (header, width, align). Cells wrap. Returns y below the table."""
    total_w = sum(w for _, w, _ in cols)
    lead = size * 1.25
    # header
    hh = lead + 2 * pad
    pen.box(x, y - hh, total_w, hh, fill=header_fill, stroke=grid)
    cx = x
    for head, w, align in cols:
        tx = cx + pad if align == "left" else (cx + w - pad if align == "right" else cx + w / 2)
        pen.text(tx, y - pad - size, head, size, bold=True, color=header_color, align=align)
        cx += w
    y -= hh
    for row in rows:
        wrapped = [simpleSplit(cell, "Helvetica", size, w - 2 * pad) or [""] for cell, (_, w, _) in zip(row, cols)]
        rh = max(len(wl) for wl in wrapped) * lead + 2 * pad
        if grid:
            pen.box(x, y - rh, total_w, rh)
        cx = x
        for wl, (_, w, align) in zip(wrapped, cols):
            ty = y - pad - size
            for line in wl:
                tx = cx + pad if align == "left" else (cx + w - pad if align == "right" else cx + w / 2)
                pen.text(tx, ty, line, size, align=align)
                ty -= lead
            cx += w
        y -= rh
    return y


def kv_rows(pen: Pen, x_label: float, x_value: float, y: float, rows: list[tuple[str, str, bool]],
            size=9.0, leading=13.0) -> float:
    for label, value, bold in rows:
        pen.text(x_label, y, label, size, bold=bold)
        pen.text(x_value, y, value, size, bold=bold, align="right")
        y -= leading
    return y


# ---------------------------------------------------------------------------
# Common data
# ---------------------------------------------------------------------------
class Ctx:
    def __init__(self, spec: InvoiceSpec):
        self.spec = spec
        self.inv: CanonicalInvoice = compute_full(spec)
        self.vendor = data.vendor_by_code()[spec.vendor_code]
        self.intra = spec.tax_mode == "cgst_sgst" or (spec.tax_mode == "auto" and is_intra_state(spec))
        rng = random.Random(spec.id)
        self.phone = f"+91 {rng.randint(70000, 99999)} {rng.randint(10000, 99999)}"
        self.bank = (f"HDFC Bank, A/c No. {rng.randint(10**11, 10**12 - 1)}, "
                     f"IFSC HDFC000{rng.randint(1000, 9999)}")
        self.date = spec.invoice_date.strftime(spec.date_format)
        self.state_line = f"State: {STATE_CODES[self.vendor.state_code]}, Code: {self.vendor.state_code}"
        self.name = self.inv.vendor_name or ""
        self.gstin = self.inv.vendor_gstin or ""
        self.email = f"accounts@{''.join(ch for ch in self.vendor.legal_name.lower() if ch.isalnum())[:18]}.example"

    @property
    def ref_text(self) -> str | None:
        return self.spec.po_ref_printed or self.spec.reference_notes

    def rates(self) -> set[Decimal]:
        return {ln.tax_rate for ln in self.inv.lines if ln.tax_rate is not None}

    def tax_label(self, kind: str) -> str:
        rates = self.rates()
        if len(rates) != 1:
            return kind
        r = next(iter(rates))
        r = r / 2 if kind in ("CGST", "SGST") else r
        return f"{kind} @ {r.normalize()}%"

    def show_total(self) -> bool:
        return "total" not in self.spec.omit


def buyer_lines() -> list[str]:
    return [data.COMPANY["legal_name"], data.COMPANY["address"], f"GSTIN: {data.COMPANY['gstin']}"]


# ---------------------------------------------------------------------------
# Layout 1: classic Indian tax invoice (wide tax table)
# ---------------------------------------------------------------------------
def draw_classic(pen: Pen, x: Ctx) -> None:
    inv = x.inv
    pen.text(M, H - 52, x.name, 15, bold=True)
    pen.text(W - M, H - 52, "TAX INVOICE", 16, bold=True, align="right")
    pen.text(W - M, H - 66, "Original for Recipient", 7.5, color=GREY, align="right")
    y = pen.wrap(M, H - 68, inv.vendor_address or "", 300, 8.5)
    pen.text(M, y, f"GSTIN: {x.gstin}", 8.5, bold=True)
    pen.text(M, y - 11, x.state_line, 8.5)
    pen.text(M, y - 22, f"Phone: {x.phone}   Email: {x.email}", 8.5)
    y -= 32
    pen.hline(M, W - M, y)
    top = y - 6
    # bill-to (left) and meta (right)
    pen.text(M, top - 10, "Bill To:", 8.5, bold=True)
    by = top - 22
    by = pen.wrap(M, by, buyer_lines()[0], 260, 9, bold=True)
    by = pen.wrap(M, by, buyer_lines()[1], 260, 8.5)
    pen.text(M, by, buyer_lines()[2], 8.5)
    meta = [("Invoice No.", x.spec.invoice_number), ("Invoice Date", x.date)]
    if x.ref_text:
        meta.append(("Reference", x.ref_text))
    meta.append(("Place of Supply", "Karnataka (29)"))
    my = top - 10
    for label, val in meta:
        pen.text(330, my, f"{label}:", 8.5, bold=True)
        my = pen.wrap(410, my, val, W - M - 410, 8.5)
    y = min(by, my) - 14

    if x.intra:
        cols = [("#", 18, "center"), ("Description", 128, "left"), ("HSN/SAC", 40, "center"),
                ("Qty", 44, "right"), ("Rate", 52, "right"), ("Taxable Value", 60, "right"),
                ("GST %", 28, "right"), ("CGST", 46, "right"), ("SGST", 46, "right"), ("Total", 61, "right")]
    else:
        cols = [("#", 18, "center"), ("Description", 160, "left"), ("HSN/SAC", 40, "center"),
                ("Qty", 44, "right"), ("Rate", 56, "right"), ("Taxable Value", 64, "right"),
                ("GST %", 30, "right"), ("IGST", 50, "right"), ("Total", 61, "right")]
    rows = []
    for ln in inv.lines:
        r = [str(ln.line_no), ln.description or "", ln.hsn_sac or "", f"{qty_str(ln.qty)} {ln.uom or ''}".strip(),
             money(ln.unit_price), money(ln.taxable_value), f"{ln.tax_rate.normalize()}"]
        r += [money(ln.cgst_amount), money(ln.sgst_amount)] if x.intra else [money(ln.igst_amount)]
        r.append(money(ln.line_total))
        rows.append(r)
    y = table(pen, M, y, cols, rows, size=7.5)

    y -= 16
    trows = [("Total Taxable Value", money(inv.subtotal), False)]
    if x.intra:
        trows += [("CGST", money(inv.cgst_total), False), ("SGST", money(inv.sgst_total), False)]
    else:
        trows += [("IGST", money(inv.igst_total), False)]
    trows += [("Total Tax", money(inv.tax_total), False)]
    if x.show_total():
        trows += [("Round Off", money(inv.round_off), False), ("Grand Total (INR)", money(inv.total), True)]
    ty = kv_rows(pen, 360, W - M, y, trows)
    if x.show_total():
        pen.text(M, y, "Amount in words:", 8.5, bold=True)
        pen.wrap(M, y - 12, amount_in_words(inv.total), 290, 8.5)
    y = min(ty, y - 40) - 18
    pen.text(M, y, "Bank details:", 8.5, bold=True)
    pen.text(M, y - 12, x.bank, 8.5)
    pen.text(M, y - 32, "Declaration: We declare that this invoice shows the actual price of the goods/services", 7.5,
             color=GREY)
    pen.text(M, y - 42, "described and that all particulars are true and correct.", 7.5, color=GREY)
    pen.text(W - M, y - 20, f"For {x.name}", 9, bold=True, align="right")
    pen.text(W - M, y - 60, "Authorised Signatory", 8.5, align="right")
    pen.text(W / 2, 30, "This is a computer generated invoice.", 7, color=GREY, align="center")


# ---------------------------------------------------------------------------
# Layout 2: modern minimal
# ---------------------------------------------------------------------------
ACCENT = HexColor("#0F766E")


def draw_modern(pen: Pen, x: Ctx) -> None:
    inv = x.inv
    pen.box(0, H - 14, W, 14, fill=ACCENT, stroke=False)
    pen.text(M, H - 60, x.name, 13, bold=True, color=ACCENT)
    y = pen.wrap(M, H - 74, inv.vendor_address or "", 260, 8, color=GREY)
    pen.text(M, y, f"GSTIN {x.gstin}", 8, color=GREY)
    pen.text(M, y - 11, x.email, 8, color=GREY)
    pen.text(W - M, H - 62, "Invoice", 26, color=ACCENT, align="right")
    meta = [("Invoice #", x.spec.invoice_number), ("Date", x.date)]
    if x.ref_text:
        meta.append(("Purchase order", x.ref_text.split(":", 1)[-1].strip() if ":" in x.ref_text else x.ref_text))
    my = H - 86
    for label, val in meta:
        pen.text(W - M - 170, my, label, 8, color=GREY)
        pen.text(W - M, my, val, 9, bold=True, align="right")
        my -= 14
    y = min(y - 30, my - 14)
    pen.text(M, y, "BILLED TO", 7.5, bold=True, color=ACCENT)
    y = pen.wrap(M, y - 13, buyer_lines()[0], 300, 10, bold=True)
    y = pen.wrap(M, y, buyer_lines()[1], 300, 8, color=GREY)
    pen.text(M, y, buyer_lines()[2], 8, color=GREY)
    y -= 26

    cols = [("ITEM", 263, "left"), ("QTY", 60, "right"), ("UNIT PRICE", 95, "right"), ("AMOUNT", 105, "right")]
    rows = []
    for ln in inv.lines:
        desc = ln.description or ""
        if ln.item_code:
            desc += f"   SKU: {ln.item_code}"
        rows.append([desc, qty_str(ln.qty), money(ln.unit_price), money(ln.taxable_value)])
    y = table(pen, M, y, cols, rows, size=8.5, header_fill=ACCENT, header_color=white, grid=False, pad=5)
    pen.hline(M, W - M, y - 2, color=LIGHT)
    y -= 22
    trows = [("Subtotal", money(inv.subtotal), False)]
    if x.intra:
        trows += [(x.tax_label("CGST"), money(inv.cgst_total), False), (x.tax_label("SGST"), money(inv.sgst_total), False)]
    else:
        trows += [(x.tax_label("IGST"), money(inv.igst_total), False)]
    if x.show_total():
        trows += [("Total due (INR)", money(inv.total), True)]
    y = kv_rows(pen, 350, W - M, y, trows, size=9.5, leading=15)
    y -= 30
    pen.text(M, y, f"Payment terms: {x.vendor.terms} days from invoice date", 8, color=GREY)
    pen.text(M, y - 12, f"Pay to: {x.bank}", 8, color=GREY)
    pen.text(M, y - 24, "Place of supply: Karnataka (29)", 8, color=GREY)
    pen.text(W / 2, 30, "Thank you for your business.", 8, color=ACCENT, align="center")


# ---------------------------------------------------------------------------
# Layout 3: retail / tax-inclusive
# ---------------------------------------------------------------------------
def draw_retail(pen: Pen, x: Ctx) -> None:
    inv = x.inv
    cx = W / 2
    pen.text(cx, H - 50, x.name.upper(), 14, bold=True, align="center")
    y = H - 64
    for line in simpleSplit(inv.vendor_address or "", "Helvetica", 8.5, 360):
        pen.text(cx, y, line, 8.5, align="center")
        y -= 11
    pen.text(cx, y, f"GSTIN: {x.gstin}   |   Ph: {x.phone}", 8.5, align="center")
    y -= 18
    pen.hline(M, W - M, y, width=1.2)
    pen.text(cx, y - 15, "TAX INVOICE", 12, bold=True, align="center")
    y -= 24
    pen.hline(M, W - M, y, width=1.2)
    y -= 16
    pen.text(M, y, f"Bill No: {x.spec.invoice_number}", 9, bold=True)
    pen.text(W - M, y, f"Date: {x.date}", 9, bold=True, align="right")
    y -= 14
    pen.text(M, y, f"Customer: {data.COMPANY['legal_name']}", 9)
    pen.text(W - M, y, f"Customer GSTIN: {data.COMPANY['gstin']}", 9, align="right")
    y -= 14
    if x.ref_text:
        pen.text(M, y, x.ref_text, 9)
        y -= 14
    y -= 6
    cols = [("Sl", 24, "center"), ("Item", 205, "left"), ("HSN", 46, "center"), ("Qty", 52, "right"),
            ("Rate (incl. GST)", 78, "right"), ("GST%", 38, "right"), ("Amount", 80, "right")]
    rows = [[str(ln.line_no), ln.description or "", ln.hsn_sac or "", f"{qty_str(ln.qty)} {ln.uom or ''}".strip(),
             money(ln.unit_price), f"{ln.tax_rate.normalize()}", money(ln.line_total)] for ln in inv.lines]
    y = table(pen, M, y, cols, rows, size=8)
    pen.text(M, y - 12, "* All prices are inclusive of GST.", 8, color=GREY)
    y -= 34
    pen.text(M, y, "GST Breakup", 9, bold=True)
    bcols = [("Taxable Value", 120, "right"), ("CGST", 95, "right"), ("SGST", 95, "right"), ("IGST", 95, "right")]
    brow = [money(inv.subtotal), money(inv.cgst_total) or "-", money(inv.sgst_total) or "-", money(inv.igst_total) or "-"]
    by = table(pen, M, y - 6, bcols, [brow], size=8)
    if x.show_total():
        ty = kv_rows(pen, 360, W - M, by - 18,
                     [("Round Off", money(inv.round_off), False), ("NET AMOUNT (INR)", money(inv.total), True)],
                     size=10, leading=16)
        pen.wrap(M, ty - 6, amount_in_words(inv.total), 400, 8.5)
    pen.text(cx, 60, "Goods once sold will not be taken back.  Subject to Bengaluru jurisdiction.", 7.5,
             color=GREY, align="center")
    pen.text(cx, 46, "Thank you! Visit again.", 9, bold=True, align="center")


# ---------------------------------------------------------------------------
# Layout 4: services letterhead
# ---------------------------------------------------------------------------
NAVY = HexColor("#1E3A5F")


def draw_services(pen: Pen, x: Ctx) -> None:
    inv = x.inv
    pen.text(W / 2, H - 50, x.name, 16, bold=True, color=NAVY, align="center")
    pen.text(W / 2, H - 64, (inv.vendor_address or "")[:110], 8, color=GREY, align="center")
    pen.text(W / 2, H - 75, f"GSTIN: {x.gstin}   •   {x.email}   •   {x.phone}", 8, color=GREY, align="center")
    pen.hline(M, W - M, H - 84, width=1.5, color=NAVY)
    pen.text(M, H - 110, "TAX INVOICE", 13, bold=True, color=NAVY)
    meta = [("Invoice No.", x.spec.invoice_number), ("Invoice Date", x.date)]
    if x.ref_text:
        meta.append(("PO Reference", x.ref_text.split(":", 1)[-1].strip() if ":" in x.ref_text else x.ref_text))
    meta.append(("Place of Supply", "Karnataka (29)"))
    my = H - 108
    for label, val in meta:
        pen.text(350, my, label, 8.5, color=GREY)
        pen.text(W - M, my, val, 8.5, bold=True, align="right")
        my -= 13
    y = H - 134
    pen.text(M, y, "To,", 9)
    y = pen.wrap(M, y - 12, buyer_lines()[0], 280, 9.5, bold=True)
    y = pen.wrap(M, y, buyer_lines()[1], 280, 8.5)
    pen.text(M, y, buyer_lines()[2], 8.5)
    y = min(y, my) - 22
    cols = [("S.No", 30, "center"), ("Description of Service", 225, "left"), ("SAC", 50, "center"),
            ("Qty", 40, "right"), ("Unit", 38, "center"), ("Rate", 65, "right"), ("Amount", 75, "right")]
    rows = [[str(ln.line_no), ln.description or "", ln.hsn_sac or "", qty_str(ln.qty), ln.uom or "",
             money(ln.unit_price), money(ln.taxable_value)] for ln in inv.lines]
    y = table(pen, M, y, cols, rows, size=8.5, header_fill=HexColor("#DCE6F2"))
    y -= 18
    trows = [("Taxable Amount", money(inv.subtotal), False)]
    if x.intra:
        trows += [(x.tax_label("CGST"), money(inv.cgst_total), False), (x.tax_label("SGST"), money(inv.sgst_total), False)]
    else:
        trows += [(x.tax_label("IGST"), money(inv.igst_total), False)]
    if x.show_total():
        trows += [("Total Invoice Value (INR)", money(inv.total), True)]
    y = kv_rows(pen, 340, W - M, y, trows, size=9.5, leading=15)
    if x.show_total():
        pen.wrap(M, y - 4, f"In words: {amount_in_words(inv.total)}", 400, 8.5)
    y -= 40
    pen.text(M, y, "Terms:", 8.5, bold=True)
    pen.text(M, y - 12, f"1. Payment due within {x.vendor.terms} days.  2. Please quote the invoice number with payment.", 8)
    pen.text(M, y - 24, f"Bank: {x.bank}", 8)
    pen.text(W - M, y - 50, f"for {x.name}", 9, bold=True, align="right")
    pen.text(W - M, y - 84, "Authorised Signatory", 8.5, align="right")


LAYOUTS = {"classic": draw_classic, "modern": draw_modern, "retail": draw_retail, "services": draw_services}


def render_pdf(spec: InvoiceSpec) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(f"Invoice {spec.invoice_number}")
    c.setAuthor(data.vendor_by_code()[spec.vendor_code].legal_name)
    LAYOUTS[spec.layout](Pen(c), Ctx(spec))
    c.showPage()
    c.save()
    return buf.getvalue()
