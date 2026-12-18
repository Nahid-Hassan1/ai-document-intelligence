"""Business logic shared by the API and the background worker (Tasks 4 and 5)."""
from __future__ import annotations

import hashlib
import logging
import re
import time
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from .config import app_settings
from .db import session_factory
from .db.models import (
    Correction, Document, DocumentPage, Invoice, LineItemRow, ProcessingEvent, ValidationIssueRow,
)
from .extraction.extractor import InvoiceExtractor
from .extraction.providers import LLMError
from .extraction.schema import FIELD_NAMES, MONEY_FIELDS, InvoiceExtraction, LineItem, MoneyField, TextField
from .processing import DocumentProcessingError, process_document
from .processing.detect import SUPPORTED_EXTENSIONS
from .search.embeddings import get_embedder, invoice_search_text
from .validation import KnownInvoice, validate_invoice
from .verification import ledger_from_rows

log = logging.getLogger(__name__)


class UploadRejected(ValueError):
    pass


# ---------------------------------------------------------------------------- uploads
def safe_filename(name: str) -> str:
    """Strip any path and unsafe characters from a user-supplied file name."""
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[^\w.\- ()]", "_", name).strip(" .") or "upload"
    return name[:200]


def create_document(session: Session, filename: str, data: bytes, batch_id: uuid.UUID | None = None) -> tuple[Document, Document | None]:
    """Store the file and create its job record. Returns (document, earlier identical upload or None)."""
    from .config import processing_settings as pcfg

    filename = safe_filename(filename)
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise UploadRejected(f"'{filename}': file type {ext or '(none)'} is not supported. Allowed: {', '.join(SUPPORTED_EXTENSIONS)}.")
    if not data:
        raise UploadRejected(f"'{filename}' is empty.")
    if len(data) > pcfg.max_file_mb * 1024 * 1024:
        raise UploadRejected(f"'{filename}' is larger than {pcfg.max_file_mb} MB.")

    digest = hashlib.sha256(data).hexdigest()
    previous = session.scalar(select(Document).where(Document.sha256 == digest).order_by(Document.created_at).limit(1))

    doc_id = uuid.uuid4()
    storage = Path(app_settings().storage_dir)
    storage.mkdir(parents=True, exist_ok=True)
    path = storage / f"{doc_id}{ext}"  # server-generated name: user input never touches the path
    path.write_bytes(data)

    doc = Document(id=doc_id, batch_id=batch_id, filename=filename, size_bytes=len(data), sha256=digest,
                   storage_path=str(path), status="queued", stage="queued", progress=0)
    session.add(doc)
    detail = {"size_bytes": len(data)}
    if previous:
        detail["identical_to"] = str(previous.id)
    session.add(ProcessingEvent(document_id=doc_id, event="uploaded", detail=detail))
    session.commit()
    return doc, previous


def enqueue(document_id: uuid.UUID) -> None:
    s = app_settings()
    if s.queue_mode == "sync":
        process_document_job(str(document_id))
        return
    from redis import Redis
    from rq import Queue, Retry

    Queue("documents", connection=Redis.from_url(s.redis_url)).enqueue(
        process_document_job, str(document_id), job_timeout=s.job_timeout_s,
        retry=Retry(max=2, interval=[10, 60]),  # crash/timeout safety net; LLM retries happen inside
        job_id=f"doc-{document_id}-{int(time.time())}",
    )


# ---------------------------------------------------------------------------- worker job
def _event(session: Session, doc: Document, event: str, **detail) -> None:
    session.add(ProcessingEvent(document_id=doc.id, event=event, detail=detail))


def _progress(session: Session, doc: Document, stage: str, pct: int) -> None:
    doc.stage, doc.progress = stage, pct
    session.commit()


def _key(s: str | None) -> str:
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def known_invoices(session: Session, inv: InvoiceExtraction, exclude_document: uuid.UUID) -> list[KnownInvoice]:
    """Previously stored invoices that could be duplicates of `inv` (narrowed in SQL, decided in Python)."""
    conds = []
    if inv.invoice_number.value:
        conds.append(func.lower(func.regexp_replace(Invoice.invoice_number, "[^A-Za-z0-9]", "", "g")) == _key(inv.invoice_number.value))
    if inv.total.value is not None:
        conds.append(Invoice.total == Decimal(str(inv.total.value)))
    if not conds:
        return []
    rows = session.scalars(select(Invoice).where(Invoice.document_id != exclude_document, or_(*conds)).limit(50))
    return [KnownInvoice(str(r.id), r.invoice_number, r.supplier_name, r.invoice_date.isoformat() if r.invoice_date else None,
                         float(r.total) if r.total is not None else None) for r in rows]


def _store_invoice(session: Session, doc: Document, position: int, inv: InvoiceExtraction) -> Invoice:
    row = Invoice(document_id=doc.id, position=position)
    _apply_extraction(row, inv)
    row.raw_extraction = inv.model_dump()
    row.extraction_warnings = list(inv.warnings)
    row.pages = inv.pages
    session.add(row)
    return row


