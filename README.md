# The Invoice That Almost Got Paid: Adepu Vishal

## The problem, in my words

A city council accounts team receives hundreds of supplier invoices a week as PDFs and scans. Staff retype them into the payment system. Typing mistakes get through, and last month one invoice was paid twice. The team wants a small web tool that reads an invoice and gives the clerk structured data they can trust.

The hard part is not reading fields. It is telling the clerk, for each invoice, what is safe to approve and what needs a human look, and being wrong in the cautious direction. A false "safe" can pay a duplicate. A false "check this" only costs a minute. So the tool leans towards AMBER, and GREEN is rare by design.

SmartInvoice splits the work in two. An extractor only reads the document. Plain Python rules then decide the verdict:

- **RED, do not pay:** a confirmed duplicate, or a document that is not an invoice (for example a supplier statement).
- **AMBER, needs a human look:** each reason points at the exact field (missing or uncertain required field, arithmetic that does not balance, ambiguous date, no PO over the threshold, scan without a text layer, possible duplicate, and so on). The clerk must tick an acknowledgement for every flag before Approve unlocks.
- **GREEN, safe to approve:** a clean digital invoice with every check passing.

The tool never triggers payment.

## Questions I asked (and the answers), and questions I'd still ask

The full list, with the assumption I made for each, is in [docs/QUESTIONS_AND_ASSUMPTIONS.md](docs/QUESTIONS_AND_ASSUMPTIONS.md). In short, I would ask the council:

1. Which country, currency and tax regime do the invoices follow?
2. Which payment or ERP system receives the data, and in what import format?
3. What counts as a duplicate (re-issues, recurring bills, credit notes)?
4. Is there a PO threshold or an approved supplier list?
5. Who approves what, and what must the audit trail record?
6. May real invoices (bank details, sole traders' names) go to a cloud AI service, and with what retention?
7. What are the volumes, page counts and file formats?
8. Which costs more: a false "safe" or a false "check this"?

Answers received: none. <!-- USER: add any answers received -->

## Assumptions I made

- Currency is read from the document and never assumed. Tax is checked arithmetically only.
- Numeric dates such as `03/04/2026` are ambiguous and go to AMBER; the tool never guesses day versus month.
- RED means a confirmed duplicate: the same file, or the same vendor and the same canonical invoice number. A similar vendor name with the same number, or the same vendor and amount within 14 days, is AMBER. Rejected invoices never block.
- Credit notes are AMBER ("not for standard payment"). Statements, delivery notes, quotes and similar documents are RED.
- A PO number is required above 500.00 in the invoice's own currency. No supplier-list check.
- An invoice is stale after 180 days, and a date more than 2 days in the future is flagged. Arithmetic tolerance is 0.02.
- One invoice per file, up to 5 pages and 10 MB, as PDF, PNG or JPG.
- Only synthetic data is used. The supervisor override is simulated and unauthenticated.
- The per-visitor ledger is a demo device. Production needs one global ledger across all clerks.

## What I built and how to run it

### What it does

A clerk uploads a PDF, PNG or JPG. The extraction pipeline is local and needs no API key:

1. **File gate.** Magic-byte check (PDF, PNG, JPEG), 10 MB limit, HEIC rejected with a clear message, up to 5 pages, UUID file names, per-IP rate limit. Corrupt or encrypted PDFs open an empty editable AMBER form instead of crashing.
2. **Reading.** Digital PDFs: the PyMuPDF text layer with word positions. Images and scanned PDFs: RapidOCR (PP-OCRv4 detection and recognition models running in ONNX Runtime).
3. **Parsing.** A deterministic, label-driven parser fills the schema (vendor, tax ID, invoice number, PO, dates, currency, line items, subtotal, tax, discount, total). It never guesses: an absent label gives a missing field, and two competing totals are both kept as candidates and flagged.
4. **Grounding.** For digital PDFs the printed text of vendor, invoice number, date and total is looked up in the text layer. Scans and photos show "Not text-verifiable" and cannot be GREEN.
5. **Rules and duplicates.** Pure Python decides RED, AMBER or GREEN.
6. **Review.** Split screen: the page images on the left, verdict banner, issues with tick-boxes, editable fields and line items on the right. Edits re-run all rules, including duplicates. Approve and reject write an audit record. The approved record can be exported as JSON.

**The AI in the product** is the neural OCR (RapidOCR). Digital PDFs are read by deterministic parsing, which is not AI. No LLM and no API key are needed. An optional Gemini engine exists behind the same `Extractor` interface (`EXTRACTION_ENGINE=gemini`). It has only been tested with a mocked client and has never been run against the live API.

### Run locally

Python 3.12 is required (`rapidocr-onnxruntime` 1.4.4 does not support 3.13). From the project root in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install --no-deps -r requirements-ocr.txt
.venv\Scripts\python.exe app.py
```

On Linux or macOS use `.venv/bin/python`. The app starts with an empty or missing `.env`; copy `.env.example` to `.env` only to change settings. `rapidocr-onnxruntime` is installed with `--no-deps` so pip does not fetch the full `opencv-python`; `opencv-python-headless` (pinned in `requirements.txt`) provides `cv2`. `pip check` will report the missing `opencv-python`, which is expected.

Tests and evaluation:

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe eval.py --runs 3 --no-cache
.venv\Scripts\python.exe tools\generate_test_invoices.py --today 2026-11-28 --out test_invoices
```

### Design choices

- **Extractor reads, rules decide.** No extractor outputs a verdict. The rules are pure functions with their own tests.
- **Local first.** No key, no data leaving the server, same result every run (see the eval run below).
- **Money is `Decimal` only**, with a second independent read of the printed text. A mismatch between the two reads is flagged.
- **OCR at 1200 px.** RapidOCR's default of 2000 px peaked at about 509 MB on a dense page, too close to Render's 512 MB. At 1200 px the measured peak was about 267 MB (`docs/research.md`).
- **One gunicorn worker, four threads.** One worker keeps a single copy of the OCR models in memory. OCR itself runs under a lock.
- **SQLite, seeded on every boot.** Free hosting storage is ephemeral. Three seeded "already paid" invoices (including Apex Roadworks Ltd, INV-8841) are visible to everyone; each visitor's own rows are private.
- **Recorded samples.** The four sample buttons replay extraction recorded from a real run of the local pipeline, labelled "Recorded extraction (rules evaluated live)". The rules run live, so a second click on the clean sample is caught as a duplicate.

Every deviation from the original brief is in [docs/DECISIONS.md](docs/DECISIONS.md).

### Deploy (Render free tier)

1. Push the repo to GitHub.
2. In Render choose New, then Blueprint, and select the repo. `render.yaml` sets Python 3.12.1, the build and start commands, `/healthz` as the health check, `TRUST_PROXY=1`, `EXTRACTION_ENGINE=local` and a generated `SECRET_KEY`.
3. The build command is `pip install -r requirements.txt && pip install --no-deps -r requirements-ocr.txt`, so the full `opencv-python` is never installed.

The Render build has not been run from this machine. A clean-venv install of the same pins on Windows passed the full test suite (see below). Live URL: <!-- USER: add live URL -->

### Known limits

- **The supervisor override is simulated and unauthenticated.** Anyone can type a note. Production needs real sign-in and roles.
- **Scans and photos with no text layer are capped at AMBER.** OCR text cannot be checked independently.
- **Adversarial text is a residual risk.** Text planted on an invoice (for example a fake "Amount due" line) could distort extracted values. Mitigations are the printed-versus-normalized cross-check, the text-layer check, and showing the original beside the data. The tool is not immune to prompt-injection-style content and does not claim to be.
- **Free hosting sleeps and forgets.** Render's free service sleeps after about 15 minutes idle and takes about a minute to wake. Storage is ephemeral, so the database is reseeded on every boot and uploads disappear.
- **Synthetic data only.** No real council invoices were used. Test files 06 and 07 are synthetic placeholders, not real phone photos.
- **The per-session ledger is demo-only.** Duplicate checks cover the seed rows and the current visitor's rows. A real deployment needs one global ledger.
- **HEIC photos are not supported.** The tool asks the clerk to convert to JPG, PNG or PDF.
- **Readability is a weak signal.** The parser is rule-based and OCR confidence is only a rough guide to correctness. Handwriting is not detected automatically; the clerk ticks "mark handwritten notes present", which forces AMBER.
- **The local engine's grounding is not independent.** For digital PDFs the check looks in the same text layer the parser read, so it only catches parser bugs. Independence exists only for the optional Gemini engine, which is unverified.
- **Not verified:** the Render build and the live `--timeout`/proxy behaviour, OCR speed on Render's 0.1 CPU, the optional Gemini engine against the live API, and the browser behaviour of `review.js` and `app.js` (syntax-checked only, never opened in a browser).

## How I checked it works

- **pytest.** 204 tests passed in a clean virtual environment built from the pinned requirements files (parsers, duplicate engine, rules, local parser, layout, OCR, document service, extractors with a mocked Gemini client, and the Flask app through the test client with real SQLite).
- **Test invoices and `eval.py`.** `tools/generate_test_invoices.py` builds 11 invoices in `test_invoices/` with an `expected.json` each. `eval.py` ran the real pipeline three times per invoice with no cache. All 11 verdicts matched, and the output was identical across the three runs. The output is in [docs/eval_output.md](docs/eval_output.md).
- **What the tool got wrong** is written up in [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md): the blurred VAT figure on 06, OCR gluing words together on 06 and 07, and the competing totals on 09.
- **A running app.** `python app.py` was started and driven over HTTP (sample replay, duplicate catch on the second click, validate, approve, export, reset). Results are in the build evidence.

Limits of this check: the expected values come from the generator's own source data, the digital-PDF cases are easy for a rule-based parser, and 06 and 07 are not real photos.

## How I used AI tools

The Kiro agent implemented the code from my brief; I planned the work and reviewed it. <!-- USER: confirm --> The neural OCR (RapidOCR) is the AI inside the product, and no LLM API is needed to run it. The optional Gemini engine is mock-tested only because I have no API key. Bugs the agent found were each reproduced by a failing test first; they are listed in [docs/DECISIONS.md](docs/DECISIONS.md) (D4). Other AI tools used, and how much of the code I read line by line: <!-- USER: fill in -->

## What I'd do next with more time

- Validate the optional LLM engine live (needs a key and terms that rule out training on the data).
- Second-read agreement for scans: read twice with different settings and allow GREEN only if both agree.
- A supervisor approval modal with real authentication instead of the typed override note.
- CSV export alongside JSON.
- A keep-alive pinger for the free host.
- A global duplicate ledger across all clerks, with real accounts.
- Handwriting detection, and tests on real phone photos and real scans (06 and 07 are placeholders).
- Browser-level tests of the review page (drag and drop, inline edit, tick-boxes).
- Run the Render build and measure OCR speed on the free tier.
- A supplier list check and per-department PO rules, once the council answers the questions above.

## Demo: <link to a 3–5 minute video>

<!-- USER: add link -->
