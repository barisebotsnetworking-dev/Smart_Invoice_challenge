"""RapidOCR wrapper: lazy singleton guarded by a lock. The only module that imports rapidocr."""
import logging
import threading
import time
from typing import List

import numpy as np

from services.extractors.base import ExtractionError
from services.layout import OcrBox

log = logging.getLogger(__name__)

_engine = None
_lock = threading.Lock()


def _get_engine(cfg):
    """Built on first use, never at import or boot. Caller holds _lock."""
    global _engine
    if _engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise ExtractionError("OCR_UNAVAILABLE", "OCR component is not installed") from exc
        _engine = RapidOCR(max_side_len=cfg.OCR_MAX_SIDE_LEN)
    return _engine


def ocr_page(rgb: np.ndarray, cfg, *, deadline: float) -> List[OcrBox]:
    """OCR one RGB page. Boxes are in the coordinates of `rgb` (verified for RapidOCR 1.4.4)."""
    wait = min(cfg.OCR_LOCK_WAIT_SECONDS, max(1.0, deadline - time.monotonic()))
    if not _lock.acquire(timeout=wait):
        raise ExtractionError("OCR_BUSY", "OCR is busy with another document")
    try:
        engine = _get_engine(cfg)
        result, _ = engine(np.ascontiguousarray(rgb[:, :, ::-1]))  # RGB -> BGR
    except ExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001 - any engine failure is recoverable (manual form)
        log.error("OCR failed", exc_info=True)
        raise ExtractionError("OCR_FAILED", "OCR failed") from exc
    finally:
        _lock.release()
    boxes: List[OcrBox] = []
    skipped = 0
    for item in result or []:
        try:
            box, text, conf = item
            quad = [(float(p[0]), float(p[1])) for p in box]
            if len(quad) != 4:
                raise ValueError("quad")
            boxes.append(OcrBox(quad, str(text), float(conf)))
        except (TypeError, ValueError, IndexError):
            skipped += 1
    if skipped:
        log.warning("OCR: %d malformed items skipped", skipped)
    return boxes
