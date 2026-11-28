# Phase B evidence (app)

No `review-b.json` existed, so this is a fresh implementation. Project venv `.venv` (Python 3.12.1), project root as cwd.
Results below come from the runs listed here.

## Built

`database/db.py` (schema, seed on every boot, `tx()`, cache, usage caps), `app.py` (routes, file gate, rate limit,
`/api/validate`, approve/reject, override note, JSON export, sample replay, reset), `services/sample_service.py`,
`tools/record_samples.py`, `templates/{base,index,review}.html`, `static/{app.js,review.js,style.css}`,
`tests/test_app.py`, config keys (`UPLOAD_RATE_PER_MIN`, `WRITE_RATE_PER_MIN`, `TRUST_PROXY`, `MAX_CONTENT_LENGTH`).
`services/edits.py` got one addition: a total can be confirmed as read (`{"normalized": <same>, "confirmed": true}`).

## Commands and results

```
.venv\Scripts\python.exe tools\record_samples.py
.venv\Scripts\python.exe -m pytest -q --no-header -p no:cacheprovider
```

- `record_samples.py`: wrote `test_invoices/recordings/{01,02a,05,06}.json` from a real run of the local pipeline
  (01, 02a, 05 text layer; 06 real RapidOCR). Engine id `local-rules-v1+rapidocr-1.4.4+s1200-t0.8-p3`.
- Full pytest: **204 passed** in 20.39 s (154 from phase A, 50 new in `tests/test_app.py`, includes the `ocr` test).
- `node --check` on `static/review.js` and `static/app.js`: exit 0 (syntax only; the pages were not opened in a browser).

## Real app start (`python app.py`, port 5058, temp DB and upload dir, empty env except PORT/SECRET_KEY/paths)

HTTP calls with a cookie session against the running server:

```
healthz: True
index: 200 hasApex=True nosniff=nosniff
sample clean 1: GREEN replayed=True
sample clean 2: RED issues=DUPLICATE_CONFIRMED:invoice_number
sample duplicate: RED issues=DUPLICATE_CONFIRMED:invoice_number
sample math_eu: AMBER issues=LINE_SUM_VS_SUBTOTAL:subtotal
validate: AMBER edited=po_number allowed=False
approve: approved AMBER 2026-11-28T19:48:57Z
export: 200 attachment; filename="invoice-<id>.json" reviewer=Live Tester po=PO-77
review.js: 200 19268 bytes
review page: 200 hasStateTag=True
reset: deleted=4
```

Multipart upload was exercised through the Flask test client (real pipeline, real SQLite), not over the live socket.

## What the tests exercise (all through the test client unless noted)

- Upload: 01 reaches GREEN end to end (all four grounding badges `verified`); corrupt PDF and encrypted PDF give the AMBER
  manual form and stay AMBER after typing values; HEIC 415 with the exact message, empty 400, unsupported 415, oversize
  413, no file 400, 6 pages 422; real OCR upload of 06 is AMBER, `not_verifiable`.
- Duplicate: second upload of the same file is RED (hard duplicate); second click of the "clean" sample is RED; the
  "duplicate" sample is RED against seeded INV-8841; a rejected invoice stops blocking; an edit to vendor and number re-runs the
  duplicate check, and editing back clears it.
- Validate: edit clears an issue; invalid edits give 422 with `fields` and persist nothing; content-type, bad JSON, foreign id and
  oversize acknowledgement list errors; handwritten checkbox forces AMBER and unticking returns GREEN.
- Approve: unacknowledged 409, reviewer required 400, success 200, second approve 409; audit columns (`raw_ai_json` untouched,
  `final_values_json`, `edit_diff_json`, `validation_snapshot_json`, engine id); export 409 before and 200 after; RED needs
  an override note of 10 to 500 characters; RED edited away still needs it (`edited_after_red`).
- Sessions: isolation (other visitor's click does not make mine a duplicate, other visitor gets 404 on my ids and previews),
  SEED visible to all, reset deletes only own rows and files; rate limit 429 with `Retry-After`.
- Embedded state: a vendor name `</script><img src=x onerror=alert(1)>` appears only as `\u003c/script\u003e` in the review page.
- Gemini caps and cache use `CachingExtractor` with a fake inner extractor (no live API): session cap, daily cap, cache hit makes no
  second call, local engine leaves usage counters at 0, truncated OCR results are not cached.

## Design-review findings applied

1. `TOTAL_COMPETING` clears after the clerk edits the total, or confirms it (new `confirmed` flag; a same-value edit without the flag does not clear it).
   Tests: `test_total_competing_clears_when_the_clerk_edits_the_total`, `..._confirms_the_total`, `test_unconfirmed_same_value_does_not_clear_total_competing`.
   The review page lists the candidate totals with "Use X" and "Confirm X as the total" buttons.
2. No duplicate issues per money field: `test_at_most_one_issue_per_money_field_across_the_pipeline` (all 11 generated invoices) and
   `test_ambiguous_total_gives_exactly_one_issue_on_that_field` (`1.140` gives only `MONEY_AMBIGUOUS_SEPARATOR`). The rules already satisfied this; no rule change was needed.
3. Editing one line item keeps other rows' readability: `test_editing_one_line_item_does_not_reset_other_rows_readability`
   (row 0 `uncertain` stays `uncertain` and `LINE_UNCERTAIN:line_items.0` stays) and the row-by-row compare in `test_validate_edit_clears_issue_and_row_edits_keep_other_rows`.
4. Vendor tax ID only from the supplier block: `test_vendor_tax_id_comes_from_the_supplier_block_not_the_customer` on 01, which prints a customer VAT number.
5. `|tojson` for embedded state: `<script id="state" type="application/json">{{ state | tojson }}</script>`, no `|safe`.

## Not verified

- The pages were never opened in a browser: `review.js` and `app.js` pass `node --check` only. Drag and drop, the debounced inline edits, tick-boxes and highlighting are untested in a real DOM.
- Gemini engine against the live API (no key); only the cap and cache wrapper is tested, with a fake inner extractor.
- Render deploy, gunicorn with `--threads 4`, memory on 0.1 CPU / 512 MB.
- Real phone photos (06 and 07 stay synthetic).
- Cookie banner logic in `app.js` (the `/api/session` endpoint is tested, the banner is not).
