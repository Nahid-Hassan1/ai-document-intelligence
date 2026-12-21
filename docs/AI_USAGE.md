# AI-assisted development disclosure

This project was built with an AI coding assistant (Claude, by Anthropic, via Claude Code),
directed and reviewed by the candidate. This file records how AI was used, as the brief asks
(deliverable 9). The prompts the *running system* sends to its LLM are in
[`backend/app/extraction/prompts.py`](../backend/app/extraction/prompts.py) and are explained in
[`AI_PROMPTS.md`](AI_PROMPTS.md).

## How AI was used

| Area | What the AI assistant did | What the candidate did |
|---|---|---|
| Planning | Broke the brief into a requirement checklist and a 3-day plan | Set the scope and the 3-day deadline; required the work to follow the brief exactly and asked for an "asked vs. done" report after every task; approved the stack; chose a free, swappable LLM (Gemini by default, Claude or local Ollama by setting) to keep running costs at zero |
| Task 1 - processing | Wrote file-type sniffing, PDF text/OCR routing, OCR preprocessing, spreadsheet readers | Reviewed behaviour on each file type |
| Task 2 - extraction | Wrote the extraction prompt, JSON schema, provider adapters, grounding (anti-hallucination) checks | Challenged whether leaving OCR-garbled values empty and the ledger handling met the brief; this led to vision-assisted extraction for scanned pages |
| Task 3 - validation | Wrote business rules and duplicate detection | Reviewed which issues are errors vs warnings |
| Task 4-6 - API, database, UI | Designed the schema, API, worker, search and the Next.js pages | Did hands-on acceptance testing of every screen. Found that Smart search padded results with unrelated invoices and that "furniture" ranked a medical invoice above office-chair invoices; both were fixed (see log, item 13) |
| Deployment | Wrote Dockerfiles, Compose setup and a step-by-step run guide | Deployed the full stack on their own Mac with Docker Desktop; kept the API key only in a local `.env`, never in chat or the repository |
| Real-model setup | Added diagnostics to the setup check | Ran the setup check against the live Gemini API and reported each result, which exposed the slow "thinking" default, overloaded models and a retired model (see log, item 12); chose `gemini-3.5-flash-lite` from the measured speed |
| Tests and evaluation | Wrote the synthetic invoice generator, test suite, labeled dataset and evaluation runner | Ran the real-model evaluation three times with their own key; the first two runs drove the date-ambiguity and backup-model fixes before the final 98.4% / 100% / 0-hallucination run |
| Documentation and demo | Drafted README, architecture, schema, prompts, this disclosure and a video script | Reviewed and edited; recorded the walkthrough video |

**Working method.** The candidate worked as product owner and tester: set requirements, questioned
results that looked wrong, and accepted a change only after seeing it work in the running system.
The AI assistant wrote the code and documents.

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

6. **Task 4-5 (API, database, search).** Decisions:
   - Uploads return `202` immediately and a Redis/RQ worker does OCR and AI, so the API stays fast
     and workers scale horizontally.
   - PostgreSQL + pgvector for both relational data and vectors (one consistent store), with
     full-text (GIN) and HNSW indexes; hybrid search fuses keyword and semantic ranks (RRF).
   - Every stage writes a `processing_events` row; every correction writes an audit row.
7. **Task 6 (web app).** A server-side proxy route keeps the API key out of the browser.
   Issue found during review: Next.js 16 requires a Suspense boundary for `useParams` on
   prerendered routes; fixed.
8. **Design flaw found by clicking through the demo.** An Excel *ledger* (one row per invoice)
   was being extracted as invoices, so every real invoice was then flagged as a duplicate. Ledgers
   are now detected and kept as reference data for PDF-vs-Excel reconciliation.
9. **Vision-assisted extraction.** On a phone photo, OCR misread one line amount and the grounding
   check correctly discarded it. To recover such values safely, scanned pages are now also sent to
   the LLM as images. An image-read number is accepted only if the OCR text shows the same number
   with at most a one-character slip.
10. **Evaluation (Task 7).** A labeled dataset of 55 documents and 57 invoices, and a runner that
    measures field accuracy, hallucinations, success and failure rate, review-flag recall and
    timings. Running it with a perfect stand-in model (an "oracle") exposed three real problems,
    all fixed:
    - Adjacent table columns ("3 189,00") were parsed as one number.
    - Tesseract's default page mode dropped isolated quantities. Mode 4 found 96.6% of printed
      amounts vs 94.6%, measured on the dataset.
    - Incomplete line items were not flagged for review.
11. **Docker.** One `docker compose up` starts PostgreSQL, Redis, the API, two workers and the
    web app. The backend image uses Ubuntu 24.04 so Tesseract and Python match the versions
    the tests ran on.
12. **First run with a real Gemini key (on the candidate's Mac).** The setup check (`check_llm`)
    surfaced real-world problems the mocked tests could not:
    - A bug in the check itself (the model list was read after the client was closed).
    - Gemini 3.x Flash models "think" at a high level by default: a one-line invoice took 115 s.
      Added `GEMINI_THINKING_LEVEL` (default `low`) and, for 2.x models, a thinking budget.
    - Repeated `504 Deadline expired` errors. To find the cause, the check now times a tiny request
      separately and reports finish reason and token counts. Even the tiny request timed out, which
      showed it was server capacity for that model, not our prompt or schema.
    - Added `LLM_MAX_OUTPUT_TOKENS` and a retryable "answer cut off" error as a guard against
      runaway JSON output.
    - `gemini-2.5-flash` is retired for new keys. `gemini-3.5-flash-lite` answered in 1.2 s (tiny)
      and 1.5 s (invoice) and became the default model.
13. **Search review on the real data.** Smart search for "chair" listed all 7 invoices: 4 with
    chairs and 3 added by the meaning-based half. Gemini similarities were 0.589-0.593 for chair
    invoices and 0.569-0.586 for the rest, so whole-invoice similarity ranks correctly but cannot
    decide relevance for a single word. Smart search now adds a meaning-only match only above
    `SEMANTIC_MIN_SIMILARITY` (0.65), and falls back to meaning-based results when no invoice
    contains the words.
    A search for "furniture" then ranked a medical-supplies invoice above two office-chair
    invoices: the embedded text was mostly invoice numbers, dates and amounts, which made every
    invoice look alike. The embedding now uses only purchased items, supplier and customer
    (numbers stay with keyword search), and `python -m app.reindex` rebuilds the index.

## Tools used

- Claude Code (Claude Opus 5.5) for design, code, tests and documentation, working in a sandbox
  with its own PostgreSQL, Redis, Tesseract and Docker for verification.
- The product itself uses Google Gemini (free tier) by default; Claude and local Ollama are supported.

## Verification of AI-written code

Every module is covered by automated tests (`backend/tests`). The LLM is mocked in tests, and the
real-model evaluation is reported separately with measured metrics.
