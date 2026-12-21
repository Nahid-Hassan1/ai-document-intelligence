# AI Document Intelligence System

Upload invoices in any format (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV). The system reads them with
OCR where needed, extracts structured data with an LLM **without inventing values**, validates the
numbers, flags what needs a human, and makes everything searchable through a REST API and a web
app. It also cross-verifies PDF against PDF and PDF against Excel.

![Documents page](docs/screenshots/01-documents.png)

| | |
|---|---|
| **Stack** | Python 3.12 · FastAPI · Tesseract 5 + OpenCV · Gemini / Claude / Ollama · PostgreSQL 16 + pgvector · Redis + RQ · Next.js 16 (React 19) · Docker Compose |
| **Tests** | 117 automated tests, all passing, 88% line coverage ([results](docs/TEST_RESULTS.md)) |
| **Evaluation** | 55 labeled documents / 57 invoices across every format. With Gemini (gemini-3.5-flash-lite): **98.4% field accuracy, 100% document success, 0 wrong values, 0 hallucinated values**; every miss was flagged for review ([report](docs/EVALUATION.md)) |
| **Docs** | [Architecture](docs/ARCHITECTURE.md) · [Database schema](docs/DATABASE.md) · [AI prompts](docs/AI_PROMPTS.md) · [AI-assisted development disclosure](docs/AI_USAGE.md) |

---

## Quick start (Docker, about 5 minutes)

