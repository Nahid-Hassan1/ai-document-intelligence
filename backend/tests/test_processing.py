"""Task 1 - document processing, OCR, spreadsheet parsing and failure scenarios."""
import io

import pytest
from pypdf import PdfReader, PdfWriter

from app import samples
from app.processing import DocumentProcessingError, FileType, ProcessingErrorCode, process_document


def _assert_has_invoice(doc, inv):
    text = doc.full_text
    assert inv.invoice_number in text
    assert f"{inv.total:,.2f}" in text or str(inv.total) in text


# ---- digital PDFs --------------------------------------------------------------------
def test_digital_pdf_uses_text_layer_not_ocr(invoice):
    doc = process_document("invoice.pdf", samples.invoice_pdf(invoice))
    assert doc.file_type == FileType.PDF
    assert not doc.used_ocr
    _assert_has_invoice(doc, invoice)


def test_multi_page_pdf_keeps_every_page_in_order(invoice):
    doc = process_document("long.pdf", samples.invoice_pdf(invoice, extra_pages=9))
    assert doc.page_count == 10
    assert [p.index for p in doc.pages] == list(range(1, 11))
    assert "page 10" in doc.pages[-1].text


def test_thousand_page_pdf_is_fast(invoice):
    doc = process_document("big.pdf", samples.invoice_pdf(invoice, extra_pages=999))
    assert doc.page_count == 1000
    assert doc.processing_ms < 30_000


def test_page_limit_is_enforced_with_warning(invoice, monkeypatch):
    import dataclasses

    from app.processing import pdf as pdf_mod
    monkeypatch.setattr(pdf_mod, "cfg", dataclasses.replace(pdf_mod.cfg, max_pdf_pages=3))
    doc = process_document("long.pdf", samples.invoice_pdf(invoice, extra_pages=5))
    assert doc.page_count == 3
    assert any("only the first 3" in w for w in doc.warnings)


# ---- scanned PDFs and images (OCR) ---------------------------------------------------------
def test_scanned_pdf_falls_back_to_ocr(invoice):
    img = samples.render_png(samples.invoice_pdf(invoice))
    doc = process_document("scan.pdf", samples.scanned_pdf([img]))
    assert doc.used_ocr
    assert doc.pages[0].ocr_confidence > 70
    _assert_has_invoice(doc, invoice)


def test_mixed_pdf_ocrs_only_scanned_pages(invoice):
    digital = samples.invoice_pdf(invoice)
    scan = samples.scanned_pdf([samples.render_png(digital)])
    w = PdfWriter()
    for part in (digital, scan):
        for p in PdfReader(io.BytesIO(part)).pages:
            w.add_page(p)
    buf = io.BytesIO()
    w.write(buf)
    doc = process_document("mixed.pdf", buf.getvalue())
    assert [p.method for p in doc.pages] == ["pdf_text", "ocr"]


@pytest.mark.parametrize("fmt,name", [("PNG", "a.png"), ("JPEG", "a.jpg")])
def test_clean_images(invoice, fmt, name):
    img = samples.render_png(samples.invoice_pdf(invoice))
    doc = process_document(name, samples.image_bytes(img, fmt))
    assert doc.file_type.is_image
    _assert_has_invoice(doc, invoice)


def test_poor_quality_photo_is_still_readable(invoice):
    """Low resolution, blur, rotation, noise and heavy JPEG compression."""
    img = samples.degrade(samples.render_png(samples.invoice_pdf(invoice)), seed=3)
    doc = process_document("phone.jpg", samples.image_bytes(img, "JPEG", quality=40))
    _assert_has_invoice(doc, invoice)
    assert doc.pages[0].ocr_confidence is not None


def test_multi_page_tiff(invoice):
    other = samples.make_invoice(99)
    imgs = [samples.render_png(samples.invoice_pdf(i)) for i in (invoice, other)]
    doc = process_document("batch.tiff", samples.multipage_tiff(imgs))
    assert doc.file_type == FileType.TIFF and doc.page_count == 2
    assert invoice.invoice_number in doc.pages[0].text
    assert other.invoice_number in doc.pages[1].text


