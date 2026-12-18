"""Synthetic invoice generator used by tests and by the labeled evaluation dataset.

Every generated file comes with its ground-truth values, so accuracy can be measured
exactly. Files cover every supported format and the hard cases from the brief:
digital PDFs, scanned PDFs, multi-page PDFs, noisy/rotated/blurred photos,
multi-page TIFFs, multi-sheet Excel workbooks, legacy XLS, CSV and corrupted files.
"""
from __future__ import annotations

import io
import random
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

SUPPLIERS = ["Northwind Traders Ltd", "Acme Industrial Supply", "Blue Harbor Logistics", "Greenfield Office Co",
             "Summit Tech Solutions", "Delta Packaging GmbH", "Orion Medical Supplies", "Pioneer Foods Inc"]
CUSTOMERS = ["Contoso Retail", "Fabrikam Manufacturing", "Tailspin Toys", "Wide World Importers",
             "Litware Systems", "Adventure Works"]
ITEMS = [("Printer paper A4 (box)", 24.5), ("Ink cartridge black", 39.99), ("USB-C cable 2m", 12.0),
         ("Office chair", 189.0), ("Shipping pallet", 55.0), ("Consulting hour", 120.0),
         ("Laptop stand", 45.25), ("Cleaning supplies kit", 18.75), ("Network switch 24-port", 310.0),
         ("Monitor 27 inch", 229.99)]
CURRENCIES = [("USD", "$"), ("EUR", "€"), ("GBP", "£")]


def _money(x: float | Decimal) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class LineItem:
    description: str
    quantity: float
    unit_price: float
    amount: float


@dataclass
class InvoiceTruth:
    invoice_number: str | None
    invoice_date: str | None  # ISO yyyy-mm-dd
    supplier_name: str | None
    customer_name: str | None
    subtotal: float | None
    tax: float | None
    total: float | None
    currency: str | None
    line_items: list[LineItem] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def make_invoice(seed: int, *, wrong_total: bool = False, missing: tuple[str, ...] = ()) -> InvoiceTruth:
    rng = random.Random(seed)
    items = []
    for desc, price in rng.sample(ITEMS, rng.randint(2, 5)):
        qty = rng.randint(1, 12)
        items.append(LineItem(desc, qty, price, float(_money(qty * price))))
    subtotal = _money(sum(Decimal(str(i.amount)) for i in items))
    tax = _money(subtotal * Decimal(str(rng.choice([0.05, 0.1, 0.15, 0.2]))))
    total = subtotal + tax + (Decimal("50.00") if wrong_total else 0)
    cur = rng.choice(CURRENCIES)[0]
    inv = InvoiceTruth(
        invoice_number=f"INV-{rng.randint(2024, 2026)}-{rng.randint(1000, 9999)}",
        invoice_date=f"{rng.choice([2025, 2026])}-{rng.randint(1, 11):02d}-{rng.randint(1, 28):02d}",  # always in the past
        supplier_name=rng.choice(SUPPLIERS), customer_name=rng.choice(CUSTOMERS),
        subtotal=float(subtotal), tax=float(tax), total=float(total), currency=cur, line_items=items,
    )
    for name in missing:
        setattr(inv, name, None)
    return inv


def _symbol(cur: str | None) -> str:
    return dict(CURRENCIES).get(cur or "", "")


def _fmt(x: float | None, cur: str | None) -> str:
    return f"{_symbol(cur)}{x:,.2f}" if x is not None else ""


