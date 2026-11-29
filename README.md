# The Invoice That Almost Got Paid: Adepu Vishal

## The problem, in my words

A city council's accounts team gets hundreds of supplier invoices a week as PDFs and scans. Staff retype them into the payment system by hand, and mistakes get through. Last month one invoice was paid twice.

So the tool has to do more than read fields. For each invoice it has to show the clerk what is safe to approve and what needs a human look. The real risks are a duplicate getting paid and a wrong amount getting paid. A false "safe" costs money. A false "check this" costs the clerk a minute. Because of that, my tool leans towards "check this", and GREEN is rare on purpose.

The tool never pays anything. It only helps the clerk decide.

## Questions I asked (and the answers), and questions I'd still ask

I had no contact with the council, so none of these were answered. For each one I wrote down the assumption the tool makes instead. The full table is in [docs/QUESTIONS_AND_ASSUMPTIONS.md](docs/QUESTIONS_AND_ASSUMPTIONS.md).

1. **Which country, currency and tax rules do the invoices follow?** I assumed nothing. The currency is read from the invoice. Tax is only checked with arithmetic. A date like `03/04/2026` is treated as ambiguous and goes to AMBER.
2. **Which payment system gets the data, and in what import format?** No integration. An approved invoice can be exported as JSON.
3. **What counts as a duplicate?** (re-issued invoices, recurring bills, credit notes) RED for the same file, or the same vendor with the same invoice number. AMBER for a similar vendor name with the same number, or the same vendor and amount within 14 days. Credit notes are AMBER. Rejected invoices do not block.
4. **Is there a PO threshold or an approved supplier list?** A PO number is required above 500.00 in the invoice's own currency. There is no supplier list check.
5. **Who approves what, and what must the audit trail keep?** A clerk approves after ticking every flag. RED needs a supervisor note, which is simulated. Each approval keeps the original extraction, the final values, the edit diff, the rule results, the engine id, the reviewer name and the time.
6. **May invoices leave the council's systems, and how long can they be kept?** I assumed no. Everything runs on the server, and no invoice data goes to any third-party AI service. I only used synthetic invoices.
7. **What are the volumes, page counts and file formats?** One invoice per file, up to 5 pages and 10 MB, as PDF, PNG or JPG.
8. **Which is worse: a false "safe" or a false "check this"?** I assumed a false "safe" is worse, because that is how a duplicate gets paid.

Answers received: none, there was no contact with the council. <!-- USER: add any answers received -->

## Assumptions I made

- Duplicate window for the same vendor and same amount: 14 days.
- An invoice older than 180 days is stale. A date more than 2 days in the future is flagged.
- Arithmetic tolerance is 0.02, rounded half up.
- A PO number is needed when the total is above 500.00, in the invoice's own currency.
- One invoice per file, up to 5 pages, up to 10 MB, PDF, PNG or JPG only. Only the first 3 pages of a scan are read by OCR, and pages not read are flagged.
- Only synthetic test data is used. No real council invoices.
- Each visitor gets their own ledger plus three seeded "already paid" invoices. This is only for the demo. In real use there must be one shared ledger for all clerks, because a duplicate entered by another clerk is exactly how the original double payment happened.
- `PO_THRESHOLD` and `STALE_DAYS` can be changed in `.env`. The other numbers are in the code.

## What I built and how to run it

### What it does

SmartInvoice is a small Flask web app. A clerk uploads an invoice, sees the page next to the extracted fields, and gets a verdict with the reasons.

The pipeline:

1. **File gate.** Checks the real file type from its first bytes (PDF, PNG, JPEG), the 10 MB limit and the 5 page limit. HEIC photos get a clear message. A corrupt or password-protected PDF opens an empty form the clerk can fill in, instead of crashing.
2. **Prepare.** SHA-256 hash of the file, PNG previews of the pages, and the PDF text layer.
3. **Local extraction.** For a digital PDF the parser reads the text layer with word positions. For a scan or photo, RapidOCR reads the page. A rule-based parser then fills the fields: vendor, tax id, invoice number, PO, dates, currency, line items, subtotal, tax, discount and total. If a label is not found the field stays empty. It does not guess.
4. **Text-layer check.** For digital PDFs, the printed vendor, invoice number, date and total must be found in the PDF text layer. Scans and photos are shown as "Not text-verifiable (scan/photo)".
5. **Rules engine.** Plain Python decides the verdict.
6. **Clerk review.** The page is on the left. On the right are the verdict, the flags with tick boxes, and the editable fields. Every edit runs all the rules again, including the duplicate check. Approve and Reject save an audit record, and an approved invoice can be exported as JSON.

| Verdict | Meaning | Causes |
|---|---|---|
| RED | Do not pay | A confirmed duplicate, or the document is not an invoice (for example a supplier statement). Approve needs a supervisor note. |
| AMBER | Needs a human look | Missing or unclear required field, numbers that do not add up, ambiguous or odd date, no PO above the threshold, scan or photo, credit note, possible duplicate, handwritten notes ticked by the clerk, or the extraction failed. Each flag names its field. |
| GREEN | Safe to approve | A clean digital invoice where every check passes. |

Approve stays disabled until the clerk ticks "I have checked this" for every flag, or fixes the field.

How duplicates work:

- **RED** if it is the same file (same hash), or the same vendor and the same invoice number after cleaning the number. Cleaning maps look-alike letters to digits (`INV-884I` is the same as `INV-8841`) and drops leading zeros (`INV-0042` is the same as `INV-42`).
- **AMBER** if the number matches but the vendor name is only similar ("Apex Roadwork Ltd" against "Apex Roadworks Ltd"), or the same vendor has the same amount within 14 days under a different number.
- Consecutive numbers such as INV-8841 and INV-8842 are never flagged. Rejected invoices are ignored.

### Design choices

- **The rules decide, not the reader.** The extractor only fills fields. The verdict comes from pure Python functions that have their own tests. This way I can test every rule without any OCR.
- **Decimal for money.** All money is `decimal.Decimal`, never float.
- **Printed vs normalized cross-check.** Each amount is stored as printed (`1.140,00`) and as a normalized number (`1140.00`). The printed text is parsed again on its own, and if the two do not agree the field is flagged. Ambiguous separators like `1.140` are flagged, not guessed.
- **No LLM.** The product does not use any LLM. So no API key is needed, there is no per-call cost, and no invoice data leaves the server. The only AI part is RapidOCR, a neural OCR model, used for scans and photos. Digital PDFs are read with deterministic parsing.
- **RapidOCR, not Tesseract.** Tesseract needs an OS binary that the free host does not have. RapidOCR installs with pip and runs on ONNX Runtime.
- **OCR at 1200 px.** RapidOCR's default 2000 px peaked at about 509 MB on a dense page, which is too close to Render's 512 MB. At 1200 px I measured about 267 MB.
- **One gunicorn worker with 4 threads.** One worker means only one copy of the OCR models in memory. OCR runs under a lock.
- **SQLite, seeded on every boot.** The free host has no lasting disk, so the three "already paid" invoices (one is Apex Roadworks Ltd, INV-8841) are written again at every start.
- **Recorded samples.** The four sample buttons replay extraction recorded from a real run of the local pipeline. The rules still run live, so clicking "Clean invoice" twice gives a real duplicate catch.

Changes from my first plan, with the reasons, are in [docs/DECISIONS.md](docs/DECISIONS.md).

### Run locally