def test_truncated_image_is_salvaged_with_warning(invoice):
    data = samples.image_bytes(samples.render_png(samples.invoice_pdf(invoice)), "JPEG")
    doc = process_document("cut.jpg", data[: int(len(data) * 0.7)])
    assert any("damaged or incomplete" in w for w in doc.warnings)


# ---- spreadsheets ----------------------------------------------------------------------
def test_xlsx_reads_all_sheets(invoice):
    doc = process_document("inv.xlsx", samples.invoice_xlsx(invoice))
    assert [p.label for p in doc.pages] == ["sheet: Invoice", "sheet: Notes"]
    assert doc.pages[0].rows[0][:2] == ["Invoice Number", invoice.invoice_number]
    _assert_has_invoice(doc, invoice)


def test_legacy_xls(invoice):
    doc = process_document("inv.xls", samples.invoice_xls(invoice))
    assert doc.file_type == FileType.XLS and doc.page_count == 2
    _assert_has_invoice(doc, invoice)


def test_csv_with_semicolons_and_windows_encoding():
    data = "Invoice No;Supplier;Total\nINV-1;Café Nord;1.234,50\n".encode("cp1252")
    doc = process_document("x.csv", data)
    assert doc.pages[0].rows == [["Invoice No", "Supplier", "Total"], ["INV-1", "Café Nord", "1.234,50"]]
    assert any("cp1252" in w for w in doc.warnings)


def test_spreadsheet_numbers_are_not_mangled():
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["Total", 1500.0, 99.95, None, "x"])
    buf = io.BytesIO()
    wb.save(buf)
    doc = process_document("n.xlsx", buf.getvalue())
    assert doc.pages[0].rows == [["Total", "1500", "99.95", "x"]]


# ---- failure scenarios ---------------------------------------------------------------
@pytest.mark.parametrize("name,maker,code", [
    ("broken.pdf", lambda i: samples.corrupt(samples.invoice_pdf(i)), ProcessingErrorCode.CORRUPTED_FILE),
    ("broken.xlsx", lambda i: samples.corrupt(samples.invoice_xlsx(i)), ProcessingErrorCode.CORRUPTED_FILE),
    ("garbage.png", lambda i: b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, ProcessingErrorCode.CORRUPTED_FILE),
    ("empty.pdf", lambda i: b"", ProcessingErrorCode.EMPTY_FILE),
    ("program.exe", lambda i: b"MZ\x90\x00\x03\x00\x00\x00", ProcessingErrorCode.UNSUPPORTED_TYPE),
    ("notes.txt", lambda i: b"hello", ProcessingErrorCode.UNSUPPORTED_TYPE),
    ("fake.pdf", lambda i: b"this is not a pdf", ProcessingErrorCode.CORRUPTED_FILE),
])
def test_bad_files_fail_cleanly(invoice, name, maker, code):
    with pytest.raises(DocumentProcessingError) as exc:
        process_document(name, maker(invoice))
    assert exc.value.code == code
    assert exc.value.message


def test_password_protected_pdf(invoice):
    w = PdfWriter()
    for p in PdfReader(io.BytesIO(samples.invoice_pdf(invoice))).pages:
        w.add_page(p)
    w.encrypt("secret")
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(DocumentProcessingError) as exc:
        process_document("locked.pdf", buf.getvalue())
    assert exc.value.code == ProcessingErrorCode.PASSWORD_PROTECTED


def test_wrong_extension_is_detected_from_content(invoice):
    doc = process_document("really_a_pdf.png", samples.invoice_pdf(invoice))
    assert doc.file_type == FileType.PDF
    assert any("contents are PDF" in w for w in doc.warnings)


def test_blank_scan_reports_no_text():
    from PIL import Image
    blank = samples.image_bytes(Image.new("RGB", (1200, 1600), "white"), "PNG")
    with pytest.raises(DocumentProcessingError) as exc:
        process_document("blank.png", blank)
    assert exc.value.code == ProcessingErrorCode.NO_TEXT_FOUND


def test_file_size_limit(monkeypatch, invoice):
    import dataclasses

    import app.processing as proc
    monkeypatch.setattr(proc, "cfg", dataclasses.replace(proc.cfg, max_file_mb=0))
    with pytest.raises(DocumentProcessingError) as exc:
        process_document("x.pdf", samples.invoice_pdf(invoice))
    assert exc.value.code == ProcessingErrorCode.TOO_LARGE
