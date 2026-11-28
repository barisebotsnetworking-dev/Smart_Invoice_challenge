# Decisions and deviations

Each entry: what changed, why, and the evidence.

## D1. Local-first, key-free extraction instead of Gemini-first

- **Change:** The default extractor is local (PyMuPDF text layer + RapidOCR + deterministic parser). Gemini is an optional engine behind an `Extractor` interface, off unless `EXTRACTION_ENGINE=gemini` (or `auto` with a key).
- **Why:** The user has no Gemini API key and wants only free tools. The earlier "Gemini" idea was a suggestion, not a requirement. The challenge text only says the tool "uses AI to read an invoice"; it does not require an LLM.
- **Consequence:** The AI component in the product is the neural OCR (RapidOCR, PP-OCRv4 models in ONNX) for scans and photos. Digital PDFs are read by deterministic parsing, not AI. README must say this and not claim an LLM. The Gemini engine can only be tested with mocked clients and is listed as UNVERIFIED.
- **Consequence for grounding:** for local + digital PDF, the text-layer check uses the same text the parser read, so it is not an independent check. It still catches parser bugs. Independence exists only for the Gemini engine.

## D2. Brief corrections found during research

1. **OCR size limit.** The brief says resize images to max 2000 px (Pillow step). At RapidOCR's default `max_side_len=2000`, a dense page peaked at about 509 MB on this machine, too close to Render's 512 MB. Measured: 1600 gives 378 MB, 1200 gives 267 MB. Decision: `OCR_MAX_SIDE_LEN=1200` for the OCR input; keep the 2000 px Pillow limit for stored previews. Evidence: `docs/research.md` section 1, `tools/smoke_ocr_page.py`.
2. **OCR drops spaces.** Smoke test read `Invoice Date: 14/03/2026` as `InvoiceDate:14/03/2026` and `VAT 20% 228.00` as `VAT20%228.00`. The label parser must allow zero whitespace between label words and values.
3. **Gemini model ID.** `gemini-2.5-flash` is rerouted from 1 Dec 2026 (as the brief says). Default `GEMINI_MODEL` is `gemini-3.8-flash`, taken from search results, not confirmed by a live list call. Configurable.
4. **opencv.** `rapidocr-onnxruntime` pulls the full `opencv-python`. `requirements.txt` lists `opencv-python-headless`; the deploy step must make sure the non-headless package does not stay installed.
5. **gunicorn is Linux-only.** It cannot run on this Windows machine. Local runs use Flask's server; gunicorn flags can only be checked on Render or another Linux host.
6. **Gunicorn workers.** `--workers 1 --threads 4 --timeout 120`; reasoning in `docs/research.md` section 4. Risk: Render's 0.1 CPU may make OCR much slower than measured here (UNMEASURED).
7. **PyMuPDF 2.2 extras.** Installing `pymupdf` also installed `pymupdf4llm` and `pymupdf-layout`. They are not used and not listed in requirements.
