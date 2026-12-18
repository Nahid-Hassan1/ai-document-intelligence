"""Task 4 - REST API (FastAPI). Interactive docs at /docs.

Uploads are stored and queued immediately; OCR and AI run in the background worker,
so the API stays fast no matter how large the files are.
"""
from __future__ import annotations

import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, Query, Security, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from . import services
from .api.schemas import (
    ApproveIn, CompareIn, CorrectionIn, DocumentDetail, DocumentOut, EventOut, InvoiceOut, LedgerOut, PageOut, ReconcileIn,
    ResultsOut, SearchHit, StatsOut, UploadItem, UploadResponse,
)
from .config import app_settings, processing_settings
from .db import get_session, init_db
from .db.models import Document, Invoice
from .processing.detect import SUPPORTED_EXTENSIONS
from .search import SearchFilters, search
from .verification import compare_invoices, ledger_from_rows, reconcile_with_ledger

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


settings = app_settings()
app = FastAPI(
    title="AI Document Intelligence API",
    version="1.0.0",
    description="Upload invoices (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV); OCR + LLM extraction, validation, search.",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["*"], allow_headers=["*"])

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: Annotated[str | None, Security(api_key_header)]) -> None:
    expected = app_settings().api_key
    if expected and not (key and secrets.compare_digest(key, expected)):
        raise HTTPException(status_code=401, detail="Missing or invalid API key (X-API-Key header).")


DB = Annotated[Session, Depends(get_session)]
auth = [Depends(require_api_key)]


def _doc_or_404(session: Session, document_id: uuid.UUID) -> Document:
    doc = session.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


def _invoice_or_404(session: Session, invoice_id: uuid.UUID) -> Invoice:
    inv = session.get(Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    return inv


# ------------------------------------------------------------------------------ health
@app.get("/health", tags=["system"])
def health(session: DB) -> dict:
    session.execute(select(1))
    return {"status": "ok", "supported_types": SUPPORTED_EXTENSIONS, "max_file_mb": processing_settings.max_file_mb}


# ------------------------------------------------------------------------------ uploads
@app.post("/api/v1/documents", response_model=UploadResponse, status_code=202, tags=["documents"], dependencies=auth)
async def upload_documents(session: DB, files: Annotated[list[UploadFile], File(description="One or more files")]):
    """Upload one or many documents. Each file is validated, stored, and queued for background processing."""
    if len(files) > settings.max_files_per_upload:
        raise HTTPException(413, f"At most {settings.max_files_per_upload} files per upload.")
    limit = processing_settings.max_file_mb * 1024 * 1024
    batch_id = uuid.uuid4()
    items: list[UploadItem] = []
    for f in files:
        name = f.filename or "upload"
        data = await f.read(limit + 1)  # never read more than the limit into memory
        try:
            if len(data) > limit:
                raise services.UploadRejected(f"'{name}' is larger than {processing_settings.max_file_mb} MB.")
            doc, previous = services.create_document(session, name, data, batch_id)
        except services.UploadRejected as exc:
            items.append(UploadItem(filename=name, accepted=False, error=str(exc)))
            continue
        items.append(UploadItem(filename=doc.filename, accepted=True, document_id=doc.id, status=doc.status,
                                identical_to=previous.id if previous else None))
    for item in items:
        if item.accepted:
            try:
                services.enqueue(item.document_id)
            except Exception as exc:  # noqa: BLE001 - queue outage: keep the upload, report it
                log.exception("enqueue failed")
                item.error = f"Stored, but could not be queued: {exc}. Use reprocess to retry."
    accepted = sum(i.accepted for i in items)
    return UploadResponse(batch_id=batch_id, accepted=accepted, rejected=len(items) - accepted, items=items)


# ------------------------------------------------------------------------------ status & results
@app.get("/api/v1/documents", response_model=list[DocumentOut], tags=["documents"], dependencies=auth)
def list_documents(session: DB, status: str | None = None, batch_id: uuid.UUID | None = None,
                   limit: Annotated[int, Query(le=500)] = 100, offset: int = 0):
    counts = (select(Invoice.document_id, func.count().label("n")).group_by(Invoice.document_id).subquery())
    stmt = select(Document, func.coalesce(counts.c.n, 0)).outerjoin(counts, counts.c.document_id == Document.id)
    if status:
        stmt = stmt.where(Document.status == status)
    if batch_id:
        stmt = stmt.where(Document.batch_id == batch_id)
    rows = session.execute(stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)).all()
    return [DocumentOut.of(d, n) for d, n in rows]


