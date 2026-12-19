# Evaluation report

This report measures the system on a **labeled dataset**, using the brief's metrics: extraction
accuracy, processing time, document success rate and failure rate.

> **Headline (real model, Gemini `gemini-3.5-flash-lite`, 2026-12-19):** 98.4% field accuracy,
> 100% document success, 0% failure rate, **0 wrong values and 0 hallucinated values**. Every value
> the system could not read was left empty and the invoice was flagged for review.
> Full report: [`backend/evaluation/results/gemini/report.md`](../backend/evaluation/results/gemini/report.md).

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

Run on the candidate's MacBook Air (Docker Desktop), 2026-12-19, free-tier API key.

| Metric | Value |
|---|---|
| Model | `gemini-3.5-flash-lite`, backup `gemini-3.1-flash-lite` (used automatically when the main model was overloaded) |
| Overall field accuracy (9 fields) | **98.4%** |
| Invoices with every field correct | 89.5% |
| Line-item accuracy | 96.9% |
| Document success rate | **100.0%** |
| Failure rate | 0.0% |
| Corrupted files rejected cleanly | 4/4 |
| Wrong values / hallucinated values | **0 / 0** |
| Missed values (left empty, flagged for review) | 4 |
| Review recall on planted problems / false-review rate | 100% / 13.3% |
| Processing time mean / p50 / p95 | 4.9 s / 2.9 s / 9.6 s per document |
| Throughput (one worker, sequential, incl. API wait) | 7.1 documents/min |

Field accuracy: invoice number, date, subtotal, tax and total 100%; supplier and customer 98.2%;
currency 96.5%; line items 93.0%. By format, every category is at 100% except phone photos (88.9%),
poor scans (98.1%) and one digital PDF whose line items were flagged for review.

### What the real-model runs found, and what was fixed

The evaluation was run three times on the same dataset. The first two runs exposed problems that
the mocked tests could not; each was fixed in code, covered by new tests, and re-measured.

| Run | Field accuracy | Success | Problem found | Fix |
|---|---|---|---|---|
| 1 | 94.2% | 96.4% | 3 wrong dates: `03/09/2026` read as 9 March instead of 3 September. 2 documents failed because Gemini returned "high demand" (503) for longer than the retry window. | Ambiguous day/month dates are resolved from other dates in the same document, else the configured `DATE_ORDER` (or sent to review with `auto`). Retries extended to ~60 s. |
| 2 | 89.3% | 96.4% | Gemini stayed overloaded for over a minute on 2 documents (5 invoices), so they still failed. | The provider switches at once to a backup model (`GEMINI_FALLBACK_MODELS`) on 429/5xx. |
| 3 | **98.4%** | **100%** | Remaining misses are on phone photos: a supplier name, a customer name and two currencies could not be confirmed against the OCR text, so they were discarded and the invoice flagged for review. | Intended behaviour: the grounding layer prefers an empty, flagged field over an unverified value. |

Earlier setup findings (before the evaluation could run): Gemini 3.x models think at a high level
by default (115 s for a one-line invoice, fixed with `GEMINI_THINKING_LEVEL=low`), and the newest
models returned repeated 504s on the free tier, which is why `gemini-3.5-flash-lite` is the default.
See [AI_USAGE.md](AI_USAGE.md).

`--sleep 4` spaces requests to stay within free-tier rate limits. It is excluded from the
per-document times but included in the overall runtime.
