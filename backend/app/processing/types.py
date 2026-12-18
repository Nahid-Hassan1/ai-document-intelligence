"""Shared data types for the document-processing stage (Task 1)."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class FileType(str, Enum):
    PDF = "pdf"
    JPG = "jpg"
    PNG = "png"
    TIFF = "tiff"
    XLSX = "xlsx"
    XLS = "xls"
    CSV = "csv"

    @property
    def is_image(self) -> bool:
        return self in (FileType.JPG, FileType.PNG, FileType.TIFF)

    @property
    def is_spreadsheet(self) -> bool:
        return self in (FileType.XLSX, FileType.XLS, FileType.CSV)


ExtractionMethod = Literal["pdf_text", "ocr", "spreadsheet"]


class PageContent(BaseModel):
    """One unit of a document: a PDF page, an image frame, or a spreadsheet sheet."""

    index: int = Field(description="1-based position inside the document")
    label: str = Field(description="Human-readable label, e.g. 'page 3' or 'sheet: Q1'")
    text: str = ""
    method: ExtractionMethod
    ocr_confidence: float | None = Field(
        default=None, description="Mean Tesseract word confidence 0-100 (OCR pages only)"
    )
    rows: list[list[str]] | None = Field(
        default=None, description="Cell grid for spreadsheet sheets (kept for cross-verification)"
    )
    warnings: list[str] = Field(default_factory=list)
    image_jpeg: bytes | None = Field(
        default=None, exclude=True, repr=False,
        description="Downscaled page image for OCR pages, sent to vision-capable LLMs (never stored)",
    )


class ProcessedDocument(BaseModel):
    filename: str
    file_type: FileType
    pages: list[PageContent]
    warnings: list[str] = Field(default_factory=list)
    processing_ms: int = 0

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def full_text(self) -> str:
        return "\n\n".join(f"--- {p.label} ---\n{p.text}" for p in self.pages if p.text.strip())

    @property
    def used_ocr(self) -> bool:
        return any(p.method == "ocr" for p in self.pages)

    @property
    def min_ocr_confidence(self) -> float | None:
        values = [p.ocr_confidence for p in self.pages if p.ocr_confidence is not None]
        return min(values) if values else None


class ProcessingErrorCode(str, Enum):
    UNSUPPORTED_TYPE = "unsupported_type"
    EMPTY_FILE = "empty_file"
    TOO_LARGE = "too_large"
    CORRUPTED_FILE = "corrupted_file"
    PASSWORD_PROTECTED = "password_protected"
    NO_TEXT_FOUND = "no_text_found"


class DocumentProcessingError(Exception):
    """Raised when a file cannot be processed at all. Partial failures become warnings instead."""

    def __init__(self, code: ProcessingErrorCode, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self) -> dict:
        return {"code": self.code.value, "message": self.message}