@app.get("/api/v1/documents/{document_id}", response_model=DocumentDetail, tags=["documents"], dependencies=auth)
def document_status(session: DB, document_id: uuid.UUID):
    """Processing status, progress (0-100), errors and full processing history."""
    doc = _doc_or_404(session, document_id)
    out = DocumentDetail.model_validate(DocumentOut.of(doc).model_dump())
    out.history = [EventOut.model_validate(e) for e in doc.events]
    return out


@app.get("/api/v1/documents/{document_id}/results", response_model=ResultsOut, tags=["documents"], dependencies=auth)
def document_results(session: DB, document_id: uuid.UUID):
    """Extracted invoice data with confidence, evidence, validation issues and corrections."""
    doc = _doc_or_404(session, document_id)
    return ResultsOut(document=DocumentOut.of(doc), invoices=[InvoiceOut.model_validate(i) for i in doc.invoices])


@app.get("/api/v1/documents/{document_id}/pages", response_model=list[PageOut], tags=["documents"], dependencies=auth)
def document_pages(session: DB, document_id: uuid.UUID):
    return [PageOut.model_validate(p) for p in _doc_or_404(session, document_id).pages]


@app.get("/api/v1/documents/{document_id}/ledger", response_model=LedgerOut, tags=["documents"], dependencies=auth)
def document_ledger(session: DB, document_id: uuid.UUID):
    """Rows of a ledger spreadsheet, as read for reconciliation."""
    doc = _doc_or_404(session, document_id)
    rows = [inv.simple() for p in doc.pages if p.rows for inv in ledger_from_rows(p.rows)]
    return LedgerOut(document_id=doc.id, rows=rows)


@app.get("/api/v1/documents/{document_id}/file", tags=["documents"], dependencies=auth)
def download_original(session: DB, document_id: uuid.UUID):
    doc = _doc_or_404(session, document_id)
    if not Path(doc.storage_path).exists():
        raise HTTPException(404, "Original file is no longer stored")
    return FileResponse(doc.storage_path, filename=doc.filename)


@app.delete("/api/v1/documents/{document_id}", status_code=204, tags=["documents"], dependencies=auth)
def delete_document(session: DB, document_id: uuid.UUID):
    doc = _doc_or_404(session, document_id)
    Path(doc.storage_path).unlink(missing_ok=True)
    session.delete(doc)
    session.commit()


# ------------------------------------------------------------------------------ reprocessing
@app.post("/api/v1/documents/{document_id}/reprocess", response_model=DocumentOut, status_code=202, tags=["reprocessing"], dependencies=auth)
def reprocess_document(session: DB, document_id: uuid.UUID):
    """Queue a document again (typically a failed one, e.g. after the AI provider was down)."""
    doc = _doc_or_404(session, document_id)
    if doc.status == "processing":
        raise HTTPException(409, "Document is being processed right now.")
    doc.status, doc.stage, doc.progress = "queued", "queued", 0
    session.add(services.ProcessingEvent(document_id=doc.id, event="requeued", detail={"previous_error": doc.error_code}))
    session.commit()
    services.enqueue(doc.id)
    session.refresh(doc)
    return DocumentOut.of(doc)


@app.post("/api/v1/documents/reprocess-failed", tags=["reprocessing"], dependencies=auth)
def reprocess_all_failed(session: DB) -> dict:
    """Queue every failed document again."""
    failed = session.scalars(select(Document).where(Document.status == "failed")).all()
    for doc in failed:
        doc.status, doc.stage, doc.progress = "queued", "queued", 0
        session.add(services.ProcessingEvent(document_id=doc.id, event="requeued", detail={"previous_error": doc.error_code}))
    session.commit()
    for doc in failed:
        services.enqueue(doc.id)
    return {"requeued": len(failed), "document_ids": [str(d.id) for d in failed]}


# ------------------------------------------------------------------------------ invoices & corrections
@app.get("/api/v1/invoices/{invoice_id}", response_model=InvoiceOut, tags=["invoices"], dependencies=auth)
def get_invoice(session: DB, invoice_id: uuid.UUID):
    return InvoiceOut.model_validate(_invoice_or_404(session, invoice_id))


