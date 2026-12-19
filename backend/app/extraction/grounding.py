"""Anti-hallucination layer: every value the LLM returns must be traceable to the document.

The LLM is told never to invent values, but a production system cannot rely on a promise.
After extraction, each value is checked against the source text deterministically:
- numbers must appear in the document (any common number format),
- names/IDs must appear verbatim or near-verbatim (OCR tolerance),
- dates must appear in some written form of that same date,
- currency must be supported by a code, symbol or word in the document.
A value that fails the check is discarded (set to null) and the reason is recorded.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from dateutil import parser as dateparser
from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from .schema import MONEY_FIELDS, InvoiceExtraction

CENT = Decimal("0.01")
_NUM = re.compile(r"(?<![\d])[-+]?\d{1,3}(?:[ ,.'\u00a0]\d{3})*(?:[.,]\d{1,4})?(?![\d])|(?<![\d])[-+]?\d+(?:[.,]\d{1,4})?(?![\d])")
CURRENCY_HINTS = {
    "USD": ("usd", "$", "us$", "dollar"),
    "EUR": ("eur", "€", "euro"),
    "GBP": ("gbp", "£", "pound", "sterling"),
    "JPY": ("jpy", "¥", "yen"),
    "INR": ("inr", "₹", "rupee", "rs."),
    "BDT": ("bdt", "৳", "taka", "tk"),
    "CAD": ("cad", "c$", "ca$"),
    "AUD": ("aud", "a$", "au$"),
    "CHF": ("chf", "franc"),
    "CNY": ("cny", "rmb", "yuan"),
}


def to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(CENT)
    except (InvalidOperation, ValueError):
        return None


def _parse_number_token(tok: str) -> set[Decimal]:
    """A token like '1.234,56' or '1,234.56' or '1234' -> its possible numeric values."""
    tok = tok.replace("\u00a0", " ").replace("'", "").replace(" ", "")
    out: set[Decimal] = set()
    candidates = []
    if "," in tok and "." in tok:
        candidates.append(tok.replace(",", "") if tok.rfind(".") > tok.rfind(",") else tok.replace(".", "").replace(",", "."))
    elif "," in tok:
        candidates += [tok.replace(",", ""), tok.replace(",", ".")]  # thousands or decimal comma
    else:
        candidates += [tok, tok.replace(".", "")]
    for c in candidates:
        try:
            out.add(Decimal(c).quantize(CENT))
        except InvalidOperation:
            pass
    return out


def numbers_in(text: str) -> set[Decimal]:
    found: set[Decimal] = set()
    for m in _NUM.finditer(text):
        tok = m.group()
        found |= _parse_number_token(tok)
        # "3 189,00" may be one number with a space separator OR a quantity followed by a price
        # (adjacent table columns): keep both readings.
        if " " in tok or "\u00a0" in tok:
            for part in re.split(r"[ \u00a0]+", tok):
                found |= _parse_number_token(part)
    return found


_OCR_DIGIT = str.maketrans({"O": "0", "o": "0", "D": "0", "S": "5", "s": "5", "I": "1", "l": "1", "|": "1", "B": "8", "Z": "2", "g": "9"})


def ocr_digit_tokens(text: str) -> set[str]:
    """Digit strings of number-like OCR tokens, with common OCR letter/digit confusions undone."""
    out = set()
    for tok in re.findall(r"\S+", text):
        if sum(ch.isdigit() for ch in tok) < 2:
            continue
        digits = re.sub(r"\D", "", tok.translate(_OCR_DIGIT))
        if digits:
            out.add(digits)
    return out


def near_number(value: Decimal, tokens: set[str]) -> str | None:
    """A number in the OCR text that differs from `value` by at most one character (an OCR slip)."""
    target = f"{abs(value):.2f}".replace(".", "")
    candidates = {target, target[:-2]} if target.endswith("00") else {target}
    # Short numbers (quantities like 10) are too easy to match by accident: they must match exactly.
    candidates = {c for c in candidates if len(c) >= 3}
    for tok in tokens:
        for c in candidates:
            if abs(len(tok) - len(c)) <= 1 and Levenshtein.distance(tok, c) <= 1:
                return tok
    return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s&.,/-]", " ", s.lower())).strip()


def text_grounded(value: str, doc_norm: str, threshold: int = 88) -> bool:
    v = _norm(value)
    if not v:
        return False
    if v in doc_norm:
        return True
    compact_v, compact_doc = v.replace(" ", ""), doc_norm.replace(" ", "")
    if compact_v in compact_doc:
        return True
    return len(v) >= 4 and fuzz.partial_ratio(v, doc_norm) >= threshold


def _date_variants(d: date) -> set[str]:
    months = ["january", "february", "march", "april", "may", "june", "july", "august",
              "september", "october", "november", "december"]
    m_full, m_abbr = months[d.month - 1], months[d.month - 1][:3]
    out = set()
    for day in (f"{d.day:02d}", str(d.day)):
        for mon in (f"{d.month:02d}", str(d.month)):
            for yr in (str(d.year), str(d.year)[2:]):
                for sep in "/.-":
                    out |= {f"{day}{sep}{mon}{sep}{yr}", f"{mon}{sep}{day}{sep}{yr}", f"{yr}{sep}{mon}{sep}{day}"}
        for mname in (m_full, m_abbr):
            out |= {f"{day}{mname}{d.year}", f"{mname}{day}{d.year}", f"{day}{mname},{d.year}", f"{mname}{day},{d.year}",
                    f"{day}-{mname}-{d.year}", f"{day}-{mname}-{str(d.year)[2:]}"}
    return out


def date_grounded(iso: str, doc_compact: str) -> bool:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return False
    return any(v in doc_compact for v in _date_variants(d))


def normalise_date(value: str | None) -> tuple[str | None, bool]:
    """Return (iso, ok). Accepts the ISO the prompt asks for, and repairs other formats."""
    if not value:
        return None, True
    try:
        return date.fromisoformat(value.strip()).isoformat(), True
    except ValueError:
        pass
    try:
        return dateparser.parse(value, dayfirst=True, fuzzy=False).date().isoformat(), True
    except (ValueError, OverflowError):
        return None, False


_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)")


def date_order(doc_text: str) -> str | None:
    """'dmy' or 'mdy' if some numeric date in the document can only be read one way, else None."""
    orders = set()
    for a, b, _ in _NUMERIC_DATE.findall(doc_text):
        a, b = int(a), int(b)
        if a > 12 >= b:
            orders.add("dmy")
        elif b > 12 >= a:
            orders.add("mdy")
    return orders.pop() if len(orders) == 1 else None


def resolve_ambiguous_date(inv: InvoiceExtraction, doc_text: str, notes: list[str], default_order: str = "auto") -> None:
    """Dates like 03/09/2026 read as 3 September or March 9, and the model has to guess.
    1. If another date in the document proves the order, use it.
    2. Else use the deployment's configured order (DATE_ORDER=dmy|mdy).
    3. Else (auto) keep the guess, lower the confidence and say why, so the invoice goes to
       human review instead of passing silently."""
    d = date.fromisoformat(inv.invoice_date.value)
    if d.day == d.month or d.day > 12 or d.month > 12:
        return
    hits = [(int(a), int(b)) for a, b, y in _NUMERIC_DATE.findall(doc_text)
            if int(y) == d.year and {int(a), int(b)} == {d.day, d.month}]
    if not hits:
        return  # written with a month name or in ISO form: not ambiguous
    a, b = hits[0]
    proven = date_order(doc_text)
    order = proven or (default_order if default_order in ("dmy", "mdy") else None)
    if order:
        day, month = (a, b) if order == "dmy" else (b, a)
        fixed = date(d.year, month, day).isoformat()
        if fixed != inv.invoice_date.value:
            source = "other dates in the document" if proven else f"the configured date order ({order})"
            notes.append(f"invoice_date: day/month order taken from {source} ({fixed})")
            inv.invoice_date.value = fixed
        return
    f = inv.invoice_date
    f.confidence = round(min(f.confidence, 0.5), 2)
    notes.append(f"invoice_date: '{a:02d}/{b:02d}/{d.year}' could be day/month or month/day; "
                 f"read as {d.isoformat()}. Check the original.")


def currency_grounded(code: str, doc_lower: str) -> bool:
    hints = CURRENCY_HINTS.get(code.upper(), (code.lower(),))
    return any(h in doc_lower for h in hints)


def ground_invoice(inv: InvoiceExtraction, doc_text: str, vision: bool = False, date_order: str = "auto") -> InvoiceExtraction:
    """`vision=True` when page images were sent with the OCR text: numbers may then differ from the
    OCR text by one character (the model read the image), and are kept with lowered confidence."""
    doc_lower = doc_text.lower()
    ocr_tokens = ocr_digit_tokens(doc_text) if vision else set()
    doc_norm = _norm(doc_text)
    doc_compact = re.sub(r"\s+", "", doc_lower)
    doc_numbers = numbers_in(doc_text)
    notes = inv.warnings

    def discard(field: str, why: str) -> None:
        f = getattr(inv, field)
        notes.append(f"Discarded {field} '{f.value}': {why}")
        f.value, f.confidence, f.evidence = None, 0.0, None

    for field in ("invoice_number", "supplier_name", "customer_name"):
        f = getattr(inv, field)
        if f.value is not None:
            f.value = f.value.strip() or None
        if f.value and not text_grounded(f.value, doc_norm):
            discard(field, "not found in the document text")

    if inv.invoice_date.value:
        iso, ok = normalise_date(inv.invoice_date.value)
        if not ok:
            discard("invoice_date", "not a valid date")
        else:
            inv.invoice_date.value = iso
            ev = inv.invoice_date.evidence
            if not (date_grounded(iso, doc_compact) or (ev and text_grounded(ev, doc_norm) and normalise_date(ev)[0] == iso)):
                discard("invoice_date", "this date does not appear in the document")
            else:
                resolve_ambiguous_date(inv, doc_text, notes, date_order)

    if inv.currency.value:
        code = inv.currency.value.strip().upper()
        inv.currency.value = code
        if not re.fullmatch(r"[A-Z]{3}", code):
            discard("currency", "not an ISO 4217 code")
        elif not currency_grounded(code, doc_lower):
            discard("currency", "no matching currency code or symbol in the document")

    for field in MONEY_FIELDS:
        f = getattr(inv, field)
        if f.value is None:
            continue
        val = to_decimal(f.value)
        if val is None:
            discard(field, "not a number")
        elif val in doc_numbers or -val in doc_numbers:
            f.value = float(val)
        elif vision and (seen := near_number(val, ocr_tokens)):
            f.value = float(val)
            f.confidence = round(min(f.confidence, 0.75), 2)
            notes.append(f"{field}: read from the page image ({val}); OCR text shows '{seen}'")
        else:
            discard(field, "this amount does not appear in the document")

    for i, li in enumerate(inv.line_items, start=1):
        for attr in ("quantity", "unit_price", "amount"):
            v = getattr(li, attr)
            if v is None:
                continue
            dv = to_decimal(v)
            if dv is not None and (dv in doc_numbers or -dv in doc_numbers):
                setattr(li, attr, float(dv))
            elif dv is not None and vision and (seen := near_number(dv, ocr_tokens)):
                setattr(li, attr, float(dv))
                li.confidence = min(li.confidence, 0.75)
                notes.append(f"Line {i}: {attr} read from the page image ({dv}); OCR text shows '{seen}'")
            else:
                notes.append(f"Line {i}: discarded {attr} '{v}' (not in the document)")
                setattr(li, attr, None)
                li.confidence = min(li.confidence, 0.5)
        if li.description and not text_grounded(li.description, doc_norm, threshold=80):
            notes.append(f"Line {i}: description not found verbatim; check it")
            li.confidence = min(li.confidence, 0.5)

    # Evidence that is not in the document lowers trust even when the value itself checks out.
    for field in ("invoice_number", "supplier_name", "customer_name", "currency", *MONEY_FIELDS):
        f = getattr(inv, field)
        if f.value is not None and f.evidence and not text_grounded(f.evidence, doc_norm, threshold=80):
            f.confidence = round(min(f.confidence, 0.6), 2)
            notes.append(f"{field}: quoted evidence not found verbatim; confidence lowered")
    return inv
