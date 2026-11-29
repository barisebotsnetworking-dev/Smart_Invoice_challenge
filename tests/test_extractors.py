import json
from types import SimpleNamespace

import pytest

from config import Config
from services.extractors import get_extractor, local_engine_id
from services.extractors.local_extractor import LocalExtractor


def result_of(pipeline, key):
    return pipeline[key]["out"].result


# ---------------------------------------------------------------- local extractor on the generated PDFs

def test_local_01_fields_labels_and_line_items(pipeline):
    s = result_of(pipeline, "01").schema
    assert (s.vendor_name.value, s.invoice_number.value, s.po_number.value) == (
        "Brightwater Stationery Ltd", "INV-5001", "PO-4471")
    assert s.vendor_tax_id.value == "GB 246 8101 35"  # not the customer's GB 999 8888 77
    assert (s.subtotal.normalized, s.total_amount.normalized, s.currency) == ("1260.00", "1260.00", "GBP")
    assert [(i.description, i.quantity, i.unit_price, i.line_total_normalized) for i in s.line_items] == [
        ("A4 Copier Paper, 80gsm (box of 5)", "20", "18.00", "360.00"),
        ("Ring Binder A4, 4D (pack of 10)", "100", "9.00", "900.00")]


def test_local_05_european_format(pipeline):
    s = result_of(pipeline, "05").schema
    assert s.total_amount.raw_text == "1.140,00" and s.total_amount.normalized == "1140.00"
    assert s.currency == "EUR" and s.invoice_date.raw_text.count(".") == 2
    assert [i.line_total_normalized for i in s.line_items] == ["500.00", "540.00"]


def test_local_09_competing_totals_keep_amount_due_and_candidates(pipeline):
    r = result_of(pipeline, "09")
    assert r.schema.total_amount.normalized == "3414.00" and r.schema.total_amount.readability == "uncertain"
    assert {"3414.00", "1104.00", "2310.00"} <= {c["normalized"] for c in r.candidates["total_amount"]}


def test_digital_meta_has_page_counts_so_results_are_cacheable(pipeline):
    for key in ("01", "04", "05", "09"):
        m = result_of(pipeline, key).meta
        assert m["pages_read"] == m["pages_total"] == 1


def test_08a_is_a_statement_not_an_invoice(pipeline):
    assert result_of(pipeline, "08a").schema.document_category == "statement_or_other"


# ---------------------------------------------------------------- end to end verdicts through the real pipeline

@pytest.mark.parametrize("key,verdict", [("01", "GREEN"), ("02a", "RED"), ("02b", "RED"), ("03", "RED"),
                                         ("04", "GREEN"), ("05", "AMBER"), ("08a", "RED"), ("08b", "AMBER"),
                                         ("09", "AMBER")])
def test_pipeline_verdict(pipeline, manifest, invoices_dir, key, verdict):
    expected = json.loads((invoices_dir / f"{key}.expected.json").read_text(encoding="utf-8"))
    assert expected["verdict"] == verdict
    assert pipeline[key]["result"].verdict == verdict
    got = {i.code for i in pipeline[key]["result"].issues}
    assert set(expected["expected_codes"]) <= got


def test_01_reaches_green_with_no_issues(pipeline):
    assert pipeline["01"]["result"].verdict == "GREEN" and pipeline["01"]["result"].issues == []


def test_extraction_is_deterministic(invoices_dir, extractor):
    from services.document_service import extract_document

    raw = (invoices_dir / "05_eu_format.pdf").read_bytes()
    a = extract_document(raw, Config, extractor).result
    b = extract_document(raw, Config, extractor).result
    assert a.schema.model_dump() == b.schema.model_dump() and a.candidates == b.candidates


def test_engine_id_carries_versions_and_config():
    eid = local_engine_id(Config)
    assert eid.startswith("local-rules-v") and "rapidocr-" in eid and f"-p{Config.OCR_MAX_PAGES}" in eid


# ---------------------------------------------------------------- engine

def cfg_with(**kw):
    return SimpleNamespace(**{**{k: getattr(Config, k) for k in dir(Config) if k.isupper()}, **kw})


def test_get_extractor_returns_the_local_extractor():
    ex = get_extractor(cfg_with())
    assert isinstance(ex, LocalExtractor) and ex.engine_id == local_engine_id(Config)
    assert ex.engine_id.startswith("local-rules-v")
