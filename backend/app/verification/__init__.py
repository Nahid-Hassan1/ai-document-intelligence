"""Cross verification from the scenario: PDF vs PDF and PDF vs Excel.

Two modes:
1. Invoice vs invoice (`compare_invoices`): e.g. the supplier's PDF vs our scanned copy, or a PDF
   invoice vs the same invoice laid out in a spreadsheet. Field-by-field and line-by-line.
2. Documents vs ledger (`reconcile_with_ledger`): invoices extracted from PDFs vs a tabular Excel/CSV
   ledger (one row per invoice). Columns are matched by header name, no AI needed, so the
   comparison is exact and repeatable. Reports mismatches, invoices missing from the ledger, and
   ledger rows with no matching document.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from ..config import validation_settings as cfg
from ..extraction.grounding import normalise_date, to_decimal
from ..extraction.schema import FIELD_NAMES, MONEY_FIELDS, InvoiceExtraction, LineItem, MoneyField, TextField


class FieldDiff(BaseModel):
    field: str
    left: str | float | None
    right: str | float | None
    status: str = Field(description="match | mismatch | missing_left | missing_right")
    note: str | None = None


class InvoiceComparison(BaseModel):
    left_label: str
    right_label: str
    invoice_number: str | None
    status: str = Field(description="match | mismatch")
    fields: list[FieldDiff] = Field(default_factory=list)
    line_item_diffs: list[str] = Field(default_factory=list)

    @property
    def mismatches(self) -> list[FieldDiff]:
        return [f for f in self.fields if f.status != "match"]


class ReconciliationReport(BaseModel):
    matched: list[InvoiceComparison] = Field(default_factory=list)
    missing_in_ledger: list[str] = Field(default_factory=list, description="In documents, not in the spreadsheet")
    missing_in_documents: list[str] = Field(default_factory=list, description="In the spreadsheet, not in any document")
    summary: dict = Field(default_factory=dict)


def _key(s) -> str:
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum())


def _same_text(a: str, b: str) -> bool:
    ka, kb = _key(a), _key(b)
    return ka == kb or fuzz.ratio(ka, kb) >= 92


def _compare_field(name: str, a, b) -> FieldDiff:
    if a is None and b is None:
        return FieldDiff(field=name, left=None, right=None, status="match", note="absent in both")
    if a is None:
        return FieldDiff(field=name, left=None, right=b, status="missing_left")
    if b is None:
        return FieldDiff(field=name, left=a, right=None, status="missing_right")
    if name in MONEY_FIELDS:
        da, db = to_decimal(a), to_decimal(b)
        ok = da is not None and db is not None and abs(da - db) <= Decimal(str(cfg.amount_tolerance))
        note = None if ok else f"difference {(db - da):,.2f}" if da is not None and db is not None else None
        return FieldDiff(field=name, left=a, right=b, status="match" if ok else "mismatch", note=note)
    if name == "invoice_date":
        return FieldDiff(field=name, left=a, right=b, status="match" if normalise_date(str(a))[0] == normalise_date(str(b))[0] else "mismatch")
    if name == "currency":
        return FieldDiff(field=name, left=a, right=b, status="match" if str(a).upper() == str(b).upper() else "mismatch")
    return FieldDiff(field=name, left=a, right=b, status="match" if _same_text(str(a), str(b)) else "mismatch")


def _compare_lines(left: list[LineItem], right: list[LineItem]) -> list[str]:
    diffs: list[str] = []
    unmatched = list(right)
    for li in left:
        best, best_score = None, 0.0
        for r in unmatched:
            score = fuzz.token_set_ratio(li.description or "", r.description or "")
            if score > best_score:
                best, best_score = r, score
        if best is None or best_score < 80:
            diffs.append(f"Line '{li.description}' is only in the left document.")
            continue
        unmatched.remove(best)
        for attr in ("quantity", "unit_price", "amount"):
            a, b = to_decimal(getattr(li, attr)), to_decimal(getattr(best, attr))
            if a is not None and b is not None and abs(a - b) > Decimal(str(cfg.amount_tolerance)):
                diffs.append(f"Line '{li.description}': {attr} {a} vs {b}.")
    diffs += [f"Line '{r.description}' is only in the right document." for r in unmatched]
    return diffs


def compare_invoices(left: InvoiceExtraction, right: InvoiceExtraction,
                     left_label: str = "left", right_label: str = "right", compare_lines: bool = True) -> InvoiceComparison:
    fields = [_compare_field(n, getattr(left, n).value, getattr(right, n).value) for n in FIELD_NAMES]
    line_diffs = _compare_lines(left.line_items, right.line_items) if compare_lines and (left.line_items or right.line_items) else []
    ok = all(f.status == "match" for f in fields) and not line_diffs
    return InvoiceComparison(
        left_label=left_label, right_label=right_label,
        invoice_number=left.invoice_number.value or right.invoice_number.value,
        status="match" if ok else "mismatch", fields=fields, line_item_diffs=line_diffs,
    )


# ----- Ledger (tabular spreadsheet) support ---------------------------------------------
COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoicenumber", "invoiceno", "invoice", "invno", "invoiceid", "billno", "documentno", "ref"),
    "invoice_date": ("invoicedate", "date", "billdate", "issuedate", "documentdate"),
    "supplier_name": ("supplier", "suppliername", "vendor", "vendorname", "seller", "payee"),
    "customer_name": ("customer", "customername", "client", "buyer", "billto"),
    "subtotal": ("subtotal", "net", "netamount", "amountexcltax", "amountbeforetax"),
    "tax": ("tax", "vat", "gst", "taxamount", "salestax"),
    "total": ("total", "grandtotal", "amount", "totalamount", "gross", "amountdue", "invoicetotal"),
    "currency": ("currency", "ccy", "cur"),
}


def _map_header(row: list[str]) -> dict[str, int] | None:
    mapping: dict[str, int] = {}
    for idx, cell in enumerate(row):
        k = _key(cell)
        for field, names in COLUMN_SYNONYMS.items():
            if field not in mapping and k in names:
                mapping[field] = idx
                break
    return mapping if "invoice_number" in mapping and len(mapping) >= 3 else None


def ledger_from_rows(rows: list[list[str]]) -> list[InvoiceExtraction]:
    """Turn a tabular sheet into invoice records. Returns [] if the sheet is not a ledger."""
    for h, row in enumerate(rows[:20]):  # header may sit below a title block
        mapping = _map_header(row)
        if mapping:
            break
    else:
        return []
    out = []
    for row in rows[h + 1:]:
        cell = lambda f: (row[mapping[f]].strip() or None) if f in mapping and mapping[f] < len(row) else None  # noqa: E731
        if not cell("invoice_number"):
            continue
        inv = InvoiceExtraction()
        for f in FIELD_NAMES:
            v = cell(f)
            if v is None:
                continue
            if f in MONEY_FIELDS:
                d = to_decimal(v.replace(",", "").replace(" ", "").lstrip("$€£"))
                setattr(inv, f, MoneyField(value=float(d) if d is not None else None, confidence=1.0, evidence=v))
            elif f == "invoice_date":
                setattr(inv, f, TextField(value=normalise_date(v)[0], confidence=1.0, evidence=v))
            else:
                setattr(inv, f, TextField(value=v, confidence=1.0, evidence=v))
        out.append(inv)
    return out


def reconcile_with_ledger(documents: list[tuple[str, InvoiceExtraction]], ledger: list[InvoiceExtraction],
                          ledger_label: str = "spreadsheet") -> ReconciliationReport:
    by_number = {_key(e.invoice_number.value): e for e in ledger}
    seen: set[str] = set()
    report = ReconciliationReport()
    for label, inv in documents:
        k = _key(inv.invoice_number.value)
        if not k or k not in by_number:
            report.missing_in_ledger.append(f"{inv.invoice_number.value or '(no number)'} from {label}")
            continue
        seen.add(k)
        report.matched.append(compare_invoices(inv, by_number[k], label, ledger_label, compare_lines=False))
    report.missing_in_documents = [e.invoice_number.value for k, e in by_number.items() if k not in seen]
    report.summary = {
        "documents": len(documents), "ledger_rows": len(ledger),
        "matched_ok": sum(1 for c in report.matched if c.status == "match"),
        "matched_with_differences": sum(1 for c in report.matched if c.status == "mismatch"),
        "missing_in_ledger": len(report.missing_in_ledger),
        "missing_in_documents": len(report.missing_in_documents),
        "checked_on": date.today().isoformat(),
    }
    return report
