"""End-to-end: real files through processing, mocked-LLM extraction and validation."""
import pytest

from app import samples
from app.extraction.providers import LLMError, MockProvider
from app.pipeline import run_pipeline
from app.validation import KnownInvoice


@pytest.mark.parametrize("name,make", [
    ("inv.pdf", lambda t: samples.invoice_pdf(t, extra_pages=2)),
    ("scan.pdf", lambda t: samples.scanned_pdf([samples.render_png(samples.invoice_pdf(t), dpi=250)])),
    ("inv.png", lambda t: samples.image_bytes(samples.render_png(samples.invoice_pdf(t), dpi=250), "PNG")),
    ("inv.xlsx", samples.invoice_xlsx),
    ("inv.xls", samples.invoice_xls),
    ("inv.csv", samples.invoice_csv),
])
def test_correct_invoice_completes_in_every_format(name, make, mock_for):
    truth = samples.make_invoice(51)
    res = run_pipeline(name, make(truth), provider=mock_for(truth))
    assert res.status == "completed", [i.message for o in res.invoices for i in o.validation.issues] + res.invoices[0].invoice.warnings
    assert res.invoices[0].invoice.simple()["total"] == truth.total
    assert res.timings_ms["total"] >= 0


def test_wrong_total_is_flagged_for_review(mock_for):
    truth = samples.make_invoice(52, wrong_total=True)
    res = run_pipeline("inv.pdf", samples.invoice_pdf(truth), provider=mock_for(truth))
    assert res.status == "needs_review"
    assert any(i.code == "total_mismatch" for i in res.invoices[0].validation.issues)


def test_duplicate_against_previously_processed(mock_for):
    truth = samples.make_invoice(53)
    prior = [KnownInvoice("rec-1", truth.invoice_number, truth.supplier_name, truth.invoice_date, truth.total)]
    res = run_pipeline("inv.pdf", samples.invoice_pdf(truth), provider=mock_for(truth), existing=prior)
    assert res.status == "needs_review"
    assert any(i.code == "duplicate_invoice" for i in res.invoices[0].validation.issues)


def test_corrupted_file_fails_at_processing_stage(mock_for):
    res = run_pipeline("bad.pdf", b"%PDF-1.7 garbage", provider=mock_for())
    assert res.status == "failed" and res.error["stage"] == "processing" and res.error["code"] == "corrupted_file"


def test_llm_outage_fails_at_extraction_stage():
    truth = samples.make_invoice(54)
    provider = MockProvider(lambda _u: LLMError("invalid API key", retryable=False))
    res = run_pipeline("inv.pdf", samples.invoice_pdf(truth), provider=provider)
    assert res.status == "failed" and res.error["stage"] == "extraction"
    assert res.document is not None  # processing output is kept so the job can be retried cheaply