@app.patch("/api/v1/invoices/{invoice_id}", response_model=InvoiceOut, tags=["invoices"], dependencies=auth)
def correct_invoice(session: DB, invoice_id: uuid.UUID, body: CorrectionIn):
    """Manually correct values. Every change is recorded (old -> new, who, why) and validation re-runs."""
    row = _invoice_or_404(session, invoice_id)
    try:
        row = services.apply_corrections(session, row, body.fields, body.line_items, body.corrected_by, body.reason)
    except ValueError as exc:
        session.rollback()
        raise HTTPException(422, str(exc)) from exc
    return InvoiceOut.model_validate(row)


@app.post("/api/v1/invoices/{invoice_id}/approve", response_model=InvoiceOut, tags=["invoices"], dependencies=auth)
def approve_invoice(session: DB, invoice_id: uuid.UUID, body: ApproveIn | None = None):
    row = services.approve_invoice(session, _invoice_or_404(session, invoice_id), body.approved_by if body else None)
    return InvoiceOut.model_validate(row)


# ------------------------------------------------------------------------------ search
@app.get("/api/v1/search", response_model=list[SearchHit], tags=["search"], dependencies=auth)
def search_invoices(
    session: DB,
    q: str | None = Query(None, description="Free text, e.g. 'office chairs from Acme' or an invoice number"),
    mode: str = Query("hybrid", pattern="^(keyword|semantic|hybrid)$"),
    supplier: str | None = None, customer: str | None = None, invoice_number: str | None = None,
    currency: str | None = None, status: str | None = Query(None, pattern="^(valid|needs_review)$"),
    date_from: date | None = None, date_to: date | None = None,
    min_total: float | None = None, max_total: float | None = None, file_type: str | None = None,
    limit: Annotated[int, Query(le=200)] = 50,
):
    f = SearchFilters(supplier, customer, invoice_number, currency, status, date_from, date_to, min_total, max_total, file_type)
    try:
        results = search(session, q, mode, f, limit)
    except RuntimeError as exc:  # e.g. semantic search without an embedding key
        raise HTTPException(503, str(exc)) from exc
    return [SearchHit.of(inv, score) for inv, score in results]


# ------------------------------------------------------------------------------ cross verification
@app.post("/api/v1/verify/compare", tags=["verification"], dependencies=auth)
def verify_compare(session: DB, body: CompareIn) -> dict:
    """PDF-vs-PDF (or any document vs document): compare two extracted invoices field by field."""
    left, right = _invoice_or_404(session, body.left_invoice_id), _invoice_or_404(session, body.right_invoice_id)
    result = compare_invoices(services.row_to_extraction(left), services.row_to_extraction(right),
                              left.document.filename, right.document.filename)
    return result.model_dump()


@app.post("/api/v1/verify/reconcile", tags=["verification"], dependencies=auth)
def verify_reconcile(session: DB, body: ReconcileIn) -> dict:
    """PDF-vs-Excel: check invoices from documents against a spreadsheet ledger."""
    ledger_doc = _doc_or_404(session, body.ledger_document_id)
    ledger = [inv for p in ledger_doc.pages if p.rows for inv in ledger_from_rows(p.rows)]
    if not ledger:
        raise HTTPException(422, "No ledger table found: the spreadsheet needs a header row with an invoice number column.")
    docs = session.scalars(select(Document).where(Document.id.in_(body.document_ids)).options(selectinload(Document.invoices))).all()
    pairs = [(d.filename, services.row_to_extraction(i)) for d in docs for i in d.invoices]
    return reconcile_with_ledger(pairs, ledger, ledger_doc.filename).model_dump()


# ------------------------------------------------------------------------------ stats
@app.get("/api/v1/stats", response_model=StatsOut, tags=["system"], dependencies=auth)
def stats(session: DB):
    docs = dict(session.execute(select(Document.status, func.count()).group_by(Document.status)).all())
    invs = dict(session.execute(select(Invoice.validation_status, func.count()).group_by(Invoice.validation_status)).all())
    avg = session.scalar(select(func.avg(Document.timings_ms["total"].as_float())).where(Document.status != "failed"))
    return StatsOut(documents=docs, invoices=invs, avg_processing_ms=round(avg, 1) if avg else None)
