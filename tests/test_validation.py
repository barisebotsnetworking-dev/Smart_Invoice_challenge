from datetime import date
from decimal import Decimal

from services.edits import apply_edits
from services.validation_service import approve_gate
from tests.conftest import (MISSING_M, TODAY, clean_values, codes, digital_ctx, mf, run, tf)

SEED = {"id": "s1", "session_id": "SEED", "vendor_name": "Apex Roadworks Ltd", "vendor_tax_id": "GB 123 4567 89",
        "invoice_number": "INV-8841", "invoice_date": "2026-03-14", "total_amount": "1368.00", "file_hash": None,
        "status": "paid"}


def test_green_reachable_no_tax_no_discount():
    r = run(clean_values())
    assert r.verdict == "GREEN" and r.issues == []
    assert r.computed["subtotal_used"] == "1260.00"


def test_green_when_subtotal_missing_uses_line_sum():
    v = clean_values()
    v["subtotal"] = MISSING_M
    r = run(v)
    assert r.verdict == "GREEN" and r.computed["subtotal_used"] == "1260.00"


def test_scan_cannot_be_green():
    r = run(clean_values(), digital_ctx(source_kind="image", grounding={}))
    assert r.verdict == "AMBER" and "NOT_TEXT_VERIFIABLE:document" in codes(r)


def test_extraction_fallback_never_green():
    r = run(clean_values(), digital_ctx(source_kind="fallback", fallback=True, fallback_reason="OCR_FAILED"))
    assert r.verdict == "AMBER" and "EXTRACTION_FALLBACK:document" in codes(r)


def test_internal_guard_catches_inconsistent_input():
    r = run(clean_values(), digital_ctx(grounding={}))
    assert r.verdict == "AMBER" and "INTERNAL_GUARD:document" in codes(r)


def test_missing_required_fields_are_amber():
    v = clean_values()
    v["vendor_name"] = {"value": None, "raw_text": None, "readability": "missing", "source_quote": None}
    r = run(v)
    assert r.verdict == "AMBER" and "REQUIRED_MISSING:vendor_name" in codes(r)


def test_missing_total_gives_only_required_missing():
    v = clean_values()
    v["total_amount"] = MISSING_M
    ids = [i.id for i in run(v).issues if i.field == "total_amount"]
    assert ids == ["REQUIRED_MISSING:total_amount"]


def test_ambiguous_total_gives_exactly_one_issue_for_the_field():
    v = clean_values()
    v["total_amount"] = {"normalized": None, "raw_text": "1.140", "readability": "uncertain", "source_quote": None}
    ids = [i.id for i in run(v).issues if i.field == "total_amount"]
    assert ids == ["MONEY_AMBIGUOUS_SEPARATOR:total_amount"]


def test_no_duplicate_issue_ids():
    v = clean_values()
    v["total_amount"] = mf("100.00", "999.00", "uncertain")
    ids = [i.id for i in run(v).issues]
    assert len(ids) == len(set(ids))


def test_printed_vs_normalized_mismatch():
    v = clean_values()
    v["total_amount"] = mf("1260.00", "1,160.00")
    assert "MONEY_PRINTED_MISMATCH:total_amount" in codes(run(v))


def test_date_rules():
    v = clean_values()
    v["invoice_date"] = {"value": None, "raw_text": "03/04/2026", "readability": "uncertain", "source_quote": None}
    assert "DATE_AMBIGUOUS:invoice_date" in codes(run(v))
    v = clean_values()
    v["due_date"] = tf("2026-11-01", "01 Nov 2026")
    assert "DUE_BEFORE_INVOICE:due_date" in codes(run(v))
    v = clean_values()
    v["invoice_date"] = tf("2026-12-10", "10 Dec 2026")
    assert "DATE_FUTURE:invoice_date" in codes(run(v))
    v = clean_values()
    v["invoice_date"] = tf("2026-03-01", "01 Mar 2026")
    assert "DATE_STALE:invoice_date" in codes(run(v))


def test_math_mismatches():
    v = clean_values()
    v["line_items"][0]["line_total_normalized"] = "370.00"
    r = run(v)
    assert "LINE_MATH:line_items.0" in codes(r) and "LINE_SUM_VS_SUBTOTAL:subtotal" in codes(r)
    v = clean_values()
    v["total_amount"] = mf("1300.00", "1,300.00")
    assert "TOTAL_MISMATCH:total_amount" in codes(run(v))


def test_tolerance_is_two_pence():
    v = clean_values()
    v["total_amount"] = mf("1260.02", "1,260.02")
    assert "TOTAL_MISMATCH:total_amount" not in codes(run(v))
    v["total_amount"] = mf("1260.03", "1,260.03")
    assert "TOTAL_MISMATCH:total_amount" in codes(run(v))


def test_missing_po_only_above_threshold():
    v = clean_values()
    v["po_number"] = {"value": None, "raw_text": None, "readability": "missing", "source_quote": None}
    assert "PO_MISSING:po_number" in codes(run(v))
    assert "PO_MISSING:po_number" not in codes(run(v, po_threshold=Decimal("5000")))


def test_credit_note_is_amber_and_statement_is_red():
    v = clean_values()
    v["document_category"] = "credit_note"
    assert run(v).verdict == "AMBER" and "CREDIT_NOTE:document" in codes(run(v))
    v["document_category"] = "statement_or_other"
    assert run(v).verdict == "RED"


