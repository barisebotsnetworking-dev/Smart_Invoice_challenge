"""Key-free local engine: PyMuPDF text layer (digital PDFs) or RapidOCR (scans, photos) + deterministic parser."""
import time
from typing import List

from services import ocr
from services.extractors.base import ExtractionError, ExtractionResult, PreparedDoc
from services.layout import Line, lines_from_ocr, lines_from_pdf
from services.local_parser import parse_document


def _quality(mean_conf: float, short_side: float) -> str:
    if short_side < 500 or mean_conf < 0.80:
        return "poor"
    return "high" if mean_conf >= 0.90 else "medium"


class LocalExtractor:
    def __init__(self, cfg, engine_id: str = "local-rules"):
        self.cfg = cfg
        self.engine_id = engine_id

    def extract(self, doc: PreparedDoc) -> ExtractionResult:
        warnings: List[str] = list(doc.warnings)
        lines: List[Line] = []
        if doc.has_text_layer:
            for i, words in enumerate(doc.page_words):
                lines += lines_from_pdf(words, i, doc.page_sizes[i][1])
            quality, mean_conf, pages_read, is_ocr = "high", None, doc.page_count, False
        else:
            is_ocr = True
            limit = min(doc.page_count, self.cfg.OCR_MAX_PAGES)
            pages_read, last_secs = 0, 0.0
            weighted = chars = 0.0
            short_side = 1e9
            for i in range(limit):
                if i > 0 and time.monotonic() + last_secs > doc.deadline:
                    warnings.append("OCR_DEADLINE")
                    break
                t0 = time.monotonic()
                rgb = doc.render_page_rgb(i)
                boxes = ocr.ocr_page(rgb, self.cfg, deadline=doc.deadline)
                last_secs = time.monotonic() - t0
                h, w = rgb.shape[:2]
                short_side = min(short_side, h, w)
                for b in boxes:
                    weighted += b.conf * len(b.text)
                    chars += len(b.text)
                page_lines, w2 = lines_from_ocr(boxes, i, float(h), float(w))
                warnings += w2
                lines += page_lines
                pages_read += 1
            if pages_read == 0:
                raise ExtractionError("OCR_TIMEOUT", "no page could be read in time")
            if not lines:
                raise ExtractionError("NOTHING_FOUND", "OCR returned no text")
            mean_conf = weighted / chars if chars else 0.0
            quality = _quality(mean_conf, short_side)
        if not lines:
            raise ExtractionError("NOTHING_FOUND", "no text")
        out = parse_document(lines, ocr=is_ocr, document_quality=quality, threshold=self.cfg.OCR_CONF_THRESHOLD)
        s = out.schema
        if (not out.found_title and s.invoice_number.readability == "missing"
                and s.total_amount.readability == "missing" and s.invoice_date.readability == "missing"):
            raise ExtractionError("NOTHING_FOUND", "no invoice fields recognised")
        warnings += out.warnings
        meta = {"ocr_mean_conf": mean_conf, "pages_read": pages_read, "pages_total": doc.page_count,
                "warnings": warnings}
        return ExtractionResult(schema=s, engine_id=self.engine_id, candidates=out.candidates, meta=meta)
