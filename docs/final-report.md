# Final report

## What was built

SmartInvoice, a Flask tool for the council scenario in the challenge. A clerk uploads a PDF, PNG or JPG invoice (up to 5 pages, 10 MB) and sees the extracted vendor, invoice number, dates, line items and totals beside the original pages. Python rules, not the extractor, decide the verdict: RED (confirmed duplicate or not an invoice), AMBER (needs a human look, with the exact field named) or GREEN (safe to approve).

- Default engine is local and needs no API key: PyMuPDF text layer plus a deterministic label-driven parser for digital PDFs, and RapidOCR (ONNX neural OCR) for scans and photos. No LLM is required.
- An optional Gemini engine sits behind the same `Extractor` interface and is used only if `EXTRACTION_ENGINE=gemini` (or `auto` with a key). It is tested with a mocked client only.
- Duplicate engine, per-session ledgers plus 3 seeded "already paid" invoices, inline edit with re-validation, acknowledgement boxes, approve/reject with a full audit snapshot, JSON export, recorded sample buttons, extraction cache.
- 11 generated test invoices with `expected.json`, `eval.py`, and docs (README, QUESTIONS_AND_ASSUMPTIONS, DECISIONS, VERIFICATION_LOG, DEMO_SCRIPT, DESIGN).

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

## Deploy (Render free tier)

Push the repo to GitHub, then in Render choose New, Blueprint, and select the repo. `render.yaml` sets:

- build: `pip install -r requirements.txt && pip install --no-deps -r requirements-ocr.txt`
- start: `gunicorn --workers 1 --threads 4 --timeout 120 app:app`
- health check `/healthz`, `EXTRACTION_ENGINE=local`, generated `SECRET_KEY`

## Verified in this run

- `pytest -q`: 204 passed (about 18 s).
- App exercised through the Flask test client with real SQLite and real RapidOCR: `GET /` 200; `POST /api/upload` with `01_clean_digital.pdf` returned 201 with approve allowed (GREEN path); `GET /review/<id>` 200; `GET /healthz` 200; upload of non-PDF bytes returned 415 `UNSUPPORTED_TYPE`; two clicks on the same recorded sample returned 201 then a confirmed duplicate (`DUPLICATE_CONFIRMED:invoice_number`) with Approve disabled.
- README headings match the exact headings in `docs/BRIEF.md` (checked by script, result True).
- Secret scan found no keys in tracked files. `.env` does not exist and is git-ignored.
- Timeline scan: no schedules or effort estimates. The remaining matches are facts about the host (Render sleeps after 15 minutes idle, about a minute to wake) and the requested length of the demo video.

## Could NOT be verified

- Live Gemini engine: no key exists, so it was tested only with a mocked client.
- Real phone photos: test invoices 06 and 07 are synthetic image-only placeholders.
- Render deploy: nothing was deployed, so `render.yaml`, the build on Render, memory use under 512 MB, and cold start are untested there.
- Eval results come from the synthetic test set only.

## USER items to fill in

- `README.md`: `<!-- USER: add any answers received -->`, `<!-- USER: add live URL -->`, `<!-- USER: confirm -->` and `<!-- USER: fill in -->` (AI tools section), `<!-- USER: add link -->` (demo video).
- `docs/QUESTIONS_AND_ASSUMPTIONS.md`: `<!-- USER: add any answers received -->`.
- `docs/DEMO_SCRIPT.md`: live URL, optional real phone photo, your own account of AI tool use.
- `docs/VERIFICATION_LOG.md`: replace test invoices 06 and 07 with real phone photos, re-run `eval.py`, update the log; add the Gemini comparison only if you obtain a key.
