"""End-to-end pipeline for one file: process (Task 1) -> extract (Task 2) -> validate (Task 3).

The API's background worker (Task 4) calls `run_pipeline`; so does the evaluation script.
"""
from __future__ import annotations

import time
from collections.abc import Iterable

from pydantic import BaseModel, Field

from .extraction.extractor import InvoiceExtractor
from .extraction.providers import LLMError, LLMProvider
from .extraction.schema import ExtractionResult, InvoiceExtraction
from .processing import DocumentProcessingError, ProcessedDocument, process_document
from .validation import KnownInvoice, ValidationReport, validate_invoice


class InvoiceOutcome(BaseModel):
    invoice: InvoiceExtraction
    validation: ValidationReport


class PipelineResult(BaseModel):
    filename: str
    status: str = Field(description="completed | needs_review | failed")
    error: dict | None = None
    document: ProcessedDocument | None = None
    extraction: ExtractionResult | None = None
    invoices: list[InvoiceOutcome] = Field(default_factory=list)
    timings_ms: dict[str, int] = Field(default_factory=dict)


def run_pipeline(filename: str, data: bytes, *, provider: LLMProvider | None = None,
                 existing: Iterable[KnownInvoice] = ()) -> PipelineResult:
    t0 = time.perf_counter()
    try:
        doc = process_document(filename, data)
    except DocumentProcessingError as exc:
        return PipelineResult(filename=filename, status="failed", error={"stage": "processing", **exc.to_dict()},
                              timings_ms={"processing": int((time.perf_counter() - t0) * 1000)})
    t1 = time.perf_counter()
    try:
        extraction = InvoiceExtractor(provider=provider).extract(doc)
    except LLMError as exc:
        return PipelineResult(filename=filename, status="failed", document=doc,
                              error={"stage": "extraction", "code": "llm_error", "message": str(exc)},
                              timings_ms={"processing": int((t1 - t0) * 1000)})
    t2 = time.perf_counter()

    known = list(existing)
    outcomes = []
    for inv in extraction.invoices:
        report = validate_invoice(inv, existing=known, ocr_confidence=doc.min_ocr_confidence)
        outcomes.append(InvoiceOutcome(invoice=inv, validation=report))
        # Invoices in the same batch are checked against each other too.
        known.append(KnownInvoice(f"{filename}#{len(outcomes)}", inv.invoice_number.value, inv.supplier_name.value,
                                  inv.invoice_date.value, inv.total.value))
    t3 = time.perf_counter()

    needs_review = not outcomes or any(o.validation.needs_review for o in outcomes)
    return PipelineResult(
        filename=filename, status="needs_review" if needs_review else "completed", document=doc,
        extraction=extraction, invoices=outcomes,
        timings_ms={"processing": int((t1 - t0) * 1000), "extraction": int((t2 - t1) * 1000),
                    "validation": int((t3 - t2) * 1000), "total": int((t3 - t0) * 1000)},
    )
