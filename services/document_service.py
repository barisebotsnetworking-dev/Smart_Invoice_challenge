"""File gate, prepare (PDF/image), previews, grounding, fallback result and the DB-free extraction pipeline."""
import hashlib
import io
import logging
import os
import re
import threading
import time
import unicodedata
import warnings
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from services.extractors.base import ExtractionError, ExtractionResult, Extractor, PreparedDoc, check_meta
from services.schemas import ExtractedMoneyField, ExtractedTextField, InvoiceExtractionSchema

log = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 5
MAX_PAGE_POINTS = 60 * 72  # 60 inch
_IMAGE_SEM = threading.BoundedSemaphore(1)

FALLBACK_MESSAGES = {
    "CORRUPT_FILE": "The file could not be opened or is too large to process.",
    "ENCRYPTED_PDF": "Password-protected PDFs are not supported. Enter the values by hand.",
    "OCR_UNAVAILABLE": "The text-recognition component is not available on this server. Enter the values by hand.",
    "OCR_FAILED": "Text recognition failed on this file. Enter the values by hand.",
    "OCR_TIMEOUT": "Reading took too long. Enter the values by hand.",
    "OCR_BUSY": "The reader is busy with another invoice. Try again in a minute or enter the values by hand.",
    "NOTHING_FOUND": "No invoice fields were recognised. Enter the values by hand.",
    "ENGINE_CAP": "The optional AI reader's usage limit was reached. Enter the values by hand.",
    "ENGINE_ERROR": "The reader failed unexpectedly. Enter the values by hand.",
}


class GateError(Exception):
    def __init__(self, http_status: int, code: str, message: str):
        super().__init__(message)
        self.http_status, self.code, self.message = http_status, code, message


class PrepareError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class GateResult:
    kind: str  # "pdf" | "image"
    ext: str


def gate(raw: bytes) -> GateResult:
    if len(raw) == 0:
        raise GateError(400, "EMPTY_FILE", "The file is empty.")
    if len(raw) > MAX_BYTES:
        raise GateError(413, "TOO_LARGE", "The file is larger than 10 MB.")
    if any(tag in raw[4:12] for tag in (b"ftypheic", b"ftypheix", b"ftyphevc", b"ftypheif", b"ftypmif1")):
        raise GateError(415, "HEIC_UNSUPPORTED", "Apple HEIC photos are not supported. Convert to JPG, PNG or PDF.")
    if raw[:5] == b"%PDF-":
        return GateResult("pdf", ".pdf")
    if raw[:4] == b"\x89PNG":
        return GateResult("image", ".png")
    if raw[:3] == b"\xff\xd8\xff":
        return GateResult("image", ".jpg")
    raise GateError(415, "UNSUPPORTED_TYPE", "Only PDF, PNG and JPG files are supported.")


