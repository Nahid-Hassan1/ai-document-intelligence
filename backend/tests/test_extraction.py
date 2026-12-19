"""Task 2 - AI extraction with a mocked LLM: parsing, anti-hallucination, retries, long documents."""
import copy

import pytest

from app import samples
from app.extraction.extractor import InvoiceExtractor, chunk_pages, merge_invoices
from app.extraction.grounding import numbers_in, to_decimal
from app.extraction.providers import LLMError, MockProvider
from app.extraction.schema import InvoiceExtraction
from app.processing import process_document
from tests.conftest import truth_to_llm_json


def _extract(doc, provider):
    return InvoiceExtractor(provider=provider, sleep=lambda _s: None).extract(doc)


def test_extracts_all_fields_as_structured_json(invoice, mock_for):
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice))
    result = _extract(doc, mock_for(invoice))
    assert len(result.invoices) == 1
    out = result.invoices[0].simple()
    assert out["invoice_number"] == invoice.invoice_number
    assert out["invoice_date"] == invoice.invoice_date
    assert out["supplier_name"] == invoice.supplier_name
    assert out["customer_name"] == invoice.customer_name
    assert out["subtotal"] == invoice.subtotal and out["tax"] == invoice.tax and out["total"] == invoice.total
    assert out["currency"] == invoice.currency
    assert len(out["line_items"]) == len(invoice.line_items)
    assert result.invoices[0].warnings == []
    assert result.prompt_version and result.llm_calls == 1


def test_hallucinated_values_are_discarded(invoice, mock_for):
    """The model 'invents' values that are not in the document: they must become null."""
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice))
    fake = truth_to_llm_json(invoice)
    fake["invoice_number"]["value"] = "INV-0000-FAKE"
    fake["total"]["value"] = 98765.43
    fake["customer_name"]["value"] = "Imaginary Customer Plc"
    fake["invoice_date"]["value"] = "1999-01-01"
    inv = _extract(doc, MockProvider(lambda _u: {"invoices": [fake]})).invoices[0]
    for f in ("invoice_number", "total", "customer_name", "invoice_date"):
        assert getattr(inv, f).value is None, f
        assert getattr(inv, f).confidence == 0
    assert sum(w.startswith("Discarded") for w in inv.warnings) == 4
    assert inv.supplier_name.value == invoice.supplier_name  # real values survive


def test_missing_fields_stay_null_not_invented(mock_for):
    truth = samples.make_invoice(11, missing=("customer_name", "tax", "currency"))
    doc = process_document("inv.pdf", samples.invoice_pdf(truth))
    inv = _extract(doc, mock_for(truth)).invoices[0]
    assert inv.customer_name.value is None and inv.tax.value is None and inv.currency.value is None


def test_currency_must_be_supported_by_document(invoice):
    doc = process_document("x.csv", b"Invoice No,Total\nINV-77,100.00\n")
    payload = {"invoices": [{"invoice_number": {"value": "INV-77", "confidence": 0.9, "evidence": "INV-77"},
                             "total": {"value": 100, "confidence": 0.9, "evidence": "100.00"},
                             "currency": {"value": "USD", "confidence": 0.5, "evidence": None}}]}
    inv = _extract(doc, MockProvider(lambda _u: payload)).invoices[0]
    assert inv.total.value == 100.0
    assert inv.currency.value is None  # nothing in the file says USD


def test_non_iso_date_from_model_is_normalised(invoice, mock_for):
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice))
    payload = truth_to_llm_json(invoice)
    y, m, d = invoice.invoice_date.split("-")
    payload["invoice_date"]["value"] = f"{d}/{m}/{y}"
    inv = _extract(doc, MockProvider(lambda _u: {"invoices": [payload]})).invoices[0]
    assert inv.invoice_date.value == invoice.invoice_date


def test_european_number_formats_are_understood():
    assert to_decimal(1234.5) in numbers_in("Total: 1.234,50 EUR")
    assert to_decimal(1234.5) in numbers_in("Total: $1,234.50")
    assert to_decimal(1234.5) in numbers_in("Total 1 234,50")


