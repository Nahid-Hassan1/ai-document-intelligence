"""Task 2 orchestration: chunk the document, call the LLM, repair/validate JSON, merge, ground."""
from __future__ import annotations

import json
import logging
import random
import time

from pydantic import ValidationError

from ..config import llm_settings
from ..processing.types import ProcessedDocument
from .grounding import ground_invoice
from .prompts import PROMPT_VERSION, REPAIR_TEMPLATE, SYSTEM_PROMPT, USER_TEMPLATE
from .providers import LLMError, LLMProvider, get_provider
from .schema import FIELD_NAMES, ExtractionResult, InvoiceExtraction, llm_response_schema

log = logging.getLogger(__name__)


def chunk_pages(doc: ProcessedDocument, max_chars: int) -> list[str]:
    """Split a document into LLM-sized chunks on page boundaries, keeping page markers."""
    chunks, current, size = [], [], 0
    for page in doc.pages:
        if not page.text.strip():
            continue
        block = f"--- page {page.index} ({page.label}) ---\n{page.text}"
        if len(block) > max_chars:  # one gigantic page/sheet: hard split
            block = block[:max_chars]
        if current and size + len(block) > max_chars:
            chunks.append("\n\n".join(current))
            current, size = [], 0
        current.append(block)
        size += len(block)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _key(inv: InvoiceExtraction) -> str | None:
    v = inv.invoice_number.value
    return "".join(ch for ch in v.lower() if ch.isalnum()) if v else None


def _merge(into: InvoiceExtraction, other: InvoiceExtraction) -> None:
    """Combine the parts of one invoice that was split across chunks."""
    for name in FIELD_NAMES:
        a, b = getattr(into, name), getattr(other, name)
        if b.value is not None and (a.value is None or b.confidence > a.confidence):
            setattr(into, name, b)
    seen = {(li.description, li.amount) for li in into.line_items}
    into.line_items += [li for li in other.line_items if (li.description, li.amount) not in seen]
    into.pages = sorted(set(into.pages) | set(other.pages))
    into.warnings += other.warnings


def merge_invoices(per_chunk: list[list[InvoiceExtraction]]) -> list[InvoiceExtraction]:
    merged: list[InvoiceExtraction] = []
    by_key: dict[str, InvoiceExtraction] = {}
    for chunk in per_chunk:
        for j, inv in enumerate(chunk):
            k = _key(inv)
            if k and k in by_key:
                _merge(by_key[k], inv)
            elif not k and j == 0 and merged:
                # An unnumbered invoice at the top of a chunk continues the previous chunk's last one.
                _merge(merged[-1], inv)
            else:
                merged.append(inv)
                if k:
                    by_key[k] = inv
    return merged


class InvoiceExtractor:
    def __init__(self, provider: LLMProvider | None = None, sleep=time.sleep):
        self.provider = provider or get_provider()
        self.settings = llm_settings()
        self._sleep = sleep
        self._schema = llm_response_schema()

    def _call(self, user: str) -> list[InvoiceExtraction]:
        """One chunk: call with retry on transient errors, and one repair round on bad JSON."""
        prompt, last_error = user, None
        for attempt in range(self.settings.max_retries + 1):
            try:
                raw = self.provider.generate_json(SYSTEM_PROMPT, prompt, self._schema)
            except LLMError as exc:
                last_error = exc
                if not exc.retryable or attempt == self.settings.max_retries:
                    raise
                delay = min(30.0, 2 ** attempt) + random.uniform(0, 0.5)
                log.warning("LLM transient error (%s); retry %s in %.1fs", exc, attempt + 1, delay)
                self._sleep(delay)
                continue
            try:
                data = json.loads(raw)
                items = data["invoices"] if isinstance(data, dict) else data
                return [InvoiceExtraction.model_validate(item) for item in items]
            except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as exc:
                last_error = exc
                log.warning("LLM returned invalid JSON (attempt %s): %s", attempt + 1, exc)
                prompt = user + "\n\n" + REPAIR_TEMPLATE.format(error=str(exc)[:1500])
        raise LLMError(f"LLM output could not be parsed after retries: {last_error}")

    def extract(self, doc: ProcessedDocument) -> ExtractionResult:
        started = time.perf_counter()
        chunks = chunk_pages(doc, self.settings.max_chars_per_call)
        source = "spreadsheet cells" if doc.file_type.is_spreadsheet else ("OCR text" if doc.used_ocr else "PDF text")
        results: list[list[InvoiceExtraction]] = []
        for i, text in enumerate(chunks, start=1):
            note = f"\nPart {i} of {len(chunks)} of a long document." if len(chunks) > 1 else ""
            results.append(self._call(USER_TEMPLATE.format(filename=doc.filename, source=source, chunk_note=note, text=text)))

        invoices = merge_invoices(results)
        full_text = "\n".join(p.text for p in doc.pages)
        invoices = [ground_invoice(inv, full_text) for inv in invoices]
        warnings = [] if invoices else ["No invoice was found in this document."]
        return ExtractionResult(
            invoices=invoices, provider=self.provider.name, model=self.provider.model,
            prompt_version=PROMPT_VERSION, llm_calls=len(chunks),
            duration_ms=int((time.perf_counter() - started) * 1000), warnings=warnings,
        )
