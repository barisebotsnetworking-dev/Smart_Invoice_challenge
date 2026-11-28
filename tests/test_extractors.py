import json
import time
from types import SimpleNamespace

import pytest

from config import Config
from services.extractors import get_extractor, local_engine_id
from services.extractors.base import ExtractionError
from services.extractors.gemini_extractor import GeminiExtractor
from services.extractors.local_extractor import LocalExtractor
from services.schemas import InvoiceExtractionSchema
from tests.conftest import clean_values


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


# ---------------------------------------------------------------- engine selection

def cfg_with(**kw):
    return SimpleNamespace(**{**{k: getattr(Config, k) for k in dir(Config) if k.isupper()}, **kw})


def test_get_extractor_selection():
    assert isinstance(get_extractor(cfg_with()), LocalExtractor)
    assert isinstance(get_extractor(cfg_with(EXTRACTION_ENGINE="gemini", GEMINI_API_KEY="")), LocalExtractor)
    assert isinstance(get_extractor(cfg_with(EXTRACTION_ENGINE="auto", GEMINI_API_KEY="")), LocalExtractor)
    assert isinstance(get_extractor(cfg_with(EXTRACTION_ENGINE="nonsense")), LocalExtractor)


# ---------------------------------------------------------------- Gemini extractor: mocked client only (UNVERIFIED live)

class FakeErr(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


class FakeClient:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.models = SimpleNamespace(generate_content=self._gen)

    def _gen(self, **kw):
        self.calls += 1
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return SimpleNamespace(text=o)


def good_json():
    from services.schemas import InvoiceExtractionSchema as S

    v = clean_values()
    v.pop("_edited", None)
    return S.model_validate(v).model_dump_json()


@pytest.fixture
def prepared(invoices_dir):
    from services.document_service import gate, prepare

    raw = (invoices_dir / "01_clean_digital.pdf").read_bytes()
    return prepare(raw, gate(raw).kind, Config, deadline=time.monotonic() + 30)


def make(client, sleeps):
    return GeminiExtractor(cfg_with(GEMINI_MODEL="gemini-test"), client=client, sleep=sleeps.append)


def test_gemini_success_sets_engine_and_page_meta(prepared):
    sleeps = []
    r = make(FakeClient([good_json()]), sleeps).extract(prepared)
    assert r.engine_id == "gemini-gemini-test" and r.meta["pages_read"] == r.meta["pages_total"] == 1
    assert isinstance(r.schema, InvoiceExtractionSchema) and sleeps == []


def test_gemini_retries_429_and_5xx_with_1_2_4_second_sleeps(prepared):
    sleeps = []
    c = FakeClient([FakeErr(429), FakeErr(503), FakeErr(500), good_json()])
    r = make(c, sleeps).extract(prepared)
    assert c.calls == 4 and sleeps == [1, 2, 4] and r.schema.vendor_name.value


def test_gemini_gives_up_after_retries(prepared):
    sleeps = []
    c = FakeClient([FakeErr(429)] * 4)
    with pytest.raises(ExtractionError) as e:
        make(c, sleeps).extract(prepared)
    assert e.value.code == "ENGINE_ERROR" and c.calls == 4 and sleeps == [1, 2, 4]


def test_gemini_does_not_retry_client_errors(prepared):
    sleeps = []
    c = FakeClient([FakeErr(400), good_json()])
    with pytest.raises(ExtractionError):
        make(c, sleeps).extract(prepared)
    assert c.calls == 1 and sleeps == []


def test_gemini_schema_failure_is_extraction_error(prepared):
    with pytest.raises(ExtractionError) as e:
        make(FakeClient(["{not json"]), []).extract(prepared)
    assert e.value.code == "ENGINE_ERROR"