def _prepare_pdf(raw: bytes, cfg, file_hash: str, deadline: float) -> PreparedDoc:
    import pymupdf

    try:
        doc = pymupdf.open(stream=raw, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise PrepareError("CORRUPT_FILE") from exc
    try:
        if doc.needs_pass:
            raise PrepareError("ENCRYPTED_PDF")
        n = doc.page_count
        if n == 0:
            raise PrepareError("CORRUPT_FILE")
        if n > MAX_PDF_PAGES:
            raise GateError(422, "TOO_MANY_PAGES", "Invoices up to 5 pages are supported.")
        texts, words, sizes, partial = [], [], [], []
        for i in range(n):
            page = doc[i]
            w, h = page.rect.width, page.rect.height
            if w > MAX_PAGE_POINTS or h > MAX_PAGE_POINTS:
                raise PrepareError("CORRUPT_FILE")
            t = page.get_text("text")
            texts.append(t)
            words.append(page.get_text("words"))
            sizes.append((float(w), float(h)))
            if len(re.sub(r"\s", "", t)) < 10 and page.get_images():
                partial.append(i + 1)
    except (PrepareError, GateError):
        raise
    except Exception as exc:  # noqa: BLE001
        raise PrepareError("CORRUPT_FILE") from exc
    finally:
        doc.close()
    chars = sum(len(re.sub(r"\s", "", t)) for t in texts)
    has_text = chars >= 30
    warns = [f"PARTIAL_TEXT_LAYER:{','.join(map(str, partial))}"] if (has_text and partial) else []
    return PreparedDoc(file_hash=file_hash, kind="pdf", page_count=n, text_pages=texts, text_chars=chars,
                       has_text_layer=has_text, page_words=words, page_sizes=sizes,
                       source_kind="digital_pdf" if has_text else "scanned_pdf", raw_bytes=raw, deadline=deadline,
                       max_side_px=cfg.MAX_RENDER_SIDE_PX, warnings=warns)


def _prepare_image(raw: bytes, cfg, file_hash: str, deadline: float) -> PreparedDoc:
    side = cfg.MAX_RENDER_SIDE_PX
    with _IMAGE_SEM:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            Image.MAX_IMAGE_PIXELS = cfg.MAX_IMAGE_PIXELS
            try:
                im = Image.open(io.BytesIO(raw))
                if im.width * im.height > cfg.MAX_IMAGE_PIXELS:  # before draft(), which shrinks im.size
                    raise PrepareError("CORRUPT_FILE")
                if im.format == "JPEG":
                    im.draft("RGB", (side, side))
                im.load()
                im = ImageOps.exif_transpose(im).convert("RGB")
                if max(im.size) > side:
                    scale = side / max(im.size)
                    im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                                   Image.LANCZOS)
                arr = np.asarray(im).copy()
            except PrepareError:
                raise
            except (Image.DecompressionBombError, Image.DecompressionBombWarning, UnidentifiedImageError, OSError,
                    ValueError, SyntaxError) as exc:
                raise PrepareError("CORRUPT_FILE") from exc
    h, w = arr.shape[:2]
    d = PreparedDoc(file_hash=file_hash, kind="image", page_count=1, text_pages=[""], text_chars=0,
                    has_text_layer=False, page_words=[[]], page_sizes=[(float(w), float(h))], source_kind="image",
                    raw_bytes=raw, deadline=deadline, max_side_px=side)
    d._image = arr
    return d


def prepare(raw: bytes, kind: str, cfg, *, deadline: float) -> PreparedDoc:
    file_hash = hashlib.sha256(raw).hexdigest()
    if kind == "pdf":
        return _prepare_pdf(raw, cfg, file_hash, deadline)
    return _prepare_image(raw, cfg, file_hash, deadline)


def save_previews(doc: PreparedDoc, name: str, upload_dir: str) -> List[str]:
    """PNG previews `<name>_p<n>.png` inside upload_dir. Failures are logged and skipped."""
    os.makedirs(upload_dir, exist_ok=True)
    names: List[str] = []
    for i in range(doc.page_count):
        try:
            rgb = doc.render_page_rgb(i, max_dpi=100.0)
            fn = f"{name}_p{i + 1}.png"
            Image.fromarray(rgb).save(os.path.join(upload_dir, fn), format="PNG")
            names.append(fn)
        except Exception:  # noqa: BLE001
            log.warning("preview render failed for page %d", i + 1, exc_info=True)
    return names


def enforce_file_cap(upload_dir: str, max_files: int) -> int:
    """Delete the oldest files (by mtime) until at most max_files remain. Returns the number deleted."""
    p = Path(upload_dir)
    if not p.is_dir():
        return 0
    files = sorted((f for f in p.iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime)
    deleted = 0
    for f in files[:max(0, len(files) - max_files)]:
        try:
            f.unlink()
            deleted += 1
        except OSError:
            log.warning("could not delete %s", f.name)
    return deleted


# ---------------------------------------------------------------- grounding

GROUND_FIELDS = ("vendor_name", "invoice_number", "invoice_date", "total_amount")


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or "")).lower()


def _date_forms(iso: str) -> List[str]:
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except ValueError:
        return []
    mon, month = d.strftime("%b"), d.strftime("%B")
    out = [d.strftime("%Y-%m-%d")]
    for day in (f"{d.day:02d}", str(d.day)):
        mm = (f"{d.month:02d}", str(d.month))
        out += [f"{day} {mon} {d.year}", f"{day} {month} {d.year}", f"{mon} {day}, {d.year}"]
        for m in mm:
            out += [f"{day}/{m}/{d.year}", f"{day}-{m}-{d.year}", f"{day}.{m}.{d.year}"]
    return out