def _draw_invoice(c: canvas.Canvas, inv: InvoiceTruth, page_note: str | None = None) -> None:
    w, h = A4
    y = h - 60
    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, y, "INVOICE")
    c.setFont("Helvetica", 11)
    if inv.supplier_name:
        c.drawString(330, y, inv.supplier_name)
        c.drawString(330, y - 14, "12 Commerce Street, Springfield")
    y -= 50
    if inv.invoice_number:
        c.drawString(50, y, f"Invoice No: {inv.invoice_number}")
    if inv.invoice_date:
        d = inv.invoice_date
        c.drawString(50, y - 16, f"Invoice Date: {d[8:10]}/{d[5:7]}/{d[0:4]}")
    if inv.currency:
        c.drawString(50, y - 32, f"Currency: {inv.currency}")
    if inv.customer_name:
        c.drawString(330, y, "Bill To:")
        c.drawString(330, y - 16, inv.customer_name)
    y -= 80
    c.setFont("Helvetica-Bold", 11)
    for x, label in ((50, "Description"), (300, "Qty"), (370, "Unit Price"), (470, "Amount")):
        c.drawString(x, y, label)
    c.line(50, y - 4, 545, y - 4)
    c.setFont("Helvetica", 11)
    for item in inv.line_items:
        y -= 20
        c.drawString(50, y, item.description)
        c.drawString(300, y, f"{item.quantity:g}")
        c.drawString(370, y, _fmt(item.unit_price, inv.currency))
        c.drawString(470, y, _fmt(item.amount, inv.currency))
    y -= 30
    c.line(350, y + 12, 545, y + 12)
    for label, val in (("Subtotal", inv.subtotal), ("Tax", inv.tax), ("Total", inv.total)):
        if val is not None:
            c.setFont("Helvetica-Bold" if label == "Total" else "Helvetica", 11)
            c.drawString(370, y, f"{label}:")
            c.drawString(470, y, _fmt(val, inv.currency))
            y -= 18
    if page_note:
        c.setFont("Helvetica-Oblique", 9)
        c.drawString(50, 40, page_note)


def _fmt_eu(x: float | None) -> str:
    return "" if x is None else f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


def _draw_invoice_b(c: canvas.Canvas, inv: InvoiceTruth, page_note: str | None = None) -> None:
    """A second, different layout: European number format, long-form date, different labels,
    supplier in a footer, totals labelled 'Net / VAT / Amount due'."""
    w, h = A4
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 50, h - 60, "TAX INVOICE")
    c.setFont("Helvetica", 10)
    y = h - 110
    if inv.customer_name:
        c.drawString(50, y, "Sold to:")
        c.setFont("Helvetica-Bold", 11)
        c.drawString(50, y - 14, inv.customer_name)
        c.setFont("Helvetica", 10)
    if inv.invoice_number:
        c.drawRightString(w - 50, y, f"Bill No. {inv.invoice_number}")
    if inv.invoice_date:
        yy, mm, dd = inv.invoice_date.split("-")
        c.drawRightString(w - 50, y - 14, f"Date of issue: {int(dd)} {MONTHS[int(mm) - 1]} {yy}")
    if inv.currency:
        c.drawRightString(w - 50, y - 28, f"All amounts in {inv.currency}")
    y -= 80
    c.setFillGray(0.92)
    c.rect(45, y - 6, w - 90, 20, fill=1, stroke=0)
    c.setFillGray(0)
    c.setFont("Helvetica-Bold", 10)
    for x, label in ((50, "Item"), (330, "Units"), (390, "Price"), (w - 50, "Line total")):
        (c.drawRightString if label == "Line total" else c.drawString)(x, y, label)
    c.setFont("Helvetica", 10)
    for item in inv.line_items:
        y -= 18
        c.drawString(50, y, item.description)
        c.drawString(330, y, f"{item.quantity:g}")
        c.drawString(390, y, _fmt_eu(item.unit_price))
        c.drawRightString(w - 50, y, _fmt_eu(item.amount))
    y -= 36
    for label, val in (("Net amount", inv.subtotal), ("VAT", inv.tax), ("Amount due", inv.total)):
        if val is not None:
            c.setFont("Helvetica-Bold" if label == "Amount due" else "Helvetica", 10)
            c.drawString(360, y, label)
            c.drawRightString(w - 50, y, _fmt_eu(val))
            y -= 16
    if inv.supplier_name:
        c.setFont("Helvetica", 8)
        c.drawCentredString(w / 2, 50, f"{inv.supplier_name} · Registered office: 4 Harbour Road · VAT reg. GB 123 4567 89")
    if page_note:
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, 35, page_note)


