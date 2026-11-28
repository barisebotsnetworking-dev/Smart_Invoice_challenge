import copy
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Config  # noqa: E402
from services.layout import Cell, Line  # noqa: E402
from services.validation_service import ValidationContext, evaluate  # noqa: E402

TODAY = date(2026, 11, 28)
PO_THRESHOLD = Decimal("500.00")


def tf(value, raw=None, read="clear"):
    return {"value": value, "raw_text": raw if raw is not None else value, "readability": read, "source_quote": None}


def mf(norm, raw=None, read="clear"):
    return {"normalized": norm, "raw_text": raw if raw is not None else norm, "readability": read,
            "source_quote": None}


MISSING_T = {"value": None, "raw_text": None, "readability": "missing", "source_quote": None}
MISSING_M = {"normalized": None, "raw_text": None, "readability": "missing", "source_quote": None}


def clean_values():
    """A clean digital invoice: no tax line, no discount line, PO present, balanced."""
    return copy.deepcopy({
        "document_category": "invoice", "document_type_label": "INVOICE",
        "vendor_name": tf("Brightwater Stationery Ltd"), "vendor_tax_id": tf("GB 246 8101 35"),
        "invoice_number": tf("INV-5001"), "po_number": tf("PO-4471"),
        "invoice_date": tf("2026-11-18", "18 Nov 2026"), "due_date": tf("2026-12-18", "18 Dec 2026"),
        "currency": "GBP",
        "line_items": [
            {"description": "Paper", "quantity": "20", "unit_price": "18.00", "line_total_normalized": "360.00",
             "line_total_raw": "360.00", "readability": "clear"},
            {"description": "Binders", "quantity": "100", "unit_price": "9.00", "line_total_normalized": "900.00",
             "line_total_raw": "900.00", "readability": "clear"}],
        "subtotal": mf("1260.00", "1,260.00"), "tax_amount": MISSING_M, "discount_amount": MISSING_M,
        "total_amount": mf("1260.00", "1,260.00"), "has_handwritten_notes": False, "document_quality": "high"})


def digital_ctx(**kw):
    base = dict(source_kind="digital_pdf", file_hash="h-new",
                grounding={k: "verified" for k in ("vendor_name", "invoice_number", "invoice_date", "total_amount")})
    base.update(kw)
    return ValidationContext(**base)


def run(values, ctx=None, ledger=None, current_id=None, today=TODAY, **kw):
    return evaluate(values, ctx or digital_ctx(), ledger or [], current_id=current_id, today=today,
                    po_threshold=kw.get("po_threshold", PO_THRESHOLD), stale_days=kw.get("stale_days", 180))


def codes(result):
    return {i.id for i in result.issues}


def mk_lines(rows, page_h=842.0, step=16.0, y0=100.0):
    """rows: list of str or list of (text, x0). Each cell is 5.5 pt per character wide and 10 pt high."""
    out = []
    for i, row in enumerate(rows):
        if isinstance(row, str):
            row = [(row, 40.0)]
        top = y0 + i * step
        cells = [Cell(t, x, top, x + len(t) * 5.5, top + 10.0, 1.0) for t, x in row]
        out.append(Line(page=0, cells=cells, page_h=page_h))
    return out


@pytest.fixture(scope="session")
def invoices_dir(tmp_path_factory):
    """Generate the test invoices once per session (reportlab is a dev dependency)."""
    from tools.generate_test_invoices import build

    d = tmp_path_factory.mktemp("invoices")
    build(date(2026, 11, 28), d)
    return d


@pytest.fixture(scope="session")
def manifest(invoices_dir):
    return json.loads((invoices_dir / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def extractor():
    from services.extractors import get_extractor

    return get_extractor(Config)


@pytest.fixture(scope="session")
def pipeline(invoices_dir, manifest, extractor):
    """id -> run result (values, result, out) with prior invoices put in the ledger, like eval does."""
    from services.seed_data import SEED_ROWS
    from tools.run_pipeline import ledger_row_from, run_one

    done = {}
    for e in manifest["invoices"]:
        ledger = list(SEED_ROWS)
        for pid in e.get("prior", []):
            ledger.append(ledger_row_from(done[pid], pid))
        done[e["id"]] = run_one(e, invoices_dir, extractor, TODAY, ledger)
    return done
