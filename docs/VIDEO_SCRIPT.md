# Walkthrough video script (about 8–10 minutes)

Deliverable 8 asks for a recorded walkthrough of the working application. Record your screen and
voice with QuickTime Player on the Mac (File > New Screen Recording, choose your microphone in
Options). Keep the system running (`docker compose up -d`) and have these tabs open:
the web app (http://localhost:3000), the API docs (http://localhost:8000/docs), and the GitHub repo.

Have the sample files ready in a Finder window: `backend/evaluation/demo_files/` (nine files,
numbered in the order you use them).

Speak slowly. The words in quotes are a guide: say them in your own way.

---

### 1. Introduction (30 s)
**Show:** the GitHub README.
> "Hi, I'm Nahid. This is my AI Document Intelligence System for the assignment. It takes invoices
> in any format (PDFs, scans, photos, Excel and CSV), reads them with OCR and an LLM, validates the
> numbers, flags anything that needs a person, and makes it all searchable. Everything starts with
> one Docker command."

### 2. Architecture (60 s)
**Show:** `docs/ARCHITECTURE.md`, the first diagram.
> "The web app is Next.js. It talks to a FastAPI backend through a server-side proxy, so the API key
> never reaches the browser. Uploads are stored and queued in Redis, and background workers do the
> slow work: OCR with Tesseract, then extraction with Gemini. Results go into PostgreSQL with
> pgvector, which gives me keyword search and semantic search in one database. The AI provider is
> pluggable. Gemini is the default, and Claude or a local model is one setting away."

**Show:** the pipeline diagram.
> "The key design choice: the LLM extracts, but deterministic code checks. Every value the model
> returns must be found in the document, or it's thrown away. That's how I guarantee it never
> invents values."

### 3. Upload many files at once (60 s)
**Show:** the Documents page. Drag in all nine demo files together.
> "I'll upload nine files at once: digital PDFs in two different layouts, a scanned PDF, a phone
> photo, Excel files, an invoice with a wrong total, one with a missing field, and a corrupted PDF."

**Show:** the progress bars moving and statuses changing.
> "Each file is processed in the background, and progress updates live. The corrupted PDF fails
> cleanly with a clear reason instead of crashing anything."

### 4. Results with confidence and evidence (90 s)
**Open:** `01_supplier_invoice.pdf`.
> "Here are the nine fields from the brief: invoice number, date, supplier, customer, subtotal,
> tax, total, currency and line items. Each one shows the AI's confidence, and under each field
> you can see the exact text it was read from."

**Open:** `02_same_invoice_phone_photo.jpg`. Click "Document text", then back.
> "This is a blurry, tilted phone photo. The system cleaned the image before OCR, and it also sent
> the page image to Gemini, so the model could read characters the OCR got wrong. If a value still
> can't be confirmed in the document, it's left blank and flagged, never guessed."

### 5. Validation and manual correction (90 s)
**Open:** `06_wrong_total.pdf`.
> "This invoice's total is wrong on the paper itself. Validation catches it: subtotal plus tax
> doesn't equal the total, and it shows the exact difference. The record is marked Needs review."

**Do:** correct the total, type a reason, click Save corrections.
> "A reviewer can fix the value here. Validation runs again immediately and the status turns valid.
> Every correction is logged: old value, new value, who changed it and why."

**Open:** `07_missing_customer.pdf`.
> "Here the customer name isn't on the document, so the system returns null and flags it. It
> doesn't make one up."

**Show:** the History tab.
> "And this is the full processing history for the document."

### 6. Search (60 s)
**Show:** the Search page. Type a supplier name, then try a meaning-based query such as
"monitors and office furniture", then use the filters (status: Needs review; total range).
> "Search works three ways: exact keywords, semantic search by meaning using vector embeddings, and
> a hybrid of both, which is the default. Plus filters for supplier, dates, amounts and status."

### 7. Cross-verification (60 s)
**Show:** the Cross-verify page.
> "The scenario mentions PDF-to-PDF and PDF-to-Excel cross-verification."

**Do:** compare `01_supplier_invoice.pdf` with `02_same_invoice_phone_photo.jpg`.
> "Here I compare two copies of the same invoice field by field and line by line."

**Do:** pick `09_accounts_ledger.xlsx`, tick files 01, 03, 04 and 05, click Reconcile.
> "And here I check PDFs against an Excel ledger: what matches, what differs, what's missing from
> the ledger, and what's in the ledger with no document."

### 8. API (45 s)
**Show:** http://localhost:8000/docs.
> "All of this is available as a REST API with interactive documentation: upload, status, results,
> search, corrections, and reprocessing failed jobs, all protected by an API key."

### 9. Tests and evaluation (60 s)
**Show:** `docs/TEST_RESULTS.md`.
> "There are 117 automated tests covering processing, OCR, spreadsheets, AI extraction, validation,
> the API and failure scenarios, all passing, with 88 percent code coverage."

**Show:** `docs/EVALUATION.md` and the Gemini report.
> "I evaluated it on a labeled dataset of 55 documents in every format, including poor scans and
> broken files. With Gemini, field accuracy was 98.4 percent, every document was processed
> successfully, and the system produced zero wrong and zero made-up values. Anything it couldn't
> confirm, it left empty and flagged for human review. The real-model runs also exposed problems,
> like dates such as 03/09 that can mean March or September, and Google's servers being overloaded,
> and I fixed each one and re-measured."

### 10. AI usage and close (30 s)
**Show:** `docs/AI_USAGE.md`.
> "I used an AI coding assistant throughout, and this file documents how: the prompts, the design
> decisions, and the bugs found along the way. The production prompts are versioned in
> AI_PROMPTS.md. Thank you for watching."

---

**Tips:** do one practice run first. If something goes wrong mid-recording, pause, then continue
and trim it later in QuickTime (Edit > Trim). Upload the video to Google Drive or YouTube
(Unlisted) and put the link in the README.
