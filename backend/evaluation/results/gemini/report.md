# Evaluation report — gemini / gemini-3.5-flash-lite

Generated 2026-12-19T09:40:19+00:00 on 55 labeled documents containing 57 invoices.

## Headline metrics

| Metric | Value |
|---|---|
| Overall field accuracy (9 fields) | **98.4%** |
| Invoices with every field correct | 89.5% |
| Line-item accuracy | 96.9% |
| Document success rate | **100.0%** |
| Failure rate (unexpected failures) | 0.0% |
| Corrupted files rejected cleanly | 4/4 |
| Hallucinated values (value returned where the document has none) | **0** |
| Missed values / wrong values | 4 / 0 |
| Review flag raised on planted problems (recall) | 100.0% |
| Review flag raised on clean invoices (false-review rate) | 13.3% |
| Processing time per document: mean / p50 / p95 | 4870 / 2903 / 9567 ms |
| Mean time per stage: processing / extraction / validation | 217 / 4652 / 0 ms |
| LLM calls / page images sent | 51 / 25 |
| Throughput (single worker, sequential) | 7.1 documents/min |

## Accuracy per field

| Field | Accuracy |
|---|---|
| invoice_number | 100.0% |
| invoice_date | 100.0% |
| supplier_name | 98.2% |
| customer_name | 98.2% |
| subtotal | 100.0% |
| tax | 100.0% |
| total | 100.0% |
| currency | 96.5% |
| line_items | 93.0% |

## By document category

| Category | Docs | Success | Field accuracy | Mean time |
|---|---|---|---|---|
| corrupted | 4 | 100.0% | n/a | 12 ms |
| csv | 3 | 100.0% | 100.0% | 1728 ms |
| image_jpg | 6 | 100.0% | 88.9% | 4346 ms |
| image_png | 3 | 100.0% | 100.0% | 2998 ms |
| image_tiff | 2 | 100.0% | 100.0% | 9406 ms |
| math_error | 3 | 100.0% | 100.0% | 1706 ms |
| missing_fields | 3 | 100.0% | 100.0% | 2648 ms |
| pdf_batch | 2 | 100.0% | 100.0% | 4872 ms |
| pdf_digital | 8 | 100.0% | 98.6% | 2576 ms |
| pdf_multipage | 3 | 100.0% | 100.0% | 3024 ms |
| pdf_scanned | 6 | 100.0% | 100.0% | 14297 ms |
| pdf_scanned_poor | 6 | 100.0% | 98.1% | 4870 ms |
| xls | 2 | 100.0% | 100.0% | 7476 ms |
| xlsx | 4 | 100.0% | 100.0% | 1718 ms |

## Documents with errors

| File | Category | Status | Missed | Wrong | Hallucinated |
|---|---|---|---|---|---|
| digital_07.pdf | pdf_digital | needs_review | — | — | — |
| scan_poor_04.pdf | pdf_scanned_poor | needs_review | — | — | — |
| photo_00.jpg | image_jpg | needs_review | supplier_name | — | — |
| photo_01.jpg | image_jpg | needs_review | customer_name | — | — |
| photo_03.jpg | image_jpg | needs_review | currency | — | — |
| photo_05.jpg | image_jpg | needs_review | currency | — | — |

## Method

- Each file runs through the production pipeline (`app.pipeline.run_pipeline`).
- Money values must match within 0.01; dates must match exactly; names are compared case- and punctuation-insensitively.
- A field that is absent from the document is correct only if the system returns null.
- Expected-failure files (corrupted/empty) count as a success when they are rejected with a clear error.
- Times are wall-clock on the machine that ran the evaluation, one document at a time.
- Dataset: `evaluation/dataset` (regenerate with `python -m evaluation.build_dataset`). It is synthetic, so labels are exact;
  see the README for its limits.