You need Python 3.12. `rapidocr-onnxruntime` 1.4.4 does not install on 3.13. In PowerShell, from the project folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install --no-deps -r requirements-ocr.txt
.venv\Scripts\python.exe app.py
```

Then open http://127.0.0.1:5000.

The second install uses `--no-deps` on purpose. `rapidocr-onnxruntime` asks for the full `opencv-python`, but `requirements.txt` already pins `opencv-python-headless`, which gives the same `cv2` module without the GUI parts. Because of this, `pip check` will say `opencv-python` is missing. That is expected.

No `.env` file is needed. If you want to change a setting, copy `.env.example` to `.env`. On Linux or macOS use `.venv/bin/python` instead.

Tests, the evaluation and the test invoices:

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe eval.py --runs 3 --no-cache
.venv\Scripts\python.exe tools\generate_test_invoices.py --today 2026-11-28 --out test_invoices
```

The last command rebuilds the 11 test invoices. They are already in the repo, so you only need it if you change the generator.

### Deploy on Render (free tier)

1. Push the repo to GitHub.
2. In Render, choose New, then Blueprint, and pick the repo.
3. `render.yaml` sets everything: Python 3.12.1, build `pip install -r requirements.txt && pip install --no-deps -r requirements-ocr.txt`, start `gunicorn --workers 1 --threads 4 --timeout 120 app:app`, health check `/healthz`, `TRUST_PROXY=1`, and a generated `SECRET_KEY`.

I have not run the Render build from my machine. A clean install of the same pinned packages on Windows passed the full test suite.

### Known limits

- The supervisor override is simulated. Anyone can type the note. There are no logins or roles.
- Scans and photos can never be GREEN. They are capped at AMBER because OCR text cannot be checked against a text layer.
- For digital PDFs the text-layer check is not independent. It looks in the same text the parser read, so it only catches parser bugs.
- The parser is rule-based. It can miss fields on invoice layouts it has not seen.
- OCR confidence is only a weak sign of whether a value is right.
- Handwriting is not detected. The clerk has to tick "Clerk: mark handwritten notes present", which forces AMBER.
- Text printed on an invoice on purpose (for example a fake "Amount due" line) can still change the extracted values. The cross-checks and the original page shown beside the data help, but they do not make it safe.
- Render's free tier sleeps after about 15 idle minutes and takes about a minute to wake. Its disk is wiped on restart, so the SQLite data and uploads are lost. The seed rows are written again on boot.
- All test data is synthetic. Test files 06 and 07 are generated placeholders, not real phone photos.
- The per-session ledger is for the demo only. Production needs one shared ledger.
- HEIC photos are not supported.
- Not verified: the Render build, OCR speed on Render's 0.1 CPU, and the browser behaviour of `review.js` and `app.js` (I only syntax-checked them).

## How I checked it works

**pytest.** 200 tests pass (`.venv\Scripts\python.exe -m pytest -q`). They cover money and date parsing, the duplicate rules, every verdict rule, line grouping, the local parser, OCR on the image test files, the file gate, the extractor, and the Flask app through the test client with a real SQLite file (upload, sample replay, edit, approve, reject, export, reset, session isolation, rate limit).

**Test invoices and eval.py.** `tools/generate_test_invoices.py` makes 11 invoices in `test_invoices/`, each with an `.expected.json`. Several are messy on purpose: 05 uses the EU number format and its lines do not add up, 06 is a tilted and blurred photo, 07 has a handwritten-style note and no PO, 08b has an ambiguous date, and 09 has two competing totals. `eval.py` ran the real pipeline 3 times on each with no cache.

| id | file | expected | got | fields ok |
|---|---|---|---|---|
| 01 | 01_clean_digital.pdf | GREEN | GREEN | 11/11 |
| 02a | 02a_duplicate_retyped.pdf | RED | RED | 11/11 |
| 02b | 02b_same_file.pdf | RED | RED | 11/11 |
| 03 | 03_lookalike.pdf | RED | RED | 11/11 |
| 04 | 04_consecutive.pdf | GREEN | GREEN | 11/11 |
| 05 | 05_eu_format.pdf | AMBER | AMBER | 11/11 |
| 06 | 06_phone_photo.jpg | AMBER | AMBER | 10/11 |
| 07 | 07_handwritten.png | AMBER | AMBER | 11/11 |
| 08a | 08a_statement.pdf | RED | RED | 11/11 |
| 08b | 08b_ambiguous_date.pdf | AMBER | AMBER | 11/11 |
| 09 | 09_competing_totals.pdf | AMBER | AMBER | 10/11 |

