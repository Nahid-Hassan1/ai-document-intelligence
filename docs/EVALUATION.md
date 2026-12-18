# Evaluation report

This report measures the system on a **labeled dataset**, using the brief's metrics: extraction
accuracy, processing time, document success rate and failure rate.

> **Status:** the evaluation harness, the dataset and the pipeline-ceiling run below are final.
> The **real-model run (Gemini)** is run with the candidate's own API key; its report is
> generated at [`backend/evaluation/results/gemini/report.md`](../backend/evaluation/results/gemini/report.md)
> and its headline numbers are copied into the table at the end of this page.

## Dataset

`backend/evaluation/dataset/`: **55 documents containing 57 invoices**, each with exact ground truth
in `labels.json`. Regenerate it with `python -m evaluation.build_dataset`.

| Category | Docs | What it tests |
|---|---|---|
| pdf_digital | 8 | Text-layer PDFs in two different layouts (A: US style; B: European number format, long dates, "Net / VAT / Amount due", supplier in footer) |
| pdf_multipage | 3 | Invoice followed by terms-and-conditions pages |
| pdf_batch | 2 | Three invoices in one PDF |
| pdf_scanned | 6 | Image-only PDFs (no text layer) |
| pdf_scanned_poor | 6 | Low resolution, skew, blur and noise |
| image_jpg | 6 | Phone-photo quality: rotation, blur, sensor noise, JPEG quality 55 |
| image_png | 3 | Screen exports at 150 dpi |
| image_tiff | 2 | Two-page fax-style TIFFs (two invoices each) |
| xlsx / xls / csv | 4 / 2 / 3 | Spreadsheets, including multi-sheet workbooks |
| missing_fields | 3 | Customer, tax and currency, or date, absent: the system must return null |
| math_error | 3 | Total is 50.00 more than subtotal + tax: the system must flag it |
| corrupted | 4 | Truncated PDF and XLSX, garbage PNG, empty CSV: must fail cleanly |

**Limitation:** the documents are synthetic, generated from two layouts. This gives exact labels
and covers every format and failure case in the brief, but it is easier than a real-world supplier
mix. The same runner works on any folder of real invoices plus a `labels.json` in the same format.

## Metrics

| Metric | Definition |
|---|---|
| Field accuracy | Per field, over all 57 invoices; a correct `null` (field absent from the document) counts as correct |
| Exact invoice rate | Invoices where all 9 fields, including every line item, are correct |
| Hallucinated values | A value returned where the document has none: the system must keep this at 0 |
| Document success rate | Document processed with the right number of invoices; corrupted files count as successes only if rejected cleanly |
| Failure rate | Documents expected to process that failed |
| Review recall / false-review rate | Share of planted-problem invoices flagged for review, and share of clean invoices flagged |
| Processing time | Wall clock per document, one at a time (mean, p50, p95), plus a per-stage breakdown |

## Run 1: pipeline ceiling (oracle model)

Command: `python -m evaluation.run_eval --provider oracle` ·
Full report: [`results/oracle/report.md`](../backend/evaluation/results/oracle/report.md)

The LLM is replaced by an oracle that returns the labeled values. **This is not AI accuracy.**
It measures how much the rest of the pipeline (OCR, grounding, validation) preserves when the
model is perfect, and it gives exact non-LLM timings.

| Metric | Value |
|---|---|
| Overall field accuracy | 99.0% |
| Invoices with every field correct | 93.0% |
| Line-item accuracy | 97.4% |
| Document success rate | 100.0% (55/55) |
| Failure rate | 0.0% |
| Corrupted files rejected cleanly | 4/4 |
| Hallucinated values | 0 |
| Review recall on planted problems | 100.0% |
| False-review rate on clean invoices | 8.9% |
| Processing time (excluding LLM): mean / p50 / p95 | 375 / 3 / 1146 ms |

Per category, digital PDFs, spreadsheets and clean scans are at 100%. Every loss is on degraded
photos and poor scans, where OCR garbled a value that then failed the grounding check. Those
invoices are **flagged for review rather than silently wrong**, which is why the false-review rate
on "clean" invoices is above zero. Without OCR, documents take about 1–3 ms; OCR adds about
0.35–1.1 s per page.

This run also found three real problems, all fixed before the final numbers above (field accuracy
was 95.7% on the first run):

1. Adjacent table columns such as `3 189,00` were parsed as one number.
2. Tesseract's default page mode dropped isolated quantities. Mode 4 was chosen after measuring
   recall of printed amounts: 96.6% vs 94.6%.
3. Incomplete line items were not flagged for review.

## Run 2: real AI model (Gemini)

Command (on the candidate's machine, inside Docker):

```bash
docker compose run --rm -v ./backend/evaluation:/app/evaluation api python -m evaluation.run_eval --provider gemini --sleep 4
```

On Linux hosts, add `--user "$(id -u)"` after `run` so the container can write the results folder. Docker Desktop on Mac and Windows does not need it.

| Metric | Value |
|---|---|
| Model | _to be filled from results/gemini/report.md_ |
| Overall field accuracy | _pending_ |
| Invoices with every field correct | _pending_ |
| Document success rate | _pending_ |
| Failure rate | _pending_ |
| Hallucinated values | _pending_ |
| Processing time mean / p50 / p95 | _pending_ |

`--sleep 4` spaces requests to stay within free-tier rate limits. It is excluded from the
per-document times but included in the overall runtime.
