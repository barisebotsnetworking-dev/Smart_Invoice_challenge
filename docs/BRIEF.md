# SmartInvoice: project brief

This is the spec for what I built. Author: Adepu Vishal. The detailed design is in `docs/DESIGN.md`, and every change from the first plan is in `docs/DECISIONS.md`.

## Challenge text (source of truth)

"The Invoice That Almost Got Paid. Associate Developer, Early Careers, SmartDocs. A city council's accounts team receives hundreds of supplier invoices a week as PDFs and scans. Staff retype them into the payment system, and mistakes slip through. Last month one invoice was paid twice. They want a small web tool that uses AI to read an invoice and produce structured data a clerk can trust. Task: build a tool where a clerk uploads an invoice and sees the extracted fields (vendor, invoice number, dates, line items, totals). The clerk should be able to tell what is safe to approve and what needs a human look. Any AI tools allowed; the author is responsible for every line. The council is a real customer with real constraints: write down the questions you would ask them; where answers are missing, state assumptions and carry on. Deploy on free hosting if possible. Submit: GitHub repo with README (setup, design choices, assumptions, known limits); live link or short screen recording; a 'Questions & Assumptions' note; a verification log: 5+ test invoices (include messy ones), what the tool got wrong, how it was checked; tell them how AI tools were used."

## Ground rules

- Free tools only. No API key is needed and no invoice data leaves the server.
- The extractor only reads the document. Plain Python rules decide the verdict. No extractor outputs a verdict.
- Money is handled with `decimal.Decimal` only.
- The tool never triggers payment.
- Results in the docs come from real runs. Things that were not run are listed as not verified.
- Facts only the author knows (time spent, live URL, video link, real photos) are left as `<!-- USER: ... -->` markers.

## Stack

Python 3.12, Flask with Jinja2 autoescape, Bootstrap 5 from a CDN, vanilla JS with no build step. PyMuPDF for page count, previews and the PDF text layer. Pillow for images. RapidOCR (`rapidocr-onnxruntime` 1.4.4, PP-OCRv4 models in ONNX Runtime) for scans and photos. SQLite with WAL. pydantic for the schema. pytest and reportlab (dev only). gunicorn on Render.

The AI part of the product is the neural OCR for scans and photos. Digital PDFs are read by deterministic parsing. There is no LLM.

## Pipeline

1. **File gate.** Magic bytes for PDF, PNG and JPEG. HEIC is rejected with "Apple HEIC photos are not supported. Convert to JPG, PNG or PDF." Max 10 MB and 5 pages. UUID file names. Per-IP rate limit (10 uploads a minute by default). Corrupt or encrypted PDFs open an empty editable AMBER form instead of crashing.
2. **Prepare.** SHA-256 of the file, PNG page previews, and the text layer.
3. **Extract.** `LocalExtractor`: the text layer with word positions for digital PDFs; RapidOCR at a 1200 px long side for images and scanned PDFs (first 3 pages). A label-driven parser fills the schema. It never guesses: no label means a missing field, and competing totals are kept as candidates and marked uncertain. Results are cached by `(file_hash, engine_id)`. Any failure gives the editable AMBER form, never GREEN.
4. **Grounding.** For a digital PDF with at least 30 non-whitespace characters of text, the printed text of vendor name, invoice number, invoice date and total must appear in the text layer. Badges: "Verified in PDF text layer", "Not found in text layer", "Not text-verifiable (scan/photo)". For digital PDFs this reads the same text the parser read, so it only catches parser bugs.
5. **Rules.** Pure Python in `services/validation_service.py` and `services/duplicate_service.py`.
6. **Review.** Split screen with inline edit, re-validation, tick-boxes, approve or reject, audit record and JSON export.

## Schema

`services/schemas.py::InvoiceExtractionSchema`: document category (`invoice`, `credit_note`, `statement_or_other`) and type label; vendor name, vendor tax id, invoice number, PO number, invoice date, due date (each with `value`, `raw_text`, `readability`, `source_quote`); currency; line items (description, quantity, unit price, line total); subtotal, tax, discount and total (each with `normalized`, `raw_text`, `readability`); `has_handwritten_notes`; document quality. Readability is `clear`, `uncertain` or `missing`. OCR lines below 0.80 confidence are `uncertain`.

## Money and dates

`services/parsers.py`. The printed text is read a second time on its own and compared with the normalized value. A difference is flagged. Cases that must hold: `1.140,00` -> 1140.00, `1,140.00` -> 1140.00, `1140,50` -> 1140.50, `1.140` -> ambiguous, `1.140.000` -> 1140000, `Rs. 500.00` -> 500.00, `₹1,45,000.50` -> 145000.50, `(1,200.00)` -> -1200.00, `£1,450.00` -> 1450.00. Quantity `0.125` is not rounded. Rounding is ROUND_HALF_UP to 0.01. A numeric date where day and month are both 12 or less and differ is ambiguous.

