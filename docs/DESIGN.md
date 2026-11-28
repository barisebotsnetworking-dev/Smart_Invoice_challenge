# SmartInvoice technical design

Authoritative inputs: `docs/BRIEF.md` (build brief and challenge text), `docs/research.md` (measured facts), `docs/DECISIONS.md` (D1 local-first, D2 corrections), and the existing `config.py`, `services/schemas.py`, `.env.example`, `requirements*.txt`. This document resolves every ambiguity found in them. Where it adds to or departs from the brief, the item is listed in section 20 and must be copied into `docs/DECISIONS.md` by the implementer.

## 1. Overview and locked stack

A clerk uploads a PDF, PNG or JPG. A key-free local pipeline reads it: PyMuPDF text layer for digital PDFs, RapidOCR for images and scanned PDFs, then a deterministic, label-driven parser that fills `InvoiceExtractionSchema`. Pure-Python rules (`validation_service`) and the duplicate engine decide RED, AMBER or GREEN. The extractor never produces a verdict. The clerk reviews, edits, acknowledges flags, and approves or rejects. Every approval writes an audit record. The tool never triggers payment.

Stack (locked once approved): Python 3.12.x only (`rapidocr-onnxruntime` 1.4.4 declares `Requires-Python >=3.6,<3.13`, read from the installed METADATA; Render must therefore be pinned to 3.12, section 3), Flask 3.1 with Jinja2 autoescape, Bootstrap 5 via CDN (`<link>` and `<script>` tags carry `integrity` SRI hashes and `crossorigin="anonymous"`, copied from the official Bootstrap 5.3.x CDN snippet by the implementer), vanilla JS, no build step. PyMuPDF, Pillow, `decimal.Decimal`, sqlite3 (stdlib), pydantic v2, rapidocr-onnxruntime 1.4.4 (opencv-python-headless, numpy), python-dotenv, gunicorn (Linux deploy only), pytest, reportlab (dev only). `google-genai` only in `requirements-gemini.txt`, imported lazily. No Tesseract, no torch, no LLM at runtime by default.

The AI in the product is the neural OCR (PP-OCRv4 detection and recognition in ONNX). Digital PDFs are read by deterministic parsing. README must say so and must not claim an LLM.

## 2. Module map and boundaries

```
app.py                      create_app(cfg=None); routes only; no business logic; `app = create_app()`
config.py                   Config (extend, section 3)
database/db.py              connection, schema, seed, repository functions (only module that writes SQL)
services/schemas.py         unchanged pydantic models
services/parsers.py         brief code verbatim (+ wording fix, section 20) ; pure
services/layout.py          Word/Cell/Line dataclasses, line grouping for PDF words and OCR boxes; pure
services/local_parser.py    label-driven parser: parse_document(lines, *, ocr, document_quality) -> ParseOutput (section 8); pure
services/ocr.py             lazy RapidOCR singleton + lock; the only module importing rapidocr
services/extractors/base.py Extractor protocol, PreparedDoc, ExtractionResult, ExtractionError
services/extractors/local_extractor.py   LocalExtractor
services/extractors/gemini_extractor.py  GeminiExtractor (optional; lazy google-genai import)
services/extractors/__init__.py          get_extractor(cfg), LOCAL_ENGINE_ID
services/document_service.py  file gate, prepare(), previews, grounding, process_upload(), fallback builder
services/duplicate_service.py brief code verbatim; pure
services/validation_service.py evaluate(), approve_gate(); pure, no DB, no clock except injected `today`
services/sample_service.py    list/replay recorded samples
eval.py, tools/generate_test_invoices.py, tools/record_samples.py
templates/base.html, index.html, review.html ; static/app.js, static/review.js, static/style.css
```

Dependency direction: `app` -> `document_service`, `validation_service`, `database.db`, `sample_service` -> `extractors` -> `local_parser`, `layout`, `ocr`, `parsers`, `duplicate_service` (only for the pure helper `canon_invoice_no`, used to compare invoice-number candidates in 8.5). `validation_service` imports `parsers` and `duplicate_service`. `duplicate_service` imports only `parsers`. `local_parser` never touches files, DB or clocks. The Gemini extractor is described in section 6.1.

## 3. Configuration (extend `config.py`, add to `.env.example`)

Existing keys stay. Add:

| Key | Default | Meaning |
|---|---|---|
| `OCR_MAX_PAGES` | 3 | Pages OCR'd per document. Pages beyond are not read (issue `PAGES_NOT_READ`). |
| `OCR_DEADLINE_SECONDS` | 60 | Absolute deadline, measured from the start of `process_upload`, after which no further OCR page is started. It includes the lock wait. |
| `OCR_LOCK_WAIT_SECONDS` | 20 | Max wait for the OCR lock, capped at the remaining deadline; then fallback `OCR_BUSY`. |
| `MAX_STORED_FILES` | 200 | Cap on files in `UPLOAD_DIR`; oldest (by mtime) deleted first when exceeded (section 14). |
| `MAX_RENDER_SIDE_PX` | 2000 | Longest side of any rendered or decoded page bitmap. |
| `MAX_IMAGE_PIXELS` | 25000000 | Reject images with more pixels than this before decoding to RGB. |
| `OCR_CONF_THRESHOLD` | 0.80 | Per-value OCR confidence below this gives readability `uncertain`. |
| `UPLOAD_RATE_PER_MIN` | 10 | Per-IP upload and sample POSTs per rolling 60 s. |
| `WRITE_RATE_PER_MIN` | 60 | Per-IP other POSTs per rolling 60 s. |
| `TRUST_PROXY` | 0 | `1` applies `ProxyFix(x_for=1)` (set to 1 in `render.yaml`). |
| `MAX_CONTENT_LENGTH` | 10 MB + 64 KB | Flask hard limit; the gate still checks 10 MB exactly. |

`render.yaml` (exact):
```yaml
services:
  - type: web
    name: smartinvoice
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt && pip uninstall -y opencv-python && pip install --force-reinstall --no-deps opencv-python-headless
    startCommand: gunicorn --workers 1 --threads 4 --timeout 120 app:app
    healthCheckPath: /healthz
    envVars:
      - {key: PYTHON_VERSION, value: 3.12.1}
      - {key: TRUST_PROXY, value: "1"}
      - {key: EXTRACTION_ENGINE, value: local}
      - {key: SECRET_KEY, generateValue: true}
```
The uninstall-then-force-reinstall order matters: `opencv-python` and `opencv-python-headless` both ship the `cv2/` directory, so uninstalling the full package after the headless one is installed would delete the headless files. `requirements.txt` lists `opencv-python-headless` pinned to the same version as the one `rapidocr-onnxruntime` pulls in, so the force reinstall restores a consistent `cv2/`. Local dev: `python app.py` (Flask server, debug off).

**Pinning rule.** `requirements.txt` uses `==` pins taken from `pip freeze` of the passing test run (research section 5 lists the candidates: Flask 3.1.3, numpy 2.5.5, onnxruntime 1.32.0, opencv-python-headless 5.1.0.95, Pillow 13.0.0, pydantic 2.14.4, pymupdf 2.2, rapidocr-onnxruntime 1.4.4, python-dotenv 1.2.4, gunicorn 27.0.1). Only direct dependencies and the ones named here are pinned; if `pymupdf` drags in `pymupdf4llm` or `pymupdf-layout`, the implementer pins a `pymupdf` version without them or documents it in DECISIONS.md. The deploy step re-runs the full pytest suite in a clean venv from this file before declaring the pins good.

**Time bound (worst case).** `OCR_DEADLINE_SECONDS` is one absolute deadline from the request start, so lock wait + OCR pages share it. Worst case is `OCR_DEADLINE_SECONDS` plus one in-flight page (the deadline is checked only between pages) plus parse, previews and DB time. At the measured 7 s per dense page locally this is far below 120 s; on 0.1 CPU the per-page time is UNMEASURED. Rule: before starting a page, skip it if `elapsed + last_page_seconds > OCR_DEADLINE_SECONDS`; the first page always runs. Two unverified platform facts are carried into README "Known limits" and the final report: (a) with `--threads 4` gunicorn uses the `gthread` worker, where `--timeout` is the worker heartbeat rather than a per-request limit; (b) Render's own proxy request limit is not documented in `research.md`. Neither is relied on for correctness: the only control that bounds request time is `OCR_DEADLINE_SECONDS`.

## 4. Data types (in `services/layout.py` and `extractors/base.py`)

```python
@dataclass(frozen=True)
class Cell:      text: str; x0: float; y0: float; x1: float; y1: float; conf: float   # conf 1.0 for PDF text
@dataclass
class Line:      page: int; cells: list[Cell]; text: str; x0,y0,x1,y1: float; conf: float; page_h: float
                 # text = "  ".join(c.text for c in cells) ; conf = min(c.conf for c in cells)
@dataclass
class PreparedDoc:
    file_hash: str                    # sha256 hex of bytes
    kind: Literal["pdf","image"]
    page_count: int
    text_pages: list[str]             # PDF text layer per page ("" for images)
    text_chars: int                   # non-whitespace chars over all pages
    has_text_layer: bool              # kind=="pdf" and text_chars >= 30
    page_words: list[list[tuple]]     # PyMuPDF "words" tuples per page (digital only)
    page_sizes: list[tuple[float,float]]
    source_kind: Literal["digital_pdf","scanned_pdf","image"]
    raw_bytes: bytes
    deadline: float                   # time.monotonic() value after which no new OCR page may start
    def render_page_rgb(self, i:int) -> "np.ndarray"   # pdf: 150 dpi; image: decoded+exif_transpose
@dataclass
class ExtractionResult:
    schema: InvoiceExtractionSchema
    engine_id: str
    candidates: dict[str, list[dict]]        # e.g. {"total_amount":[{"raw_text","normalized","label","source_quote","role"}]}
    meta: dict                               # {"ocr_mean_conf":float|None,"pages_read":int,"pages_total":int,"warnings":[str]}
class ExtractionError(Exception): code: str; message: str   # always recoverable -> fallback
class Extractor(Protocol):
    engine_id: str
    def extract(self, doc: PreparedDoc) -> ExtractionResult: ...
```

`raw_ai_json` stored in the DB is `json.dumps({"schema": schema.model_dump(), "candidates": ..., "meta": ..., "engine_id": ...})`. It is never modified after insert.

`LOCAL_ENGINE_ID = f"local-rules-v{PARSER_VERSION}+rapidocr-{importlib.metadata.version('rapidocr-onnxruntime')}+s{cfg.OCR_MAX_SIDE_LEN}-t{cfg.OCR_CONF_THRESHOLD}-p{cfg.OCR_MAX_PAGES}"` (config values that change output are part of the cache key); `PARSER_VERSION = "1"` in `local_parser.py`; bump on any change to `local_parser.py`, `layout.py` or `ocr.py` (invalidates the cache). The cache key is `(file_hash, engine_id)` and `engine_id` embeds the version. If rapidocr is not importable the version part is `rapidocr-unavailable` and image/scan extraction raises `ExtractionError("OCR_UNAVAILABLE")`.

## 5. File gate and prepare (`document_service.py`)

`gate(raw: bytes) -> GateResult(kind, ext)` raises `GateError(http_status, code, message)`. Order:
1. `len(raw)==0` -> 400 `EMPTY_FILE`. `len(raw) > 10*1024*1024` -> 413 `TOO_LARGE`.
2. Bytes 4..12 contain `ftypheic`, `ftypheix`, `ftyphevc`, `ftypheif`, or `ftypmif1` -> 415 `HEIC_UNSUPPORTED`, message "Apple HEIC photos are not supported. Convert to JPG, PNG or PDF."
3. Magic: PDF is exactly `raw[:5] == b"%PDF-"`, PNG `89504E47`, JPEG `FFD8FF`; else 415 `UNSUPPORTED_TYPE` ("Only PDF, PNG and JPG files are supported."). The client filename and MIME type are ignored. Stored name is `uuid4().hex + ext` where ext comes from the magic result.

