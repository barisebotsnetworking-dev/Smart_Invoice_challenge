# Final report

## What was built

SmartInvoice, a Flask tool for the council scenario in the challenge. A clerk uploads a PDF, PNG or JPG invoice (up to 5 pages, 10 MB) and sees the extracted vendor, invoice number, dates, line items and totals beside the original pages. Python rules, not the extractor, decide the verdict: RED (confirmed duplicate or not an invoice), AMBER (needs a human look, with the exact field named) or GREEN (safe to approve).

- The only extractor is local and needs no API key: PyMuPDF text layer plus a deterministic label-driven parser for digital PDFs, and RapidOCR (ONNX neural OCR) for scans and photos. No LLM is used and no invoice data leaves the server.
- Duplicate engine, per-session ledgers plus 3 seeded "already paid" invoices, inline edit with re-validation, acknowledgement boxes, approve/reject with a full audit snapshot, JSON export, recorded sample buttons, extraction cache.
- 11 generated test invoices with `expected.json`, `eval.py`, and docs (README, BRIEF, DESIGN, DECISIONS, QUESTIONS_AND_ASSUMPTIONS, VERIFICATION_LOG, DEMO_SCRIPT, SUBMISSION_ANSWERS).

## Changes in this round

- Removed the unused optional cloud reader: its extractor module, its requirements file, its config settings and engine choice, its tests, and the two usage caps that only applied to it. `.env.example` now holds only `SECRET_KEY`, `PO_THRESHOLD` and `STALE_DAYS`. `render.yaml` no longer sets an engine. Details in `docs/DECISIONS.md` D8.
- Fixed the edit/approve race: `db.update_working` now changes only a `pending` row, and `/api/validate` answers `409 NOT_PENDING` if an approve or reject landed first. Two new tests.
- Deleted the `.agents/` workflow folder from the repo and added `.agents/` and `.wf_scratch/` to `.gitignore`.
- Rewrote `README.md` to the challenge template, rewrote `docs/BRIEF.md` as a spec of what was built, rewrote `docs/DEMO_SCRIPT.md` as a recording guide, added `docs/SUBMISSION_ANSWERS.md`, and cleaned the other docs.

## Run locally (empty .env works)

