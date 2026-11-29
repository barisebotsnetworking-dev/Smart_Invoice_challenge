# Decisions and deviations

Each entry: what changed, why, and the evidence.

## D1. Local extraction only, no cloud LLM

- **Change:** The only extractor is local: PyMuPDF text layer plus a deterministic parser for digital PDFs, and RapidOCR for scans and photos. An LLM-based reader was considered and dropped, so no API key, no cloud upload and no per-call cost are needed.
- **Why:** I want to use free tools only, and the challenge does not require an LLM. It only says the tool uses AI to read an invoice.
- **Consequence:** The AI part of the product is the neural OCR (RapidOCR, PP-OCRv4 models in ONNX) for scans and photos. Digital PDFs are read by deterministic parsing, not AI. The README says this.
- **Consequence for grounding:** for digital PDFs the text-layer check uses the same text the parser read, so it is not an independent check. It still catches parser bugs. Scans and photos cannot be checked against a text layer at all.

## D2. Brief corrections found during research

1. **OCR size limit.** The brief says resize images to max 2000 px (Pillow step). At RapidOCR's default `max_side_len=2000`, a dense page peaked at about 509 MB on this machine, too close to Render's 512 MB. Measured: 1600 gives 378 MB, 1200 gives 267 MB. Decision: `OCR_MAX_SIDE_LEN=1200` for the OCR input; keep the 2000 px Pillow limit for stored previews. Evidence: `docs/research.md` section 1, `tools/smoke_ocr_page.py`.
2. **OCR drops spaces.** Smoke test read `Invoice Date: 14/03/2026` as `InvoiceDate:14/03/2026` and `VAT 20% 228.00` as `VAT20%228.00`. The label parser must allow zero whitespace between label words and values.
3. **opencv.** `rapidocr-onnxruntime` pulls the full `opencv-python`. `requirements.txt` lists `opencv-python-headless`; the deploy step must make sure the non-headless package does not stay installed.
4. **gunicorn is Linux-only.** It cannot run on this Windows machine. Local runs use Flask's server; gunicorn flags can only be checked on Render or another Linux host.
5. **Gunicorn workers.** `--workers 1 --threads 4 --timeout 120`; reasoning in `docs/research.md` section 4. Risk: Render's 0.1 CPU may make OCR much slower than measured here (UNMEASURED).
6. **PyMuPDF 2.2 extras.** Installing `pymupdf` also installed `pymupdf4llm` and `pymupdf-layout`. They are not used and not listed in requirements.

## D3. Final design-review findings: how each was applied (Phase A)

