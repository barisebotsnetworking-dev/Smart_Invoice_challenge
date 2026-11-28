"""Extractor interface and the shared data types. An extractor only reads; it never decides a verdict."""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Protocol, Tuple

from services.schemas import InvoiceExtractionSchema


class ExtractionError(Exception):
    """Always recoverable: the caller falls back to the manual form."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message or code


@dataclass
class PreparedDoc:
    file_hash: str
    kind: Literal["pdf", "image"]
    page_count: int
    text_pages: List[str]
    text_chars: int
    has_text_layer: bool
    page_words: List[list]
    page_sizes: List[Tuple[float, float]]
    source_kind: Literal["digital_pdf", "scanned_pdf", "image"]
    raw_bytes: bytes
    deadline: float
    max_side_px: int = 2000
    warnings: List[str] = field(default_factory=list)
    _image: Any = None  # decoded RGB numpy array for kind == "image"

    @property
    def doc_text(self) -> str:
        return "\n".join(self.text_pages)

    def render_page_rgb(self, i: int, max_dpi: float = 150.0):
        """RGB numpy array of page i. PDF: dpi is capped so the long side never exceeds max_side_px."""
        import numpy as np

        if self.kind == "image":
            return self._image
        import pymupdf

        doc = pymupdf.open(stream=self.raw_bytes, filetype="pdf")
        try:
            page = doc[i]
            w_in, h_in = page.rect.width / 72.0, page.rect.height / 72.0
            cap = self.max_side_px / max(w_in, h_in, 1e-6) * 0.999  # 0.999: rounding never exceeds the cap
            dpi = min(max_dpi, cap)  # pages over 60 in are rejected earlier, so cap stays above ~33 dpi
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()
        finally:
            doc.close()


@dataclass
class ExtractionResult:
    schema: InvoiceExtractionSchema
    engine_id: str
    candidates: Dict[str, List[dict]] = field(default_factory=dict)
    # Every extractor must set pages_read and pages_total (cache and PAGES_NOT_READ depend on them).
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_raw_json(self) -> dict:
        return {"schema": self.schema.model_dump(), "candidates": self.candidates, "meta": self.meta,
                "engine_id": self.engine_id}


class Extractor(Protocol):
    engine_id: str

    def extract(self, doc: PreparedDoc) -> ExtractionResult: ...


def check_meta(result: ExtractionResult) -> None:
    for k in ("pages_read", "pages_total"):
        if k not in result.meta:
            raise ValueError(f"extractor bug: meta.{k} missing")