`prepare(raw, kind) -> PreparedDoc` can fail with `PrepareError(code)`:
- PDF: `pymupdf.open(stream=raw, filetype="pdf")`. An exception on open -> `CORRUPT_FILE`. If it opens and `doc.needs_pass` is truthy -> `ENCRYPTED_PDF`. `doc.is_encrypted` is ignored when `needs_pass` is 0 (some PDFs are flagged encrypted but open without a password). `page_count == 0` -> `CORRUPT_FILE`. `page_count > 5` -> **rejected** (422 `TOO_MANY_PAGES`, "Invoices up to 5 pages are supported"), not a fallback. Per page, before any rendering: if `page.rect.width` or `page.rect.height` exceeds 60 inch (4320 pt) -> `CORRUPT_FILE`. Text per page `page.get_text("text")`, words `page.get_text("words")`.
- Image (memory guard, order matters): wrap the work in `warnings.catch_warnings(); warnings.simplefilter("error", Image.DecompressionBombWarning)` so a warning becomes an exception (Pillow only warns between 1x and 2x `MAX_IMAGE_PIXELS` and raises above 2x; verified on Pillow 13.0.0). Set `Image.MAX_IMAGE_PIXELS = cfg.MAX_IMAGE_PIXELS`. `Image.open(...)` reads only the header; check `im.width * im.height > cfg.MAX_IMAGE_PIXELS` **before** `im.load()`/`convert` and raise `PrepareError("CORRUPT_FILE")` ("Image is too large to process."). The whole decode-and-resize block runs inside a module-level `_IMAGE_SEM = threading.BoundedSemaphore(1)` (acquired with `with`, released before OCR; the OCR lock is separate), so at most one full-size bitmap exists at a time. For JPEG, call `im.draft("RGB", (cfg.MAX_RENDER_SIDE_PX, cfg.MAX_RENDER_SIDE_PX))` after `Image.open` and before `load()`, so the decoder works at 1/2, 1/4 or 1/8 scale (a no-op for PNG). Memory budget: 25 MP RGB is about 75 MB per copy; a PNG at the cap holds about two copies (about 150 MB) during decode, and only one request can be in this block at a time. Overlap with another request's OCR peak (about 270 MB) is accepted and listed in section 22. Then `ImageOps.exif_transpose`, `convert("RGB")`, and downscale so the long side is at most `MAX_RENDER_SIDE_PX` (LANCZOS). `DecompressionBombError`, `DecompressionBombWarning` (as error), `UnidentifiedImageError`, `OSError` -> `CORRUPT_FILE`. `page_count = 1`.
- `render_page_rgb(i)` for PDFs: compute `w_in, h_in` from `page.rect / 72`, then `dpi = min(150, MAX_RENDER_SIDE_PX / max(w_in, h_in))` (floor 30) **before** calling `get_pixmap(dpi=dpi)`. The pixmap long side therefore never exceeds `MAX_RENDER_SIDE_PX`.
- `source_kind`: PDF with `text_chars >= 30` -> `digital_pdf`; PDF below 30 -> `scanned_pdf`; image -> `image`.
- Mixed PDFs: for a `digital_pdf`, a page with fewer than 10 non-whitespace characters that has at least one image (`page.get_images()`) is recorded in `meta.warnings` as `PARTIAL_TEXT_LAYER:<page numbers>`; the validation context carries `partial_text_layer=True` and rules raise `PARTIAL_TEXT_LAYER` (amber, section 11). Such a page is not OCR'd (documented limit).

Previews: `save_previews(doc, uuid) -> list[path]` renders each PDF page with the same dpi rule as `render_page_rgb` but capped at dpi 100; images are already at most `MAX_RENDER_SIDE_PX` on the long side; PNG saved as `uploads/<uuid>_p<n>.png`. Failure to render a preview is logged at WARNING and the review page shows "Preview unavailable"; it is not fatal.

## 6. Extraction orchestration (`process_upload`)

```python
def process_upload(raw: bytes, session_id: str, cfg, extractor: Extractor, conn, *, as_of: date|None=None) -> str  # invoice id
```
`start = time.monotonic()` is taken first; `deadline = start + cfg.OCR_DEADLINE_SECONDS` is passed to the extractor via `PreparedDoc.deadline` (a monotonic float).
1. `gate` (errors propagate to the route as HTTP errors).
2. `prepare`. `PrepareError` -> fallback with reason code (no extraction). `TOO_MANY_PAGES` is raised as an HTTP 422 instead.
3. Cache lookup `extraction_cache(file_hash, engine_id)`; hit -> use (no usage counted). Miss -> for Gemini engines run the cap check and increment (section 6.1), then `extractor.extract(doc)`. A successful result is written to the cache only if `meta.pages_read == meta.pages_total`; a deadline-truncated result is used for this request but never cached, so a retry can read all pages. Local engine does not touch usage counters.
4. `ExtractionError` or any unexpected `Exception` -> fallback (reason = error code, or `ENGINE_ERROR` for unexpected; unexpected is logged with traceback at ERROR).
5. Parser "nothing found" is detected inside `LocalExtractor` (section 8.12) and raised as `ExtractionError("NOTHING_FOUND")`.
6. Compute grounding (section 9), run `evaluate` (section 11), save files and row, return id.

Fallback builder `fallback_result(reason) -> ExtractionResult`: category `invoice`, `document_type_label="Unknown (manual entry)"`, every text/money field `readability="missing"` with null values, `line_items=[]`, `document_quality="poor"`, engine_id `"manual-fallback"`. The invoice row has `fallback=1`, `fallback_reason=<code>`. Fallback never reaches GREEN (section 11 rule E1).

Reason codes and messages shown to the clerk:

| Code | Message |
|---|---|
| `CORRUPT_FILE` | "The file could not be opened or is too large to process." |
| `ENCRYPTED_PDF` | "Password-protected PDFs are not supported. Enter the values by hand." |
| `OCR_UNAVAILABLE` | "The text-recognition component is not available on this server. Enter the values by hand." |
| `OCR_FAILED` | "Text recognition failed on this file. Enter the values by hand." |
| `OCR_TIMEOUT` | "Reading took too long. Enter the values by hand." |
| `OCR_BUSY` | "The reader is busy with another invoice. Try again in a minute or enter the values by hand." |
| `NOTHING_FOUND` | "No invoice fields were recognised. Enter the values by hand." |
| `ENGINE_CAP` | "The optional AI reader's usage limit was reached. Enter the values by hand." |
| `ENGINE_ERROR` | "The reader failed unexpectedly. Enter the values by hand." |

All are recoverable (clerk types the values), none is fatal to the request. The HTTP status for these is 201, the same as success; the body carries `"fallback": true` and `fallback_reason`.

File storage: after every insert `document_service.enforce_file_cap(cfg)` deletes the oldest files in `UPLOAD_DIR` (by mtime) until at most `MAX_STORED_FILES` remain (files of SEED rows do not exist). A preview of a deleted file shows "Preview unavailable".

### 6.1 Engine selection and the optional Gemini engine
`get_extractor(cfg) -> Extractor`: returns `GeminiExtractor` only if `cfg.EXTRACTION_ENGINE == "gemini"`, or `"auto"` and `GEMINI_API_KEY` is non-empty. If the engine is `gemini` but the key is empty or `google-genai` cannot be imported, log WARNING and return `LocalExtractor` (the app must work with an empty `.env`). Any other value of `EXTRACTION_ENGINE` is treated as `local` with a WARNING. The decision is made once in `create_app` and stored on `app.extensions["extractor"]`.

`GeminiExtractor(cfg, client=None)`: `engine_id = f"gemini-{cfg.GEMINI_MODEL}"`; the client is injected for tests, else `genai.Client(api_key=...)` built lazily. Input: the page PNGs from `render_page_rgb` (at most 5) plus a fixed prompt that says "read only, return the schema, never judge validity, null when absent". Call `client.models.generate_content(model, contents=[types.Part.from_bytes(data=png, mime_type="image/png")..., PROMPT], config=GenerateContentConfig(response_mime_type="application/json", response_schema=InvoiceExtractionSchema))` and `InvoiceExtractionSchema.model_validate_json(resp.text)`. `candidates={}`, `meta.ocr_mean_conf=None`. Retry: only on HTTP 429 and 5xx (inspect `exc.code`), at most 3 attempts with sleeps 1 s, 2 s, 4 s between them (the sleep function is injectable for tests). Exhausted retries, any other exception, or a schema parse failure -> `ExtractionError("ENGINE_ERROR")` logged at WARNING. Grounding for Gemini + digital PDF is independent of the engine (the response was not built from the text layer); this is the only independent case.

Caps: `process_upload` checks them after a cache miss and before `extract`, only when `extractor.engine_id.startswith("gemini")`. `db.usage_try_consume(conn, day, session_id, daily_cap, session_cap) -> bool` runs in one `BEGIN IMMEDIATE` transaction, increments `daily_usage(day)` and `session_usage(session_id)` only if both are below `DAILY_LIVE_CAP` / `SESSION_LIVE_CAP`, and returns `False` otherwise -> fallback `ENGINE_CAP`. A failed call after consumption still counts (conservative). Status: UNVERIFIED against the live API; tested with a mocked client only.

## 7. Layout: line grouping (`layout.py`)

### 7.1 Digital PDF words -> lines
`lines_from_pdf(page_words, page_no, page_h) -> list[Line]`:
- Drop words with empty text. Compute `h = median(y1 - y0)` over the page (minimum 6.0).
- Sort by y-centre. Greedy clustering: a word joins the current line if `abs(yc - line_mean_yc) <= 0.5*h`. Then sort the line's words by x0.
- Do not rely on PyMuPDF `(block, line)` ids. Table rows and label/value pairs often sit in different blocks.
- Cells inside a line: a new cell starts when `gap = next.x0 - prev.x1 > 1.0*h`; otherwise words join with a single space. `Line.text` joins cells with two spaces. `conf = 1.0`.

### 7.2 OCR boxes -> lines
`lines_from_ocr(boxes, page_no, page_h, page_w) -> list[Line]` with `OcrBox(quad: 4 points, text, conf)`.
1. Deskew: for boxes with width > 3*height, angle = `atan2(dy, dx)` of quad edge p0->p1. `theta = median(angles)`. If `abs(theta) >= 0.5°` rotate all box centres and extents about the page centre by `-theta`; otherwise skip. Clamp: ignore theta beyond 20° (set 0, warning `LARGE_SKEW`).
2. Axis-aligned bbox of each (rotated) quad -> `Cell(text, x0,y0,x1,y1, conf)`. Drop cells with empty text.
3. Cluster by y-centre exactly as 7.1 using the median cell height; cell gap rule as 7.1. OCR often returns a whole "Invoice No: INV-8841" as one cell; this is fine.
4. `Line.conf = min(cell.conf)`. Individual cell confidence is kept for field-level readability (section 8.1).
5. Pages concatenate in order; `Line.page` is kept, and "bottom-most" always means last page then largest y.

### 7.3 Confidence mapping
- A parsed value carries `conf = min(conf of the cells that contributed text to the value)`. Digital value conf is 1.0.
- `readability = "uncertain"` if `conf < OCR_CONF_THRESHOLD` (default 0.80), else `clear`. Not found -> `missing`. Ambiguous or conflicting -> `uncertain` regardless of conf.
- `document_quality` for OCR docs: char-weighted mean confidence `m` over all cells; `m >= 0.90` high, `0.80 <= m < 0.90` medium, else poor. Also `poor` if the decoded image short side < 500 px. Digital PDFs: `high`. `meta.ocr_mean_conf = m`.

## 8. Local parser algorithm (`local_parser.py`)

```python
@dataclass
class ParseOutput:
    schema: InvoiceExtractionSchema
    candidates: dict[str, list[dict]]
    found_title: bool
def parse_document(lines: list[Line], *, ocr: bool, document_quality: Literal["high","medium","poor"]) -> ParseOutput
```
`LocalExtractor` computes `document_quality` (section 7.3) before the call; `parse_document` copies it into the schema and uses `ocr` only to decide whether the confidence threshold applies (digital values always have conf 1.0). Never guess: a field with no labelled hit is `missing` (value/raw null).