def _money_forms(norm: str) -> List[str]:
    out = [norm]
    m = re.fullmatch(r"(-?)(\d+)(?:\.(\d+))?", norm or "")
    if m:
        sign, ip, fp = m.group(1), m.group(2), m.group(3)
        groups = f"{int(ip):,}"
        if fp:
            out += [f"{sign}{groups}.{fp}", f"{sign}{groups.replace(',', '.')},{fp}"]
            if set(fp) == {"0"}:
                out += [f"{sign}{ip}", f"{sign}{groups}"]
        else:
            out += [f"{sign}{groups}"]
    return out


def compute_grounding(values: dict, doc_text: str, source_kind: str) -> Dict[str, str]:
    """verified | not_found | not_verifiable | empty for the four required fields.

    Honesty: for the local engine on a digital PDF this reads the same text the parser read, so it catches
    parser bugs only. Independence exists only for the Gemini engine.
    """
    if source_kind != "digital_pdf":
        return {k: "not_verifiable" for k in GROUND_FIELDS}
    hay = _squash(doc_text)
    edited = values.get("_edited") or {}
    out: Dict[str, str] = {}
    for k in GROUND_FIELDS:
        f = values.get(k) or {}
        raw = f.get("raw_text")
        if not raw:
            out[k] = "empty"
            continue
        cands = [raw]
        if edited.get(k):
            if k == "invoice_date":
                cands += _date_forms(f.get("value") or raw)
            elif k == "total_amount":
                cands += _money_forms(f.get("normalized") or raw)
        out[k] = "verified" if any(_squash(c) and _squash(c) in hay for c in cands) else "not_found"
    return out


# ---------------------------------------------------------------- fallback and pipeline


def fallback_result(reason: str) -> ExtractionResult:
    t = ExtractedTextField(value=None, raw_text=None, readability="missing", source_quote=None)
    m = ExtractedMoneyField(normalized=None, raw_text=None, readability="missing", source_quote=None)
    schema = InvoiceExtractionSchema(
        document_category="invoice", document_type_label="Unknown (manual entry)", vendor_name=t, vendor_tax_id=t,
        invoice_number=t, po_number=t, invoice_date=t, due_date=t, currency=None, line_items=[], subtotal=m,
        tax_amount=m, discount_amount=m, total_amount=m, has_handwritten_notes=False, document_quality="poor")
    return ExtractionResult(schema=schema, engine_id="manual-fallback", candidates={},
                            meta={"ocr_mean_conf": None, "pages_read": 0, "pages_total": 0, "warnings": [reason]})


@dataclass
class PipelineOutput:
    doc: Optional[PreparedDoc]
    result: ExtractionResult
    grounding: Dict[str, str]
    source_kind: str  # digital_pdf | scanned_pdf | image | fallback
    fallback: bool
    fallback_reason: Optional[str]
    file_hash: str
    doc_text: str


def extract_document(raw: bytes, cfg, extractor: Extractor, *, start: Optional[float] = None) -> PipelineOutput:
    """gate -> prepare -> extract -> grounding. No DB, no cache (the caller adds those). Never raises for
    recoverable failures: they become a fallback result. GateError (HTTP-level) is propagated."""
    start = time.monotonic() if start is None else start
    deadline = start + cfg.OCR_DEADLINE_SECONDS
    g = gate(raw)
    file_hash = hashlib.sha256(raw).hexdigest()

    def fb(code: str, doc: Optional[PreparedDoc] = None) -> PipelineOutput:
        return PipelineOutput(doc, fallback_result(code), {k: "not_verifiable" for k in GROUND_FIELDS},
                              "fallback", True, code, file_hash, "")

    try:
        doc = prepare(raw, g.kind, cfg, deadline=deadline)
    except PrepareError as exc:
        return fb(exc.code)
    try:
        result = extractor.extract(doc)
        check_meta(result)
    except ExtractionError as exc:
        log.info("extraction fallback: %s", exc.code)
        return fb(exc.code, doc)
    except Exception:  # noqa: BLE001
        log.error("unexpected extractor failure", exc_info=True)
        return fb("ENGINE_ERROR", doc)
    values = result.schema.model_dump()
    grounding = compute_grounding(values, doc.doc_text, doc.source_kind)
    return PipelineOutput(doc, result, grounding, doc.source_kind, False, None, file_hash, doc.doc_text)
