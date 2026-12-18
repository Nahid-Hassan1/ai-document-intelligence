"""API response/request models (also drive the auto-generated OpenAPI docs at /docs)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from ..db.models import Document, Invoice


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    event: str
    detail: dict
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    batch_id: uuid.UUID | None
    filename: str
    file_type: str | None
    document_kind: str
    size_bytes: int
    status: str
    stage: str | None
    progress: int
    error_stage: str | None
    error_code: str | None
    error_message: str | None
    attempts: int
    page_count: int | None
    used_ocr: bool | None
    ocr_confidence: float | None
    warnings: list
    timings_ms: dict
    llm_provider: str | None
    llm_model: str | None
    prompt_version: str | None
    invoice_count: int = 0
    created_at: datetime
    updated_at: datetime | None

    @classmethod
    def of(cls, d: Document, invoice_count: int | None = None) -> "DocumentOut":
        out = cls.model_validate(d)
        out.invoice_count = invoice_count if invoice_count is not None else len(d.invoices)
        return out


class DocumentDetail(DocumentOut):
    history: list[EventOut] = Field(default_factory=list)


class UploadItem(BaseModel):
    filename: str
    accepted: bool
    document_id: uuid.UUID | None = None
    status: str | None = None
    error: str | None = None
    identical_to: uuid.UUID | None = Field(None, description="An earlier upload with exactly the same bytes")


class UploadResponse(BaseModel):
    batch_id: uuid.UUID
    accepted: int
    rejected: int
    items: list[UploadItem]


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    severity: str
    field: str | None
    message: str


class LineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    position: int
    description: str | None
    quantity: float | None
    unit_price: float | None
    amount: float | None
    confidence: float


class CorrectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    field: str
    old_value: str | None
    new_value: str | None
    corrected_by: str | None
    reason: str | None
    created_at: datetime


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    document_id: uuid.UUID
    position: int
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    customer_name: str | None
    subtotal: float | None
    tax: float | None
    total: float | None
    currency: str | None
    confidence: dict
    evidence: dict
    extraction_warnings: list
    pages: list[int]
    validation_status: str
    reviewed: bool
    line_items: list[LineItemOut]
    issues: list[IssueOut]
    corrections: list[CorrectionOut] = Field(default_factory=list)


class SearchHit(BaseModel):
    score: float
    invoice: InvoiceOut
    filename: str
    document_status: str

    @classmethod
    def of(cls, inv: Invoice, score: float) -> "SearchHit":
        return cls(score=score, invoice=InvoiceOut.model_validate(inv), filename=inv.document.filename,
                   document_status=inv.document.status)


class ResultsOut(BaseModel):
    document: DocumentOut
    invoices: list[InvoiceOut]


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    page_index: int
    label: str
    method: str
    text: str
    ocr_confidence: float | None


class CorrectionIn(BaseModel):
    fields: dict[str, str | float | None] = Field(default_factory=dict, examples=[{"total": "1534.57", "currency": "USD"}])
    line_items: list[dict] | None = None
    corrected_by: str | None = None
    reason: str | None = None


class ApproveIn(BaseModel):
    approved_by: str | None = None


class CompareIn(BaseModel):
    left_invoice_id: uuid.UUID
    right_invoice_id: uuid.UUID


class ReconcileIn(BaseModel):
    document_ids: list[uuid.UUID] = Field(description="Processed invoice documents (PDFs, images...)")
    ledger_document_id: uuid.UUID = Field(description="A processed spreadsheet with one row per invoice")


class LedgerOut(BaseModel):
    document_id: uuid.UUID
    rows: list[dict]


class StatsOut(BaseModel):
    documents: dict[str, int]
    invoices: dict[str, int]
    avg_processing_ms: float | None