def _apply_extraction(row: Invoice, inv: InvoiceExtraction) -> None:
    for f in FIELD_NAMES:
        v = getattr(inv, f).value
        if f == "invoice_date" and v:
            v = date.fromisoformat(v)
        setattr(row, f, v)
    row.confidence = {f: getattr(inv, f).confidence for f in FIELD_NAMES}
    row.evidence = {f: getattr(inv, f).evidence for f in FIELD_NAMES if getattr(inv, f).evidence}
    row.line_items = [
        LineItemRow(position=i, description=li.description, quantity=li.quantity, unit_price=li.unit_price,
                    amount=li.amount, confidence=li.confidence)
        for i, li in enumerate(inv.line_items, start=1)
    ]


def row_to_extraction(row: Invoice) -> InvoiceExtraction:
    conf = row.confidence or {}
    inv = InvoiceExtraction(pages=list(row.pages or []), warnings=list(row.extraction_warnings or []))
    for f in FIELD_NAMES:
        v = getattr(row, f)
        if f in MONEY_FIELDS:
            setattr(inv, f, MoneyField(value=float(v) if v is not None else None, confidence=conf.get(f, 0)))
        else:
            setattr(inv, f, TextField(value=v.isoformat() if isinstance(v, date) else v, confidence=conf.get(f, 0)))
    inv.line_items = [LineItem(description=li.description, quantity=_f(li.quantity), unit_price=_f(li.unit_price),
                               amount=_f(li.amount), confidence=li.confidence) for li in row.line_items]
    return inv


def _f(v) -> float | None:
    return float(v) if v is not None else None


def _validate_and_store(session: Session, row: Invoice, doc: Document, extra_known: list[KnownInvoice] = ()) -> None:
    inv = row_to_extraction(row)
    report = validate_invoice(inv, existing=[*known_invoices(session, inv, doc.id), *extra_known],
                              ocr_confidence=doc.ocr_confidence)
    row.issues = [ValidationIssueRow(code=i.code, severity=i.severity.value, field=i.field, message=i.message) for i in report.issues]
    row.validation_status = report.status


def _embed(rows: list[Invoice]) -> str | None:
    if not rows:
        return None
    try:
        vectors = get_embedder().embed([invoice_search_text(r) for r in rows])
        for r, v in zip(rows, vectors):
            r.embedding = v
        return None
    except Exception as exc:  # noqa: BLE001 - search indexing must never fail the job
        log.warning("embedding failed: %s", exc)
        return f"Semantic search index not updated: {exc}"


def process_document_job(document_id: str, provider=None) -> str:
    """Background job: run Tasks 1-3 for one stored document and save every result."""
    Session_ = session_factory()
    with Session_() as session:
        doc = session.get(Document, uuid.UUID(document_id))
        if doc is None:
            return "missing"
        doc.attempts += 1
        doc.status, doc.error_stage, doc.error_code, doc.error_message = "processing", None, None, None
        _event(session, doc, "started", attempt=doc.attempts)
        # Reprocessing starts clean.
        session.execute(delete(DocumentPage).where(DocumentPage.document_id == doc.id))
        session.execute(delete(Invoice).where(Invoice.document_id == doc.id))
        _progress(session, doc, "reading", 10)

        t0 = time.perf_counter()
        try:
            data = Path(doc.storage_path).read_bytes()
            processed = process_document(doc.filename, data)
        except (DocumentProcessingError, OSError) as exc:
            code, msg = (exc.code.value, exc.message) if isinstance(exc, DocumentProcessingError) else ("storage_error", str(exc))
            return _fail(session, doc, "processing", code, msg)

        doc.file_type = processed.file_type.value
        doc.page_count = processed.page_count
        doc.used_ocr = processed.used_ocr
        doc.ocr_confidence = processed.min_ocr_confidence
        doc.warnings = list(processed.warnings)
        for p in processed.pages:
            session.add(DocumentPage(document_id=doc.id, page_index=p.index, label=p.label, method=p.method, text=p.text,
                                     ocr_confidence=p.ocr_confidence, rows=p.rows))
            doc.warnings += [f"{p.label}: {w}" for w in p.warnings]
        t1 = time.perf_counter()
        _event(session, doc, "text_extracted", pages=processed.page_count, ocr=processed.used_ocr, ms=int((t1 - t0) * 1000))

        # A spreadsheet laid out as a ledger (header row + one row per invoice) is reference data for
        # PDF-vs-Excel reconciliation, not a set of new invoices: storing its rows as invoices would make
        # every real invoice look like a duplicate. It is read deterministically, without the LLM.
        ledger_rows = sum(len(ledger_from_rows(p.rows)) for p in processed.pages if p.rows) if processed.file_type.is_spreadsheet else 0
        if ledger_rows:
            doc.document_kind = "ledger"
            doc.timings_ms = {"processing": int((t1 - t0) * 1000), "total": int((t1 - t0) * 1000)}
            doc.status, doc.stage, doc.progress = "completed", "done", 100
            _event(session, doc, "ledger_detected", rows=ledger_rows)
            _event(session, doc, "completed", status=doc.status, invoices=0, ms=doc.timings_ms["total"])
            session.commit()
            return doc.status
        doc.document_kind = "invoice"
        _progress(session, doc, "extracting", 40)

        try:
            extraction = InvoiceExtractor(provider=provider).extract(processed)
        except LLMError as exc:
            return _fail(session, doc, "extraction", "llm_error", str(exc))
        doc.llm_provider, doc.llm_model, doc.prompt_version = extraction.provider, extraction.model, extraction.prompt_version
        doc.warnings += extraction.warnings
        t2 = time.perf_counter()
        _event(session, doc, "fields_extracted", invoices=len(extraction.invoices), llm_calls=extraction.llm_calls, ms=int((t2 - t1) * 1000))
        _progress(session, doc, "validating", 80)

        rows, batch_known = [], []
        for pos, inv in enumerate(extraction.invoices, start=1):
            row = _store_invoice(session, doc, pos, inv)
            session.flush()
            _validate_and_store(session, row, doc, batch_known)
            batch_known.append(KnownInvoice(str(row.id), inv.invoice_number.value, inv.supplier_name.value,
                                            inv.invoice_date.value, inv.total.value))
            rows.append(row)
        embed_warning = _embed(rows)
        if embed_warning:
            doc.warnings = [*doc.warnings, embed_warning]
        t3 = time.perf_counter()

        doc.timings_ms = {"processing": int((t1 - t0) * 1000), "extraction": int((t2 - t1) * 1000),
                          "validation": int((t3 - t2) * 1000), "total": int((t3 - t0) * 1000)}
        needs_review = not rows or any(r.validation_status == "needs_review" for r in rows)
        doc.status = "needs_review" if needs_review else "completed"
        doc.stage, doc.progress = "done", 100
        _event(session, doc, "completed", status=doc.status, invoices=len(rows), ms=doc.timings_ms["total"])
        session.commit()
        return doc.status


