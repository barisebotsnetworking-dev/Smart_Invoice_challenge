"""App tests through the Flask test client: real local pipeline on the generated invoices, real SQLite (temp file)."""
import io
import json
import sqlite3
from datetime import date

import pytest

from app import create_app
from config import Config
from database import db
from tests.conftest import TODAY

pytestmark = pytest.mark.filterwarnings("ignore")


def make_cfg(tmp_path, **kw):
    attrs = dict(DATABASE_PATH=str(tmp_path / "t.db"), UPLOAD_DIR=str(tmp_path / "uploads"),
                 SECRET_KEY="test-secret", UPLOAD_RATE_PER_MIN=1000, WRITE_RATE_PER_MIN=1000)
    attrs.update(kw)
    return type("TestCfg", (Config,), attrs)


@pytest.fixture
def cfg(tmp_path):
    return make_cfg(tmp_path)


@pytest.fixture
def app(cfg, extractor):
    return create_app(cfg, extractor=extractor, today_fn=lambda: TODAY)


@pytest.fixture
def client(app):
    c = app.test_client()
    c.get("/")  # carries the signed session cookie
    return c


def pdf_bytes(invoices_dir, manifest, inv_id):
    e = next(x for x in manifest["invoices"] if x["id"] == inv_id)
    return (invoices_dir / e["file"]).read_bytes()


def upload(client, raw, name="invoice.pdf"):
    return client.post("/api/upload", data={"file": (io.BytesIO(raw), name)}, content_type="multipart/form-data")


def codes_of(state):
    return {i["id"] for i in state["issues"]}


def validate(client, inv_id, edits=None, ack=None, note=None):
    body = {"invoice_id": inv_id, "edits": edits or {}, "acknowledged": ack or []}
    if note is not None:
        body["override_note"] = note
    return client.post("/api/validate", json=body)


def approve(client, inv_id, ack, name="A. Clerk", note=None):
    body = {"reviewer_name": name, "acknowledged": ack}
    if note is not None:
        body["override_note"] = note
    return client.post(f"/api/invoices/{inv_id}/approve", json=body)


def sample(client, key):
    r = client.post(f"/api/samples/{key}")
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()


# ---------------------------------------------------------------- basics


def test_healthz_headers_and_session(app):
    c = app.test_client()
    first = c.get("/api/session").get_json()
    second = c.get("/api/session").get_json()
    assert first == {"cookie_ok": False} and second == {"cookie_ok": True}
    r = c.get("/healthz")
    assert r.get_json() == {"ok": True}
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_index_lists_seed_ledger_and_sample_buttons(client):
    html = client.get("/").get_data(as_text=True)
    assert "Apex Roadworks Ltd" in html and "INV-8841" in html
    for title in ("Clean invoice", "Duplicate (re-typed)", "Math error (EU format)", "Messy phone photo"):
        assert title in html
    assert "Already paid (demo seed)" in html


def test_api_errors_share_one_shape(client):
    r = client.get("/api/invoices/" + "a" * 32)
    assert r.status_code == 404 and r.get_json()["error"]["code"] == "NOT_FOUND"
    assert client.get("/api/invoices/not-an-id").status_code == 404
    r = client.get("/api/reset")
    assert r.status_code == 405 and r.get_json()["error"]["code"] == "METHOD_NOT_ALLOWED"


# ---------------------------------------------------------------- upload and gate


def test_upload_clean_invoice_reaches_green_end_to_end(client, invoices_dir, manifest):
    r = upload(client, pdf_bytes(invoices_dir, manifest, "01"))
    assert r.status_code == 201
    s = r.get_json()
    assert s["verdict"] == "GREEN" and s["issues"] == [] and s["status_label"] == "SAFE_TO_APPROVE"
    assert s["source_kind"] == "digital_pdf" and not s["fallback"] and not s["replayed"]
    assert set(s["grounding"].values()) == {"verified"}
    assert s["approve"]["allowed"] is True
    assert s["page_urls"] == [f"/files/{s['id']}/1.png"]
    assert "_edited" not in s["values"]