All 11 verdicts matched, and all 3 runs gave the same output. Full output: [docs/eval_output.md](docs/eval_output.md).

**What the tool got wrong.**

- 09: the total was read as 3,414.00 (the "Amount due" including the balance brought forward) instead of 1,104.00. I left this on purpose. The tool flags it AMBER with "Two or more different totals were found" and a total mismatch, so a clerk has to pick.
- 06: the blurred VAT amount was not read. The total check caught it ("Subtotal + tax - discount = 240.00, but the total says 288.00"), so it went to AMBER.
- 06 and 07: OCR glued words together in line descriptions (`Emergencycallout`). Quantities and amounts were right, and no verdict changed.

**What I changed because of the checks.**

Found by measuring on my machine:

- RapidOCR at its default 2000 px used about 509 MB, so I set the OCR size to 1200 px (about 267 MB).
- OCR drops spaces (`InvoiceDate:14/03/2026`), so the label patterns allow zero spaces.

Found by tests, each reproduced by a failing test before the fix:

- `PO Number: PO-4471` matched the PO label twice and made 01 AMBER. Labels inside an already read value are now skipped.
- `normalize_money("9"*30)` crashed with `decimal.InvalidOperation`. It now returns "not a number".
- A 50-inch PDF page crashed the preview render with a `TypeError`. It is now rendered with a capped size.
- OCR-glued text like `PONumber:PO-9` and `TotalDueGBP  288.00` was not matched. The patterns now accept it.
- A quantity of `1.250` was read as a decimal. It is now treated as ambiguous (`0.125` stays a fraction).

Found in design review, then fixed with a test:

- The vendor tax id on 01 could be taken from the customer block (`Customer VAT No`). Customer-labelled ids are now dropped.
- The "competing totals" flag did not clear after the clerk fixed the total. It does now.
- Reading the code, I found that an edit sent at the same moment as Approve could overwrite the approved record. Now an edit can only change a pending invoice. Two tests cover it, and both fail if the fix is removed.

**Running the app.** I drove the app through the Flask test client: the home page, uploading `01_clean_digital.pdf` (GREEN), an edit, approve, export, and the "Clean invoice" sample twice (the second one RED as a duplicate). I also started `python app.py` with no `.env` file and checked `/healthz`.

Limits of these checks: the expected values come from the same generator that made the invoices, the digital PDFs are easy for a rule-based parser, and 06 and 07 are not real photos. Details are in [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md).

## How I used AI tools

I planned the design and the rules myself, with help from a chat assistant to brainstorm and stress-test the plan. <!-- USER: confirm which chat assistant --> I used the Kiro coding agent to write the code, the tests and first drafts of the docs from my brief. I reviewed the output, ran the tests and the app myself, and checked the verdict on every test invoice against what I expected.

What I changed by hand: <!-- USER: confirm -->

The bugs listed above under "What I changed because of the checks" are the ones I can show with a test or a measurement. I did not list anything that I cannot reproduce.

Inside the product, the only AI is RapidOCR, a neural OCR model for scans and photos. No LLM is used.

## What I'd do next with more time

- Test with real phone photos and real (redacted) council invoices.
- One shared ledger with logins and real supervisor roles.
- A second reader for scans, for example two OCR passes with different settings, or an optional on-premises model, so clean scans could reach GREEN when both agree.
- CSV or ERP export next to the JSON export.
- A check against the council's supplier master list.
- Better table parsing for line items on unusual layouts.
- A keep-alive ping, or a paid host with a lasting database.
- Browser tests for the review page.

## Demo: https://drive.google.com/file/d/136MfcCVvSpYb37zJBtbFrB2siE9DDYYk/view?usp=sharing

<!-- USER: add link -->

Live app: 