## Duplicate rules

- RED: the same file hash, or the same vendor and the same canonical invoice number. Canonical numbers treat look-alike `O/I/l` as `0/1/1` and drop leading zeros, so `INV-884I` equals `INV-8841` and `INV-0042` equals `INV-42`.
- AMBER: the same canonical number with a vendor name that is only similar (ratio 0.9 or more, for example "Apex Roadwork Ltd"), or the same vendor and the same amount within 14 days with a different number.
- Never flagged: consecutive numbers (`INV-1042` and `INV-1043`), and different vendors with the same number.
- Rejected rows never block. The invoice under review is excluded from its own check. Checks re-run on every clerk edit.

## Verdicts

- **RED (CRITICAL_HOLD):** a confirmed duplicate, or a document that is not an invoice. Approve needs a supervisor override note. The note is simulated and unauthenticated.
- **AMBER (NEEDS_REVIEW):** credit note; a required field (vendor, invoice number, invoice date, total) missing or uncertain; a money read issue; arithmetic off by more than 0.02 (line, line sum, subtotal + tax - discount); ambiguous date; due date before invoice date; date more than 2 days in the future; older than 180 days; no PO number above 500.00 in the invoice's own currency; handwritten notes (clerk checkbox) or poor quality; a scan or photo with no text layer; required text not found in the text layer; a soft duplicate; the fallback form.
- **GREEN (SAFE_TO_APPROVE):** a clean digital invoice where every check passes. It must be reachable with no tax and no discount line.

Approve stays disabled until every flag is ticked or fixed. Each issue names its field.

## Data, sessions and audit

- Tables: `invoices` (the column `model_used` stores the engine id) and `extraction_cache`.
- Three synthetic "already paid" rows are seeded on every boot with session id `SEED`, including Apex Roadworks Ltd, INV-8841, with a tax id.
- Each visitor gets a signed-cookie session id. Duplicate checks cover SEED plus that visitor's rows. "Reset my demo session" deletes only the visitor's rows. This is a demo device. Production needs one shared ledger.
- On approve the record keeps the untouched extractor output, final values, the edit diff, the validation snapshot, engine id, reviewer name and time. An edit can only change a pending invoice.
- Sample buttons "Clean invoice", "Duplicate (re-typed)", "Math error (EU format)" and "Messy phone photo" replay extraction recorded from a real local run, labelled "Recorded extraction (rules evaluated live)". The rules run live, so a second click is caught as a duplicate.

## Tests and verification

- pytest over parsers, duplicates, rules, layout, the local parser, OCR, the document service, the extractor and the Flask app through the test client with real SQLite.
- 11 generated test invoices in `test_invoices/` with `*.expected.json`, built by `tools/generate_test_invoices.py`: 01 clean (GREEN), 02a re-typed duplicate of INV-8841 (RED), 02b same file as 01 (RED), 03 look-alike `INV-884I` (RED), 04 consecutive INV-8842 (GREEN), 05 EU number format with lines that do not add up (AMBER), 06 tilted and blurred photo placeholder (AMBER), 07 handwritten-style note with no PO (AMBER), 08a supplier statement (RED), 08b ambiguous date (AMBER), 09 competing totals (AMBER).
- `eval.py` runs the real pipeline 3 times per invoice and reports field accuracy, verdict match and run-to-run consistency. `docs/VERIFICATION_LOG.md` is built from its real output.

## Hosting

Render free tier from `render.yaml`: Python 3.12.1, build `pip install -r requirements.txt && pip install --no-deps -r requirements-ocr.txt`, start `gunicorn --workers 1 --threads 4 --timeout 120 app:app`, health check `/healthz`. One worker so only one copy of the OCR models is in memory. Storage is ephemeral, so the DB is seeded on every boot. The app runs with an empty or missing `.env`.

## README structure

```
# The Invoice That Almost Got Paid: Adepu Vishal
## The problem, in my words
## Questions I asked (and the answers), and questions I'd still ask
## Assumptions I made
## What I built and how to run it
## How I checked it works
## How I used AI tools
## What I'd do next with more time
## Demo: <link to a 3–5 minute video>
```

## Other documents

- `docs/QUESTIONS_AND_ASSUMPTIONS.md`: questions for the council, each with the assumption the tool makes.
- `docs/DECISIONS.md`: changes from the first plan and bugs found, with evidence.
- `docs/VERIFICATION_LOG.md`: the test invoices, what the tool got wrong and how it was checked.
- `docs/DEMO_SCRIPT.md`: how to record the demo.
- `docs/SUBMISSION_ANSWERS.md`: draft answers for the submission form.
