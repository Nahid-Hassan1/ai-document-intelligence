"""Task 3 - Data Validation.

Deterministic business rules run on every extracted invoice. Each problem becomes a
ValidationIssue; any error or warning marks the record `needs_review` for a person.
Rules are plain Python (not the LLM) so they are predictable, testable and auditable.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field

from ..config import validation_settings as cfg
from ..extraction.grounding import to_decimal
from ..extraction.schema import FIELD_NAMES, InvoiceExtraction

REQUIRED_FIELDS = FIELD_NAMES  # all 8 header fields are required by the brief


class Severity(str, Enum):
    ERROR = "error"      # data is wrong or missing - must be fixed
    WARNING = "warning"  # data may be wrong - a person should look
    INFO = "info"        # worth knowing, no action needed


class ValidationIssue(BaseModel):
    code: str
    severity: Severity
    field: str | None = None
    message: str


class ValidationReport(BaseModel):
    status: str = Field(description="'valid' or 'needs_review'")
    needs_review: bool
    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == Severity.ERROR]


@dataclass(frozen=True)
class KnownInvoice:
    """Minimal view of an already-stored invoice, used for duplicate detection."""
    record_id: str
    invoice_number: str | None
    supplier_name: str | None
    invoice_date: str | None
    total: float | None


def _key(s: str | None) -> str:
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _supplier_key(s: str | None) -> str:
    k = _key(s)
    for suffix in ("incorporated", "limited", "gmbh", "inc", "ltd", "llc", "plc", "co", "corp"):
        if k.endswith(suffix) and len(k) > len(suffix) + 2:
            return k[: -len(suffix)]
    return k


def _money(x: Decimal) -> str:
    return f"{x:,.2f}"


def validate_invoice(
    inv: InvoiceExtraction,
    *,
    existing: Iterable[KnownInvoice] = (),
    ocr_confidence: float | None = None,
    today: date | None = None,
) -> ValidationReport:
    issues: list[ValidationIssue] = []
    tol = Decimal(str(cfg.amount_tolerance))
    today = today or date.today()

    def add(code: str, sev: Severity, msg: str, field: str | None = None) -> None:
        issues.append(ValidationIssue(code=code, severity=sev, field=field, message=msg))

    # 1. Missing fields ---------------------------------------------------------------
    for name in REQUIRED_FIELDS:
        if getattr(inv, name).value in (None, ""):
            sev = Severity.ERROR if name in ("invoice_number", "total", "supplier_name") else Severity.WARNING
            add("missing_field", sev, f"{name.replace('_', ' ').capitalize()} is missing.", name)
    if not inv.line_items:
        add("missing_line_items", Severity.WARNING, "No line items were found.", "line_items")

    # 2. Incorrect numeric values -----------------------------------------------------
    subtotal, tax, total = (to_decimal(getattr(inv, f).value) for f in ("subtotal", "tax", "total"))
    for name, val in (("subtotal", subtotal), ("tax", tax), ("total", total)):
        if val is not None and val < 0:
            add("negative_amount", Severity.WARNING, f"{name.capitalize()} is negative ({_money(val)}); is this a credit note?", name)
    if total is not None and total == 0:
        add("zero_total", Severity.WARNING, "Total is 0.00.", "total")
    if tax is not None and subtotal is not None and subtotal > 0 and tax > subtotal:
        add("tax_exceeds_subtotal", Severity.ERROR, f"Tax ({_money(tax)}) is larger than the subtotal ({_money(subtotal)}).", "tax")
    elif tax is not None and subtotal and subtotal > 0 and tax / subtotal > Decimal("0.35"):
        add("unusual_tax_rate", Severity.WARNING, f"Tax rate is {tax / subtotal:.0%}, which is unusually high.", "tax")

    for i, li in enumerate(inv.line_items, start=1):
        q, p, a = to_decimal(li.quantity), to_decimal(li.unit_price), to_decimal(li.amount)
        if a is None:
            add("line_amount_missing", Severity.WARNING, f"Line {i} has no amount.", "line_items")
        elif q is None or p is None:
            add("line_incomplete", Severity.WARNING, f"Line {i} is missing its {'quantity' if q is None else 'unit price'}.", "line_items")
        if q is not None and q <= 0:
            add("invalid_quantity", Severity.WARNING, f"Line {i} has quantity {q}.", "line_items")
        if q is not None and p is not None and a is not None:
            expected = (q * p).quantize(Decimal("0.01"))
            if abs(expected - a) > max(tol, abs(a) * Decimal("0.005")):
                add("line_math_mismatch", Severity.ERROR,
                    f"Line {i}: {q:g} x {_money(p)} = {_money(expected)}, but the line says {_money(a)}.", "line_items")

    # 3. Date sanity ---------------------------------------------------------------
    if inv.invoice_date.value:
        try:
            d = date.fromisoformat(inv.invoice_date.value)
            if d > today + timedelta(days=1):
                add("future_date", Severity.WARNING, f"Invoice date {d} is in the future.", "invoice_date")
            elif d < today - timedelta(days=365 * 10):
                add("old_date", Severity.WARNING, f"Invoice date {d} is more than 10 years ago.", "invoice_date")
        except ValueError:
            add("invalid_date", Severity.ERROR, f"'{inv.invoice_date.value}' is not a valid date.", "invoice_date")

    # 4. Cross-field consistency ------------------------------------------------------
    line_amounts = [to_decimal(li.amount) for li in inv.line_items]
    lines_sum = sum((a for a in line_amounts if a is not None), Decimal("0")) if line_amounts and all(a is not None for a in line_amounts) else None
    if lines_sum is not None and subtotal is not None and abs(lines_sum - subtotal) > tol:
        add("subtotal_mismatch", Severity.ERROR,
            f"Line items add up to {_money(lines_sum)}, but the subtotal is {_money(subtotal)} "
            f"(difference {_money(subtotal - lines_sum)}).", "subtotal")
    base = subtotal if subtotal is not None else lines_sum
    if base is not None and tax is not None and total is not None:
        if abs(base + tax - total) > tol:
            label = "Subtotal" if subtotal is not None else "Line items"
            add("total_mismatch", Severity.ERROR,
                f"{label} {_money(base)} + tax {_money(tax)} = {_money(base + tax)}, but the total is {_money(total)} "
                f"(difference {_money(total - base - tax)}).", "total")
    elif base is not None and tax is None and total is not None and abs(base - total) > tol:
        add("total_mismatch", Severity.WARNING,
            f"Total {_money(total)} differs from {_money(base)} and no tax amount was found to explain it.", "total")

    # 5. Duplicates -----------------------------------------------------------------
    num, sup = _key(inv.invoice_number.value), _supplier_key(inv.supplier_name.value)
    for other in existing:
        if num and num == _key(other.invoice_number) and (not sup or not _supplier_key(other.supplier_name) or sup == _supplier_key(other.supplier_name)):
            add("duplicate_invoice", Severity.ERROR,
                f"Invoice {inv.invoice_number.value} from this supplier was already processed (record {other.record_id}).", "invoice_number")
            break
        if (sup and sup == _supplier_key(other.supplier_name) and total is not None
                and to_decimal(other.total) == total and inv.invoice_date.value and inv.invoice_date.value == other.invoice_date):
            add("possible_duplicate", Severity.WARNING,
                f"Same supplier, date and total as record {other.record_id} (invoice {other.invoice_number}); possible duplicate.", "invoice_number")
            break

    # 6. Extraction confidence -------------------------------------------------------
    for name in FIELD_NAMES:
        f = getattr(inv, name)
        if f.value is not None and f.confidence < cfg.min_field_confidence:
            add("low_confidence", Severity.WARNING, f"{name.replace('_', ' ').capitalize()} was read with low confidence ({f.confidence:.0%}).", name)
    if ocr_confidence is not None and ocr_confidence < cfg.min_ocr_confidence:
        add("low_ocr_quality", Severity.WARNING, f"Scan quality is poor (OCR confidence {ocr_confidence:.0f}%). Check the values against the original.")
    for w in inv.warnings:
        if w.startswith("Discarded"):
            add("value_discarded", Severity.INFO, w)

    needs_review = any(i.severity in (Severity.ERROR, Severity.WARNING) for i in issues)
    return ValidationReport(status="needs_review" if needs_review else "valid", needs_review=needs_review, issues=issues)
