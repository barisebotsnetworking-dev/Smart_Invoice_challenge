# Demo recording guide

Target length: 3 to 5 minutes, as the challenge asks. Every file name below is in `test_invoices/`, and every button and message is the text the app really shows.

## 1. Start the app

### From a fresh clone

You need Python 3.12. In PowerShell:

```powershell
git clone <!-- USER: add repo URL --> SmartDocs
Set-Location SmartDocs
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install --no-deps -r requirements-ocr.txt
.venv\Scripts\python.exe app.py
```

### From the existing .venv on this machine

```powershell
Set-Location "d:\Desktop\Computer Vision pro\SmartDocs"
& "d:\Desktop\Computer Vision pro\SmartDocs\.venv\Scripts\python.exe" app.py
```

No `.env` file is needed. Open http://127.0.0.1:5000 in the browser. Leave the terminal open. To stop the app, press Ctrl+C in that terminal.

## 2. Before you press record

1. Upload `06_phone_photo.jpg` once. The first scan loads the OCR model, which takes a few seconds. After that it is quicker.
2. Click "Reset my demo session" and confirm the browser message "Delete all invoices in your demo session? The seeded ledger stays." The "Your invoices" table is now empty, and "Already paid (demo seed)" still shows the three seeded invoices, including Apex Roadworks Ltd, INV-8841.
3. Wait a minute. Uploads and sample clicks are limited to 10 a minute per computer. If you see "Too many requests. Wait a moment and try again." during recording, wait a minute and try again.
4. Open a second terminal in the project folder for the test scene.

To go back to the home page from a review page, use the browser's back button or open http://127.0.0.1:5000 again.

## 3. Scenes

### Scene 1: the problem (talk only)

Say it in your own words: a council paid one invoice twice because staff retype invoices by hand. The tool reads the invoice, and plain Python rules decide what is safe to approve and what needs a human look. The reader never decides the verdict.

### Scene 2: clean invoice, GREEN

- On the home page, under "Upload an invoice", drag `01_clean_digital.pdf` onto the box that says "Drag a PDF, PNG or JPG here (up to 10 MB and 5 pages)", or pick it with the file button. "Reading invoice..." shows for a moment.
- The review page opens. Show the page under "Original" on the left.
- On the right the banner says "GREEN: Safe to approve". "Flagged issues" says "No issues found."
- Under "Extracted fields", the vendor, invoice number, date and total each have the badge "Verified in PDF text layer".
- Point out that "Approve" is enabled with no ticks. Say that GREEN is rare on purpose.

### Scene 3: re-typed duplicate, RED

- Go back to the home page and upload `02a_duplicate_retyped.pdf`. You can also click "Duplicate (re-typed)" under "Try a sample", which replays the same file.
- The banner says "RED: Do not pay: critical hold".
- The flag says "This invoice has already been entered: same vendor + canonical invoice number." Under it you see the seeded invoice it matched (Apex Roadworks Ltd, INV-8841).
- Say that the vendor is printed as "Apex Road Works Ltd" on this file and "Apex Roadworks Ltd" in the ledger, and the tool still matched them.
- Show that "Approve" is disabled, and that the "Supervisor override note (10 to 500 characters)" box is shown. Say that the override is simulated and has no login.

### Scene 4: same file again, RED

- Go back and upload `02b_same_file.pdf`. It is the same file as 01.
- The flag says "This invoice has already been entered: same file already uploaded."
- (Clicking "Clean invoice" now would give the same result, because you already uploaded 01.)

### Scene 5: consecutive number, GREEN

- Go back and upload `04_consecutive.pdf`. It is INV-8842 from the same vendor as the seeded INV-8841, with a different amount.
- The banner says "GREEN: Safe to approve". Say that a similar or next invoice number alone is never flagged.

### Scene 6: EU number format with a maths error, AMBER

- Go back and upload `05_eu_format.pdf`, or click "Math error (EU format)".
- The banner says "AMBER: Needs a human look".
- The flag says "The lines add up to 1040.00, but the subtotal says 1140.00." and the tick box text under it is "I have checked this (subtotal)".
- Point at the Subtotal field: it shows "Printed: 1.140,00" so the clerk can compare with the page.

### Scene 7: messy phone photo, AMBER, then edit and approve

- Go back and upload `06_phone_photo.jpg`, or click "Messy phone photo". Say that this file is a generated placeholder, not a real photo.
- The banner says "AMBER: Needs a human look". The badges say "Not text-verifiable (scan/photo)".
- Two flags:
  - "Subtotal + tax - discount = 240.00, but the total says 288.00." The blurred VAT figure was not read.
  - "Scan or photo: the values cannot be checked against a PDF text layer. A human must check them."
- Look at the photo on the left and type `48.00` in the "Tax" field. The rules run again, and the total flag goes away. The Tax field now says "Edited by the clerk."
- Tick the box next to the remaining flag ("I have checked this (document)").
- Type a name in "Your name (required to approve)" and click "Approve".
- The green box says "Approved by <name> at <time> with verdict AMBER. The audit record is saved." Click "Export JSON".
- In the JSON show `engine_id`, `edit_diff` (tax_amount before null, after 48.00), `validation_snapshot` (the flags at approval and which ones were acknowledged), and `notice`.

### Scene 8: tests and evaluation

In the second terminal:

```powershell
& "d:\Desktop\Computer Vision pro\SmartDocs\.venv\Scripts\python.exe" -m pytest -q
$env:PYTHONIOENCODING = "utf-8"
& "d:\Desktop\Computer Vision pro\SmartDocs\.venv\Scripts\python.exe" eval.py --runs 3 --no-cache
```

- pytest should end with `200 passed`.
- eval.py prints a table. Point at the "match" column (all yes), "identical across runs" (all yes), and the line "Verdicts matching: 11/11."
- The `PYTHONIOENCODING` line is needed on Windows, because the eval output contains a character the default console encoding cannot print.
- Open `docs/VERIFICATION_LOG.md` and show "What the tool got wrong": the 09 total, the 06 VAT figure, and the glued OCR words.

### Scene 9: known limits

Read a few lines from "Known limits" in `README.md`: the simulated supervisor override, scans capped at AMBER, the text-layer check not being independent for digital PDFs, synthetic test data only (06 and 07 are not real photos), the free host sleeping and losing its data, and the per-session ledger being demo-only. Say that there is no LLM in the product, and that the only AI is the RapidOCR model.

## 4. If time allows

- `07_handwritten.png`: AMBER with "No purchase order number, and the total is above 500.00 (invoice currency)." Then tick "Clerk: mark handwritten notes present" to show the handwriting flag.
- `08a_statement.pdf`: RED with "This is not an invoice (Statement of Account). Do not pay from it."
- `08b_ambiguous_date.pdf`: AMBER with "The date '12/11/2026' could be day/month or month/day. Check the original."
- `09_competing_totals.pdf`: AMBER with "Two or more different totals were found on the document. Check which one is the amount to pay."
- `03_lookalike.pdf`: RED. The number is printed `INV-884I` with a letter I and still matches INV-8841.

Remember the limit of 10 uploads a minute when you add these.
