# Test results

**116 automated tests, 116 passed, 0 failed, 0 skipped. Line coverage 88%.**
Run on 2026-12-19 (Python 3.13, PostgreSQL 16 + pgvector 0.6, Tesseract 5.3.4), in 17 s.

Raw output: [`test-results/pytest-output.txt`](test-results/pytest-output.txt) ·
JUnit XML: [`test-results/junit.xml`](test-results/junit.xml) ·
Frontend checks: [`test-results/frontend-checks.txt`](test-results/frontend-checks.txt)

## Coverage of the brief's test areas (Task 7)

| Area named in the brief | Test file | Tests | Examples of what is checked |
|---|---|---|---|
| Document processing | `test_processing.py` | 26 | Digital PDFs use the text layer; 10-page and 1000-page PDFs; page limit; mixed digital and scanned PDF only OCRs scanned pages; wrong extension detected from content |
| OCR | `test_processing.py`, `test_pipeline.py` | (incl.) | Scanned PDF, PNG, JPG, multi-page TIFF; low-resolution, blurred, rotated, noisy, heavily compressed photo; blank scan |
| Spreadsheet parsing | `test_processing.py` | (incl.) | XLSX with several sheets, legacy XLS, CSV with `;` separators and Windows encoding, numbers kept exact |
| AI extraction | `test_extraction.py`, `test_providers.py` | 49 | All 9 fields to JSON; ambiguous day/month dates (03/09/2026); invented values discarded; missing fields stay null; currency must be supported by the document; date normalisation; European number formats; retries; JSON repair; long documents chunked and merged; vision for scanned pages; request shape and error mapping for Gemini, Claude and Ollama; Gemini backup model on overload, answer-length cap and thinking settings |
| Validation | `test_validation.py` | 14 | Missing fields; total and subtotal mismatches; line math; negative and excessive values; future dates; duplicates (same number and supplier) and possible duplicates; low confidence; rounding tolerance; incomplete lines |
| API endpoints | `test_api.py` | 11 | Auth; multi-file upload; per-file rejection; status and history; results; reprocessing failed jobs; identical-file and duplicate-invoice detection; audited corrections with re-validation; keyword, semantic and hybrid search; compare and reconcile endpoints; stats; download |
| Failure scenarios | across files | (incl.) | Corrupted PDF, XLSX and PNG; empty file; password-protected PDF; unsupported types; oversized file; LLM outage; bad API key; invalid corrections |
| End-to-end pipeline | `test_pipeline.py` | 10 | Real files in every format through processing, extraction and validation |
| Cross verification | `test_verification.py` | 6 | PDF vs PDF match and mismatch; PDF vs Excel ledger reconciliation; header detection and synonyms |

The LLM is replaced by a deterministic mock in these tests, so they run offline without an API
key. Real-model accuracy is measured separately in the [evaluation report](EVALUATION.md).

## Coverage by module

| Module | Coverage |
|---|---|
| `processing/` (detect, pdf, image, ocr, spreadsheet) | 78–100% |
| `extraction/` (extractor, grounding, providers, schema) | 89–100% |
| `validation/` | 91% |
| `verification/` | 95% |
| `services.py` (worker job, corrections) | 89% |
| `main.py` (REST API) | 85% |
| `search/` | 80–91% |
| `pipeline.py`, `db/`, `api/schemas.py` | 100% |
| `worker.py`, `check_llm.py` (entry points, exercised in Docker) | 0% |
| **Total** | **88%** |

## Frontend

TypeScript type check: 0 errors · ESLint: 0 problems · production build: succeeded.

## Also verified by hand

- The full Docker Compose stack (database, Redis, API, 2 workers, web app): 9 sample files uploaded
  through the web app, OCR done in the worker containers, a corrupted file rejected, and the API
  refusing requests without the key.
- The web pages, clicked through in a browser (screenshots in [`screenshots/`](screenshots)).

## How to run

```bash
cd backend
pip install -r requirements-dev.txt          # also needs Tesseract and PostgreSQL with pgvector
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/docintel_test pytest --cov=app
```

Without `TEST_DATABASE_URL` (or a reachable local `docintel_test` database), the 11 API tests are skipped and
the other 88 still run. The API tests drop and recreate tables, so never point them at a real database.
