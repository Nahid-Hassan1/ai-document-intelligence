# AI-assisted development disclosure

This project was built with an AI coding assistant (Claude, by Anthropic, via Claude Code),
directed and reviewed by the candidate. This file records how AI was used, as the brief asks
(deliverable 9). The prompts the *running system* sends to its LLM are in
[`backend/app/extraction/prompts.py`](../backend/app/extraction/prompts.py) and are explained in
[`AI_PROMPTS.md`](AI_PROMPTS.md) (added with the documentation).

## How AI was used

| Area | What the AI assistant did | What the candidate did |
|---|---|---|
| Planning | Broke the brief into a requirement checklist and a 3-day plan | Approved the stack and plan; chose the free Gemini tier as default |
| Task 1 - processing | Wrote file-type sniffing, PDF text/OCR routing, OCR preprocessing, spreadsheet readers | Reviewed behaviour on each file type |
| Task 2 - extraction | Wrote the extraction prompt, JSON schema, provider adapters, grounding (anti-hallucination) checks | Reviewed the "never invent values" rules |
| Task 3 - validation | Wrote business rules and duplicate detection | Reviewed which issues are errors vs warnings |
| Tests | Wrote the synthetic invoice generator and the test suite | Ran and reviewed results |

## Development log (key prompts and decisions)

1. **Requirement breakdown.** Prompt: "Read the assignment PDF and list every requirement, then
   propose a stack and a 3-day plan." Output: 10-point checklist covering Tasks 1-7, the
   scenario's PDF-PDF / PDF-Excel cross verification, deliverables and security.
2. **Task 1.** Prompt: "Build a processing layer for PDF, JPG, PNG, TIFF, XLSX, XLS, CSV with OCR
   for scans, multi-page and multi-sheet support, and clean failures for corrupted files."
   Decisions made during review:
   - Detect file type from content bytes, not just the extension (security + robustness).
   - `pypdfium2` instead of PyMuPDF to avoid AGPL licensing in a commercial codebase.
   - Two-pass OCR (light, then heavy cleanup only when confidence is low) to keep clean scans fast.
   - Bug found by profiling: parallel Tesseract calls each spawned threads on every core, making
     scanned PDFs ~170x slower (120 s -> 0.7 s for 2 pages after fixing with `OMP_THREAD_LIMIT=1`).
   - Bug found by tests: multi-page TIFF frames were all read as the last page; fixed.
   - Switched Excel reading to `calamine` (faster; `xlrd` is deprecated in pandas).
3. **Task 2.** Prompt: "Design LLM extraction that returns strict JSON for the 9 invoice fields and
   never invents values." Decisions:
   - Each field carries `value`, `confidence` and verbatim `evidence`.
   - A deterministic **grounding check** after the LLM: numbers, names, dates and currency must be
     found in the source text, otherwise the value is discarded and the reason logged. The prompt
     asks the model not to invent values; the grounding check enforces it.
   - Long documents (approx. 1000 pages) are chunked on page boundaries; one PDF can hold many
     invoices, which are merged across chunks by invoice number.
   - Provider is pluggable (Gemini / Claude / Ollama / mock) so tests run without an API key.
4. **Task 3.** Prompt: "Implement validation for missing fields, bad numbers, duplicates and
   subtotal/tax/line-item/total consistency; flag records for manual review." Decision: rules are
   plain Python, not LLM calls, so results are predictable and auditable.
5. **Cross verification.** Ledger columns are matched by header synonyms (no AI), so
   PDF-vs-Excel reconciliation is exact and repeatable.

## Verification of AI-written code

Every module is covered by automated tests (`backend/tests`). The LLM is mocked in tests, and the
real-model evaluation is reported separately with measured metrics.