def invoice_pdf(inv: InvoiceTruth, extra_pages: int = 0, layout: str = "a") -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    (_draw_invoice_b if layout == "b" else _draw_invoice)(c, inv, "Page 1" if extra_pages else None)
    for p in range(extra_pages):
        c.showPage()
        c.setFont("Helvetica", 11)
        c.drawString(50, 780, f"Terms and conditions - page {p + 2}")
        c.drawString(50, 760, "Payment is due within 30 days. Late payments incur 1.5% monthly interest.")
    c.save()
    return buf.getvalue()


def render_png(pdf_bytes: bytes, dpi: int = 200) -> Image.Image:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        return doc[0].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        doc.close()


def degrade(img: Image.Image, seed: int, *, rotate: float = 1.5, blur: float = 1.0, noise: float = 18.0,
            scale: float = 0.6) -> Image.Image:
    """Simulate a poor phone photo / fax: downscale, blur, rotate, add sensor noise."""
    rng = np.random.default_rng(seed)
    img = img.resize((int(img.width * scale), int(img.height * scale)), Image.BILINEAR)
    img = img.rotate(rotate, expand=True, fillcolor=(235, 235, 230))
    img = img.filter(ImageFilter.GaussianBlur(blur))
    arr = np.asarray(img).astype(np.float32)
    arr = arr * 0.85 + 25 + rng.normal(0, noise, arr.shape)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def scanned_pdf(images: list[Image.Image]) -> bytes:
    """A PDF that contains only pictures (no text layer), like a scanner output."""
    buf = io.BytesIO()
    images[0].save(buf, format="PDF", save_all=True, append_images=images[1:], resolution=200)
    return buf.getvalue()


def image_bytes(img: Image.Image, fmt: str, **kw) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kw)
    return buf.getvalue()


def multipage_tiff(images: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    images = [Image.fromarray(np.asarray(i.convert("RGB"))) for i in images]  # drop renderer metadata
    images[0].save(buf, format="TIFF", save_all=True, append_images=images[1:], compression="tiff_lzw")
    return buf.getvalue()


def _invoice_rows(inv: InvoiceTruth) -> list[list]:
    rows: list[list] = [
        ["Invoice Number", inv.invoice_number], ["Invoice Date", inv.invoice_date],
        ["Supplier", inv.supplier_name], ["Customer", inv.customer_name], ["Currency", inv.currency], [],
        ["Description", "Quantity", "Unit Price", "Amount"],
    ]
    rows += [[i.description, i.quantity, i.unit_price, i.amount] for i in inv.line_items]
    rows += [[], ["", "", "Subtotal", inv.subtotal], ["", "", "Tax", inv.tax], ["", "", "Total", inv.total]]
    return rows


def invoice_xlsx(inv: InvoiceTruth, extra_sheet: bool = True) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Invoice"
    for row in _invoice_rows(inv):
        ws.append(row)
    if extra_sheet:
        notes = wb.create_sheet("Notes")
        notes.append(["Prepared by", "Accounts Payable"])
        notes.append(["Status", "Approved"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def invoice_xls(inv: InvoiceTruth) -> bytes:
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Invoice")
    for r, row in enumerate(_invoice_rows(inv)):
        for c, v in enumerate(row):
            ws.write(r, c, v)
    wb.add_sheet("Summary").write(0, 0, "Single invoice workbook")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def invoice_csv(inv: InvoiceTruth) -> bytes:
    import csv

    buf = io.StringIO()
    writer = csv.writer(buf)
    for row in _invoice_rows(inv):
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8")


def ledger_xlsx(invoices: list[InvoiceTruth]) -> bytes:
    """An accounts ledger: one row per invoice. Used for PDF-vs-Excel cross verification."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Ledger"
    ws.append(["Invoice Number", "Invoice Date", "Supplier", "Customer", "Currency", "Subtotal", "Tax", "Total"])
    for inv in invoices:
        ws.append([inv.invoice_number, inv.invoice_date, inv.supplier_name, inv.customer_name, inv.currency,
                   inv.subtotal, inv.tax, inv.total])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def corrupt(data: bytes, keep_ratio: float = 0.4) -> bytes:
    """Truncate a file and scramble the middle: simulates a broken upload."""
    cut = data[: int(len(data) * keep_ratio)]
    mid = len(cut) // 2
    return cut[:mid] + bytes(reversed(cut[mid:mid + 200])) + cut[mid + 200:]
