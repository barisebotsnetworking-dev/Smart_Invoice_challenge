# Phase A evidence (engine)

Fresh implementation (no `review-a.json` existed). All commands run from the project root with the project venv
(`.venv`, Python 3.12.1). Results below were produced by these runs, not written by hand.

## Commands

```
.venv\Scripts\python.exe tools\generate_test_invoices.py --today 2026-11-28 --out test_invoices
.venv\Scripts\python.exe tools\run_pipeline.py
.venv\Scripts\python.exe -m pytest -q --no-header -p no:cacheprovider
.venv\Scripts\python.exe -m pytest -q --no-header -p no:cacheprovider -m ocr
.venv\Scripts\python.exe -m pytest -q --no-header -p no:cacheprovider -m "not ocr"
```

## pytest

| Run | Result |
|---|---|
| full suite | **154 passed** in 12.04 s |
| `-m ocr` (real RapidOCR) | 4 passed |
| `-m "not ocr"` | 150 passed, 4 deselected |

Tests per file: test_parsers 19, test_duplicates 12, test_validation 27, test_local_parser 49, test_layout 4,
test_document_service 16, test_extractors 23, test_ocr 4 (counts include parametrised cases).
Extractor tests include the Gemini extractor with a mocked client only (retry 1 s / 2 s / 4 s, no retry on 400,
schema failure, page meta). The Gemini engine is UNVERIFIED against the live API (no key).

## Real pipeline on the generated invoices (`tools/run_pipeline.py`, gate -> prepare -> extract -> grounding -> rules)

Engine id: `local-rules-v1+rapidocr-1.4.4+s1200-t0.8-p3`. "today" = 2026-11-28 (manifest `generated_on`).
Ledger = the three seeded rows (Apex Roadworks Ltd INV-8841 among them) plus the prior invoice listed in the manifest.

| id | source | expected | actual | issues raised |
|---|---|---|---|---|
| 01 | digital | GREEN | **GREEN** | none |
| 02a | digital | RED | **RED** | DUPLICATE_CONFIRMED (vs seeded INV-8841) |
| 02b | digital (bytes of 01) | RED | **RED** | DUPLICATE_CONFIRMED (same file hash) |
| 03 | digital | RED | **RED** | DUPLICATE_CONFIRMED (INV-884I) |
| 04 | digital | GREEN | **GREEN** | none |
| 05 | digital | AMBER | AMBER | LINE_SUM_VS_SUBTOTAL |
| 06 | synthetic photo (OCR) | AMBER | AMBER | TOTAL_MISMATCH, NOT_TEXT_VERIFIABLE |
| 07 | synthetic scan (OCR) | AMBER | AMBER | PO_MISSING, NOT_TEXT_VERIFIABLE |
| 08a | digital | RED | **RED** | NOT_AN_INVOICE, PO_MISSING |
| 08b | digital | AMBER | AMBER | DATE_AMBIGUOUS |
| 09 | digital, known hard | AMBER | AMBER | TOTAL_COMPETING, TOTAL_MISMATCH |

11 of 11 verdicts match. Extraction determinism: `test_extraction_is_deterministic` runs 05 twice and compares the
schema and candidates (equal).

## Field-level check against `*.expected.json` (whitespace/case-insensitive compare, ad hoc run of the same pipeline)

117 of 121 scalar fields match. The 4 mismatches, all real:

- 06 `tax_amount`: expected 48.00, got missing. The VAT figure is deliberately blurred and OCR returned only the label `VAT20%`. The rules then flag TOTAL_MISMATCH. (Error found by the system, correctly sent to a human.)
- 06 line-item descriptions: OCR dropped spaces and garbled a comma (`Copperpipe15mm...3mlength`). Quantities, unit prices and totals are right.
- 09 `total_amount`: expected 1104.00, got 3414.00. Documented known-hard case; the parser keeps "Amount due", marks it uncertain and keeps all three candidates, so the rules force AMBER.
- Earlier runs also showed currency missing on 06/07 (OCR glued `TotalDueGBP`); fixed (D4 in DECISIONS.md).

06 and 07 are synthetic placeholders (a PDF page rasterised and degraded with Pillow), not real phone photos.
Handwriting is never detected automatically (`has_handwritten_notes` is always false from the local engine).

## Reviewer findings applied

See DECISIONS.md D3 (items 1 to 8). Item 5 (`|tojson`) is carried to the app phase because Phase A has no
templates. Item 6 is applied in `requirements.txt`, `requirements-cv.txt`, `render.yaml`; the Render build itself is not verified here.

## Not verified

- Live Gemini engine, daily/session caps (DB-bound, app phase).
- Render build, gunicorn flags, OCR speed and memory on Render (0.1 CPU / 512 MB).
- Real phone photos.