def test_retries_transient_errors_then_succeeds(invoice, mock_for):
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice))
    good = {"invoices": [truth_to_llm_json(invoice)]}
    answers = iter([LLMError("429 rate limited", retryable=True), LLMError("503", retryable=True), good])
    provider = MockProvider(lambda _u: next(answers))
    result = _extract(doc, provider)
    assert result.invoices[0].total.value == invoice.total
    assert len(provider.calls) == 3


def test_repairs_invalid_json(invoice):
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice))
    answers = iter(['{"invoices": [ {broken', {"invoices": [truth_to_llm_json(invoice)]}])
    provider = MockProvider(lambda _u: next(answers))
    result = _extract(doc, provider)
    assert result.invoices[0].invoice_number.value == invoice.invoice_number
    assert "not valid for the required schema" in provider.calls[1]


def test_non_retryable_error_is_raised(invoice):
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice))
    provider = MockProvider(lambda _u: LLMError("401 bad API key", retryable=False))
    with pytest.raises(LLMError):
        _extract(doc, provider)
    assert len(provider.calls) == 1


def test_document_with_no_invoice(invoice):
    doc = process_document("letter.csv", b"Dear customer,\nThank you for your business.\n")
    result = _extract(doc, MockProvider(lambda _u: {"invoices": []}))
    assert result.invoices == []
    assert "No invoice" in result.warnings[0]


def test_long_document_is_chunked_and_invoices_merged(monkeypatch):
    """A batch PDF with several invoices, split across several LLM calls."""
    import dataclasses

    invs = [samples.make_invoice(s) for s in (21, 22, 23)]
    from pypdf import PdfReader, PdfWriter
    import io
    w = PdfWriter()
    for inv in invs:
        for p in PdfReader(io.BytesIO(samples.invoice_pdf(inv, extra_pages=1))).pages:
            w.add_page(p)
    buf = io.BytesIO()
    w.write(buf)
    doc = process_document("batch.pdf", buf.getvalue())
    assert doc.page_count == 6

    def responder(user):
        found = [i for i in invs if i.invoice_number in user]
        return {"invoices": [truth_to_llm_json(i) for i in found]}

    ex = InvoiceExtractor(provider=MockProvider(responder), sleep=lambda _s: None)
    ex.settings = dataclasses.replace(ex.settings, max_chars_per_call=1200)
    result = ex.extract(doc)
    assert result.llm_calls > 1
    assert [i.invoice_number.value for i in result.invoices] == [i.invoice_number for i in invs]


def test_split_invoice_parts_are_merged():
    a = InvoiceExtraction.model_validate({"invoice_number": {"value": "INV-1", "confidence": 0.9},
                                          "line_items": [{"description": "A", "amount": 1, "confidence": 0.9}], "pages": [1]})
    b = InvoiceExtraction.model_validate({"total": {"value": 5, "confidence": 0.9},
                                          "line_items": [{"description": "B", "amount": 4, "confidence": 0.9}], "pages": [2]})
    merged = merge_invoices([[a], [copy.deepcopy(b)]])
    assert len(merged) == 1
    assert merged[0].total.value == 5 and merged[0].pages == [1, 2] and len(merged[0].line_items) == 2


def test_chunking_keeps_page_markers(invoice):
    doc = process_document("inv.pdf", samples.invoice_pdf(invoice, extra_pages=3))
    chunks = chunk_pages(doc, 10_000)
    assert len(chunks) == 1 and "--- page 4" in chunks[0]


def test_unknown_provider_name():
    from app.extraction.providers import get_provider
    with pytest.raises(LLMError):
        get_provider("nonexistent")


def test_gemini_without_key_gives_clear_error(monkeypatch):
    from app.extraction.providers import get_provider
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        get_provider("gemini")


# ---- vision-assisted extraction for scanned pages ---------------------------------------
def _phone_photo(truth):
    img = samples.degrade(samples.render_png(samples.invoice_pdf(truth)), 3)
    return process_document("phone.jpg", samples.image_bytes(img, "JPEG", quality=60))


def test_scanned_pages_are_sent_as_images():
    truth = samples.make_invoice(3)
    doc = _phone_photo(truth)
    provider = MockProvider(lambda _u: {"invoices": [truth_to_llm_json(truth)]})
    result = _extract(doc, provider)
    assert provider.images == [1] and result.images_sent == 1
    assert "Page images are attached" in provider.calls[0]