1. **TOTAL_COMPETING clears after an edit.** `evaluate` raises it only when `values["_edited"]["total_amount"]` is not set; `services/edits.py` sets that flag when the clerk changes the total. It also skips `REQUIRED_UNCERTAIN` for the total while competing, so one problem gives one issue. Tests: `test_competing_total_flag_clears_after_clerk_edit`. Invoice-number candidates: no new rule; an edit sets readability `clear`, so `REQUIRED_UNCERTAIN` goes away on edit.
2. **No duplicate issues per money field.** Issue ids are `code:field` and `add()` drops repeats. For required money fields at most one of REQUIRED_MISSING, REQUIRED_UNCERTAIN, MONEY_* is emitted (MISMATCH and AMBIGUOUS_SEPARATOR may co-occur). Tests: `test_ambiguous_total_gives_exactly_one_issue_for_the_field`, `test_missing_total_gives_only_required_missing`, `test_no_duplicate_issue_ids`.
3. **Editing one line item keeps other rows' readability.** `services/edits.py::_lines` compares rows by index and keeps unchanged rows verbatim. Test: `test_edit_line_item_keeps_other_rows_uncertain`.
4. **Title detection cannot cause false RED.** Window is the first 15 lines of page 1, full-line (or full-cell) match only, the topmost title decides, a later disagreeing title only adds a `SECOND_TITLE:<text>` warning, and `pro forma` maps to `statement_or_other`. Tests: `test_remittance_advice_late_in_document_does_not_turn_invoice_red`, `test_pro_forma_is_not_an_invoice`, `test_second_title_inside_window_keeps_topmost`, `test_title_full_match_only`.
5. **`|tojson` for embedded state.** NOT DONE IN PHASE A: there are no templates yet (templates/UI belong to the app phase). Requirement carried forward verbatim: `<script id="state" type="application/json">{{ state | tojson }}</script>`, no `|safe`, plus `test_review_page_script_injection`.
6. **opencv pin and deploy.** `requirements.txt` pins `opencv-python-headless==5.1.0.95` (from the passing venv). `rapidocr-onnxruntime` is installed separately with `--no-deps` from `requirements-ocr.txt` (superseded by D6; the earlier uninstall-and-reinstall scheme and `requirements-cv.txt` were removed). `pip check` locally reports `rapidocr-onnxruntime requires opencv-python, which is not installed`: this is the intended state (headless provides `cv2`); the OCR tests pass in it. NOT verified on Render (Linux build not run here).
7. **Page-count meta.** Every extractor sets `meta.pages_read` and `meta.pages_total` (digital PDF: page count; scans: pages OCR'd). `extract_document` calls `check_meta`, which fails loudly if a key is missing. Test: `test_digital_meta_has_page_counts_so_results_are_cacheable`.
8. **Customer tax id is not the vendor's.** Tax-id hits are dropped when the label line says customer/client/buyer/your, or when the hit sits at or below a Bill To / Ship To / Customer line in the same column (x within 60 pt). A supplier label (supplier/vendor/seller/our) always wins. When two different ids remain, the field is `uncertain` and the rules pass no tax id to `find_duplicates`, so only names decide. Tests: `test_customer_tax_id_is_not_the_vendor_tax_id`, `test_customer_tax_id_must_not_make_two_suppliers_duplicates` (includes a control showing the false RED when the id is trusted), `test_local_01_fields_labels_and_line_items` (01 prints a customer VAT number).

## D4. Bugs found by the new tests (all reproduced by a failing test first)

- `PreparedDoc.render_page_rgb`: `page.get_pixmap(dpi=<float>)` raised `TypeError ... argument 2 of type 'int'` for a 50-inch page (test `test_pdf_huge_mediabox_is_rejected_and_big_page_render_is_bounded`). Fixed by rendering with a float `Matrix` zoom; long side is capped at `MAX_RENDER_SIDE_PX`.
- `normalize_money("9"*30)` raised `decimal.InvalidOperation` (test `test_long_numeric_strings_are_not_numbers`). Now returns `(None, False)`.
- A label inside an already-read value (`PO Number: PO-4471`, where `PO-4471` matched the PO label again and produced a second hit `4471`) made the PO `uncertain` and invoice 01 AMBER. `find_hits` now skips labels that start inside a value it already consumed.
- `PONumber:PO-9` (OCR glued) did not match the PO label; label regex extended to accept a glued Number/No/Num/Ref suffix, while `Portal2024` and `PO Box` still do not match.
- Regex-fallback line items (single merged header cell) were dropped as "continuation lines"; fixed so only column mode treats a row without numeric cells as a wrapped description.
- Currency code glued to a label by OCR (`TotalDueGBP  288.00`) was not found; the total-line search no longer requires a letter boundary before an upper-case code.
- `normalize_quantity("1.250")` returned a decimal; a quantity with a non-zero leading digit and a 3-digit group is now ambiguous (`0.125` stays a fraction).

## D5. Small departures from the design text

- `parse_normalized` validates with `NUM_RE` (14 integer digits, 6 decimals) instead of the brief's `NORM_RE`, as design section 11 requires for values entering `evaluate`. `NORM_RE` stays defined.
- Header-over-value lookup accepts a gap of -0.3 to 2.0 line heights (design: 0.3 to 2.0). PyMuPDF word boxes overlap vertically at normal leading, so a lower bound of +0.3 h would miss real PDFs.
- Money tokens may be glued to a label word from a short list (`Total`, `Due`, `VAT`, `Amount`, ...) such as `TotalDue1,368.00`; `INV8841` and `ABC1234.50` are still rejected. A money token has at most 16 digits in total.
- A role line (total, tax, ...) is ignored when letters follow the amount (`Total due within 30 days`), so prose cannot become a total.
- OCR vendor names: `value` splits long glued words at lower-to-upper boundaries (`HarlowPlumbingSuppliesLtd` -> `Harlow Plumbing Supplies Ltd`) so the duplicate engine's legal-suffix stripping works; `raw_text` stays exactly as OCR read it. A glued `Ltd/Limited/GmbH/PLC/LLC/LLP` counts as a legal suffix.
- `visible_ledger()` (SEED plus the visitor's rows) lives in `duplicate_service.py` so session isolation is unit-testable before the DB layer exists.
- The cache lookup and `process_upload` need the DB and belong to the app phase. Phase A provides the DB-free `document_service.extract_document`.

## D6. Never install the full opencv-python (final phase)
- **Change:** `requirements.txt` no longer lists `rapidocr-onnxruntime`; its other dependencies (pyclipper, PyYAML, shapely, six, tqdm) are pinned instead. `requirements-ocr.txt` holds `rapidocr-onnxruntime==1.4.4` and is installed with `pip install --no-deps`. `render.yaml` builds with `pip install -r requirements.txt && pip install --no-deps -r requirements-ocr.txt`. `requirements-cv.txt` is deleted.
- **Why:** the earlier build installed the full `opencv-python` and then removed it, which still downloaded it and depended on pip's uninstall order. Skipping it with `--no-deps` never installs it.
- **Evidence:** a fresh venv built from `requirements-dev.txt` plus `requirements-ocr.txt` (`--no-deps`) listed only `opencv-python-headless==5.1.0.95` in `pip freeze` and passed the full suite at that point: 204 passed (200 after the optional cloud reader and its tests were removed). Not run on Render (Linux).

## D7. eval.py and the verification run (final phase)
- `eval.py` reuses `tools/run_pipeline.py::run_one` (real gate, prepare, extract, grounding, rules). It does not use a cache, so `--no-cache` is accepted and has no further effect.
- Real run, 3 runs per invoice: 11 of 11 verdicts matched and all runs were identical. Remaining extraction errors are in `docs/VERIFICATION_LOG.md`; none were changed in code because the 09 error is correct flagging of an ambiguous document and the 06/07 differences come from OCR and do not affect verdicts.

## D8. Removed the optional cloud reader and fixed the edit/approve race
- **Removed:** the optional cloud reader module, its requirements file, its config settings, its engine choice, and the two per-day and per-session usage caps. The caps only ever guarded that reader; the local path never touched them (a test proved it). Local OCR load is still limited by the per-IP upload rate limit (`UPLOAD_RATE_PER_MIN`), the OCR lock and the OCR deadline. `get_extractor` now always returns `LocalExtractor`. The `daily_usage` and `session_usage` tables are no longer created; old DB files that still have them are harmless.
- **Kept:** the DB column `model_used`. It stores the engine id. Renaming it would need a migration and gives nothing.
- **Tests:** 5 mocked-client tests and 2 cap tests were deleted, 1 cache test was added.
- **Edit vs approve race:** `db.update_working` had no status guard. If an approve committed between the status check in `/api/validate` and its write, the edit overwrote the approved row's values and verdict. `update_working` now updates only `status = 'pending'` rows and returns False otherwise, and `/api/validate` answers `409 NOT_PENDING`. Found by reading the code, not by a report. Tests: `test_update_working_refuses_a_non_pending_row`, `test_edit_that_races_with_approve_cannot_overwrite_the_approved_record`. Both fail with the guard removed and pass with it. pytest after both changes: 200 passed (204 before).
- **Eval:** `eval.py --runs 3 --no-cache` after the change gave the same table as before: 11 of 11 verdicts matched, identical across runs, same field counts.
