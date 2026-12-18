"""Task 1 - Document Processing.

Single entry point: `process_document(filename, data)` turns any supported file
(PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) into a ProcessedDocument with per-page text.
"""
from __future__ import annotations

import time

from ..config import processing_settings as cfg
from .detect import SUPPORTED_EXTENSIONS, detect_file_type
from .image import process_image
from .pdf import process_pdf
from .spreadsheet import process_spreadsheet
from .types import (
    DocumentProcessingError,
    FileType,
    PageContent,
    ProcessedDocument,
    ProcessingErrorCode,
)

__all__ = [
    "SUPPORTED_EXTENSIONS", "DocumentProcessingError", "FileType", "PageContent",
    "ProcessedDocument", "ProcessingErrorCode", "process_document",
]


def process_document(filename: str, data: bytes) -> ProcessedDocument:
    started = time.perf_counter()
    if len(data) > cfg.max_file_mb * 1024 * 1024:
        raise DocumentProcessingError(
            ProcessingErrorCode.TOO_LARGE, f"'{filename}' is larger than the {cfg.max_file_mb} MB limit."
        )
    file_type, warnings = detect_file_type(filename, data)

    if file_type == FileType.PDF:
        pages, more = process_pdf(data, filename)
    elif file_type.is_image:
        pages, more = process_image(data, filename)
    else:
        pages, more = process_spreadsheet(data, filename, file_type)
    warnings.extend(more)

    if not any(p.text.strip() for p in pages):
        raise DocumentProcessingError(
            ProcessingErrorCode.NO_TEXT_FOUND, f"No readable text or data was found in '{filename}'."
        )
    return ProcessedDocument(
        filename=filename, file_type=file_type, pages=pages, warnings=warnings,
        processing_ms=int((time.perf_counter() - started) * 1000),
    )
