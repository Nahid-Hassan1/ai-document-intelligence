"""Scenario requirement: PDF-PDF and PDF-Excel cross verification."""
from app import samples
from app.extraction.schema import InvoiceExtraction
from app.processing import process_document
from app.verification import compare_invoices, ledger_from_rows, reconcile_with_ledger
from tests.conftest import truth_to_llm_json


def _inv(truth) -> InvoiceExtraction:
    return InvoiceExtraction.model_validate(truth_to_llm_json(truth))


def test_pdf_vs_pdf_identical():
    t = samples.make_invoice(31)
    r = compare_invoices(_inv(t), _inv(t), "supplier.pdf", "scan.pdf")
    assert r.status == "match" and r.mismatches == []


def test_pdf_vs_pdf_detects_changed_total_and_line():
    t = samples.make_invoice(31)
    other = _inv(t)
    other.total.value = t.total + 100
    other.line_items[0].quantity = (other.line_items[0].quantity or 0) + 1
    r = compare_invoices(_inv(t), other, "original.pdf", "copy.pdf")
    assert r.status == "mismatch"
    assert [m.field for m in r.mismatches] == ["total"]
    assert "difference 100.00" in r.mismatches[0].note
    assert any("quantity" in d for d in r.line_item_diffs)


def test_name_differences_in_case_and_punctuation_still_match():
    t = samples.make_invoice(31)
    b = _inv(t)
    b.supplier_name.value = t.supplier_name.upper().replace(" ", "  ") + "."
    assert compare_invoices(_inv(t), b).status == "match"


def test_pdf_vs_excel_ledger_reconciliation():
    invs = [samples.make_invoice(s) for s in (41, 42, 43, 44)]
    # Ledger: has 41, 42 (with a wrong total), 43; is missing 44; has an extra row 45.
    ledger_truth = [invs[0], samples.make_invoice(42, wrong_total=True), invs[2], samples.make_invoice(45)]
    sheet = process_document("ledger.xlsx", samples.ledger_xlsx(ledger_truth))
    ledger = ledger_from_rows(sheet.pages[0].rows)
    assert len(ledger) == 4

    docs = [(f"{i.invoice_number}.pdf", _inv(i)) for i in invs]
    rep = reconcile_with_ledger(docs, ledger, "ledger.xlsx")
    assert rep.summary["matched_ok"] == 2
    assert rep.summary["matched_with_differences"] == 1
    bad = next(c for c in rep.matched if c.status == "mismatch")
    assert bad.invoice_number == invs[1].invoice_number and [m.field for m in bad.mismatches] == ["total"]
    assert rep.missing_in_ledger == [f"{invs[3].invoice_number} from {invs[3].invoice_number}.pdf"]
    assert rep.missing_in_documents == [samples.make_invoice(45).invoice_number]


def test_ledger_header_below_title_and_synonyms():
    rows = [["ACME Payables Export"], [], ["Inv No", "Vendor", "Date", "Grand Total"], ["A-1", "Acme", "05/03/2026", "1,250.00"]]
    ledger = ledger_from_rows(rows)
    assert ledger[0].invoice_number.value == "A-1"
    assert ledger[0].supplier_name.value == "Acme"
    assert ledger[0].total.value == 1250.0
    assert ledger[0].invoice_date.value == "2026-03-05"


def test_non_ledger_sheet_returns_nothing():
    assert ledger_from_rows([["Prepared by", "AP"], ["Status", "Approved"]]) == []
