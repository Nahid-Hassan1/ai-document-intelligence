"""Task 5 - database schema (PostgreSQL + pgvector).

documents            one row per uploaded file; job status and error details
processing_events    processing history / audit trail for each document
document_pages       extracted text per page or sheet (+ full-text index)
invoices             structured results (+ full-text index + embedding for semantic search)
line_items           invoice lines
validation_issues    validation errors and warnings per invoice
corrections          manual corrections (who changed what, old -> new)
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger, Boolean, Computed, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from ..config import EMBEDDING_DIM


class Base(DeclarativeBase):
    pass


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str | None] = mapped_column(String(10))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_path: Mapped[str] = mapped_column(String(500))
    # "invoice" (one or more invoices) or "ledger" (a table with one row per invoice, used for reconciliation)
    document_kind: Mapped[str] = mapped_column(String(10), default="invoice", server_default="invoice")
    # queued -> processing -> completed | needs_review | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    stage: Mapped[str | None] = mapped_column(String(30))          # current/last pipeline stage
    progress: Mapped[int] = mapped_column(Integer, default=0)       # 0-100 for the UI
    error_stage: Mapped[str | None] = mapped_column(String(30))
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int | None] = mapped_column(Integer)
    used_ocr: Mapped[bool | None] = mapped_column(Boolean)
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    timings_ms: Mapped[dict] = mapped_column(JSONB, default=dict)
    llm_provider: Mapped[str | None] = mapped_column(String(30))
    llm_model: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    pages: Mapped[list[DocumentPage]] = relationship(back_populates="document", cascade="all, delete-orphan", order_by="DocumentPage.page_index")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="document", cascade="all, delete-orphan", order_by="Invoice.position")
    events: Mapped[list[ProcessingEvent]] = relationship(back_populates="document", cascade="all, delete-orphan", order_by="ProcessingEvent.id")


class ProcessingEvent(Base):
    __tablename__ = "processing_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    document: Mapped[Document] = relationship(back_populates="events")


class DocumentPage(Base):
    __tablename__ = "document_pages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page_index: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(120))
    method: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text, default="")
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    rows: Mapped[list | None] = mapped_column(JSONB)
    text_tsv: Mapped[str] = mapped_column(TSVECTOR, Computed("to_tsvector('simple', coalesce(text, ''))", persisted=True))

    document: Mapped[Document] = relationship(back_populates="pages")

    __table_args__ = (Index("ix_pages_text_tsv", "text_tsv", postgresql_using="gin"),)


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=1)  # several invoices can share one document
    invoice_number: Mapped[str | None] = mapped_column(String(100), index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    customer_name: Mapped[str | None] = mapped_column(String(255))
    subtotal: Mapped[float | None] = mapped_column(Numeric(16, 2))
    tax: Mapped[float | None] = mapped_column(Numeric(16, 2))
    total: Mapped[float | None] = mapped_column(Numeric(16, 2), index=True)
    currency: Mapped[str | None] = mapped_column(String(3), index=True)
    confidence: Mapped[dict] = mapped_column(JSONB, default=dict)   # {field: 0-1}
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)     # {field: verbatim snippet}
    extraction_warnings: Mapped[list] = mapped_column(JSONB, default=list)
    raw_extraction: Mapped[dict] = mapped_column(JSONB, default=dict)  # untouched model output after grounding
    pages: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    validation_status: Mapped[str] = mapped_column(String(20), default="valid", index=True)  # valid | needs_review
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    search_tsv: Mapped[str] = mapped_column(TSVECTOR, Computed(
        "to_tsvector('simple', coalesce(invoice_number,'') || ' ' || coalesce(supplier_name,'') || ' ' || "
        "coalesce(customer_name,'') || ' ' || coalesce(currency,''))", persisted=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    document: Mapped[Document] = relationship(back_populates="invoices")
    line_items: Mapped[list[LineItemRow]] = relationship(back_populates="invoice", cascade="all, delete-orphan", order_by="LineItemRow.position")
    issues: Mapped[list[ValidationIssueRow]] = relationship(back_populates="invoice", cascade="all, delete-orphan")
    corrections: Mapped[list[Correction]] = relationship(back_populates="invoice", cascade="all, delete-orphan", order_by="Correction.id")

    __table_args__ = (
        Index("ix_invoices_search_tsv", "search_tsv", postgresql_using="gin"),
        Index("ix_invoices_embedding", "embedding", postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class LineItemRow(Base):
    __tablename__ = "line_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[float | None] = mapped_column(Numeric(16, 4))
    unit_price: Mapped[float | None] = mapped_column(Numeric(16, 4))
    amount: Mapped[float | None] = mapped_column(Numeric(16, 2))
    confidence: Mapped[float] = mapped_column(Float, default=0)

    invoice: Mapped[Invoice] = relationship(back_populates="line_items")


class ValidationIssueRow(Base):
    __tablename__ = "validation_issues"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(50), index=True)
    severity: Mapped[str] = mapped_column(String(10))
    field: Mapped[str | None] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text)

    invoice: Mapped[Invoice] = relationship(back_populates="issues")


class Correction(Base):
    __tablename__ = "corrections"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(50))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    corrected_by: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped[Invoice] = relationship(back_populates="corrections")
