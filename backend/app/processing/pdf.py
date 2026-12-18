"""PDF processing: digital text when present, OCR for scanned pages, page by page.

Each page is judged on its own, so mixed PDFs (some typed pages, some scanned) work.
OCR pages run in parallel threads (Tesseract is a separate process, so threads scale).
A page that fails is recorded as a warning; the rest of the document still processes.
"""
from __future__ import annotations

import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import pypdfium2 as pdfium

from ..config import processing_settings as cfg
from .ocr import ocr_image, page_jpeg
from .types import DocumentProcessingError, PageContent, ProcessingErrorCode

log = logging.getLogger(__name__)
logging.getLogger("pypdf").setLevel(logging.ERROR)  # repair attempts are expected to be noisy
_MEANINGFUL = re.compile(r"[A-Za-z0-9]")


def _open_pdf(data: bytes, filename: str) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        msg = str(exc).lower()
        if "password" in msg:
            raise DocumentProcessingError(
                ProcessingErrorCode.PASSWORD_PROTECTED,
                f"'{filename}' is password-protected. Remove the password and upload it again.",
            ) from exc
        repaired = _try_repair(data)
        if repaired is not None:
            try:
                return pdfium.PdfDocument(repaired)
            except pdfium.PdfiumError:
                pass
        raise DocumentProcessingError(
            ProcessingErrorCode.CORRUPTED_FILE, f"'{filename}' is a damaged PDF and could not be opened."
        ) from exc


def _try_repair(data: bytes) -> bytes | None:
    """Rebuild a PDF with a broken cross-reference table (a common kind of damage)."""
    try:
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(io.BytesIO(data), strict=False)
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue() if len(reader.pages) else None
    except Exception:  # noqa: BLE001 - any failure just means "not repairable"
        return None


def _ocr_page(data: bytes, index: int) -> PageContent:
    # Each worker opens its own handle: pdfium objects must not be shared across threads.
    doc = pdfium.PdfDocument(data)
    try:
        page = doc[index]
        bitmap = page.render(scale=cfg.ocr_dpi / 72)
        pil = bitmap.to_pil()
        result = ocr_image(pil)
        jpeg = page_jpeg(pil)
    finally:
        doc.close()
    warnings = []
    if not result.text:
        warnings.append("OCR found no readable text on this page.")
    return PageContent(
        index=index + 1, label=f"page {index + 1}", text=result.text, method="ocr",
        ocr_confidence=result.confidence, warnings=warnings, image_jpeg=jpeg,
    )


def process_pdf(data: bytes, filename: str) -> tuple[list[PageContent], list[str]]:
    doc = _open_pdf(data, filename)
    warnings: list[str] = []
    try:
        total = len(doc)
        if total == 0:
            raise DocumentProcessingError(ProcessingErrorCode.CORRUPTED_FILE, f"'{filename}' has no pages.")
        if total > cfg.max_pdf_pages:
            warnings.append(f"PDF has {total} pages; only the first {cfg.max_pdf_pages} were processed.")
            total = cfg.max_pdf_pages

        pages: dict[int, PageContent] = {}
        needs_ocr: list[int] = []
        for i in range(total):
            try:
                text = doc[i].get_textpage().get_text_range().strip()
            except Exception as exc:  # noqa: BLE001
                log.warning("text layer failed on page %s of %s: %s", i + 1, filename, exc)
                text = ""
            if len(_MEANINGFUL.findall(text)) >= cfg.min_text_chars_per_page:
                pages[i] = PageContent(index=i + 1, label=f"page {i + 1}", text=text, method="pdf_text")
            else:
                needs_ocr.append(i)
    finally:
        doc.close()

    if needs_ocr:
        with ThreadPoolExecutor(max_workers=cfg.ocr_workers) as pool:
            futures = {i: pool.submit(_ocr_page, data, i) for i in needs_ocr}
            for i, fut in futures.items():
                try:
                    pages[i] = fut.result()
                except Exception as exc:  # noqa: BLE001
                    log.exception("OCR failed on page %s of %s", i + 1, filename)
                    pages[i] = PageContent(
                        index=i + 1, label=f"page {i + 1}", text="", method="ocr", ocr_confidence=0.0,
                        warnings=[f"Page could not be read: {exc}"],
                    )

    ordered = [pages[i] for i in sorted(pages)]
    failed = sum(1 for p in ordered if not p.text)
    if failed:
        warnings.append(f"{failed} of {len(ordered)} page(s) had no readable text.")
    return ordered, warnings
