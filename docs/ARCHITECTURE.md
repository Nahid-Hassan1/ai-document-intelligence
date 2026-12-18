# Architecture

## System overview

```mermaid
flowchart LR
    U[User browser] -->|HTTPS| W["Web app<br/>Next.js 16 (React)"]
    W -->|"server-side proxy<br/>adds X-API-Key"| A["REST API<br/>FastAPI"]
    C[Other systems] -->|"REST + X-API-Key"| A
    A -->|"store file, create job"| FS[(File storage<br/>volume)]
    A -->|"read/write"| DB[("PostgreSQL 16<br/>+ pgvector")]
    A -->|enqueue job| Q[(Redis queue)]
    Q --> WK1["Worker 1"]
    Q --> WK2["Worker N<br/>(scale horizontally)"]
    WK1 & WK2 -->|read file| FS
    WK1 & WK2 -->|"results, history,<br/>embeddings"| DB
    WK1 & WK2 -->|"text + page images<br/>JSON schema"| LLM["LLM provider<br/>Gemini (default) / Claude / Ollama"]
    WK1 & WK2 -->|embeddings| EMB["Embedding model<br/>gemini-embedding-001"]
```

The API never does heavy work in the request: an upload is validated, stored and queued, and
returns `202 Accepted` in milliseconds. OCR and AI calls run in background workers, which scale
horizontally (`docker compose up --scale worker=8`). Progress is written to the database at
every stage, and the UI polls it.

## Processing pipeline (one document)

```mermaid
flowchart TD
    F[Uploaded file] --> D{"Detect type<br/>from content bytes"}
    D -->|unsupported / empty / damaged| X["failed<br/>(clear error code)"]
    D -->|PDF| P["Per page: text layer?"]
    P -->|yes| T1[Digital text]
    P -->|"no (scanned)"| O["OCR (Tesseract)<br/>light cleanup, then heavy cleanup<br/>if confidence is low"]
    D -->|JPG/PNG/TIFF| O
    D -->|XLSX/XLS/CSV| S["Spreadsheet parser<br/>all sheets, cell grid"]
    S --> L{Ledger layout?}
    L -->|"yes: one row per invoice"| LG["Stored as reference data<br/>for PDF-vs-Excel reconciliation"]
    L -->|no| E
    T1 --> E
    O --> E["LLM extraction<br/>chunked by pages, strict JSON schema,<br/>page images for scanned pages"]
    E --> G["Grounding check<br/>every value must appear in the document,<br/>otherwise discarded"]
    G --> V["Validation rules<br/>missing fields, arithmetic, duplicates,<br/>dates, confidence"]
    V --> R{Any error or warning?}
    R -->|no| OK[completed]
    R -->|yes| NR["needs_review<br/>(human corrects in the UI; audit trail)"]
```

## Components

| Component | Technology | Responsibility |
|---|---|---|
| Web app | Next.js 16, React 19, Tailwind CSS | Upload, live progress, review/correct, search, cross-verify. A server-side route proxies API calls so the API key never reaches the browser. |
| REST API | FastAPI, Pydantic | Uploads, status, results, corrections, reprocessing, search, verification. OpenAPI docs at `/docs`. |
| Worker | RQ (Redis Queue) | Runs the pipeline per document; retries crashed jobs; scales horizontally. |
| Processing | pypdfium2, pypdf, Tesseract 5, OpenCV, Pillow, pandas + calamine | Text from PDFs, OCR for scans/photos, spreadsheet parsing. |
| Extraction | Gemini / Claude / Ollama behind one interface | Structured JSON output; vision for scanned pages. |
| Grounding + validation | Plain Python | Deterministic, testable rules: no AI in the checking step. |
| Storage | PostgreSQL 16 + pgvector | Metadata, text, results, issues, history; full-text (GIN) and vector (HNSW) indexes. |

## Key design decisions

1. **Python for the backend.** The brief suggests Python OCR tools and pandas/openpyxl. Using
   Python end-to-end avoids a second backend language and a cross-language queue.
2. **PostgreSQL + pgvector instead of a separate vector database.** One system holds relational
   data, full-text indexes and vectors, so filters and semantic ranking run in the same SQL
   query and stay consistent. A separate vector store can be added if the corpus reaches tens of
   millions of invoices.
3. **The LLM extracts; deterministic code verifies.** The prompt forbids invented values, and the
   grounding layer enforces it: numbers, names, dates and currency must be found in the source
   text. Validation is rule-based for predictable, auditable results.
4. **Pluggable LLM provider.** Gemini (free tier) is the default. Claude and local Ollama are
   switched with one setting. Tests use a mock provider, so the suite runs offline with no key.
5. **Per-page routing.** Each PDF page is checked separately, so mixed PDFs (typed and scanned
   pages) only OCR the pages that need it. Reading a text layer is orders of magnitude faster than OCR (measured: 1000 digital pages in under 1 s vs about 0.3 s per scanned page).
6. **Vision only where it helps.** Page images are sent to the LLM only for OCR'd pages. Values
   read from the image are accepted only if the OCR text shows the same number with at most a
   one-character slip.
7. **Ledgers are reference data.** A spreadsheet with one row per invoice is used for
   reconciliation, not stored as new invoices (otherwise every real invoice looks like a duplicate).
8. **Background jobs and idempotent reprocessing.** A job clears its previous results before
   writing, so any document can be safely reprocessed (for example after an AI provider outage).

## Scalability and performance

- **Large PDFs (around 1000 pages):** text extraction streams page by page (a 1000-page digital
  PDF reads in under 1 s). OCR runs in parallel threads per document (one Tesseract per core, with
  `OMP_THREAD_LIMIT=1`, which measured ~170x faster than letting each call spawn its own threads).
  LLM input is chunked on page boundaries, and invoices split across chunks are merged.
- **Many documents:** add workers. Redis distributes jobs; PostgreSQL connection pooling is on.
- **Search:** GIN indexes for full-text, HNSW for vectors, B-tree on common filters.

## Security

- API key on every endpoint (constant-time comparison); key kept server-side by the web proxy.
- File type is detected from the bytes, not trusted from the name; size and count limits.
- Uploaded files are stored under server-generated names, so user input never forms a path.
- Secrets come only from environment variables (`.env`, git-ignored); `.env.example` documents them.
- Containers run as non-root users; CORS restricted to the web origin.
- Every manual correction is audited (old value, new value, who, why, when).

## Reliability

- Per-stage failures are recorded with stage, code and message; failed jobs can be reprocessed
  individually or all at once.
- LLM calls retry transient errors (429/5xx/timeouts) with exponential backoff and jitter, and
  repair invalid JSON with one corrective prompt.
- Damaged PDFs get a repair attempt; truncated images are partially recovered with a warning.
- Embedding failures never fail a job (search indexing is best-effort and logged).