### 8.1 Shared helpers
- `norm_label_text(s)`: lowercase, NFKC. Label regexes are compiled `re.I` and use `\s*` between every label word, because OCR drops spaces (research section 1: `InvoiceDate:14/03/2026`, `VAT20%228.00`). No `\b` before a label; use `(?<![a-z])` instead. After a label allow `[\s:#.\-–=]*`.
- `value_after_label(lines, label_re, token_re) -> list[Hit]` returns all hits in document order. A hit is found by:
  1. same line: text after the label match, token at its start (skip separators);
  2. same line, next cell to the right (when the label is its own cell);
  3. below: the line whose gap `next.y0 - label.y1` lies within `[0.3h, 2.0h]` (measured from the label line's bottom edge `y1`) and whose cell overlaps the label cell's x-range by at least 30% of the narrower width (header-over-value table layout, e.g. a row "Invoice No | Date | Due" over values). First token in that cell.
  `Hit` has `raw`, `line`, `cells_used` (for conf), `label_name`.
- Numeric length cap (applies to every number the parser or an edit produces): at most 14 integer digits and at most 6 decimals, i.e. `^-?\d{1,14}(\.\d{1,6})?$` for normalized strings (`NUM_RE`, defined once in `parsers.py` beside `NORM_RE`; `NORM_RE` itself stays as in the brief for reading stored values). A token with more digits is not a number: the parser treats it as absent.
- Money token `MONEY_RE`: a run containing at least one digit and at most 14 digits before the decimal separator, optionally wrapped in `( )` or with leading or trailing `-`, optionally prefixed by `£ € ₹ $ Rs. Rs`, and containing only digits and the separators `. , '` and a thin space inside. It must not be immediately followed by `%`. It must not be preceded by a digit, `.` or `,`, and it must not be preceded by a letter unless those letters are the end of a currency code from the 8.8 set (`GBP`, `EUR`, ...) or `Rs`. That allows the OCR output `TotalDueGBP1,368.00` (preceded by `GBP`) and `VAT20%228.00` (preceded by `%`), and rejects `INV8841` (preceded by `V`, not a currency code, so no money token) and `ABC1234.50`. The amount on a label line is the rightmost `MONEY_RE` match of the line text, so `VAT20%228.00` yields `228.00`. If the line has none, the first money token on the nearest line below with `0 < next.y0 - label.y1 <= 2h` and x-overlap. `raw_text` is the matched token verbatim (symbol attached, code words excluded). Unit tests must pin: `£1,450.00`, `Rs. 500.00`, `₹1,45,000.50`, `(1,200.00)`, `1.140,00`, `VAT20%228.00` -> `228.00`, `TotalDueGBP1,368.00` -> token `1,368.00` with `GBP` read as currency, `EUR1.140,00` -> `1.140,00`, `INV8841` -> no money token, a 20-digit run -> no money token.
- `normalize_money(raw) -> (normalized|None, ambiguous)`: calls `parse_printed`. Ambiguous -> `(None, True)` and readability `uncertain`. Unambiguous: `normalized = format(v, "f")`; if the printed decimals are at most 2, quantize to 2 dp, else keep the decimals (`"0.125"`). The result must match `NUM_RE`; otherwise `(None, False)` and the field is treated as unreadable (`uncertain`). Never `float`.
- `normalize_quantity(raw)`: `^\d{1,14}(\.\d{1,6})?$` as is; `^\d+,\d{1,2}$` -> dot; `^\d{1,3}([.,]\d{3})+$` -> `None` (ambiguous, uncertain). Quantity is not parsed by `parse_printed`, because `0.125` would count as an ambiguous thousands value there.

### 8.2 document_category and type label
Normalise each of the first 40 lines of page 1 (plus any line, anywhere, that has a single cell and at most 5 words): lowercase, non-alphanumerics to space, collapse. A title is a **full match** of:
`(?:(tax|vat|sales|commercial|final|proforma|pro forma)\s+)?(?P<kw>invoice|credit note|credit memo|statement of account|account statement|customer statement|statement|delivery note|dispatch note|packing slip|quotation|quote|estimate|purchase order|remittance advice|receipt)(?:\s+(copy|original|duplicate))?`
Mapping: `credit note|credit memo` -> `credit_note`; the statement, delivery, dispatch, packing, quotation, quote, estimate, purchase order, remittance, receipt, proforma words -> `statement_or_other`; `invoice` (including "tax invoice") -> `invoice`. Precedence when several titles match: statement_or_other > credit_note > invoice. `document_type_label` is the matched line's original text. Full-match prevents "Invoice Date: ..." or "See statement below" from triggering. No title match: category `invoice`, label `"Unlabelled document"`, `found_title=False`.

### 8.3 vendor_name
1. Labelled override: `(?:supplier|vendor|from|seller|remit\s*to|issued\s*by)\s*[:\-]` hit on page 1 -> value is the rest of the line (or the first cell below). Readability `clear` (if conf passes).
2. Letterhead heuristic on page 1: take lines with `y1 < 0.30*page_h` (and at most the first 12 lines), stopping at the first line matching `bill\s*to|invoice\s*to|sold\s*to|ship\s*to|deliver\s*to|customer|attention`. Skip lines that: are a title (8.2), contain a label word (invoice, date, no., number, tax, vat, gst, tel, phone, fax, email, www, http, @), have more than 50% digits, or have fewer than 2 letters. Among remaining lines pick the topmost whose last words match `(ltd|limited|llc|llp|inc|plc|pvt|gmbh|ag|sarl|co|corp|company|s\.?a\.?)\.?$` (legal suffix) -> `clear`. If none has a legal suffix, take the topmost remaining line with `readability="uncertain"` (a letterhead without a legal suffix is a weak signal) and add a candidate list of the next two lines. If no line remains: `missing`.
3. `value` = whitespace-collapsed text; `raw_text` = same string (exact printed); `source_quote` = line text.

### 8.4 vendor_tax_id
Label regex (word-bounded on both sides, no `\b`): `(?<![a-z])(?:vat|gst|gstin|tin|tax|ein|pan|abn)(?![a-z])\s*(?:id|no|number|reg(?:istration)?\s*(?:no|number)?|#)?(?![a-z])` or `(?<![a-z])company\s*(?:no|number|reg(?:istration)?)(?![a-z])`. After the label a separator `[\s:#.\-]+` is required (a separator-free label such as `Tinsley` never matches because of the `(?![a-z])` guards). The token is `(?:[A-Z]{2}[ \-]?)?\d[\dA-Z \-]{5,20}`: an optional two-letter country prefix, then it must start with a digit, followed by 5 to 20 further characters (matches the regex). Trim the token (do not reject it) in this order: (a) cut at the first double space (cell boundary); (b) cut before the first whitespace-separated word that is a label word (`invoice|inv|tax|no|number|date|vat|gst|total|due|po|ref`, case-insensitive, trailing `:`/`.`/`#` stripped) or that is purely alphabetic and comes after the first digit-bearing word; (c) strip trailing spaces, `-` and punctuation. Then reject the trimmed result only if it has fewer than 6 characters, ends with `%`, or its trailing part matches `MONEY_RE` with two decimals (so `VAT 20% 228.00` is not a tax id). Example: `VAT No: GB123456789 Invoice No: INV-1` yields `GB123456789`. First accepted hit wins. Normalised `value` = token with inner whitespace collapsed, uppercase; `raw_text` verbatim. Two different canonical tax ids (`canon_tax`) -> first one, `uncertain`, candidates. Pinned tests: "VAT No: GB123456789 Invoice No: INV-1" -> `GB123456789`; "Tinsley Road 12345" -> none; "Tax Invoice INV-5001" -> none; "VAT No: GB 123 4567 89" -> `GB 123 4567 89`.

### 8.5 invoice_number
Label: `(?:tax\s*)?(?:invoice|inv|bill|document|doc|credit\s*note|cn)\s*(?:no|number|num|nr|#)\.?` and `invoice\s*#`. Token: `[A-Za-z0-9][A-Za-z0-9\-/_.]{1,24}` that contains at least one digit and is not a date or money token, with trailing `.,;:` stripped. All hits are collected. Distinct values after `canon_invoice_no` -> `uncertain`, `candidates["invoice_number"]` lists all; value is the first. One distinct value -> `clear`. `value == raw_text` (case preserved). Credit notes use the same field.

### 8.6 Dates
Date token regexes (applied after the label, or on the cell below): ISO `\d{4}-\d{2}-\d{2}`; numeric `(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})`; `(\d{1,2})\s*(Jan|Feb|...|Dec)[a-z]*\.?,?\s*(\d{4})`; `(Jan|...)[a-z]*\.?\s*(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})`.
- `invoice_date` labels: `invoice\s*date|date\s*of\s*issue|issue\s*date|tax\s*point|document\s*date`; fallback bare `date` only when the label text before it contains none of `due|delivery|dispatch|order|payment|ship|print|expiry`. If still none: `missing`.
- `due_date` labels: `due\s*date|payment\s*due|pay(?:ment)?\s*by|due\s*on|due`.
- Conversion: ISO and month-name dates -> `value` ISO, unambiguous. Numeric: parts `a,b,y`. If `a > 12` -> day first. If `b > 12` -> month first. If `a == b` -> unambiguous. If `a,b <= 12` and `a != b` -> **ambiguous**: `value=None`, `raw_text` kept, `readability="uncertain"`. Two-digit year -> `2000+yy`. Impossible date (e.g. 31/02/2026) -> `value=None`, `raw_text` kept, `uncertain`. Validation distinguishes the cases from `raw_text` (section 11, `DATE_AMBIGUOUS` vs `DATE_UNPARSEABLE`).
- Several distinct invoice_date hits -> first, `uncertain`, candidates.

### 8.7 po_number
Label: `p\.?\s?o\.?\s*(?:no|number|num|#|ref)?|purchase\s*order(?:\s*(?:no|number|num|#))?|order\s*(?:no|number|ref)|your\s*ref`; ignore a hit when the next word is `box` (`PO Box`). Token as in 8.5 with at least one digit. Absent -> `missing` (rules decide whether this matters).

### 8.8 currency
Search the whole text, in this order: (1) a three-letter code from `{GBP,USD,EUR,INR,AUD,CAD,CHF,SEK,NOK,DKK,JPY,CNY,NZD,ZAR,AED,SGD}` on the chosen total line; (2) the same set anywhere, if exactly one distinct code appears; (3) a symbol: `£`->GBP, `€`->EUR, `₹`/`Rs`->INR. A lone `$` yields `None` (USD, AUD and CAD are indistinguishable). Several distinct codes and none on the total line -> `None`. Never assumed. Departure (section 20 item 15): the brief says "3-letter ISO code if printed"; mapping a printed symbol (`£`, `€`, `₹`, `Rs`) to a code is an inference, and it is logged in DECISIONS.md.

### 8.9 Money fields and totals
**Order of operations (no circularity).** (1) Find the line-item header (8.10 step 1). (2) Classify every line **after the header** and every line **before the header** with the anchored patterns below (before the header, all roles are allowed). (3) The table body (8.10) then ends at the first line classified `subtotal`, `tax`, `discount`, `paid`, `competitor`, total tier 1 or tier 2, or matching the stop words. Total tier 3 never ends the body and a line inside the body (between header and its end) is never given tier 3. So an item row "Total Station Survey 1 500.00 500.00" stays a line item, while "Total 1,260.00" after the body still classifies as tier 3.

Classify each line (not each cell) by the **first matching** role in this priority order. Patterns are matched against the label text left of the amount, lowercased, with spaces and punctuation collapsed to single spaces, and are anchored at the start of that label text with `^\s*` (a label word in the middle of a longer sentence does not match). Use `(?<![a-z])` / `(?![a-z])` instead of `\b`, so OCR output without spaces still matches.
1. `competitor`: `^(?:balance\s*(?:brought|b/?f|carried|forward)|previous\s*balance|amount\s*overdue|opening\s*balance)`.
2. Total tiers 1 and 2 are tested **before** discount, tax and paid, so a label that says "total ... incl. VAT" cannot become `tax`:
   - tier 1: `^(?:total\s*(?:amount\s*)?due|amount\s*due|balance\s*due|grand\s*total|total\s*payable|amount\s*payable|please\s*pay)`;
   - tier 2: `^(?:invoice\s*total|total\s*amount|total\s*(?:incl|inc|including|gross)[a-z.]*(?:\s*(?:vat|tax|gst))?|total\s*(?:gbp|eur|usd|inr)|total\s*payable\s*inc[a-z.]*)`. (A label starting `total incl` is tier 2 whatever follows.)
3. `subtotal`: `^(?:sub\s*-?\s*total|net\s*(?:amount|total|value)|total\s*(?:excl|ex|before|net)[a-z.]*(?:\s*(?:vat|tax|gst))?|goods\s*total)`.
4. `discount`: `^(?:discount|rebate|promo|less\s*(?:discount|rebate|promo))`. A bare `less` is not a discount label.
5. `tax`: let `L` be the label with a trailing rate `\s*\d+(?:\.\d+)?\s*%` removed. `tax` iff `L` matches `^(?:total\s*)?(?:vat|gst|igst|cgst|sgst|sales\s*tax|tax)(?![a-z])` (so "VAT 20%" and "Total VAT" are tax; "Tax Invoice" has no amount and is not a tax line).
6. `paid`: `^(?:amount\s*paid|payments?\s*received|deposit|paid\s*to\s*date)` (ignored for totals).
7. total tier 3: `^total(?![a-z])` not followed by `qty|quantity|items|units|weight`, and not inside a table body.
A line with no money token is not classified. Pinned tests: "Total incl. VAT 1,368.00" -> tier 2; "Total excl. VAT 1,140.00" -> subtotal; "VAT 20% 228.00" -> tax; "TotalGBP1,368.00" -> tier 2; "Balance less payments 100.00" -> not a discount; "Total Station Survey" row inside a table -> line item.

- `subtotal`, `discount_amount`: last classified line of that role (bottom-most). `tax_amount`: if one tax line, its value. If **more than one tax line with different amounts** (CGST+SGST) -> `normalized=None`, `raw_text` of the first, `uncertain`, candidates list all. The rules raise `FIELD_UNCERTAIN` for it (section 11), so such invoices go to AMBER by an actual issue.
- `discount_amount`: a printed negative (`-50.00`, `(50.00)`) keeps its sign in `normalized` and `raw_text` so `read_money` sees no mismatch; `validation_service` always uses `abs()` of it.
- Absent optional field: `readability="missing"`, `normalized=None`, `raw_text=None`.
- `total_amount`: collect all lines of roles tier 1, 2, 3. Choose the lowest tier number present; within the tier choose the bottom-most line; deduplicate by `normalized` (same value repeated is not competing).
  - If the chosen tier has two or more **distinct** normalized values -> `uncertain`; value is the bottom-most; `candidates["total_amount"]` lists all distinct (role `"final_total"`).
  - If any `competitor` line exists with a value different from the chosen one -> `uncertain` and add the competitors (role `"competitor"`) and any lines of other tiers with a different value (role `"other_total"`) to `candidates["total_amount"]`.
  - Otherwise `clear` if conf passes. The "reconcile the b/f balance" case (Amount due = invoice total + brought-forward) is deliberately not auto-resolved: the parser keeps `Amount due`, flags it, and test invoice 09 documents this as a known hard case.
- Subtotal/total/tax lines: `source_quote` = the line text.

### 8.10 line_items
1. Find the header: the first line with at least two distinct keyword groups among: description `(?:description|item|details|particulars|service|product)`, quantity `(?:qty|quantity|units|hours|hrs)`, price `(?:unit\s*price|price|rate|unit\s*cost)`, amount `(?:amount|line\s*total|total|net)`. Record each matched cell's x-centre as a column anchor. If the header is only one merged cell (OCR), use the regex fallback below.
2. Body: lines after the header until the first line classified `subtotal|tax|discount|paid|competitor` or total tier 1 or 2 (8.9; tier 3 `total` does not end it) or matching `payment\s*terms|bank|notes?|thank`. Page breaks continue the body; a repeated header line is skipped.
3. Column mode (anchors found): assign each cell to the anchor with the nearest x-centre (right-aligned numeric columns: compare cell `x1` to anchor `x1`). Description = description-column text; quantity, unit price, line total from their columns.
4. Regex fallback (no usable anchors): take `MONEY_RE`/number tokens of the row from the right. Three or more numeric tokens: last = line total, second last = unit price, third last = quantity, description = text before the third last. Exactly two: line total = last, unit_price = second last, quantity `None`. Exactly one: line total only. Zero numeric tokens: a continuation line, appended to the previous row's description with a space (ignored if there is no previous row).
5. Per row: `quantity` via `normalize_quantity`; `unit_price` and `line_total_normalized` via `normalize_money`; `line_total_raw` verbatim; `description` required non-empty (else the row is dropped). `readability = "uncertain"` if any number is ambiguous or `min conf < threshold` or the regex fallback assigned fewer than three numbers; else `clear`. Max 100 rows (extra rows ignored, warning).
6. No header and no body found: `line_items = []`.

### 8.11 has_handwritten_notes
Always `False` from the local engine. Handwriting detection needs a model the project does not ship. The UI checkbox sets it. README Known limits must state this.

### 8.12 "Nothing found"
`LocalExtractor` raises `ExtractionError("NOTHING_FOUND")` when `found_title` is False and `invoice_number`, `total_amount` and `invoice_date` are all `missing`. Otherwise the result is returned even if mostly empty (rules then raise AMBER issues per field).

### 8.13 LocalExtractor.extract
1. `has_text_layer` -> build lines from `page_words` (7.1) for all pages. Parse. `source_kind=digital_pdf`.
2. Else OCR: pages `0 .. min(page_count, OCR_MAX_PAGES)-1`. For each page call `ocr.ocr_page(rgb, cfg, deadline=doc.deadline)` (section 8.14). Before each page after the first: if `time.monotonic() + last_page_seconds > doc.deadline`, stop. The first page always runs. Lock wait inside `ocr_page` is `min(OCR_LOCK_WAIT_SECONDS, doc.deadline - now)` (at least 1 s). No page read -> `ExtractionError("OCR_TIMEOUT")`. Some pages read -> proceed with `meta.pages_read < meta.pages_total` (not cached, section 6, and rules raise `PAGES_NOT_READ`). `pages_total` is the document's real page count, so pages skipped by `OCR_MAX_PAGES` also count as not read. A page with zero boxes counts as read with no lines. If all pages yield zero boxes -> `ExtractionError("NOTHING_FOUND")`.
3. `LocalExtractor` computes `document_quality` per 7.3 and then calls `parse_document(lines, ocr=<bool>, document_quality=q)`. `meta.warnings` collects `LARGE_SKEW`, `PARTIAL_TEXT_LAYER:<pages>` etc.

### 8.14 ocr.py
```python
def ocr_page(rgb: np.ndarray, cfg, *, deadline: float) -> list[OcrBox]   # raises ExtractionError
```
Module-level `_engine=None`, `_lock=threading.Lock()`. `_get_engine()` builds `RapidOCR(max_side_len=cfg.OCR_MAX_SIDE_LEN)` on first call (lazy; never at import or boot). `ocr_page` acquires `_lock` with `timeout=min(OCR_LOCK_WAIT_SECONDS, max(1, deadline - monotonic()))`; failure -> `ExtractionError("OCR_BUSY")`. Converts RGB to BGR for RapidOCR. `result is None` -> `[]`. RapidOCR downsizes the input to `max_side_len`; the returned boxes are in the coordinates of the input image (verified on RapidOCR 1.4.4: 1414x2000 page, `max_side_len=1200`, 30 of 30 lines, max y 1835.5); `ocr_page` does not rescale. Mandatory smoke test `tests/test_ocr_coords.py` (marked `ocr`): OCR the 1414x2000 sample page and assert every box x/y lies within `[0, w] x [0, h]` and that the lowest-line y exceeds 0.6 h; it is a regression pin only. Each item `[box, text, conf]` -> `OcrBox(box, str(text), float(conf))`; items with non-numeric conf or malformed box are skipped and counted in warnings. Any exception from the engine -> `ExtractionError("OCR_FAILED")` and logged at ERROR. ImportError -> `OCR_UNAVAILABLE`.

## 9. Grounding (`document_service.compute_grounding`)

```python
def compute_grounding(values: dict, doc_text: str, source_kind: str) -> dict[str, str]
# keys: vendor_name, invoice_number, invoice_date, total_amount ; values: "verified" | "not_found" | "not_verifiable" | "empty"
```
- `source_kind != digital_pdf` -> all four `not_verifiable` (badge "Not text-verifiable (scan/photo)").
- Digital: for each field with non-empty `raw_text`: `squash(raw_text) in squash(doc_text)` where `squash` = NFKC, lowercase, remove all whitespace -> `verified` ("Verified in PDF text layer") else `not_found` ("Not found in text layer"). Field with no raw_text -> `empty`.
- Edited values. An edit changes `raw_text` to a typed or ISO/normalized string that is not what the page prints (the page prints `14 Mar 2026` and `1,368.00`, the edit stores `2026-03-14` and `1368.00`). Rules: (a) `/api/validate` applies an edit only if the submitted value differs from the current `value` (text, date) or `normalized` (money); an unchanged field keeps its original `raw_text`, `readability` and `source_quote` (section 15), so re-sending every field never degrades grounding. (b) For a field whose `raw_text` is not the extracted original (flag `edited: true` kept in `final_values_json._edited[field]`), grounding tries these candidates and is `verified` if **any** `squash(candidate)` is in `squash(doc_text)`: the typed text itself; for dates: ISO, `DD Mon YYYY`, `DD Month YYYY`, `Mon DD, YYYY`, `DD/MM/YYYY`, `DD-MM-YYYY`, `DD.MM.YYYY` (zero-padded and unpadded day) rendered from the date; for money: the normalized string, the same with thousands commas (`1,368.00`), with dots as thousands and a comma decimal (`1.368,00`), and with the trailing `.00` dropped. Otherwise `not_found`. Tests `test_grounding_after_edit_date` and `test_grounding_after_edit_money` pin both.
- `doc_text` = all page text layers joined with `\n`, stored in `invoices.doc_text` so clerk edits can be re-grounded after each validation.
- Honesty: for local+digital the check reads the same text as the parser. It catches parser bugs only. The UI badge tooltip and README state that independence exists only with the Gemini engine.

## 10. Validation inputs

`values`: the dict form of `InvoiceExtractionSchema` (the working copy, `final_values_json`). `ValidationContext`:
```python
@dataclass
class ValidationContext:
    source_kind: str            # digital_pdf | scanned_pdf | image | fallback
    fallback: bool; fallback_reason: str|None
    file_hash: str|None
    grounding: dict[str,str]
    candidates: dict[str,list[dict]]
    pages_read: int; pages_total: int
    ocr_conf: float|None
    partial_text_layer: bool = False
    initial_verdict: str|None = None     # "RED"|"AMBER"|"GREEN" stored at insert, never updated
```

## 11. Rules (`validation_service.py`)

```python
@dataclass(frozen=True)
class Issue:
    code: str; field: str; severity: Literal["red","amber"]; message: str; detail: dict|None=None
    @property
    def id(self) -> str: return f"{self.code}:{self.field}"        # stable key used for acknowledgements
@dataclass
class ValidationResult:
    verdict: Literal["RED","AMBER","GREEN"]; status_label: str      # CRITICAL_HOLD | NEEDS_REVIEW | SAFE_TO_APPROVE
    issues: list[Issue]; duplicates: {"hard": list[dict], "soft": list[dict]}
    computed: {"lines_sum": str|None, "subtotal_used": str|None, "expected_total": str|None}
def evaluate(values: dict, ctx: ValidationContext, ledger: list[dict], *, current_id: str|None,
             today: date, po_threshold: Decimal, stale_days: int) -> ValidationResult
def approve_gate(result, acknowledged: set[str], override_note: str|None, *, initial_verdict: str|None) -> ApproveDecision(allowed, unacked: list[str], needs_override_note: bool, reason: str|None, edited_after_red: bool)
```
All money and totals arithmetic in `evaluate` is wrapped: any `decimal.InvalidOperation` or `ArithmeticError` from `round_money` or the sums is caught per check and becomes a `MONEY_UNREADABLE` issue on the affected field (never an exception to the caller). Numeric strings entering `evaluate` are only trusted if they match `NUM_RE` (14 integer digits, 6 decimals); anything longer is treated as unreadable.

Field keys: `vendor_name vendor_tax_id invoice_number po_number invoice_date due_date currency subtotal tax_amount discount_amount total_amount`, `line_items.<i>` (0-based) and `document`. The UI maps a key to an input element id `f-<key with . replaced by ->`.

Issue catalogue. Every issue requires acknowledgement.

| Code | Field | Sev | Trigger |
|---|---|---|---|
| `DUPLICATE_CONFIRMED` | invoice_number | red | `find_duplicates` hard list non-empty. `detail.matches` lists reason, ledger id, vendor, number, date, total, status |
| `NOT_AN_INVOICE` | document | red | `document_category == "statement_or_other"` |
| `CREDIT_NOTE` | document | amber | category `credit_note`; message "Credit note: not for standard payment" |
| `REQUIRED_MISSING` | vendor_name / invoice_number / invoice_date / total_amount | amber | readability `missing` or no value (for dates only if the date is not ambiguous/unparseable) |
| `REQUIRED_UNCERTAIN` | same | amber | readability `uncertain` with a value present |
| `FIELD_UNCERTAIN` | `vendor_tax_id`, `po_number`, `due_date`, `subtotal`, `tax_amount`, `discount_amount` (any non-required field with a readability) | amber | readability `uncertain` (includes several different tax lines, ambiguous separators, low OCR confidence). Skipped for a date field that already has a `DATE_*` issue, and for a money field that already has a `MONEY_*` issue. GREEN requires none |
| `MONEY_UNREADABLE` | any money field present with data | amber | `read_money` issue "unreadable amount" on a field that has `normalized` or `raw_text`; for `total_amount` only when `raw_text` is present and no number is derivable (a missing total gives only `REQUIRED_MISSING`); also raised when arithmetic raises `InvalidOperation` |
| `MONEY_PRINTED_MISMATCH` | money field | amber | normalized and printed differ at 2 dp |
| `MONEY_AMBIGUOUS_SEPARATOR` | money field | amber | `parse_printed` ambiguous |
| `LINE_UNCERTAIN` | line_items.i | amber | line readability `uncertain` |
| `LINE_MATH` | line_items.i | amber | qty, unit price, line total all present and `abs(round_money(q*p) - total) > 0.02` |
| `LINE_SUM_VS_SUBTOTAL` | subtotal | amber | printed subtotal present, every line has a total, `abs(sum - subtotal) > 0.02` |
| `TOTAL_MISMATCH` | total_amount | amber | `abs((subtotal_used + tax - abs(discount)) - total) > 0.02`, subtotal_used = printed subtotal else line sum else skip the check |
| `TOTAL_COMPETING` | total_amount | amber | `ctx.candidates["total_amount"]` has two or more distinct normalized values. `detail.candidates` is shown in the UI |
| `DATE_AMBIGUOUS` | invoice_date / due_date | amber | `parse_and_check_date` ambiguous flag set, or value null with `raw_text` matching the numeric pattern with both parts <= 12 and differing |
| `DATE_UNPARSEABLE` | date field | amber | error from `parse_and_check_date`, or value null with raw_text present and not ambiguous |
| `DUE_BEFORE_INVOICE` | due_date | amber | both parsed and `due < invoice` |
| `DATE_FUTURE` | invoice_date | amber | `invoice_date > today + 2 days` |
| `DATE_STALE` | invoice_date | amber | `today - invoice_date > stale_days` |
| `PO_MISSING` | po_number | amber | no PO value and total > `po_threshold` (compared in the invoice's own currency, no conversion) |
| `HANDWRITTEN` | document | amber | `has_handwritten_notes` true |
| `POOR_QUALITY` | document | amber | `document_quality == "poor"` |
| `NOT_TEXT_VERIFIABLE` | document | amber | `source_kind` in `scanned_pdf`, `image` |
| `NOT_IN_TEXT_LAYER` | the field | amber | digital and grounding `not_found` for one of the four fields |
| `DUPLICATE_PROBABLE` | invoice_number | amber | soft list non-empty (one issue per soft match, id suffix is not needed: one issue lists all matches) |
| `EXTRACTION_FALLBACK` | document | amber | `ctx.fallback` |
| `PAGES_NOT_READ` | document | amber | `pages_read < pages_total` |
| `PARTIAL_TEXT_LAYER` | document | amber | `ctx.partial_text_layer` (a page of a digital PDF has an image but almost no text) |

Rules and ordering:
- **R1 money**: call `read_money` only when the field has a `normalized` or `raw_text` value. `subtotal` with readability `missing` and no values is skipped (no issue; the line sum is used). `tax_amount` and `discount_amount` always go through `money_or_zero` (absent means 0.00, no issue). `total_amount` with readability `missing` and no values yields only `REQUIRED_MISSING` (never also `MONEY_UNREADABLE`); `MONEY_UNREADABLE` for the total appears only when `raw_text` is present and no number is derivable. An issue string maps to the code by its prefix ("unreadable", "extracted number", "ambiguous separator"). The brief's `read_money` wording "model's number" is changed to "extracted number".
- **R2 line items**: line total = `parse_normalized(line_total_normalized)` falling back to `parse_printed(line_total_raw)`. A line missing quantity or unit price skips `LINE_MATH`.
- **R3 required fields**: one required-field issue per field, at most. If a date field produced a date-specific issue, no `REQUIRED_*` for it.
- **E1 no GREEN on failure**: if `ctx.fallback` or `source_kind != "digital_pdf"` the verdict can't be GREEN: those are already AMBER issues. After computing, a final guard: `if verdict == GREEN and (ctx.fallback or ctx.source_kind != "digital_pdf" or any(g != "verified" for g in grounding for the 4 fields))` append `INTERNAL_GUARD` (document, amber) and set AMBER. Unreachable by construction; unit tested by forcing inconsistent input.
- **Verdict**: any red -> RED; elif any amber -> AMBER; else GREEN.
- **Acknowledgement and approve** (`approve_gate`): GREEN with `initial_verdict != "RED"`: allowed, no acknowledgements. AMBER: allowed iff every issue id is in `acknowledged`. RED: allowed iff every issue id is acknowledged **and** `override_note` stripped length is 10 to 500 (simulated supervisor override; no authentication, README says so). `unacked` is the list of missing ids. Extra ids in `acknowledged` are ignored. The server recomputes the verdict at approval; it never trusts the client.
- **RED cannot be edited away.** `invoices.initial_verdict` and `initial_issue_ids_json` are written once at insert and never updated. If `initial_verdict == "RED"` and the current verdict is below RED (the clerk changed `document_category` or the invoice number, or the matched ledger row changed), `approve_gate` still requires `override_note` of 10 to 500 characters (`needs_override_note=True`, `edited_after_red=True`) in addition to every current issue acknowledged. The snapshot written at approval records `initial_verdict`, `initial_issue_ids`, `edited_after_red: true` and the note. Tests: `test_red_statement_edited_to_invoice_still_needs_override`, `test_red_duplicate_number_edited_still_needs_override`.
- A clerk edit that clears a trigger removes the issue on re-validation (the exception is the RED rule above, which keeps the override requirement). `EXTRACTION_FALLBACK` is never cleared by edits (fallback stays 1), so a fallback document is permanently AMBER and needs an acknowledgement. `NOT_TEXT_VERIFIABLE` likewise.
- `today` is injected; `as_of` for sample rows (section 15) is passed here.

### GREEN reachability for a clean digital invoice
A clean digital PDF with no tax and no discount line: `tax_amount` and `discount_amount` are `missing` and `money_or_zero` returns 0, no issue. A missing `subtotal` (readability `missing`, no values) is skipped by R1, produces no `MONEY_UNREADABLE`, and `subtotal_used` is the line sum, no issue. If neither a subtotal nor line items exist, the total check is skipped. No `FIELD_UNCERTAIN` may be present (a missing optional field is not uncertain). Required fields come from labels or a legal-suffix letterhead (`clear`), grounding is `verified`, PO present or total <= 500, the date is unambiguous, not stale, not future, quality `high`, no ledger match. Generator rule (section 16): GREEN invoices print dates in `DD Mon YYYY`, so no numeric ambiguity can occur. Mandatory regression test: `test_green_reachable_no_tax_no_discount` on raw values, plus end to end on `test_invoices/01_clean_digital.pdf`.

## 12. Duplicate engine
`services/duplicate_service.py` is the brief's code verbatim. Verified by hand: `canon_vendor("Apex Road Works Ltd") == canon_vendor("Apex Roadworks Ltd") == "apexroadworks"` -> `exact`; `"Apex Roadwork Ltd"` -> ratio `2*12/25 = 0.96 >= 0.9` -> `fuzzy` (AMBER); `canon_invoice_no("INV-884I") == canon_invoice_no("INV-8841") == "1nv8841"`; `INV-0042` and `INV-42` both `1nv42`; `INV-8842` differs from `INV-8841`. Tests must confirm these by running the code. The ledger passed in is `database.db.ledger_rows(conn, session_id)` = rows where `session_id IN ('SEED', <visitor>)` with keys `id, vendor_name, vendor_tax_id, invoice_number, invoice_date, total_amount, file_hash, status`. `total` passed to `find_duplicates` is `parse_normalized(total.normalized)` else the `read_money` value. `inv_date` is the parsed date or `None`. Duplicate checks run on upload, sample replay and every `/api/validate`.

## 13. Database (`database/db.py`)

Per-request connection stored on `flask.g`, closed in `teardown_appcontext`. Open with `sqlite3.connect(path, isolation_level=None, timeout=5)` (autocommit mode: Python does not open implicit transactions, so explicit `BEGIN IMMEDIATE` never fails with "cannot start a transaction within a transaction"). Single statements run in autocommit. Multi-statement writes (insert + usage, approve, reject, reset, seed, `usage_try_consume`) use a helper `with tx(conn):` that issues `BEGIN IMMEDIATE`, then `COMMIT`, or `ROLLBACK` on exception. On open: `PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; PRAGMA foreign_keys=ON`; `row_factory = sqlite3.Row`. All SQL uses `?` parameters. The `database/` directory is created if missing. `init_db()` runs `CREATE TABLE IF NOT EXISTS` and `seed()` on every boot (inside `create_app`).

```sql
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY,                 -- uuid4 hex
  session_id TEXT NOT NULL,            -- visitor id or 'SEED'
  file_hash TEXT,
  vendor_name TEXT, vendor_tax_id TEXT, invoice_number TEXT,
  invoice_date TEXT,                   -- ISO or NULL
  total_amount TEXT,                   -- normalized string or NULL
  currency TEXT,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','paid')),
  verdict TEXT CHECK (verdict IN ('RED','AMBER','GREEN')),          -- latest, overwritten on each validate
  initial_verdict TEXT CHECK (initial_verdict IN ('RED','AMBER','GREEN')),  -- written once at insert, never updated
  initial_issue_ids_json TEXT,                                        -- JSON list, written once at insert
  model_used TEXT,                     -- engine id
  raw_ai_json TEXT,                    -- untouched extractor output
  final_values_json TEXT,              -- working copy, updated on each validate
  edit_diff_json TEXT,                 -- written on approve
  validation_snapshot_json TEXT,       -- latest result; on approve includes acknowledged ids
  override_note TEXT, reject_reason TEXT, reviewer_name TEXT,
  source_kind TEXT, fallback INTEGER NOT NULL DEFAULT 0, fallback_reason TEXT,
  replayed INTEGER NOT NULL DEFAULT 0, as_of TEXT,   -- as_of: ISO date used as "today" for sample rows, else NULL
  candidates_json TEXT, doc_text TEXT, page_count INTEGER,
  created_at TEXT NOT NULL, approved_at TEXT,
  file_path TEXT, preview_paths TEXT   -- JSON list of file names inside UPLOAD_DIR
);
CREATE INDEX IF NOT EXISTS ix_inv_session ON invoices(session_id);
CREATE TABLE IF NOT EXISTS extraction_cache (
  file_hash TEXT NOT NULL, engine_id TEXT NOT NULL, json TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (file_hash, engine_id));
CREATE TABLE IF NOT EXISTS daily_usage (day TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS session_usage (session_id TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0);
```
Timestamps are UTC ISO-8601 with `Z`. Money and dates in the ledger columns are normalized text (`"1368.00"`, `"2026-03-14"`). Columns `vendor_name ... total_amount, currency` are refreshed from the values on every validate, so duplicate checks see clerk edits.

Seed (delete rows with `session_id='SEED'`, then insert; `status='paid'`, `verdict='GREEN'`, `file_hash=NULL`, all read-only because no route accepts a SEED id):
1. Apex Roadworks Ltd, tax id `GB 123 4567 89`, `INV-8841`, `2026-03-14`, `1368.00`, GBP.
2. Northgate Office Supplies Ltd, `GB 987 6543 21`, `INV-20931`, `2026-03-02`, `482.50`, GBP.
3. Civic Print & Signage Ltd, `GB 555 0101 77`, `INV-7714`, `2026-02-20`, `2210.40`, GBP.
Test invoices must avoid colliding with these in a way not intended (vendor names, amounts in section 16).

Repository functions: `insert_invoice(conn, row: dict)`, `get_invoice(conn, id, session_id)` (returns `None` unless `session_id` matches; SEED is never returned), `update_working(conn, id, values, result, ctx_json)`, `ledger_rows(conn, session_id)`, `cache_get/cache_put`, `approve(conn, id, ...)`, `reject(conn, id, ...)`, `delete_session(conn, session_id) -> (rows, files)`, `usage_*` (Gemini only). Approve and reject run inside `with tx(conn):`, re-read the row, and require `status='pending'` (otherwise `409 NOT_PENDING`). Cache JSON is `raw_ai_json`; cache hits are stored per file hash and contain no session data.

## 14. Sessions, rate limiting, security
- `before_request`: `had = "sid" in session`; if not, `session["sid"] = uuid4().hex`. Flask signed cookie: `SESSION_COOKIE_SAMESITE="Lax"`, `HTTPONLY=True`, `SECURE` true when `request.is_secure`/Render (`SESSION_COOKIE_SECURE = cfg.TRUST_PROXY`), non-permanent. `SECRET_KEY` from env; without it a random per-boot key logs a WARNING (sessions reset on restart).
- `GET /api/session` returns `{"cookie_ok": had}`. `static/app.js` calls it after page load; `false` shows a banner "Cookies are blocked. Your ledger will not persist. Enable cookies for this site." There is no `NO_SESSION` error: `before_request` always creates a session, so a first POST without a prior GET simply gets a new empty session (its invoice ids will 404). Test clients should `GET /` first to carry the cookie.
- Ownership: all invoice routes look up by `(id, session_id)`; not found or foreign -> `404 NOT_FOUND` (no information leak). Ids must match `^[0-9a-f]{32}$` else 404.
- Rate limit: in-memory per-IP deque of timestamps, lock-protected; upload and sample POSTs use `UPLOAD_RATE_PER_MIN`, other POSTs `WRITE_RATE_PER_MIN`. Exceeded -> 429 `RATE_LIMITED` with `Retry-After`. State is per-process and lost on restart (acceptable, one worker).
- CSRF: cookie is `SameSite=Lax` (cross-site POSTs carry no cookie). `Content-Type: application/json` is required (415 `BAD_CONTENT_TYPE` otherwise) only on `POST /api/validate`, `POST /api/invoices/<id>/approve` and `POST /api/invoices/<id>/reject`. `POST /api/upload` is `multipart/form-data`; `POST /api/samples/<key>` and `POST /api/reset` take no body and no content-type check. Custom-header protection is not added (SameSite=Lax is the control; stated in README).
- Headers: `X-Content-Type-Options: nosniff` on every response; previews via `send_from_directory(UPLOAD_DIR, name)` after ownership check, `mimetype="image/png"`; the original file is not served. Jinja autoescape on; JS writes with `textContent` or `.value`, never `innerHTML` with extracted text.
- Logging: standard `logging`, INFO. Never log extracted field values or file contents; log invoice id, session id prefix (8 chars), engine id, durations, error codes.

## 15. API (all JSON; errors share one shape)

Error shape: `{"error": {"code": "<CODE>", "message": "<human text>", "fields": {"<key>": "<msg>"}?}}`. Handlers for 404, 405, 413, 429 and unexpected 500 return this shape for `/api/*` paths (500 logs the traceback at ERROR; body code `INTERNAL`).

`InvoiceState` (returned by upload, sample, GET invoice, validate):
```json
{
  "id": "...", "status": "pending|approved|rejected", "verdict": "GREEN|AMBER|RED",
  "status_label": "SAFE_TO_APPROVE|NEEDS_REVIEW|CRITICAL_HOLD",
  "engine": "local-rules-v1+rapidocr-1.4.4", "replayed": false, "recorded_label": null,
  "source_kind": "digital_pdf|scanned_pdf|image|fallback", "fallback": false, "fallback_reason": null,
  "as_of": null,
  "page_urls": ["/files/<id>/1.png"],
  "values": { ...InvoiceExtractionSchema dict (working copy)... },
  "candidates": {"total_amount": [...]},
  "grounding": {"vendor_name":"verified","invoice_number":"verified","invoice_date":"verified","total_amount":"verified"},
  "issues": [{"id":"PO_MISSING:po_number","code":"PO_MISSING","field":"po_number","severity":"amber","message":"...","detail":null}],
  "duplicates": {"hard": [], "soft": []},
  "computed": {"lines_sum":"1260.00","subtotal_used":"1260.00","expected_total":"1260.00"},
  "initial_verdict": "AMBER",
  "approve": {"allowed": false, "unacked": ["..."], "needs_override_note": false, "edited_after_red": false}
}
```
Routes:

| Route | Request | Success | Errors |
|---|---|---|---|
| `GET /` | | index HTML (visitor ledger, SEED rows shown in a separate "Already paid (demo seed)" table) | |
| `GET /review/<id>` | | review HTML | 404 |
| `GET /files/<id>/<n>.png` | n 1..5 | PNG | 404 |
| `GET /healthz` | | `{"ok":true}` (no DB write) | |
| `GET /api/session` | | `{"cookie_ok":bool}` | |
| `POST /api/upload` | multipart field `file` | 201 `InvoiceState` | 400 `NO_FILE`/`EMPTY_FILE`, 413 `TOO_LARGE`, 415 `HEIC_UNSUPPORTED`/`UNSUPPORTED_TYPE`, 422 `TOO_MANY_PAGES`, 429 |
| `POST /api/samples/<key>` | no body; key in `clean`,`duplicate`,`math_eu`,`photo` | 201 `InvoiceState` with `replayed:true`, `recorded_label:"Recorded extraction (rules evaluated live)"` | 404 `UNKNOWN_SAMPLE`, 429 |
| `GET /api/invoices/<id>` | | `InvoiceState` | 404 |
| `POST /api/validate` | `{"invoice_id":str,"edits":{...}?,"acknowledged":[ids]?}` | 200 `InvoiceState` (edits persisted to `final_values_json`) | 400 `BAD_JSON`, 404, 409 `NOT_PENDING`, 422 `INVALID_EDIT` with `fields` |
| `POST /api/invoices/<id>/approve` | `{"reviewer_name":str,"acknowledged":[ids],"override_note":str?}` | 200 `{"status":"approved","verdict":..,"approved_at":..,"export_url":..}` | 400 `REVIEWER_REQUIRED`, 404, 409 `NOT_PENDING`, 409 `ISSUES_NOT_ACKNOWLEDGED` (`detail.unacked`), 422 `OVERRIDE_NOTE_REQUIRED` |
| `POST /api/invoices/<id>/reject` | `{"reviewer_name":str?,"reason":str?}` | 200 `{"status":"rejected"}` | 404, 409 `NOT_PENDING` |
| `GET /api/invoices/<id>/export` | | attachment `invoice-<id>.json` | 404, 409 `NOT_APPROVED` |
| `POST /api/reset` | no body | 200 `{"deleted": n}` | |

`/api/validate` request details:
- `edits` partial schema-shaped object containing **only the fields the clerk changed** (the client sends one field per call, section 15.1). The server additionally ignores any edit whose submitted value equals the current `value` (text, date) or `normalized` (money) or the current list (line items): the field keeps its original `raw_text`, `readability`, `source_quote`. Any key not listed below is ignored (422 only for malformed listed keys). A genuinely changed field is marked in `final_values_json._edited[<key>] = true` (the `_edited` key is stripped before pydantic validation and never exported inside `values`).
  - Text fields (`vendor_name vendor_tax_id invoice_number po_number`): `{"value": str}`, at most 200 chars after strip. Empty -> field becomes `missing` with null value/raw. Otherwise `value = raw_text = text`, `readability="clear"`, `source_quote` null.
  - Date fields (`invoice_date due_date`): `{"value": "YYYY-MM-DD"}` or empty; must pass `datetime.strptime`; `raw_text` = the same ISO string (an edited date is unambiguous by construction), `clear`. Grounding of an edited date uses the rendered-form candidates in section 9.
  - Money fields (`subtotal tax_amount discount_amount total_amount`): `{"normalized": str}`, must match `NUM_RE` (`^-?\d{1,14}(\.\d{1,6})?$`). Empty -> `missing`. `raw_text` = the same string. Grounding uses the candidates in section 9.
  - `currency`: `^[A-Z]{3}$` or empty (null).
  - `line_items`: list of at most 100 objects `{description (1..200 chars), quantity?, unit_price?, line_total_normalized?}` where numeric strings match `NUM_RE`; replaces the list; `line_total_raw` = normalized; `readability="clear"`.
  - `has_handwritten_notes`: boolean.
  - `document_category`: one of the three literals (clerk can correct a mislabelled document); `document_type_label` is kept.
  Failure: 422 `INVALID_EDIT`, nothing persisted, `fields` maps each bad key to a message.
- Each validate re-runs grounding from `doc_text`, the duplicate pass with `current_id=id`, and the full rules with `today = as_of or date.today()`.
- `acknowledged` (optional): list of at most 100 strings, each at most 80 chars (else 422 `INVALID_EDIT` with `fields.acknowledged`). It is only used to fill the `approve` block of the response; acknowledgements are persisted at approval only. The same limits apply to the approve route.
- `override_note` is optional on validate and, if sent, is used only to fill `approve.allowed`.

Approve procedure: load row (pending), recompute `evaluate` from stored values, `approve_gate(..., initial_verdict=row.initial_verdict)`; on failure return the error above (`OVERRIDE_NOTE_REQUIRED` when `needs_override_note` and the note is missing or outside 10 to 500 characters, which covers both a current RED and an edited-after-RED invoice). On success in one transaction write `status='approved'`, `approved_at`, `reviewer_name` (1..80 chars, stripped), `override_note`, `edit_diff_json` = `{field_key: {"before": ..., "after": ...}}` comparing the schema-shaped `raw_ai_json.schema` with the final values at the leaf level (`value` for text fields, `normalized` for money, `line_items` as a whole list, flags, category, currency); fields that differ only in `readability`/`raw_text` after an edit are shown under their key anyway. `validation_snapshot_json` = `{"verdict","status_label","initial_verdict","initial_issue_ids":[...],"edited_after_red":bool,"issues":[...],"acknowledged":[ids actually required],"override_note_present":bool,"as_of":..}`. Reject: `reason` at most 500 chars into `reject_reason`; the row then stops blocking duplicates.

Export JSON: `{"export_version":1,"invoice_id","status","verdict","engine_id","reviewer_name","approved_at","override_note","source":{"file_hash","source_kind","replayed"},"values":<final values>,"edit_diff":{...},"validation_snapshot":{...},"notice":"This tool does not trigger payment."}`.

Reset: delete the visitor's rows, their upload files (best effort, failures logged at WARNING), and `session_usage`. SEED and `extraction_cache` are untouched.

Sample replay (`sample_service.replay(key, session_id)`): `test_invoices/recordings/<NN>.json` produced by `tools/record_samples.py` (a real `LocalExtractor` run over the generated sample file; never hand-written; if any were hand-written the label must read "synthetic fixture"). Recording: `{"recorded_label","engine_id","generated_on","file","file_hash","source_kind","page_count","doc_text","raw_ai_json"}`. Replay copies the sample file into `UPLOAD_DIR` under a new uuid name, renders previews (no OCR), inserts a row with `replayed=1`, `as_of = generated_on`, the **real file hash** (so a second click of the same sample is a hard duplicate and turns RED, and `duplicate` is RED on the first click through the seeded Apex INV-8841), then runs grounding and the live rules. Mapping: `clean`->01, `duplicate`->02a, `math_eu`->05, `photo`->06. Why `as_of`: the sample dates are fixed at generation and would become stale after `STALE_DAYS`, which would silently change a clean sample from GREEN to AMBER. The review page shows "Evaluated as of <date> (recorded sample)". Missing recording file or sample file -> 500 `SAMPLE_UNAVAILABLE` logged at ERROR.

### 15.1 UI and client behaviour (`templates/*.html`, `static/app.js`, `static/review.js`)
Insert paths (upload and sample replay) both set `initial_verdict` and `initial_issue_ids_json` from the first `evaluate` result.

Index page (`app.js`):
- Drag-and-drop zone plus a file input. On submit: disable the zone, show the "Reading invoice..." spinner, `fetch("/api/upload", {method:"POST", body: FormData})`. 201 -> `location = "/review/" + id`. Any error JSON -> show `error.message` in a dismissible alert and re-enable the zone. Network failure -> "Could not reach the server. It may be waking up (about a minute on the free host). Try again."
- Sample buttons call `POST /api/samples/<key>` with the same spinner; the response redirects to the review page.
- "Reset my demo session" asks `confirm(...)`, then `POST /api/reset`, then reloads.
- Banners (static text in `base.html`): free-host sleep (about a minute to wake after 15 minutes idle) and ephemeral storage reset; plus the cookie banner from `/api/session`.

Review page (`review.js`):
1. Layout: left column page images (`page_urls`), right column verdict banner, issue list, fields, line items, handwritten checkbox, reviewer name, override note, Approve/Reject. Initial state is rendered server-side from `InvoiceState` embedded as JSON in a `<script type="application/json">` tag (autoescaped), and `review.js` re-renders from each `/api/validate` response.
2. Editing: each input sends `POST /api/validate` on `change`, debounced 400 ms, with `{"invoice_id", "edits": {<only that field>}, "acknowledged": [...], "override_note": "..."}`. Line items are one field: any change in the table sends the whole `line_items` list. Pending calls are serialised (the next waits for the previous). A 422 response marks the input with `is-invalid` and shows `fields[key]`; the old value stays in the input. Any other error shows an alert; the page keeps the last good state.
3. Acknowledgements: the client keeps `acknowledged` as a `Set` of issue ids. After each response it drops ids that are not in the latest `issues`, so a cleared issue disappears and a re-appearing issue needs a fresh tick. Each issue has a tick-box labelled "I have checked this".
4. Reviewer name: a required text input (1..80 chars) directly above the Approve button.
5. RED handling: the override textarea is shown when `approve.needs_override_note` is true (current RED or `edited_after_red`). Approve is enabled only when `approve.allowed` is true on the last response and, if the textarea is visible, its trimmed length is 10 to 500, and the reviewer name is filled.
6. Click on an issue scrolls to and highlights the element `#f-<field key>` (dots in keys replaced by `-`, e.g. `f-line_items-1`); the field input gets a red or amber outline per severity. `document`-level issues scroll to the verdict banner.
7. Grounding badges next to the four required fields: "Verified in PDF text layer" (green), "Not found in text layer" (amber), "Not text-verifiable (scan/photo)" (grey), with the independence tooltip from section 9. `recorded_label` is shown as a badge on replayed samples. Candidates for competing totals are listed under the total field.
8. Handwritten checkbox: "Clerk: mark handwritten notes present", sends `{"edits": {"has_handwritten_notes": true}}`.
9. Approve sends `POST /api/invoices/<id>/approve` with `{reviewer_name, acknowledged, override_note}`; success shows the audit summary and an "Export JSON" link; 409/422 errors show their message and, for `ISSUES_NOT_ACKNOWLEDGED`, highlight the unacknowledged boxes. After approve or reject the inputs are disabled.
10. All extracted text goes in via `textContent` or `.value`; no `innerHTML` with extracted text.

## 16. Test invoices and expected verdicts

`tools/generate_test_invoices.py --today 2026-11-28 --out test_invoices` (default `--today` = real today). Deterministic: reportlab `Canvas(invariant=1)` so PDF bytes are stable (02b equals 01 byte for byte), Pillow degradation with `random.Random(1234)`. It writes the files, `<id>.expected.json`, and `manifest.json` (`generated_on`, ordered list `{id,file,expected,prior:[ids],source}`). Generated files are committed so deployment and samples do not need reportlab. All dates are `today - k` days (`k` per invoice, inside 180 days). Date print format: `DD Mon YYYY` for GREEN candidates (01, 04) and 09; numeric `DD.MM.YYYY` with a day >= 13 for 05; 08b searches backwards from `today-5` for the first date with day and month both <= 12 and different, printed `DD/MM/YYYY`.

`expected.json`: `{"id","file","source":"digital|synthetic_scan","document_category","fields":{vendor_name,vendor_tax_id,invoice_number,po_number,invoice_date,due_date,currency,subtotal,tax_amount,discount_amount,total_amount (strings or null)},"line_items":[{description,quantity,unit_price,line_total}],"has_handwritten_notes":bool,"verdict":"GREEN|AMBER|RED","expected_codes":[...],"prior":[ids],"known_hard":bool,"notes":str}`.

| ID | File and source | Content | Expected verdict | Expected codes (at least) |
|---|---|---|---|---|
| 01 | `01_clean_digital.pdf`, digital | Brightwater Stationery Ltd, `INV-5001`, PO-4471, GBP, 2 lines, `Subtotal` = `Total Due GBP 1,260.00`, no VAT line, no discount | GREEN | none |
| 02a | `02a_duplicate_retyped.pdf`, digital | "Apex Road Works Ltd", `INV-8841`, total 1,368.00, PO present, balanced | RED | `DUPLICATE_CONFIRMED` |
| 02b | `02b_same_file.pdf` = bytes of 01, prior `["01"]` | identical to 01 | RED | `DUPLICATE_CONFIRMED` (same file hash) |
| 03 | `03_lookalike.pdf`, digital | "Apex Roadworks Ltd", `INV-884I`, balanced | RED | `DUPLICATE_CONFIRMED` |
| 04 | `04_consecutive.pdf`, digital | Apex Roadworks Ltd, tax id as seed, `INV-8842`, total 912.00, PO present, balanced, `DD Mon YYYY` | GREEN | none (false-positive guard) |
| 05 | `05_eu_format.pdf`, digital | Kessler Bauservice GmbH, EUR, `1.140,00`, lines 2 x 250,00 = 500,00 and 1 x 540,00 = 540,00 (sum 1.040,00), subtotal and total 1.140,00, PO present | AMBER | `LINE_SUM_VS_SUBTOTAL` |
| 06 | `06_phone_photo.jpg`, synthetic_scan | Harlow Plumbing Supplies Ltd; rendered from a PDF page, rotated 3 degrees, Gaussian blur, heavier blur on the VAT figure, JPEG quality 55, 120 dpi | AMBER | `NOT_TEXT_VERIFIABLE` (plus whatever OCR gets wrong) |
| 07 | `07_handwritten.png`, synthetic_scan | total 800.00 (> 500), no PO, hand-drawn jittered strokes near the total as a "discount" note (`has_handwritten_notes: true` in expected) | AMBER | `NOT_TEXT_VERIFIABLE`, `PO_MISSING` |
| 08a | `08a_statement.pdf`, digital | "Statement of Account", Meridian Utilities Ltd | RED | `NOT_AN_INVOICE` |
| 08b | `08b_ambiguous_date.pdf`, digital | otherwise clean, date `03/04/<year>`-style (per the search rule) | AMBER | `DATE_AMBIGUOUS` |
| 09 | `09_competing_totals.pdf`, digital, `known_hard` | subtotal 920.00, VAT 20% 184.00, `Invoice total 1,104.00`, `Balance brought forward 2,310.00`, `Amount due 3,414.00` | AMBER | `TOTAL_COMPETING`, `TOTAL_MISMATCH`. Expected `total_amount` = `1104.00`; the parser keeps tier 1 `3414.00`, so eval reports one honest field error here |

06 and 07 are synthetic placeholders; the log must say so and tell the user to replace them with real phone photos. `has_handwritten_notes` in 07 is a known miss (never auto-detected) and eval reports it under "known limitations", not as a bug.

## 17. eval.py

`python eval.py [--engine local|gemini] [--runs 3] [--no-cache] [--only 01,05] [--out docs/eval_results.md] [--json PATH]`. Defaults: engine `local`, runs 3. `--no-cache` skips `extraction_cache` entirely (eval uses an in-memory SQLite DB, so by default it has an empty cache anyway; the flag is still honoured and printed in the header). `--engine gemini` requires `GEMINI_API_KEY`, otherwise exits 2 with a clear message; `--models` is not built (gemini model comes from `GEMINI_MODEL`).

Per invoice and per run: a fresh in-memory DB, `init_db()` + seed, insert each `prior` invoice as a pending ledger row built from its expected values and file hash, then `prepare` + `extract` + `compute_grounding` + `evaluate(today = manifest.generated_on)`. The OCR engine is loaded once per process.

Scoring:
- Fields (11 scalars + `line_items`): text fields compare after NFKC, casefold, whitespace removal; money fields compare `Decimal`; dates compare ISO; line items match when counts equal and every row's description (normalized as text), quantity, unit price and total match. `null` expected equals null/missing actual.
- Verdict match (`actual == expected.verdict`) and codes check (`expected_codes ⊆ actual codes`).
- Consistency: the sorted-key JSON of `schema` plus `candidates` is hashed per run; "deterministic" is yes only when all runs match; verdicts and issue ids must also match. Expected result for the local engine: yes. For the Gemini engine consistency may differ and is reported as measured.
- Output Markdown: header (engine id, runs, cache flag, `as_of`), summary table (`id | source | fields correct/12 | verdict expected | verdict actual | match | codes ok | deterministic`), field-level mismatch list (`id, field, expected, actual, raw_text, readability, ocr conf`), known-limitations list, totals (`fields correct %`, `verdicts matched n/N`). Exit code 0 normally; 1 if a verdict mismatch occurs on an invoice not marked `known_hard`; 2 for usage errors. The output is what `docs/VERIFICATION_LOG.md` is built from; the log must not state any result the eval did not produce.

## 18. Failure and fallback matrix

| Operation | Condition | Class | Caller receives | Log |
|---|---|---|---|---|
| Upload gate | empty/oversize/HEIC/unknown type/over 5 pages | recoverable, user fix | 4xx JSON error | INFO |
| PDF open | corrupt/encrypted | recoverable | 201, fallback AMBER form, `fallback_reason` | WARNING |
| Image decode | corrupt, decompression bomb | recoverable | 201, fallback AMBER form | WARNING |
| OCR | lock wait exceeded, engine exception, import error, deadline | recoverable | 201, fallback AMBER form (or partial pages with `PAGES_NOT_READ`) | WARNING for busy/timeout, ERROR for exception |
| Parser | nothing recognised | recoverable | 201, fallback AMBER form | INFO |
| Parser | unexpected exception | recoverable | 201, fallback AMBER form | ERROR with traceback |
| Gemini engine | cap reached, 3 failed attempts | recoverable | fallback with `ENGINE_CAP`/`ENGINE_ERROR` | WARNING |
| Cache read/write | sqlite error | recoverable | ignored, extraction continues | WARNING |
| Preview render | exception | recoverable | review page says "Preview unavailable" | WARNING |
| DB write (insert, approve) | `sqlite3.OperationalError` (locked after 5 s) | fatal for the request | 500 `INTERNAL`; clerk retries | ERROR |
| Approve | not pending / unacked / no note | recoverable | 409 or 422 | INFO |
| Sample replay | missing recording | fatal for the request | 500 `SAMPLE_UNAVAILABLE` | ERROR |
| Any route | unexpected exception | fatal for the request | 500 JSON `INTERNAL`, never a stack trace | ERROR |

A failure never yields GREEN (rule E1). The review page for a fallback invoice shows the empty editable form with the reason. Cold start on Render free: the first request after 15 min idle takes about a minute; OCR model loads lazily on the first scan or photo (about 0.9 s measured locally). UI banner and README state both and the ephemeral storage reset.

## 19. Testing plan

Additional tests required by the design review: `test_money_re_ocr_tokens` (`TotalDueGBP1,368.00`, `EUR1.140,00`, `INV8841`, 20-digit run), `test_role_classification` (section 8.9 pinned labels), `test_tax_id_rules`, `test_green_missing_subtotal`, `test_missing_total_only_required_missing`, `test_field_uncertain_tax_is_amber`, `test_long_numeric_strings_do_not_crash` (validate and evaluate with 40-digit values), `test_image_prepare_is_serialised` (two threads call prepare; the observed concurrent decode count never exceeds 1), `test_tax_id_merged_cells`, `test_image_pixel_guard` (a 9000x9000 PNG and a 25.1 MP image are `CORRUPT_FILE`; a 6500x6500 JPEG-sized image in the 1x-2x range is also rejected), `test_pdf_huge_mediabox` (100 inch page -> `CORRUPT_FILE`; 50 inch page renders with long side at most `MAX_RENDER_SIDE_PX`), `test_encrypted_pdf_maps_to_encrypted`, `test_truncated_ocr_not_cached` (fake extractor with `pages_read < pages_total`), `test_get_extractor_selection` (engine `gemini` without key returns local), `test_gemini_caps_and_retry` (mocked), `test_partial_text_layer`, `test_edit_unchanged_field_keeps_raw_text`, `test_grounding_after_edit_date/money`, `test_red_*_edited_still_needs_override`, `test_upload_file_cap`, and `tests/test_ocr_coords.py` (section 8.14). A concurrent `/healthz` check during an OCR run is a manual verification item recorded in VERIFICATION_LOG (whether threads stay responsive is UNVERIFIED until run).

Unit tests (pure, fast): `tests/test_parsers.py` (every brief case, `money_or_zero`, quantity `0.125`, ROUND_HALF_UP, ambiguity), `test_duplicates.py` (all brief cases plus soft within/beyond 14 days, rejected ignored, self excluded), `test_validation.py` (each code, GREEN regression, scan cannot be GREEN, fallback cannot be GREEN, guard, approve_gate for GREEN/AMBER/RED, `today` injected), `test_layout.py` (line grouping with synthetic words and tilted boxes, deskew, space-less labels), `test_local_parser.py` (parser on hand-built `Line` lists: labels with dropped spaces, header-over-value, competing totals, ambiguous date, EU numbers, tier choice, discount sign, multiple tax lines, title full-match, regex fallback line items), `test_grounding.py`, `test_gemini_extractor.py` (mocked client: retry 1/2/4 s with sleep patched, caps, schema parse failure -> fallback).
Integration tests (reportlab dev dependency, temp dir): generate the test invoices once per session fixture with `--today 2026-11-28`; `LocalExtractor` on each digital PDF compared with expected; end-to-end 01 reaches GREEN; 02a/03 RED; 04 GREEN; 05/08b/09 AMBER; `test_app.py` with Flask test client and a temp DB: upload fallback (corrupt bytes -> 201 fallback AMBER), HEIC 415, oversize 413, too many pages 422, sample replay twice -> second RED, `/api/validate` edit clears issue, invalid edit 422, approve without acks 409, approve with acks 200, export before/after approval, reject, reset deletes only own rows, session isolation (second client sees SEED but not first client's rows), rate limit 429. OCR-dependent tests (06, 07) are marked `@pytest.mark.ocr` and run in the normal suite (RapidOCR is a hard dependency); they assert verdict AMBER and that the extraction returned without error, not exact text. Mark them skippable with `-m "not ocr"`.

## 20. Resolved ambiguities and departures from the brief (log in DECISIONS.md)

1. `candidates` is carried beside the schema (the schema is fixed), inside `raw_ai_json` and the DB `candidates_json`.
2. Ambiguous numeric dates: `value=None`, `raw_text` kept, `uncertain`, reported as `DATE_AMBIGUOUS` (brief's rules need the raw text for the check).
3. `read_money` message "model's number" becomes "extracted number" (engine-neutral).
4. Quantity uses its own parser, because `parse_printed("0.125")` reports ambiguous.
5. Discount sign is preserved and `abs()` is applied in rules.
6. OCR limited to `OCR_MAX_PAGES=3` and an `OCR_DEADLINE_SECONDS=60` absolute budget (0.1 CPU risk in research section 1); the brief's 5-page limit still applies to the upload gate.
7. `as_of` date on sample rows so recorded samples don't expire; real uploads use the real date.
8. A lone `$` leaves `currency` null.
9. Fallback rows are permanently AMBER even after the clerk types values; scans stay AMBER after edits.
10. Hard-coded GREEN-safe date print format in the generator; GREEN needs unambiguous dates.
11. Expected total for 09 is the invoice total, and the parser's choice of `Amount due` is documented as a real error.
12. `INVOICE`-titled documents with a "Statement" inside body text do not trigger RED (full-line title match).
13. HTTP 201 on upload even for fallback; `fallback` flag in the body (also for sample replay).
14. Reviewer name is required to approve and optional to reject.
15. Currency symbols (`£ € ₹ Rs`) are mapped to ISO codes; the brief says "if printed". Logged as an inference.
16. `initial_verdict` and `initial_issue_ids_json` columns; a RED document still needs the override note after the clerk edits the trigger away.
17. Added issue codes `FIELD_UNCERTAIN` and `PARTIAL_TEXT_LAYER`; `FIELD_UNCERTAIN` makes uncertain optional fields AMBER.
18. `NUM_RE` (14 integer digits, 6 decimals) caps every number; `NORM_RE` from the brief stays for reading stored values.
19. Image and PDF render sizes are bounded before decoding or rendering (section 5); `OCR_DEADLINE_SECONDS` is 60 and absolute from request start.
20. Render pins: `PYTHON_VERSION=3.12.1`, opencv swap as an explicit build command, `==` pins in `requirements.txt`.
21. Truncated OCR results are not cached.
22. `MAX_STORED_FILES=200` disk cap.
23. Encryption: only `doc.needs_pass` truthy maps to `ENCRYPTED_PDF`; `is_encrypted` alone is ignored (departs from research.md section 2, which treated either as fallback), because owner-password-only PDFs open and read normally.
24. Image memory: `MAX_IMAGE_PIXELS` 25 MP, JPEG `draft()`, image decode serialised with a semaphore.

## 21. Not built (go to README "next steps")
Second-read agreement for scans (GREEN on scans), supervisor modal, CSV export, keep-alive pinger, live Gemini validation (UNVERIFIED, mocked only), automatic handwriting detection, global ledger across clerks, multi-currency PO threshold, multiple tax-line summing.

## 22. Unverified assumptions (carried into README Known limits and the final report)
- gunicorn `--timeout 120` with `--threads 4` (`gthread` worker) is a worker heartbeat, not a per-request limit; Render's proxy request limit is undocumented here. Request time is bounded by `OCR_DEADLINE_SECONDS`, not by these.
- OCR speed and total memory on Render (0.1 CPU, 512 MB) with Flask, PyMuPDF and OCR together are UNMEASURED.
- `onnxruntime` releasing the GIL during inference (threads stay responsive) is untested until a concurrent `/healthz` check is run.
- Peak memory when one request's OCR overlaps another's image prepare (serialised prepare, 25 MP cap, JPEG draft) is UNMEASURED on Render.
- Whether `pip install pymupdf` pulls `pymupdf4llm`/`pymupdf-layout`: settled at pinning time.
- `gemini-3.8-flash` model ID and the whole Gemini engine: UNVERIFIED, mocked tests only.

## 23. Responses to the design review (`.agents/tasks/design-review.md`)
All 26 findings of the first review are addressed; none is backlogged or ignored. Second-review responses are at the end of this section.
1. Addressed: `PYTHON_VERSION=3.12.1`, exact `render.yaml` with uninstall then force-reinstall headless build command, `==` pinning rule (sections 1, 3).
2. Addressed: pixel check before decode, warning turned into error, PDF dpi computed from `page.rect` before rendering, 60 inch cap, `MAX_RENDER_SIDE_PX` (section 5).
3. Addressed: R1 rewritten; missing subtotal skipped, missing total gives only `REQUIRED_MISSING` (section 11).
4. Addressed: `MONEY_RE` preceding-character rule now allows currency codes and `%`, rejects `INV8841`; tests pinned (8.1).
5. Addressed: edits apply only when the value changed; grounding of edited dates and money tries rendered forms (sections 9, 15).
6. Addressed: `initial_verdict` stored once; override note still required after an edit clears RED (sections 11, 13, 15).
7. Addressed: total tiers 1 and 2 before tax, anchored patterns, `(?<![a-z])total(?![a-z])` for tier 3, bare `less` removed (8.9).
8. Addressed: `FIELD_UNCERTAIN` (section 11).
9. Addressed: explicit order of operations; tier 3 never ends or classifies inside the body (8.9, 8.10).
10. Addressed: 201 everywhere (section 6).
11. Addressed: single `parse_document(lines, *, ocr, document_quality)` signature, `LocalExtractor` owns quality (sections 2, 8, 8.13).
12. Addressed: section 6.1 (selection, caps, retry, errors, input, parse failure).
13. Addressed: absolute deadline from request start including lock wait, worst case stated, truncated results not cached (sections 3, 6, 8.13, 8.14). The gunicorn and proxy limits are listed as unverified in section 22.
14. Addressed: `NUM_RE`, wrapped arithmetic (sections 8.1, 11, 15).
15. Addressed: tax-id pattern rewritten with tests (8.4).
16. Addressed: section 15.1.
17. Addressed (section 11 sentence). 18. Addressed (section 5 mapping). 19. Addressed (section 5 magic). 20. Addressed: `NO_SESSION` removed (section 14). 21. Addressed: section 20 item 15 and 8.8. 22. Addressed: section 4. 23. Addressed: `isolation_level=None` plus `tx()` helper (section 13). 24. Addressed: dependency list (section 2). 25. Addressed: `PARTIAL_TEXT_LAYER` (sections 5, 11). 26. Addressed: messages table (section 6), `y1` reference (8.1), SRI (section 1), ack list limits (section 15), content-type scope (section 14), file cap (sections 3, 6).

**Second review (6 findings), all addressed:**
1. Addressed: MAX_IMAGE_PIXELS 25000000, JPEG draft(), BoundedSemaphore(1) around decode and resize in document_service.prepare; tests 	est_image_prepare_is_serialised and the 25 MP case in 	est_image_pixel_guard (sections 3, 5, 19, 22).
2. Addressed: tax-id token is trimmed at the first label word or trailing alphabetic word instead of rejected; length text now 5 to 20 further characters; pinned test added (8.4).
3. Addressed: box coordinates stated as input-image coordinates, conditional rescale branch and section 22 bullet removed; 	est_ocr_coords.py kept as a regression pin (8.14, 22).
4. Addressed: 	ypes.Part.from_bytes(data=png, mime_type="image/png") (6.1).
5. Addressed: LOCAL_ENGINE_ID carries +s{OCR_MAX_SIDE_LEN}-t{OCR_CONF_THRESHOLD}-p{OCR_MAX_PAGES} (section 4).
6. Addressed: needs_pass-only encryption handling recorded as item 23 in section 20.
