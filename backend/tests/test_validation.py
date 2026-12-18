"""Task 3 - validation rules and manual-review flags."""
from datetime import date

from app import samples
from app.extraction.schema import InvoiceExtraction
from app.validation import KnownInvoice, validate_invoice
from tests.conftest import truth_to_llm_json

TODAY = date(2026, 12, 18)


def _inv(truth=None, **overrides) -> InvoiceExtraction:
    data = truth_to_llm_json(truth or samples.make_invoice(5))
    for k, v in overrides.items():
        if isinstance(v, dict) or k == "line_items":
            data[k] = v
        else:
            data[k]["value"] = v
    return InvoiceExtraction.model_validate(data)


def _codes(report):
    return {i.code for i in report.issues}


def test_correct_invoice_passes():
    r = validate_invoice(_inv(), today=TODAY)
    assert r.status == "valid" and not r.needs_review and r.issues == []


def test_missing_fields_are_flagged():
    r = validate_invoice(_inv(invoice_number=None, total=None, currency=None), today=TODAY)
    missing = {i.field for i in r.issues if i.code == "missing_field"}
    assert missing == {"invoice_number", "total", "currency"}
    assert r.needs_review


def test_total_mismatch():
    truth = samples.make_invoice(5, wrong_total=True)  # total is 50.00 too high
    r = validate_invoice(_inv(truth), today=TODAY)
    issue = next(i for i in r.issues if i.code == "total_mismatch")
    assert "difference 50.00" in issue.message and r.needs_review


def test_subtotal_does_not_match_line_items():
    truth = samples.make_invoice(5)
    r = validate_invoice(_inv(truth, subtotal=truth.subtotal + 10, total=truth.total + 10), today=TODAY)
    assert "subtotal_mismatch" in _codes(r)


def test_line_quantity_times_price_mismatch():
    truth = samples.make_invoice(5)
    inv = _inv(truth)
    inv.line_items[0].amount = inv.line_items[0].amount + 5
    assert "line_math_mismatch" in _codes(validate_invoice(inv, today=TODAY))


def test_total_checked_against_lines_when_subtotal_missing():
    truth = samples.make_invoice(5)
    r = validate_invoice(_inv(truth, subtotal=None, total=truth.total + 1), today=TODAY)
    assert "total_mismatch" in _codes(r)


def test_incorrect_numeric_values():
    r = validate_invoice(_inv(tax=99999.0), today=TODAY)
    assert "tax_exceeds_subtotal" in _codes(r)
    r = validate_invoice(_inv(total=-10.0), today=TODAY)
    assert "negative_amount" in _codes(r)


def test_future_date():
    assert "future_date" in _codes(validate_invoice(_inv(invoice_date="2027-06-01"), today=TODAY))


def test_duplicate_invoice_same_number_and_supplier():
    inv = _inv()
    prior = KnownInvoice("doc-1", inv.invoice_number.value.lower(), inv.supplier_name.value.upper(), None, None)
    r = validate_invoice(inv, existing=[prior], today=TODAY)
    assert "duplicate_invoice" in _codes(r)


def test_same_number_from_different_supplier_is_not_duplicate():
    inv = _inv()
    prior = KnownInvoice("doc-1", inv.invoice_number.value, "Completely Different Supplier", None, None)
    assert "duplicate_invoice" not in _codes(validate_invoice(inv, existing=[prior], today=TODAY))


def test_possible_duplicate_with_different_number():
    inv = _inv()
    prior = KnownInvoice("doc-9", "OTHER-1", inv.supplier_name.value, inv.invoice_date.value, inv.total.value)
    assert "possible_duplicate" in _codes(validate_invoice(inv, existing=[prior], today=TODAY))


def test_low_confidence_and_poor_scan_need_review():
    inv = _inv()
    inv.total.confidence = 0.4
    r = validate_invoice(inv, ocr_confidence=45, today=TODAY)
    assert {"low_confidence", "low_ocr_quality"} <= _codes(r)
    assert r.needs_review


def test_rounding_within_tolerance_is_accepted():
    truth = samples.make_invoice(5)
    r = validate_invoice(_inv(truth, total=round(truth.total + 0.01, 2)), today=TODAY)
    assert "total_mismatch" not in _codes(r)


def test_incomplete_line_is_flagged():
    inv = _inv()
    inv.line_items[0].quantity = None
    assert "line_incomplete" in _codes(validate_invoice(inv, today=TODAY))