Python 3.12 is required.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install --no-deps -r requirements-ocr.txt
.venv\Scripts\python.exe app.py
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe eval.py --runs 3 --no-cache
.venv\Scripts\python.exe tools\generate_test_invoices.py --today 2026-11-28 --out test_invoices
```

On Windows set `$env:PYTHONIOENCODING = "utf-8"` before `eval.py`. Without it, `eval.py` stops with `UnicodeEncodeError` when it prints its table, because one OCR character from 06 (a full-width comma) cannot be printed in the cp1252 console encoding. This happened in this round, also with `--out`.

## Deploy (Render free tier)

Push the repo to GitHub, then in Render choose New, Blueprint, and select the repo. `render.yaml` sets:

- build: `pip install -r requirements.txt && pip install --no-deps -r requirements-ocr.txt`
- start: `gunicorn --workers 1 --threads 4 --timeout 120 app:app`
- health check `/healthz`, Python 3.12.1, `TRUST_PROXY=1`, generated `SECRET_KEY`

## Verified in this run

- **pytest:** before the change 204 passed. After the change `.venv\Scripts\python.exe -m pytest -q` gave 200 passed (5 mocked-client tests and 2 cap tests removed, 1 cache test and 2 race tests added).
- **Race fix:** with the `AND status = 'pending'` guard removed, `test_update_working_refuses_a_non_pending_row` and `test_edit_that_races_with_approve_cannot_overwrite_the_approved_record` both failed (2 failed). With the guard back, both pass.
- **eval.py:** `eval.py --runs 3 --no-cache --out docs/eval_output.md` wrote a file byte-identical to the committed one (`git diff` empty): 11 of 11 verdicts matched, identical across runs, same field counts and timings (0.0 s digital, 2.4 s for 06, 1.8 s for 07).
- **Flask test client** (temp DB and upload dir): visitor A: `GET /` 200; upload `01_clean_digital.pdf` 201 GREEN with approve allowed; `/api/validate` with a PO edit 200 GREEN, `edited: ['po_number']`; approve 200 `approved`; export 200 with `engine_id` `local-rules-v1+rapidocr-1.4.4+s1200-t0.8-p3` and `edit_diff` holding `po_number`. Visitor B: `POST /api/samples/clean` twice gave 201 GREEN with no issues, then 201 RED with `DUPLICATE_CONFIRMED:invoice_number`; reset 200 `{'deleted': 2}`.
- **Demo flow** (test client): 01 GREEN, 02a RED, 02b RED, 04 GREEN, 05 AMBER (`LINE_SUM_VS_SUBTOTAL`), 06 AMBER (`TOTAL_MISMATCH`, `NOT_TEXT_VERIFIABLE`); typing tax 48.00 on 06 cleared `TOTAL_MISMATCH`, approve 200, export showed `edit_diff` `tax_amount` before null, after 48.00.
- **`python app.py` with no `.env`:** `Test-Path .env` was False. Started `.venv\Scripts\python.exe app.py`; `GET /healthz` returned 200 `{"ok":true}` and `GET /` returned 200 with "Upload an invoice" in the page. Stopped the process afterwards.
- **Removed-engine grep:** a case-insensitive search of every file in the repo (excluding `.venv`, `.git` and `.wf_scratch`) for the removed vendor name, its SDK package names, its key and model setting names, a model option name and the vendor's studio product name returned no hits. The search pattern is kept in the workflow evidence, not here, so this report does not match itself.
- **LLM / "api key" grep:** the remaining hits are statements that no LLM or API key is used (README, BRIEF, DECISIONS D1, research section 3, DESIGN stack line, DEMO_SCRIPT scene 9, this report), the package name `pymupdf4llm` (DECISIONS D2.6, DESIGN, research), and the Python function `re.fullmatch` in the parsers, which contains the letters "llm".
- **README headings:** a script compared the `#` and `##` lines of `README.md` (outside code blocks) with the 9-line template. Result: equal. The demo heading uses a real U+2013 en dash.
- **DEMO_SCRIPT:** a script checked that all 11 file names exist in `test_invoices/`, that 32 button and label strings exist in `templates/`, `static/` or `services/sample_service.py`, and that 9 quoted server messages exist in `services/` or `app.py`. None missing.
- **SUBMISSION_ANSWERS summary:** 237 words.

## Could NOT be verified

- Real phone photos: test invoices 06 and 07 are synthetic image-only placeholders.
- Render deploy: nothing was deployed, so `render.yaml`, the build on Render, memory use under 512 MB, and cold start are untested there.
- The browser behaviour of `review.js` and `app.js`. They were not opened in a browser in this round.
- Eval results come from the synthetic test set only.

## USER items to fill in

- `README.md`: `<!-- USER: add any answers received -->`, `<!-- USER: confirm which chat assistant -->`, `<!-- USER: confirm -->` (what was changed by hand), `<!-- USER: add link -->` (demo video), `<!-- USER: add live URL -->`.
- `docs/SUBMISSION_ANSWERS.md`: `<!-- USER: confirm which chat assistant -->`, `<!-- USER: confirm -->`, `<!-- USER: fill in -->` (time spent), `<!-- USER: add live URL -->`, `<!-- USER: add link -->`.
- `docs/DEMO_SCRIPT.md`: `<!-- USER: add repo URL -->`.
- `docs/QUESTIONS_AND_ASSUMPTIONS.md`: `<!-- USER: add any answers received -->`.
- `docs/VERIFICATION_LOG.md`: replace test invoices 06 and 07 with real phone photos, re-run `eval.py`, update the log (two markers).