def _fail(session: Session, doc: Document, stage: str, code: str, message: str) -> str:
    doc.status, doc.stage, doc.progress = "failed", "failed", 100
    doc.error_stage, doc.error_code, doc.error_message = stage, code, message
    _event(session, doc, "failed", stage=stage, code=code, message=message)
    session.commit()
    return "failed"


# ---------------------------------------------------------------------------- corrections
EDITABLE = set(FIELD_NAMES)


def _parse_value(field: str, value):
    if value in (None, ""):
        return None
    if field in MONEY_FIELDS:
        try:
            return Decimal(str(value).replace(",", "")).quantize(Decimal("0.01"))
        except InvalidOperation as exc:
            raise ValueError(f"{field} must be a number") from exc
    if field == "invoice_date":
        try:
            return date.fromisoformat(str(value))
        except ValueError as exc:
            raise ValueError("invoice_date must be yyyy-mm-dd") from exc
    if field == "currency":
        v = str(value).strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", v):
            raise ValueError("currency must be a 3-letter ISO code, e.g. USD")
        return v
    return str(value).strip()


def apply_corrections(session: Session, row: Invoice, changes: dict, line_items: list[dict] | None,
                      corrected_by: str | None, reason: str | None) -> Invoice:
    for field, value in changes.items():
        if field not in EDITABLE:
            raise ValueError(f"'{field}' cannot be corrected")
        new = _parse_value(field, value)
        old = getattr(row, field)
        if (str(old) if old is not None else None) == (str(new) if new is not None else None):
            continue
        session.add(Correction(invoice_id=row.id, field=field, old_value=None if old is None else str(old),
                               new_value=None if new is None else str(new), corrected_by=corrected_by, reason=reason))
        setattr(row, field, new)
        row.confidence = {**(row.confidence or {}), field: 1.0}  # human-confirmed
    if line_items is not None:
        session.add(Correction(invoice_id=row.id, field="line_items", old_value=str(len(row.line_items)) + " lines",
                               new_value=str(len(line_items)) + " lines", corrected_by=corrected_by, reason=reason))
        row.line_items = [LineItemRow(position=i, description=li.get("description"), quantity=li.get("quantity"),
                                      unit_price=li.get("unit_price"), amount=li.get("amount"), confidence=1.0)
                          for i, li in enumerate(line_items, start=1)]
    session.flush()
    _validate_and_store(session, row, row.document)
    _embed([row])
    doc = row.document
    doc.status = "needs_review" if any(i.validation_status == "needs_review" for i in doc.invoices) else "completed"
    _event(session, doc, "corrected", invoice_id=str(row.id), fields=sorted(changes) + (["line_items"] if line_items is not None else []))
    session.commit()
    session.refresh(row)
    return row


def approve_invoice(session: Session, row: Invoice, approved_by: str | None) -> Invoice:
    row.reviewed, row.reviewed_at = True, datetime.now(timezone.utc)
    _event(session, row.document, "approved", invoice_id=str(row.id), by=approved_by)
    session.commit()
    return row