def test_vendor_tax_id_comes_from_the_supplier_block_not_the_customer(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    assert s["values"]["vendor_tax_id"]["value"] == "GB 246 8101 35"
    assert s["values"]["vendor_tax_id"]["readability"] == "clear"


def test_preview_is_served_with_nosniff_and_only_to_the_owner(app, client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    r = client.get(s["page_urls"][0])
    assert r.status_code == 200 and r.mimetype == "image/png" and r.data[:4] == b"\x89PNG"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get(f"/files/{s['id']}/9.png").status_code == 404
    other = app.test_client()
    other.get("/")
    assert other.get(s["page_urls"][0]).status_code == 404


def test_upload_corrupt_pdf_gives_amber_manual_form_never_green(client):
    r = upload(client, b"%PDF-1.4\nthis is not a pdf at all")
    assert r.status_code == 201
    s = r.get_json()
    assert s["fallback"] is True and s["fallback_reason"] == "CORRUPT_FILE" and s["source_kind"] == "fallback"
    assert s["verdict"] == "AMBER" and "EXTRACTION_FALLBACK:document" in codes_of(s)
    assert s["engine"] == "manual-fallback"
    assert s["approve"]["allowed"] is False
    # the clerk types the values; the fallback flag never clears
    s2 = validate(client, s["id"], {"vendor_name": {"value": "Hand Typed Ltd"}}).get_json()
    assert s2["values"]["vendor_name"]["value"] == "Hand Typed Ltd"
    assert s2["verdict"] == "AMBER" and "EXTRACTION_FALLBACK:document" in codes_of(s2)


def test_upload_encrypted_pdf_maps_to_fallback(client):
    import pymupdf

    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "Invoice INV-1 secret")
    raw = d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    s = upload(client, raw).get_json()
    assert s["fallback_reason"] == "ENCRYPTED_PDF" and s["verdict"] == "AMBER"


@pytest.mark.parametrize("raw,status,code", [
    (b"", 400, "EMPTY_FILE"),
    (b"\x00\x00\x00\x18ftypheic" + b"0" * 40, 415, "HEIC_UNSUPPORTED"),
    (b"GIF89a" + b"0" * 40, 415, "UNSUPPORTED_TYPE"),
    (b"%PDF-1.4" + b"0" * (10 * 1024 * 1024), 413, "TOO_LARGE"),
])
def test_upload_gate_errors(client, raw, status, code):
    r = upload(client, raw)
    assert r.status_code == status and r.get_json()["error"]["code"] == code


def test_heic_message_text(client):
    r = upload(client, b"\x00\x00\x00\x18ftypheic" + b"0" * 40)
    assert r.get_json()["error"]["message"] == "Apple HEIC photos are not supported. Convert to JPG, PNG or PDF."


def test_upload_without_file_field(client):
    r = client.post("/api/upload", data={}, content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "NO_FILE"


def test_upload_too_many_pages_is_422(client):
    import pymupdf

    d = pymupdf.open()
    for i in range(6):
        d.new_page().insert_text((72, 72), f"page {i}")
    r = upload(client, d.tobytes())
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "TOO_MANY_PAGES"


def test_duplicate_on_second_upload_of_the_same_file(client, invoices_dir, manifest):
    raw = pdf_bytes(invoices_dir, manifest, "01")
    first = upload(client, raw).get_json()
    second = upload(client, raw).get_json()
    assert first["verdict"] == "GREEN"
    assert second["verdict"] == "RED" and "DUPLICATE_CONFIRMED:invoice_number" in codes_of(second)
    assert second["duplicates"]["hard"][0]["id"] == first["id"]


def test_rejected_invoice_stops_blocking(client, invoices_dir, manifest):
    raw = pdf_bytes(invoices_dir, manifest, "01")
    first = upload(client, raw).get_json()
    assert client.post(f"/api/invoices/{first['id']}/reject", json={"reason": "wrong supplier"}).status_code == 200
    assert upload(client, raw).get_json()["verdict"] == "GREEN"


def test_extraction_is_cached_by_file_hash_and_engine(app, client, cfg, invoices_dir, manifest):
    raw = pdf_bytes(invoices_dir, manifest, "01")
    upload(client, raw)
    conn = sqlite3.connect(cfg.DATABASE_PATH)
    n = conn.execute("SELECT COUNT(*) FROM extraction_cache").fetchone()[0]
    engine = conn.execute("SELECT engine_id FROM extraction_cache").fetchone()[0]
    assert n == 1 and engine == app.extensions["svc"].extractor.engine_id
    s = upload(client, raw).get_json()  # served from the cache
    assert s["values"]["invoice_number"]["value"] == "INV-5001"


@pytest.mark.ocr
def test_upload_phone_photo_runs_real_ocr_and_is_never_green(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "06"), "photo.jpg").get_json()
    assert s["source_kind"] == "image" and not s["fallback"]
    assert s["verdict"] == "AMBER" and "NOT_TEXT_VERIFIABLE:document" in codes_of(s)
    assert set(s["grounding"].values()) == {"not_verifiable"}


# ---------------------------------------------------------------- samples


def test_sample_clean_then_second_click_is_a_real_duplicate(client):
    a = sample(client, "clean")
    assert a["replayed"] is True and a["recorded_label"] == "Recorded extraction (rules evaluated live)"
    assert a["verdict"] == "GREEN" and a["as_of"] == "2026-11-28"
    assert a["page_urls"] and client.get(a["page_urls"][0]).status_code == 200
    b = sample(client, "clean")
    assert b["verdict"] == "RED" and "DUPLICATE_CONFIRMED:invoice_number" in codes_of(b)
    assert b["duplicates"]["hard"][0]["reason"] == "Same file already uploaded"


def test_sample_duplicate_is_red_against_the_seed_ledger(client):
    s = sample(client, "duplicate")
    assert s["verdict"] == "RED"
    m = s["duplicates"]["hard"][0]
    assert m["invoice_number"] == "INV-8841" and m["status"] == "paid"


def test_sample_math_eu_and_photo_are_amber(client):
    m = sample(client, "math_eu")
    assert m["verdict"] == "AMBER" and "LINE_SUM_VS_SUBTOTAL:subtotal" in codes_of(m)
    p = sample(client, "photo")
    assert p["verdict"] == "AMBER" and p["source_kind"] == "image"
    assert "NOT_TEXT_VERIFIABLE:document" in codes_of(p)


def test_unknown_sample_is_404(client):
    r = client.post("/api/samples/nope")
    assert r.status_code == 404 and r.get_json()["error"]["code"] == "UNKNOWN_SAMPLE"


def test_recordings_come_from_the_real_local_pipeline():
    from services import sample_service

    for key in sample_service.SAMPLES:
        rec = sample_service.load(key)["recording"]
        assert rec["engine_id"].startswith("local-rules-v") and rec["raw_ai_json"]["engine_id"] == rec["engine_id"]
        assert "pages_read" in rec["raw_ai_json"]["meta"]


# ---------------------------------------------------------------- validate


def test_validate_edit_clears_issue_and_row_edits_keep_other_rows(client):
    s = sample(client, "math_eu")
    rows = s["values"]["line_items"]
    assert len(rows) == 2
    first_before = dict(rows[0])
    new_rows = [{k: rows[0].get(k) for k in ("description", "quantity", "unit_price", "line_total_normalized")},
                {"description": rows[1]["description"], "quantity": "1", "unit_price": "640.00",
                 "line_total_normalized": "640.00"}]
    s2 = validate(client, s["id"], {"line_items": new_rows}).get_json()
    assert "LINE_SUM_VS_SUBTOTAL:subtotal" not in codes_of(s2)
    assert s2["values"]["line_items"][0] == first_before  # untouched row is byte-for-byte what was stored
    assert s2["values"]["line_items"][1]["readability"] == "clear"
    assert "line_items" in s2["edited"]


def test_editing_one_line_item_does_not_reset_other_rows_readability(app, cfg, client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    conn = sqlite3.connect(cfg.DATABASE_PATH)
    vals = json.loads(conn.execute("SELECT final_values_json FROM invoices WHERE id=?", (s["id"],)).fetchone()[0])
    vals["line_items"][0]["readability"] = "uncertain"
    conn.execute("UPDATE invoices SET final_values_json=? WHERE id=?", (json.dumps(vals), s["id"]))
    conn.commit()
    rows = [{k: li.get(k) for k in ("description", "quantity", "unit_price", "line_total_normalized")}
            for li in vals["line_items"]]
    rows[1]["description"] = "Binders (corrected)"
    s2 = validate(client, s["id"], {"line_items": rows}).get_json()
    assert s2["values"]["line_items"][0]["readability"] == "uncertain"
    assert s2["values"]["line_items"][1]["readability"] == "clear"
    assert "LINE_UNCERTAIN:line_items.0" in codes_of(s2)


def test_validate_invalid_edit_is_422_and_persists_nothing(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    r = validate(client, s["id"], {"total_amount": {"normalized": "12,5"}, "invoice_date": {"value": "31/02/2026"}})
    j = r.get_json()
    assert r.status_code == 422 and j["error"]["code"] == "INVALID_EDIT"
    assert set(j["error"]["fields"]) == {"total_amount", "invoice_date"}
    assert client.get(f"/api/invoices/{s['id']}").get_json()["values"] == s["values"]


def test_validate_request_shape_errors(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    assert client.post("/api/validate", data="x", content_type="text/plain").status_code == 415
    assert client.post("/api/validate", data="[1]", content_type="application/json").get_json()["error"]["code"] == "BAD_JSON"
    assert validate(client, "b" * 32).status_code == 404
    r = client.post("/api/validate", json={"invoice_id": s["id"], "acknowledged": ["x" * 81]})
    assert r.status_code == 422 and "acknowledged" in r.get_json()["error"]["fields"]


def test_edit_marks_value_and_reruns_duplicate_check(client, invoices_dir, manifest):
    sample(client, "clean")  # INV-5001 is now in the visitor's ledger
    other = upload(client, pdf_bytes(invoices_dir, manifest, "04")).get_json()  # INV-8842, a different invoice
    assert other["verdict"] == "GREEN"
    s = validate(client, other["id"], {"vendor_name": {"value": "Brightwater Stationery Ltd"},
                                       "invoice_number": {"value": "INV-5001"}}).get_json()
    assert s["verdict"] == "RED" and "DUPLICATE_CONFIRMED:invoice_number" in codes_of(s)
    assert {"vendor_name", "invoice_number"} <= set(s["edited"])
    back = validate(client, other["id"], {"vendor_name": {"value": "Apex Roadworks Ltd"},
                                          "invoice_number": {"value": "INV-8842"}}).get_json()
    assert "DUPLICATE_CONFIRMED:invoice_number" not in codes_of(back)


def test_handwritten_checkbox_forces_amber(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    s2 = validate(client, s["id"], {"has_handwritten_notes": True}).get_json()
    assert s2["verdict"] == "AMBER" and "HANDWRITTEN:document" in codes_of(s2)
    assert validate(client, s["id"], {"has_handwritten_notes": False}).get_json()["verdict"] == "GREEN"


def test_total_competing_clears_when_the_clerk_edits_the_total(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "09")).get_json()
    assert "TOTAL_COMPETING:total_amount" in codes_of(s)
    assert len({c["normalized"] for c in s["candidates"]["total_amount"]}) >= 2
    s2 = validate(client, s["id"], {"total_amount": {"normalized": "1104.00"}}).get_json()
    assert "TOTAL_COMPETING:total_amount" not in codes_of(s2)
    assert "TOTAL_MISMATCH:total_amount" not in codes_of(s2)
    assert s2["grounding"]["total_amount"] == "verified"  # edited money is grounded by its printed forms


def test_total_competing_clears_when_the_clerk_confirms_the_total(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "09")).get_json()
    cur = s["values"]["total_amount"]["normalized"]
    s2 = validate(client, s["id"], {"total_amount": {"normalized": cur, "confirmed": True}}).get_json()
    assert "TOTAL_COMPETING:total_amount" not in codes_of(s2)
    assert s2["values"]["total_amount"]["raw_text"] == s["values"]["total_amount"]["raw_text"]
    assert "REQUIRED_UNCERTAIN:total_amount" not in codes_of(s2)
    assert "total_amount" in s2["edited"]


def test_unconfirmed_same_value_does_not_clear_total_competing(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "09")).get_json()
    cur = s["values"]["total_amount"]["normalized"]
    s2 = validate(client, s["id"], {"total_amount": {"normalized": cur}}).get_json()
    assert "TOTAL_COMPETING:total_amount" in codes_of(s2)


MONEY_CODES = {"REQUIRED_MISSING", "REQUIRED_UNCERTAIN", "MONEY_UNREADABLE", "MONEY_AMBIGUOUS_SEPARATOR",
               "FIELD_UNCERTAIN"}


def test_at_most_one_issue_per_money_field_across_the_pipeline(pipeline):
    for inv_id, run in pipeline.items():
        per_field = {}
        for i in run["result"].issues:
            if i.code in MONEY_CODES:
                per_field.setdefault(i.field, []).append(i.code)
        for fld, found in per_field.items():
            assert len(found) == 1, (inv_id, fld, found)


def test_ambiguous_total_gives_exactly_one_issue_on_that_field():
    from tests.conftest import clean_values, mf, run

    v = clean_values()
    v["total_amount"] = mf(None, "1.140", "uncertain")
    flagged = [i.code for i in run(v).issues if i.field == "total_amount"]
    assert flagged == ["MONEY_AMBIGUOUS_SEPARATOR"]


# ---------------------------------------------------------------- approve, audit, export


def test_approve_flow_with_audit_and_export(client, cfg):
    s = sample(client, "math_eu")
    ids = [i["id"] for i in s["issues"]]
    assert ids and s["approve"]["allowed"] is False
    r = approve(client, s["id"], [])
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "ISSUES_NOT_ACKNOWLEDGED"
    assert set(r.get_json()["error"]["detail"]["unacked"]) == set(ids)
    assert approve(client, s["id"], ids, name="  ").get_json()["error"]["code"] == "REVIEWER_REQUIRED"
    assert client.get(f"/api/invoices/{s['id']}/export").status_code == 409  # not approved yet
    # one edit so the diff has content
    validate(client, s["id"], {"po_number": {"value": "PO-1234"}})
    r = approve(client, s["id"], ids, name="Priya Clerk")
    assert r.status_code == 200
    j = r.get_json()
    assert j["status"] == "approved" and j["export_url"] == f"/api/invoices/{s['id']}/export" and j["approved_at"]
    assert approve(client, s["id"], ids).status_code == 409  # second approve: NOT_PENDING
    assert validate(client, s["id"]).status_code == 409

    conn = sqlite3.connect(cfg.DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM invoices WHERE id=?", (s["id"],)).fetchone()
    assert row["status"] == "approved" and row["reviewer_name"] == "Priya Clerk"
    raw = json.loads(row["raw_ai_json"])
    assert raw["schema"]["po_number"]["value"] != "PO-1234"  # untouched extractor output
    assert json.loads(row["final_values_json"])["po_number"]["value"] == "PO-1234"
    diff = json.loads(row["edit_diff_json"])
    assert diff["po_number"]["after"] == "PO-1234" and set(diff) == {"po_number"}
    snap = json.loads(row["validation_snapshot_json"])
    assert snap["verdict"] == "AMBER" and snap["initial_verdict"] == "AMBER" and set(snap["acknowledged"]) == set(ids)
    assert snap["engine_id"] == row["model_used"]

    e = client.get(j["export_url"])
    assert e.status_code == 200 and "attachment" in e.headers["Content-Disposition"]
    body = json.loads(e.get_data(as_text=True))
    assert body["export_version"] == 1 and body["reviewer_name"] == "Priya Clerk"
    assert body["values"]["po_number"]["value"] == "PO-1234" and "_edited" not in body["values"]
    assert body["notice"] == "This tool does not trigger payment."


def test_green_invoice_approves_without_acknowledgements(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    assert approve(client, s["id"], []).status_code == 200


def test_red_needs_override_note_and_all_acks(client):
    s = sample(client, "duplicate")
    ids = [i["id"] for i in s["issues"]]
    assert s["approve"]["needs_override_note"] is True and s["approve"]["allowed"] is False
    r = approve(client, s["id"], ids)
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "OVERRIDE_NOTE_REQUIRED"
    assert approve(client, s["id"], ids, note="too short").status_code == 422
    ok = validate(client, s["id"], ack=ids, note="Supervisor says pay: original was lost.").get_json()
    assert ok["approve"]["allowed"] is True
    assert approve(client, s["id"], ids, note="Supervisor says pay: original was lost.").status_code == 200


def test_red_edited_away_still_needs_the_override_note(client):
    s = sample(client, "duplicate")
    edited = validate(client, s["id"], {"invoice_number": {"value": "INV-9999"}}).get_json()
    assert edited["verdict"] != "RED" and edited["initial_verdict"] == "RED"
    assert edited["approve"]["needs_override_note"] is True and edited["approve"]["edited_after_red"] is True
    ids = [i["id"] for i in edited["issues"]]
    assert approve(client, s["id"], ids).status_code == 422
    r = approve(client, s["id"], ids, note="Number corrected after supervisor check.")
    assert r.status_code == 200


def test_reject_and_not_pending(client):
    s = sample(client, "math_eu")
    r = client.post(f"/api/invoices/{s['id']}/reject", json={"reviewer_name": "P", "reason": "x" * 501})
    assert r.status_code == 422
    assert client.post(f"/api/invoices/{s['id']}/reject", json={}).get_json() == {"status": "rejected"}
    assert client.post(f"/api/invoices/{s['id']}/reject", json={}).status_code == 409
    assert client.get(f"/api/invoices/{s['id']}").get_json()["status"] == "rejected"


# ---------------------------------------------------------------- sessions, reset, limits


def test_session_isolation_and_reset_only_deletes_own_rows(app, client):
    mine = sample(client, "clean")
    other = app.test_client()
    other.get("/")
    theirs = sample(other, "clean")
    assert theirs["verdict"] == "GREEN"  # the other visitor's click did not make mine a duplicate
    assert other.get(f"/api/invoices/{mine['id']}").status_code == 404
    assert "INV-8841" in other.get("/").get_data(as_text=True)  # SEED is visible to everyone
    r = client.post("/api/reset")
    assert r.get_json() == {"deleted": 1}
    assert client.get(f"/api/invoices/{mine['id']}").status_code == 404
    assert other.get(f"/api/invoices/{theirs['id']}").status_code == 200
    assert sample(client, "clean")["verdict"] == "GREEN"  # ledger is empty again for me
    assert "INV-8841" in client.get("/").get_data(as_text=True)


def test_reset_removes_stored_files(cfg, client):
    import os

    s = sample(client, "clean")
    assert os.listdir(cfg.UPLOAD_DIR)
    client.post("/api/reset")
    assert os.listdir(cfg.UPLOAD_DIR) == []
    assert client.get(s["page_urls"][0]).status_code == 404


def test_rate_limit_returns_429_with_retry_after(tmp_path, extractor):
    app = create_app(make_cfg(tmp_path, UPLOAD_RATE_PER_MIN=2), extractor=extractor, today_fn=lambda: TODAY)
    c = app.test_client()
    c.get("/")
    assert c.post("/api/samples/clean").status_code == 201
    assert c.post("/api/samples/duplicate").status_code == 201
    r = c.post("/api/samples/math_eu")
    assert r.status_code == 429 and r.get_json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["Retry-After"]) >= 1


def test_review_page_script_injection_is_escaped(client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    evil = "</script><img src=x onerror=alert(1)>"
    validate(client, s["id"], {"vendor_name": {"value": evil}})
    html = client.get(f"/review/{s['id']}").get_data(as_text=True)
    assert evil not in html and "</script><img" not in html
    assert "\\u003c/script\\u003e" in html
    state = html.split('<script id="state" type="application/json">')[1].split("</script>")[0]
    assert json.loads(state)["values"]["vendor_name"]["value"] == evil  # still round-trips as data


def test_review_page_renders_and_is_owner_only(app, client, invoices_dir, manifest):
    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    assert client.get(f"/review/{s['id']}").status_code == 200
    other = app.test_client()
    other.get("/")
    assert other.get(f"/review/{s['id']}").status_code == 404
    assert client.get("/review/zzz").status_code == 404


# ---------------------------------------------------------------- caps, cache, db


class FakeInner:
    def __init__(self, engine_id, pages_read=1, pages_total=1):
        self.engine_id, self.calls = engine_id, 0
        self.pages_read, self.pages_total = pages_read, pages_total

    def extract(self, doc):
        from services.document_service import fallback_result

        self.calls += 1
        r = fallback_result("x")
        r.engine_id = self.engine_id
        r.meta = {"pages_read": self.pages_read, "pages_total": self.pages_total}
        return r


class FakeDoc:
    file_hash = "h1"


def test_caching_extractor_reuses_cached_result(tmp_path):
    from app import CachingExtractor

    path = str(tmp_path / "c.db")
    db.init_db(path)
    conn = db.connect(path)
    inner = FakeInner("local-rules-v1")
    ce = CachingExtractor(inner, conn)
    ce.extract(FakeDoc())
    ce.extract(FakeDoc())  # same hash and engine: cache hit, no second extraction
    assert inner.calls == 1


def test_truncated_ocr_result_is_not_cached(tmp_path):
    from app import CachingExtractor

    path = str(tmp_path / "c.db")
    db.init_db(path)
    conn = db.connect(path)
    inner = FakeInner("local-rules-v1", pages_read=1, pages_total=3)
    CachingExtractor(inner, conn).extract(FakeDoc())
    assert db.cache_get(conn, "h1", "local-rules-v1") is None


def test_db_seed_is_rewritten_each_boot_and_never_returned(tmp_path):
    path = str(tmp_path / "s.db")
    db.init_db(path)
    db.init_db(path)
    conn = db.connect(path)
    rows = conn.execute("SELECT * FROM invoices WHERE session_id='SEED'").fetchall()
    assert len(rows) == 3 and {r["status"] for r in rows} == {"paid"}
    apex = next(r for r in rows if r["invoice_number"] == "INV-8841")
    assert apex["vendor_name"] == "Apex Roadworks Ltd" and apex["vendor_tax_id"]
    assert db.get_invoice(conn, apex["id"], "SEED") is None
    assert db.get_invoice(conn, apex["id"], "someone") is None
    assert db.delete_session(conn, "SEED") == (0, [])
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    ledger = db.ledger_rows(conn, "visitor")
    assert len(ledger) == 3 and {r["session_id"] for r in ledger} == {"SEED"}


def test_empty_env_default_engine_is_local():
    from services.extractors import get_extractor

    assert get_extractor(Config).engine_id.startswith("local-rules-v")


def _insert_pending(conn, session_id="visitor"):
    values = json.dumps({"vendor_name": {"value": "Acme Ltd"}})
    db.insert_invoice(conn, {
        "id": "a" * 32, "session_id": session_id, "file_hash": "fh", "status": "pending", "verdict": "GREEN",
        "final_values_json": values, "validation_snapshot_json": "{}", "source_kind": "digital_pdf",
        "fallback": 0, "created_at": db.now_iso()})
    return "a" * 32


def test_update_working_refuses_a_non_pending_row(tmp_path):
    path = str(tmp_path / "u.db")
    db.init_db(path)
    conn = db.connect(path)
    inv = _insert_pending(conn)
    ledger = {"vendor_name": "Other Ltd"}
    assert db.update_working(conn, inv, values_json='{"x": 1}', verdict="AMBER", snapshot_json="{}", ledger=ledger)
    assert db.approve(conn, inv, "visitor", reviewer_name="A", override_note=None, edit_diff_json="{}",
                      snapshot_json="{}", values_json='{"x": 1}', verdict="AMBER")
    assert not db.update_working(conn, inv, values_json='{"x": 2}', verdict="RED", snapshot_json="{}",
                                 ledger={"vendor_name": "Changed Ltd"})
    row = conn.execute("SELECT final_values_json, verdict, vendor_name FROM invoices WHERE id = ?", (inv,)).fetchone()
    assert (row["final_values_json"], row["verdict"], row["vendor_name"]) == ('{"x": 1}', "AMBER", "Other Ltd")


def test_edit_that_races_with_approve_cannot_overwrite_the_approved_record(client, cfg, invoices_dir, manifest,
                                                                          monkeypatch):
    import app as app_module

    s = upload(client, pdf_bytes(invoices_dir, manifest, "01")).get_json()
    assert s["verdict"] == "GREEN"
    real_apply = app_module.apply_edits

    def approve_in_between(values, edits):
        # a second request approves after /api/validate checked the status and before it writes
        other = db.connect(cfg.DATABASE_PATH)
        sid = other.execute("SELECT session_id FROM invoices WHERE id = ?", (s["id"],)).fetchone()["session_id"]
        assert db.approve(other, s["id"], sid, reviewer_name="Other Clerk", override_note=None, edit_diff_json="{}",
                          snapshot_json="{}", values_json=json.dumps(values), verdict="GREEN")
        other.close()
        return real_apply(values, edits)

    monkeypatch.setattr(app_module, "apply_edits", approve_in_between)
    r = validate(client, s["id"], {"vendor_name": {"value": "Someone Else Ltd"}})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "NOT_PENDING"
    body = client.get(f"/api/invoices/{s['id']}/export").get_json()
    assert body["status"] == "approved" and body["verdict"] == "GREEN" and body["reviewer_name"] == "Other Clerk"
    assert body["values"]["vendor_name"]["value"] == "Brightwater Stationery Ltd"
