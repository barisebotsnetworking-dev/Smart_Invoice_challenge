# Research notes (research + skeleton phase)

Machine: Windows, Python 3.12.1, project `.venv`. All "measured" numbers below come from real runs on this machine (scripts: `tools/smoke_ocr.py`, `tools/smoke_ocr_page.py`). Anything not measured is marked UNMEASURED.

## 1. RapidOCR

**Package.** `rapidocr-onnxruntime` 1.4.4 installs from a plain `pip install` on Python 3.12.1 (Windows, wheels only, no OS binaries, no Tesseract, no torch). An older PyPI page lists the 1.3.x line as Python `<3.12`, but 1.4.4 installed and ran here. The maintainers also publish a successor package, `rapidocr` (3.x, Python >=3.8, listed up to 3.13). It was not tested. Source: [rapidocr on PyPI](https://pypi.org/project/rapidocr), [rapidocr-onnxruntime 1.3.6 page](https://www.pypi.org/project/rapidocr-onnxruntime/1.3.6/).

**Dependencies pulled in:** onnxruntime 1.32.0, numpy 2.5.5, opencv-python 5.1.0.95, Shapely 2.2.0, pyclipper 1.4.0, PyYAML, Pillow, tqdm, six, protobuf, flatbuffers. `rapidocr-onnxruntime` depends on the non-headless `opencv-python`; I replaced it with `opencv-python-headless` 5.1.0.95 (same version, no GUI libs, which matters on a Linux container without libGL) and the OCR still ran. `requirements.txt` lists `opencv-python-headless`. On a fresh install pip will still fetch `opencv-python` as a dependency; install order or a post-step `pip uninstall opencv-python` must be handled at deploy time (to check in the deployment phase).

**Models.** Bundled in the wheel: PP-OCRv4 detection and recognition, plus a 2.0 mobile angle classifier. No download at runtime.

**API used.**
```python
from rapidocr_onnxruntime import RapidOCR
engine = RapidOCR(max_side_len=1200)      # kwargs override config.yaml Global/Det/Rec keys
result, elapse = engine(np_bgr_array)     # result: list of [box(4 points), text, confidence] or None
```
`result` is `None` when nothing is found, so callers must handle that. Confidence is a float string/number per text line; I cast with `float()`.

**Smoke test 1 (small image, 900x420, 6 lines of printed text, Pillow-rendered, Arial 30pt).**

| Item | Value |
|---|---|
| Model load (`RapidOCR()`) | 0.87 s |
| Inference, 3 runs | 1.59 s (first), 0.75 s, 0.78 s |
| RSS before import / after load | 31.5 MB / 101.5 MB |
| Peak working set | 326.8 MB |

Recognised lines and confidences (all lines found; spaces dropped in three of them):

| Confidence | Text read | Printed text |
|---|---|---|
| 0.966 | `Apex Roadworks Ltd` | `Apex Roadworks Ltd` |
| 0.958 | `Invoice No: INV-8841` | `Invoice No: INV-8841` |
| 0.987 | `InvoiceDate:14/03/2026` | `Invoice Date: 14/03/2026` |
| 0.971 | `Subtotal 1,140.00` | `Subtotal 1,140.00` |
| 0.968 | `VAT20%228.00` | `VAT 20% 228.00` |
| 0.982 | `TotalDueGBP1,368.00` | `Total Due GBP 1,368.00` |

Finding: the recogniser often drops spaces between words. The label parser must match labels with optional whitespace (e.g. `Invoice\s*Date\s*:?`), and cannot rely on word boundaries around labels in OCR text.

**Smoke test 2 (full-page-size image 1414x2000, 40 text lines).** Memory depends strongly on `max_side_len` (library default 2000):

| `max_side_len` | Peak working set | Inference time | Lines returned |
|---|---|---|---|
| 2000 (default) | 508 to 509 MB | 9.4 to 10.5 s | 45 |
| 1600 | 378 MB | 8.9 s | 40 |
| 1200 | 267 MB | 6.8 s | 39 |

Note: `det_limit_side_len` passed as a kwarg did not change anything (peak stayed 509 MB); the working option is `max_side_len`. Peak is the Windows peak working set of the whole process, which includes Python, numpy, onnxruntime and the page image, so it is a fair proxy for the Linux RSS but not identical.

**Render free tier fit (512 MB).** At the default size a dense A4 page peaks at about 509 MB on this machine, which would exceed or touch the limit once Flask, PyMuPDF and a request thread are added. At `max_side_len=1200` the OCR peak is about 270 MB, leaving headroom. Decision: `OCR_MAX_SIDE_LEN` defaults to 1200 (in `config.py`), OCR model is lazy-loaded on first scan/photo, and there is exactly one OCR engine per process, guarded by a lock so only one page is OCR'd at a time. Cost: smaller text at 1200 px may be misread; the eval must report this. UNMEASURED: behaviour on Render itself, and total process memory with Flask + PyMuPDF + OCR together. To be measured in the app phase.

**CPU risk.** Render free is 0.1 CPU (see section 4). Inference on this machine takes about 7 s per dense page. On 0.1 CPU that could be many times slower (UNMEASURED), so a 5-page scan could exceed a 120 s gunicorn timeout. Mitigations to build: OCR pages one at a time, cap OCR pages, show "Reading invoice..." in the UI, fall back to the manual AMBER form on timeout.

## 2. PyMuPDF

Installed `pymupdf` 2.2 (import name `pymupdf`; the legacy `fitz` import emitted a warning). `pip` also installed `pymupdf4llm` and `pymupdf-layout` 2.2 as dependencies of this version; they are not used and should not be added to our requirements. The only direct requirement is `pymupdf`. UNVERIFIED: whether a clean `pip install pymupdf==2.2` always drags those extras (check at pinning time and prefer a version without them if size matters).

Verified on a reportlab-generated PDF:
- `doc = pymupdf.open(stream=bytes, filetype="pdf")`; `doc.page_count`; `doc.needs_pass` (0 here); `doc.is_encrypted` (False here). For encrypted files: treat `needs_pass`/`is_encrypted` truthy as the manual-form fallback.
- `page.get_text("words")` returns tuples `(x0, y0, x1, y1, word, block_no, line_no, word_no)`. Real output: `(72.0, 128.99, 110.02, 145.48, 'Invoice', 0, 0, 0)`. Lines are rebuilt by grouping `(block_no, line_no)`.
- `page.get_pixmap(dpi=100)` gives 827x1170 for A4; `pm.tobytes("png")` gave 8,745 bytes for a near-empty page.
- `page.get_text("text")` is available for the plain text layer and the 30 non-whitespace char check.

Docs: [PyMuPDF text recipes](https://pymupdf.readthedocs.io/en/latest/recipes-text.html), [word tuple layout](https://github.com/pymupdf/PyMuPDF-Utilities/blob/master/textbox-extraction/readme.md).

## 3. Gemini (optional engine only)

- Gemini 2.5 Flash and 2.5 Pro stop being accessible on 1 Dec 2026 and are rerouted ([Google AI forum post](https://discuss.ai.google.dev/t/does-existing-gemini-2-5-flash-access-survive-a-billing-account-change/201155/3)). Do not use `gemini-2.5-flash`.
- The [Gemini API changelog](https://ai.google.dev/gemini-api/docs/changelog) says `gemini-3.5-flash` is deprecated and routed to `gemini-3.6-flash`.
- `gemini-3.8-flash` is the current Flash model ID, with no preview suffix, released 2 Sep 2026, according to a [third-party write-up](https://apidog.com/jp/blog/how-to-use-gemini-3-8-flash-api/) and Google's own [model page listing](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash). I could not read Google's live model table (it is JavaScript-rendered and redirects to aistudio.google.com), so this ID is not confirmed against a list call. It is used as the default for `GEMINI_MODEL` and is configurable.
- SDK: `google-genai` 3.6.1 installed; `types.GenerateContentConfig` has `response_mime_type`, `response_schema` and `response_json_schema`. Structured output pattern from the [Gemini structured output docs](https://ai.google.dev/gemini-api/docs/generate-content/structured-output) (marked "legacy" generateContent page; a newer Interactions API exists, not used):
```python
from google import genai
from google.genai import types
client = genai.Client(api_key=KEY)
resp = client.models.generate_content(
    model=GEMINI_MODEL,
    contents=[types.Part.from_bytes(data=png_bytes, mime_type="image/png"), PROMPT],
    config=types.GenerateContentConfig(response_mime_type="application/json",
                                       response_schema=InvoiceExtractionSchema))
data = InvoiceExtractionSchema.model_validate_json(resp.text)
```
- Status: UNVERIFIED. No API key exists, so this path can only be tested with a mocked client. Retries on 429/5xx are our own code.

## 4. Render free tier and gunicorn

Facts (sources: [Render article](https://render.com/articles/from-side-project-to-production-scaling-your-first-app), [odown guide](https://odown.com/blog/how-to-keep-a-render-free-service-from-sleeping/), [GitHub discussion](https://github.com/orgs/community/discussions/197645)):
- Free web service: 512 MB RAM, 0.1 CPU.
- Spins down after 15 minutes without inbound traffic; wakes on the next request in roughly 1 minute.
- Filesystem is ephemeral: SQLite and uploads are lost on restart/redeploy.
- 750 free instance hours per month per account.

**Gunicorn decision: `gunicorn --workers 1 --threads 4 --timeout 120 app:app`.**
- One worker, because each worker holds its own OCR model and its own working memory. At about 270 MB peak for OCR at `max_side_len=1200` plus the app baseline, a second worker would cross 512 MB.
- Threads (4) share that one OCR engine and handle light requests (page views, `/api/validate`) while OCR runs. `onnxruntime` releases the GIL during inference, so threads are useful. A lock allows only one OCR run at a time to cap peak memory.
- `--timeout 120` follows the brief; see CPU risk in section 1. May need raising once Render speed is known (UNMEASURED).
- `--preload` is not used, so the OCR model loads lazily on first scan, not at boot.
- Windows note: gunicorn does not run on Windows (needs `fcntl`). Local development uses `flask run` or `python app.py`; gunicorn is for Render (Linux) only.

## 5. Install summary

Direct install order used: `rapidocr-onnxruntime pymupdf pillow psutil` first (the combined command exited 1 because the pip upgrade output was last in a tail; a retry of `rapidocr-onnxruntime` alone succeeded), then `flask pydantic python-dotenv gunicorn pytest reportlab google-genai psutil`, then swap `opencv-python` for `opencv-python-headless`.

Installed versions: Flask 3.1.3, gunicorn 27.0.1, numpy 2.5.5, onnxruntime 1.32.0, opencv-python-headless 5.1.0.95, Pillow 13.0.0, pydantic 2.14.4, pymupdf 2.2, rapidocr-onnxruntime 1.4.4, pytest 9.2.0, python-dotenv 1.2.4, reportlab 5.1.2, google-genai 3.6.1, psutil 7.2.2. Requirements stay unpinned until tests pass.