Requirements: [Docker Desktop](https://www.docker.com/products/docker-desktop/) and a free Gemini
API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/Nahid-Hassan1/ai-document-intelligence.git
cd ai-document-intelligence
cp .env.example .env            # then open .env and paste your GEMINI_API_KEY, and set API_KEY
docker compose up --build -d    # starts database, Redis, API, 2 workers and the web app
docker compose run --rm api python -m app.check_llm   # optional: confirms the AI key works
```

Open **http://localhost:3000** for the web app, and **http://localhost:8000/docs** for interactive
API documentation (send the `X-API-Key` header with the value of `API_KEY` from `.env`).

Stop with `docker compose down`. Add `-v` to also delete the stored data.

Sample files to try are in [`backend/evaluation/demo_files`](backend/evaluation/demo_files), and many more in the evaluation dataset.

---

## What the assignment asked, and where it is

| Task | Delivered | Code |
|---|---|---|
| **1. Document processing** | PDF (digital text per page; OCR only for scanned pages), JPG/PNG/TIFF (multi-page TIFF), XLSX/XLS/CSV (all sheets). Poor images: EXIF rotation, upscaling, denoise, contrast, adaptive threshold, deskew; two-pass OCR. Corrupted, empty, password-protected and mislabelled files fail with clear error codes; truncated images are partially recovered. | [`app/processing`](backend/app/processing) |
| **2. AI extraction** | Invoice number, date, supplier, customer, subtotal, tax, total, currency, line items, as JSON with per-field confidence and verbatim evidence. Missing values are `null`. A **grounding check** discards any value not found in the document. Scanned pages are also sent as images so the model can read what OCR garbled. | [`app/extraction`](backend/app/extraction) |
| **3. Validation** | Missing fields; invalid numbers; tax above subtotal; quantity × price ≠ amount; Σ lines ≠ subtotal; subtotal + tax ≠ total; duplicates (same number and supplier) and possible duplicates (same supplier, date and total); future dates; low confidence; poor scan quality. Any error or warning marks the record **needs review**. | [`app/validation`](backend/app/validation) |
| **4. Backend API** | Upload (multi-file), status with progress and history, results, page text, original file, search, manual corrections (audited), approve, reprocess one or all failed jobs, PDF-vs-PDF compare, PDF-vs-Excel reconcile, stats. OCR and AI run in background workers. | [`app/main.py`](backend/app/main.py), [`app/services.py`](backend/app/services.py) |
| **5. Database and search** | PostgreSQL schema for metadata, text, results, validation errors, processing history and corrections. Keyword filtering, full-text search, semantic search (pgvector) and hybrid ranking. | [`app/db`](backend/app/db), [`app/search`](backend/app/search), [schema](docs/DATABASE.md) |
| **6. Frontend** | Next.js: drag-and-drop multi-upload with live progress, results with confidence and evidence, validation issues, inline correction of fields and line items, approval, history, search with filters, cross-verification. | [`frontend/src`](frontend/src) |
| **7. Testing and evaluation** | Tests for processing, OCR, spreadsheets, extraction, validation, API and failure cases; labeled dataset; metrics runner reporting accuracy, time, success rate and failure rate. | [`backend/tests`](backend/tests), [`backend/evaluation`](backend/evaluation) |
| **Scenario: cross verification** | PDF vs PDF (field by field and line by line) and PDF vs Excel ledger (matches, differences, missing on either side). | [`app/verification`](backend/app/verification) |

---

## How it works

```mermaid
flowchart LR
    U[Browser] --> W[Next.js web app] -->|proxy adds API key| A[FastAPI]
    A --> DB[(PostgreSQL + pgvector)]
    A --> Q[(Redis queue)] --> WK[Workers x N]
    WK --> P[Processing: text / OCR / sheets] --> E[LLM extraction] --> G[Grounding check] --> V[Validation]
    V --> DB
```

1. **Upload:** the API checks the type (from the bytes, not the name) and the size, stores the
   file, creates a job and returns at once.
2. **Process:** a worker reads digital text, or runs OCR on scanned pages and images, or parses
   spreadsheets. Spreadsheets laid out as ledgers are kept as reference data for reconciliation.
3. **Extract:** the text (plus page images for scanned pages) goes to the LLM with a strict JSON
   schema. Long documents are split on page boundaries, and invoices are merged across chunks.
4. **Ground:** every number, name, date and currency must be found in the document, or it is
   discarded and the reason recorded.
5. **Validate:** business rules decide `valid` or `needs_review`, and a person corrects it in the UI.
6. **Index:** each invoice gets an embedding for semantic search. Full-text indexes update automatically.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for diagrams, design decisions, scalability,
security and reliability.

## Design decisions (summary)

- **The LLM extracts, and deterministic code checks.** Prompts ask the model not to invent values,
  and the grounding layer enforces it. In evaluation, hallucinated values are counted explicitly.
- **PostgreSQL + pgvector** instead of a separate vector database, so filters and semantic ranking
  run in one consistent store.
- **Pluggable LLM.** Gemini's free tier is the default. Claude or a local Ollama model is one
  setting away (`LLM_PROVIDER`). Tests run on a mock, with no key needed.
- **Python end-to-end** for the backend: the brief suggests Python OCR and pandas, and one
  language keeps the queue and the models shared.
- **Async by design.** Uploads return `202`. Workers scale horizontally
  (`docker compose up --scale worker=8`). OCR runs page-parallel within a document.

## Configuration

All settings are environment variables. [`.env.example`](.env.example) lists them with defaults.
The main ones:

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini`, `anthropic`, `ollama` or `mock` |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | (none) / `gemini-3.5-flash-lite` | Gemini key and model (`check_llm` lists the models your key can use) |
| `GEMINI_FALLBACK_MODELS` | `gemini-3.1-flash-lite` | Backup model(s) used at once when the main model is overloaded |
| `GEMINI_THINKING_LEVEL` | `low` | How much the model reasons before answering (extraction needs little) |
| `LLM_MAX_RETRIES` / `LLM_MAX_OUTPUT_TOKENS` | `5` / `8192` | Retries with 2–30 s backoff; answer length cap |
| `DATE_ORDER` | `dmy` | How to read 03/09/2026 when the document gives no hint: `dmy`, `mdy`, or `auto` (send to review) |
| `SEMANTIC_MIN_SIMILARITY` | `0.65` | Smart search adds a meaning-only match only above this similarity |
| `EMBEDDING_PROVIDER` | `gemini` | `gemini`, or `hash` (offline, basic) |
| `API_KEY` | (none) | Required `X-API-Key` for the REST API; also used by the web proxy |
| `LLM_VISION` | `true` | Send scanned-page images with the OCR text |
| `MAX_FILE_MB` / `MAX_PDF_PAGES` | `100` / `2000` | Upload limits |

## Running tests and the evaluation

```bash
cd backend
pip install -r requirements-dev.txt   # needs Tesseract and PostgreSQL+pgvector installed locally
pytest --cov=app                      # 117 tests; API tests use the docintel_test database

python -m evaluation.build_dataset    # (re)build the labeled dataset
python -m evaluation.run_eval --provider gemini --sleep 4   # measured metrics -> evaluation/results/
```

With Docker only: `docker compose run --rm -v ./backend/evaluation:/app/evaluation api python -m evaluation.run_eval --provider gemini --sleep 4` (on Linux, add `--user "$(id -u)"` after `run` so the results folder is writable)

## Project structure

```
backend/
  app/
    processing/     Task 1: file detection, PDF, OCR, images, spreadsheets
    extraction/     Task 2: prompts, JSON schema, LLM providers, grounding
    validation/     Task 3: business rules
    verification/   PDF-PDF and PDF-Excel cross verification
    db/ search/     Task 5: schema, full-text and semantic search
    main.py         Task 4: REST API
    services.py     background job, corrections
    worker.py       queue worker entry point
  tests/            Task 7: automated tests
  evaluation/       Task 7: labeled dataset, runner, reports
frontend/           Task 6: Next.js web app
docs/               architecture, schema, prompts, test results, evaluation, AI disclosure
docker-compose.yml  one-command setup
```

## Limitations and next steps

- The evaluation dataset is synthetic (exact labels, two layouts). A production rollout would add
  a sample of real supplier invoices, labeled by the AP team, to the same runner.
- The schema is created on startup. A production deployment would add Alembic migrations.
- Authentication is a single API key. Multi-user roles (for example reviewer vs admin) would come
  next, via an identity provider.
- OCR is English-only by default (`OCR_LANG`). Other Tesseract language packs can be added to the image.
- Very large deployments could move files to S3-compatible storage and add per-tenant rate limiting.

## AI-assisted development

This project was built with an AI coding assistant, directed and reviewed by the candidate. What
was generated, which decisions were made, and which bugs were found and fixed are listed in
[docs/AI_USAGE.md](docs/AI_USAGE.md). The prompts the system itself uses are in
[docs/AI_PROMPTS.md](docs/AI_PROMPTS.md).