def test_handwritten_and_poor_quality_are_amber():
    v = clean_values()
    v["has_handwritten_notes"] = True
    v["document_quality"] = "poor"
    c = codes(run(v))
    assert "HANDWRITTEN:document" in c and "POOR_QUALITY:document" in c


def test_not_in_text_layer_is_amber():
    ctx = digital_ctx()
    ctx.grounding["total_amount"] = "not_found"
    assert "NOT_IN_TEXT_LAYER:total_amount" in codes(run(clean_values(), ctx))


def test_field_uncertain_tax_is_amber():
    v = clean_values()
    v["tax_amount"] = {"normalized": None, "raw_text": "228.00", "readability": "uncertain", "source_quote": None}
    r = run(v)
    assert r.verdict == "AMBER" and "FIELD_UNCERTAIN:tax_amount" in codes(r)


def test_hard_duplicate_is_red_and_soft_is_amber():
    v = clean_values()
    v["vendor_name"], v["invoice_number"], v["vendor_tax_id"] = tf("Apex Road Works Ltd"), tf("INV-8841"), tf("GB 123 4567 89")
    assert run(v, ledger=[SEED]).verdict == "RED"
    v["vendor_name"], v["vendor_tax_id"] = tf("Apex Roadwork Ltd"), tf(None, None, "missing")
    r = run(v, ledger=[SEED])
    assert r.verdict == "AMBER" and "DUPLICATE_PROBABLE:invoice_number" in codes(r)


def test_consecutive_invoice_is_not_flagged():
    v = clean_values()
    v["vendor_name"], v["vendor_tax_id"], v["invoice_number"] = tf("Apex Roadworks Ltd"), tf("GB 123 4567 89"), tf("INV-8842")
    v["subtotal"] = mf("1260.00")
    assert run(v, ledger=[SEED]).verdict == "GREEN"


def test_competing_total_flag_clears_after_clerk_edit():
    v = clean_values()
    cands = [{"normalized": "3414.00", "raw_text": "3,414.00", "role": "final_total"},
             {"normalized": "1104.00", "raw_text": "1,104.00", "role": "other_total"}]
    v["total_amount"] = mf("3414.00", "3,414.00", "uncertain")
    ctx = digital_ctx(candidates={"total_amount": cands})
    assert "TOTAL_COMPETING:total_amount" in codes(run(v, ctx))
    assert "REQUIRED_UNCERTAIN:total_amount" not in codes(run(v, ctx))  # one issue per field and problem
    edited, errs = apply_edits(v, {"total_amount": {"normalized": "1260.00"}})
    assert not errs
    assert "TOTAL_COMPETING:total_amount" not in codes(run(edited, ctx))


def test_edit_line_item_keeps_other_rows_uncertain():
    v = clean_values()
    v["line_items"][0]["readability"] = "uncertain"
    rows = [dict(description=li["description"], quantity=li["quantity"], unit_price=li["unit_price"],
                 line_total_normalized=li["line_total_normalized"]) for li in v["line_items"]]
    rows[1]["description"] = "Binders A4"
    edited, errs = apply_edits(v, {"line_items": rows})
    assert not errs
    assert edited["line_items"][0]["readability"] == "uncertain"
    assert edited["line_items"][1]["readability"] == "clear"
    assert "LINE_UNCERTAIN:line_items.0" in codes(run(edited))


def test_unchanged_field_edit_keeps_raw_text():
    v = clean_values()
    edited, _ = apply_edits(v, {"invoice_date": {"value": "2026-11-18"}, "vendor_name": {"value": "Brightwater Stationery Ltd"}})
    assert edited["invoice_date"]["raw_text"] == "18 Nov 2026" and not edited["_edited"]


def test_invalid_edits_are_reported():
    _, errs = apply_edits(clean_values(), {"total_amount": {"normalized": "12,5"}, "invoice_date": {"value": "18/11/2026"}})
    assert set(errs) == {"total_amount", "invoice_date"}


def test_long_numeric_strings_do_not_crash():
    v = clean_values()
    v["total_amount"] = mf("9" * 40, "9" * 40)
    v["line_items"][0]["quantity"] = "9" * 40
    r = run(v)
    assert r.verdict == "AMBER"


def test_approve_gate_green_amber_red():
    g = run(clean_values())
    assert approve_gate(g, set(), None, initial_verdict="GREEN").allowed
    v = clean_values()
    v["po_number"] = {"value": None, "raw_text": None, "readability": "missing", "source_quote": None}
    a = run(v)
    assert not approve_gate(a, set(), None, initial_verdict="AMBER").allowed
    assert approve_gate(a, {i.id for i in a.issues}, None, initial_verdict="AMBER").allowed
    v["document_category"] = "statement_or_other"
    red = run(v)
    acks = {i.id for i in red.issues}
    assert not approve_gate(red, acks, "short", initial_verdict="RED").allowed
    assert approve_gate(red, acks, "Supervisor agreed by phone, see ticket 4411.", initial_verdict="RED").allowed


def test_red_edited_to_invoice_still_needs_override():
    v = clean_values()
    v["document_category"] = "invoice"
    d = approve_gate(run(v), set(), None, initial_verdict="RED")
    assert d.edited_after_red and d.needs_override_note and not d.allowed
