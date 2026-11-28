import io
import os
import threading
import time

import pymupdf
import pytest
from PIL import Image

from config import Config
from services import document_service as ds
from services.document_service import (GateError, PrepareError, compute_grounding, enforce_file_cap, gate, prepare)
from services.extractors import get_extractor
from tests.conftest import clean_values


def png_bytes(w=200, h=100):
    b = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(b, format="PNG")
    return b.getvalue()


def pdf_bytes(pages=1, text="Hello invoice text that is long enough to count as a layer"):
    d = pymupdf.open()
    for _ in range(pages):
        d.new_page().insert_text((72, 72), text)
    return d.tobytes()


def test_gate_rejects_empty_oversize_heic_and_unknown():
    for raw, status, code in [(b"", 400, "EMPTY_FILE"), (b"%PDF-" + b"0" * (10 * 1024 * 1024), 413, "TOO_LARGE"),
                              (b"\x00\x00\x00\x18ftypheic" + b"0" * 20, 415, "HEIC_UNSUPPORTED"),
                              (b"GIF89a....", 415, "UNSUPPORTED_TYPE")]:
        with pytest.raises(GateError) as e:
            gate(raw)
        assert (e.value.http_status, e.value.code) == (status, code)


def test_gate_accepts_by_magic_not_by_name():
    assert gate(b"%PDF-1.4 x").ext == ".pdf"
    assert gate(png_bytes()).ext == ".png"
    assert gate(b"\xff\xd8\xff\xe0abc").ext == ".jpg"


def test_corrupt_pdf_is_prepare_error():
    with pytest.raises(PrepareError) as e:
        prepare(b"%PDF-1.4 this is not a pdf", "pdf", Config, deadline=time.monotonic() + 5)
    assert e.value.code == "CORRUPT_FILE"


def test_encrypted_pdf_maps_to_encrypted():
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "secret")
    raw = d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    with pytest.raises(PrepareError) as e:
        prepare(raw, "pdf", Config, deadline=time.monotonic() + 5)
    assert e.value.code == "ENCRYPTED_PDF"


def test_too_many_pages_is_rejected_not_fallback():
    with pytest.raises(GateError) as e:
        prepare(pdf_bytes(6), "pdf", Config, deadline=time.monotonic() + 5)
    assert e.value.http_status == 422


def test_digital_pdf_prepare_sets_text_layer_and_page_meta():
    doc = prepare(pdf_bytes(2), "pdf", Config, deadline=time.monotonic() + 5)
    assert doc.has_text_layer and doc.source_kind == "digital_pdf" and doc.page_count == 2 and len(doc.page_words) == 2


def test_pdf_huge_mediabox_is_rejected_and_big_page_render_is_bounded():
    d = pymupdf.open()
    d.new_page(width=100 * 72, height=100 * 72).insert_text((72, 72), "x" * 50)
    with pytest.raises(PrepareError):
        prepare(d.tobytes(), "pdf", Config, deadline=time.monotonic() + 5)
    d = pymupdf.open()
    d.new_page(width=50 * 72, height=50 * 72).insert_text((72, 72), "x" * 50)
    doc = prepare(d.tobytes(), "pdf", Config, deadline=time.monotonic() + 5)
    assert max(doc.render_page_rgb(0).shape[:2]) <= Config.MAX_RENDER_SIDE_PX


def test_image_pixel_guard_and_large_image_is_downscaled():
    class Small(Config):
        MAX_IMAGE_PIXELS = 10_000

    with pytest.raises(PrepareError) as e:
        prepare(png_bytes(200, 100), "image", Small, deadline=time.monotonic() + 5)
    assert e.value.code == "CORRUPT_FILE"
    doc = prepare(png_bytes(3000, 1000), "image", Config, deadline=time.monotonic() + 5)
    assert max(doc.render_page_rgb(0).shape[:2]) == Config.MAX_RENDER_SIDE_PX
    with pytest.raises(PrepareError):
        prepare(b"\x89PNG\r\n\x1a\nnot really", "image", Config, deadline=time.monotonic() + 5)


def test_image_prepare_is_serialised(monkeypatch):
    active, peak = [0], [0]
    lock = threading.Lock()
    real_open = Image.open

    def slow_open(*a, **k):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.15)
        try:
            return real_open(*a, **k)
        finally:
            with lock:
                active[0] -= 1

    monkeypatch.setattr(ds.Image, "open", slow_open)
    raw = png_bytes()
    ts = [threading.Thread(target=prepare, args=(raw, "image", Config), kwargs={"deadline": time.monotonic() + 9})
          for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert peak[0] == 1


def test_extract_document_corrupt_and_encrypted_become_fallback():
    ex = get_extractor(Config)
    out = ds.extract_document(b"%PDF-1.4 garbage", Config, ex)
    assert out.fallback and out.fallback_reason == "CORRUPT_FILE" and out.source_kind == "fallback"
    assert out.result.schema.vendor_name.readability == "missing"


def test_extract_document_blank_pdf_is_nothing_found_fallback():
    d = pymupdf.open()
    d.new_page()
    out = ds.extract_document(d.tobytes(), Config, get_extractor(Config))
    # a blank page has no text layer, so it is OCR'd as a scan and yields no text
    assert out.fallback and out.fallback_reason in ("NOTHING_FOUND", "OCR_FAILED")


def test_grounding_digital_verified_and_not_found():
    v = clean_values()
    text = "Brightwater Stationery Ltd INV-5001 18 Nov 2026 1,260.00"
    assert set(compute_grounding(v, text, "digital_pdf").values()) == {"verified"}
    v["invoice_number"]["raw_text"] = "INV-9999"
    assert compute_grounding(v, text, "digital_pdf")["invoice_number"] == "not_found"


def test_grounding_scan_is_not_verifiable():
    assert set(compute_grounding(clean_values(), "x", "image").values()) == {"not_verifiable"}


def test_grounding_after_edit_date_and_money():
    v = clean_values()
    text = "Brightwater Stationery Ltd INV-5001 18 Nov 2026 1,260.00"
    v["invoice_date"] = {"value": "2026-11-18", "raw_text": "2026-11-18", "readability": "clear", "source_quote": None}
    v["total_amount"] = {"normalized": "1260.00", "raw_text": "1260.00", "readability": "clear", "source_quote": None}
    assert compute_grounding(v, text, "digital_pdf")["invoice_date"] == "not_found"
    v["_edited"] = {"invoice_date": True, "total_amount": True}
    g = compute_grounding(v, text, "digital_pdf")
    assert g["invoice_date"] == "verified" and g["total_amount"] == "verified"
    v["total_amount"]["normalized"] = "999.00"
    assert compute_grounding(v, text, "digital_pdf")["total_amount"] == "not_found"


def test_file_cap_deletes_oldest(tmp_path):
    for i in range(5):
        p = tmp_path / f"f{i}.png"
        p.write_bytes(b"x")
        os.utime(p, (1000 + i, 1000 + i))
    assert enforce_file_cap(str(tmp_path), 3) == 2
    assert sorted(x.name for x in tmp_path.iterdir()) == ["f2.png", "f3.png", "f4.png"]


def test_previews_are_written(tmp_path):
    doc = prepare(pdf_bytes(2), "pdf", Config, deadline=time.monotonic() + 5)
    names = ds.save_previews(doc, "abc", str(tmp_path))
    assert names == ["abc_p1.png", "abc_p2.png"] and all((tmp_path / n).stat().st_size > 0 for n in names)
