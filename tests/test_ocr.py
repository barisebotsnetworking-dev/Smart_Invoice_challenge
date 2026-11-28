"""Real RapidOCR runs on the synthetic scan/photo placeholders. Skip with -m "not ocr"."""
import time

import pytest

from config import Config
from services import ocr
from services.document_service import gate, prepare

pytestmark = pytest.mark.ocr


def test_ocr_boxes_stay_inside_the_input_image(invoices_dir):
    raw = (invoices_dir / "06_phone_photo.jpg").read_bytes()
    doc = prepare(raw, gate(raw).kind, Config, deadline=time.monotonic() + 60)
    rgb = doc.render_page_rgb(0)
    h, w = rgb.shape[:2]
    boxes = ocr.ocr_page(rgb, Config, deadline=time.monotonic() + 60)
    assert len(boxes) > 10
    assert all(-1 <= x <= w + 1 and -1 <= y <= h + 1 for b in boxes for x, y in b.quad)
    assert max(y for b in boxes for _, y in b.quad) > 0.6 * h


def test_scan_and_photo_are_never_green(pipeline):
    for key in ("06", "07"):
        r = pipeline[key]
        assert r["out"].source_kind == "image" and not r["out"].fallback
        assert r["result"].verdict == "AMBER"
        assert "NOT_TEXT_VERIFIABLE:document" in {i.id for i in r["result"].issues}


def test_photo_reads_core_fields_through_real_ocr(pipeline):
    s = pipeline["06"]["values"]
    assert s["invoice_number"]["value"] == "INV-3307"
    assert s["total_amount"]["normalized"] == "288.00"
    assert s["document_quality"] in ("high", "medium", "poor")
    assert pipeline["06"]["out"].result.meta["ocr_mean_conf"] > 0.5


def test_handwritten_png_total_over_threshold_without_po_is_flagged(pipeline):
    ids = {i.id for i in pipeline["07"]["result"].issues}
    assert "PO_MISSING:po_number" in ids