def test_digital_pdf_sends_no_images(invoice, mock_for):
    provider = mock_for(invoice)
    _extract(process_document("inv.pdf", samples.invoice_pdf(invoice)), provider)
    assert provider.images == [0]


def test_value_read_from_image_is_kept_when_ocr_nearly_agrees():
    """OCR garbled one digit of an amount; the model read it from the image. Kept, lower confidence."""
    truth = samples.make_invoice(3)
    doc = _phone_photo(truth)
    amount = truth.line_items[0].amount
    assert f"{amount:,.2f}" not in doc.full_text  # this sample's OCR really misreads it
    inv = _extract(doc, MockProvider(lambda _u: {"invoices": [truth_to_llm_json(truth)]})).invoices[0]
    assert inv.line_items[0].amount == amount
    assert inv.line_items[0].confidence <= 0.75
    assert any("read from the page image" in w for w in inv.warnings)


def test_vision_does_not_let_invented_values_through():
    truth = samples.make_invoice(3)
    doc = _phone_photo(truth)
    fake = truth_to_llm_json(truth)
    fake["total"]["value"] = 98765.43
    inv = _extract(doc, MockProvider(lambda _u: {"invoices": [fake]})).invoices[0]
    assert inv.total.value is None


def test_vision_can_be_switched_off(monkeypatch):
    import dataclasses
    truth = samples.make_invoice(3)
    provider = MockProvider(lambda _u: {"invoices": [truth_to_llm_json(truth)]})
    ex = InvoiceExtractor(provider=provider, sleep=lambda _s: None)
    ex.settings = dataclasses.replace(ex.settings, vision=False)
    ex.extract(_phone_photo(truth))
    assert provider.images == [0]


def test_adjacent_table_columns_are_not_merged_into_one_number():
    """'3 189,00' in a table row is quantity 3 and price 189,00 (found by the evaluation run)."""
    nums = numbers_in("Office chair 3 189,00 567,00")
    assert {to_decimal(3), to_decimal(189), to_decimal(567)} <= nums
    assert to_decimal(3189) in nums  # the thousands-separator reading is kept too


def _date_only(value):
    from app.extraction.schema import InvoiceExtraction
    inv = InvoiceExtraction.model_validate({"invoice_date": {"value": value, "confidence": 0.95, "evidence": None}})
    return inv


@pytest.mark.parametrize("text,model_says,expected,confidence_low", [
    # Ambiguous and no other hint: keep the guess, lower confidence so it goes to review.
    ("Invoice Date: 03/09/2026", "2026-03-09", "2026-03-09", True),
    # Another date in the document proves day-first: the model's month-first guess is corrected.
    ("Invoice Date: 03/09/2026\nDue Date: 25/09/2026", "2026-03-09", "2026-09-03", False),
    # ...and month-first.
    ("Invoice Date: 03/09/2026\nDue Date: 09/25/2026", "2026-09-03", "2026-03-09", False),
    # Unambiguous forms are left alone.
    ("Invoice Date: 25/09/2026", "2026-09-25", "2026-09-25", False),
    ("Invoice Date: 3 September 2026", "2026-09-03", "2026-09-03", False),
    ("Invoice Date: 05/05/2026", "2026-05-05", "2026-05-05", False),
])
def test_ambiguous_day_month_dates(text, model_says, expected, confidence_low):
    from app.extraction.grounding import ground_invoice
    inv = ground_invoice(_date_only(model_says), text)
    assert inv.invoice_date.value == expected
    assert (inv.invoice_date.confidence <= 0.5) is confidence_low


@pytest.mark.parametrize("order,expected,low", [("dmy", "2026-09-03", False), ("mdy", "2026-03-09", False),
                                                ("auto", "2026-03-09", True)])
def test_configured_date_order_resolves_ambiguous_dates(order, expected, low):
    from app.extraction.grounding import ground_invoice
    inv = ground_invoice(_date_only("2026-03-09"), "Invoice Date: 03/09/2026", date_order=order)
    assert inv.invoice_date.value == expected
    assert (inv.invoice_date.confidence <= 0.5) is low
