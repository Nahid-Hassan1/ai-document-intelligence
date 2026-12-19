# Evaluation report — mock / oracle

Generated 2026-12-19T09:26:45+00:00 on 55 labeled documents containing 57 invoices.

> **Pipeline ceiling run.** The LLM was replaced by an oracle that returns the labeled values,
> so these numbers measure OCR, grounding and validation only. They are **not** AI extraction accuracy.

## Headline metrics

| Metric | Value |
|---|---|
| Overall field accuracy (9 fields) | **99.0%** |
| Invoices with every field correct | 93.0% |
| Line-item accuracy | 97.4% |
| Document success rate | **100.0%** |
| Failure rate (unexpected failures) | 0.0% |
| Corrupted files rejected cleanly | 4/4 |
| Hallucinated values (value returned where the document has none) | **0** |
| Missed values / wrong values | 2 / 0 |
| Review flag raised on planted problems (recall) | 100.0% |
| Review flag raised on clean invoices (false-review rate) | 8.9% |
| Processing time per document: mean / p50 / p95 | 359 / 3 / 1090 ms |
| Mean time per stage: processing / extraction / validation | 358 / 0 / 0 ms |
| LLM calls / page images sent | 51 / 25 |
| Throughput (single worker, sequential) | 179.4 documents/min |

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
| currency | 100.0% |
| line_items | 94.7% |

## By document category

| Category | Docs | Success | Field accuracy | Mean time |
|---|---|---|---|---|
| corrupted | 4 | 100.0% | n/a | 10 ms |
| csv | 3 | 100.0% | 100.0% | 0 ms |
| image_jpg | 6 | 100.0% | 92.6% | 868 ms |
| image_png | 3 | 100.0% | 100.0% | 337 ms |
| image_tiff | 2 | 100.0% | 100.0% | 724 ms |
| math_error | 3 | 100.0% | 100.0% | 1 ms |
| missing_fields | 3 | 100.0% | 100.0% | 1 ms |
| pdf_batch | 2 | 100.0% | 100.0% | 3 ms |
| pdf_digital | 8 | 100.0% | 100.0% | 1 ms |
| pdf_multipage | 3 | 100.0% | 100.0% | 1 ms |
| pdf_scanned | 6 | 100.0% | 100.0% | 681 ms |
| pdf_scanned_poor | 6 | 100.0% | 98.1% | 1087 ms |
| xls | 2 | 100.0% | 100.0% | 2 ms |
| xlsx | 4 | 100.0% | 100.0% | 3 ms |

## Documents with errors

| File | Category | Status | Missed | Wrong | Hallucinated |
|---|---|---|---|---|---|
| scan_poor_04.pdf | pdf_scanned_poor | needs_review | — | — | — |
| photo_00.jpg | image_jpg | needs_review | supplier_name | — | — |
| photo_01.jpg | image_jpg | needs_review | customer_name | — | — |
| photo_03.jpg | image_jpg | needs_review | — | — | — |

## Method

- Each file runs through the production pipeline (`app.pipeline.run_pipeline`).
- Money values must match within 0.01; dates must match exactly; names are compared case- and punctuation-insensitively.
- A field that is absent from the document is correct only if the system returns null.
- Expected-failure files (corrupted/empty) count as a success when they are rejected with a clear error.
- Times are wall-clock on the machine that ran the evaluation, one document at a time.
- Dataset: `evaluation/dataset` (regenerate with `python -m evaluation.build_dataset`). It is synthetic, so labels are exact;
  see the README for its limits.
