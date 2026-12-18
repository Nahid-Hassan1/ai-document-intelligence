# Database schema

PostgreSQL 16 with the `pgvector` extension. Tables are defined in
[`backend/app/db/models.py`](../backend/app/db/models.py); the generated SQL is in
[`schema.sql`](schema.sql).

```mermaid
erDiagram
    documents ||--o{ processing_events : "history"
    documents ||--o{ document_pages : "text per page/sheet"
    documents ||--o{ invoices : "extracted"
    invoices ||--o{ line_items : ""
    invoices ||--o{ validation_issues : ""
    invoices ||--o{ corrections : "audit trail"

    documents {
        uuid id PK
        uuid batch_id
        string filename
        string file_type
        string document_kind "invoice | ledger"
        bigint size_bytes
        string sha256 "identical-upload detection"
        string storage_path
        string status "queued | processing | completed | needs_review | failed"
        string stage
        int progress "0-100"
        string error_stage
        string error_code
        text error_message
        int attempts
        int page_count
        bool used_ocr
        float ocr_confidence
        jsonb warnings
        jsonb timings_ms
        string llm_provider
        string llm_model
        string prompt_version
        timestamptz created_at
        timestamptz updated_at
    }
    processing_events {
        bigint id PK
        uuid document_id FK
        string event "uploaded, started, text_extracted, fields_extracted, completed, failed, requeued, corrected, approved"
        jsonb detail
        timestamptz created_at
    }
    document_pages {
        bigint id PK
        uuid document_id FK
        int page_index
        string label
        string method "pdf_text | ocr | spreadsheet"
        text text
        float ocr_confidence
        jsonb rows "spreadsheet cell grid"
        tsvector text_tsv "GIN index"
    }
    invoices {
        uuid id PK
        uuid document_id FK
        int position
        string invoice_number
        date invoice_date
        string supplier_name
        string customer_name
        numeric subtotal
        numeric tax
        numeric total
        string currency
        jsonb confidence "per field 0-1"
        jsonb evidence "verbatim source snippet per field"
        jsonb extraction_warnings
        jsonb raw_extraction
        int_array pages
        string validation_status "valid | needs_review"
        bool reviewed
        vector embedding "768-d, HNSW index"
        tsvector search_tsv "GIN index"
    }
    line_items {
        bigint id PK
        uuid invoice_id FK
        int position
        text description
        numeric quantity
        numeric unit_price
        numeric amount
        float confidence
    }
    validation_issues {
        bigint id PK
        uuid invoice_id FK
        string code
        string severity "error | warning | info"
        string field
        text message
    }
    corrections {
        bigint id PK
        uuid invoice_id FK
        string field
        text old_value
        text new_value
        string corrected_by
        text reason
        timestamptz created_at
    }
```

## How the brief's storage requirements map to tables

| Requirement (Task 5) | Where |
|---|---|
| Document metadata | `documents` (type, size, hash, pages, OCR quality, model and prompt version, timings) |
| Extracted text | `document_pages.text` (per page or sheet; spreadsheet cells also kept in `rows`) |
| Structured results | `invoices`, `line_items` (+ per-field `confidence` and `evidence`) |
| Validation errors | `validation_issues` |
| Processing history | `processing_events` (every stage, retry, correction and approval) and `corrections` |

## Search

| Kind | How |
|---|---|
| Keyword filtering | B-tree indexes on supplier, number, date, total, currency, status; `ILIKE` for partial names |
| Full-text | `websearch_to_tsquery` against `invoices.search_tsv` and `document_pages.text_tsv` (GIN) |
| Semantic | Cosine distance between a query embedding and `invoices.embedding` (HNSW index) |
| Hybrid (default) | Keyword and semantic rankings merged with Reciprocal Rank Fusion |

Money is stored as `NUMERIC` (never floating point). Generated `tsvector` columns stay in sync
automatically. Deleting a document cascades to all of its rows.
