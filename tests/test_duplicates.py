from datetime import date
from decimal import Decimal

from services.duplicate_service import (canon_invoice_no, canon_vendor, find_duplicates, vendor_match,
                                        visible_ledger)

SEED = {"id": "s1", "session_id": "SEED", "vendor_name": "Apex Roadworks Ltd", "vendor_tax_id": "GB 123 4567 89",
        "invoice_number": "INV-8841", "invoice_date": "2026-03-14", "total_amount": "1368.00", "file_hash": None,
        "status": "paid"}


def dup(name="Apex Roadworks Ltd", tax=None, no="INV-8841", total=Decimal("100"), d=date(2026, 3, 20),
        fh="x", ledger=None, current_id=None):
    return find_duplicates(name, tax, no, total, d, fh, ledger if ledger is not None else [SEED], current_id)


def test_ratio_facts():
    assert canon_vendor("Apex Road Works Ltd") == canon_vendor("Apex Roadworks Ltd") == "apexroadworks"
    assert vendor_match("Apex Roadwork Ltd", None, "Apex Roadworks Ltd", None) == "fuzzy"


def test_road_works_spelling_same_number_is_hard():
    hard, soft = dup(name="Apex Road Works Ltd")
    assert len(hard) == 1 and soft == []


def test_fuzzy_vendor_same_number_is_soft_not_hard():
    hard, soft = dup(name="Apex Roadwork Ltd")
    assert hard == [] and len(soft) == 1


def test_lookalike_invoice_numbers_match():
    assert canon_invoice_no("INV-884I") == canon_invoice_no("INV-8841")
    assert canon_invoice_no("INV-0042") == canon_invoice_no("INV-42")
    hard, _ = dup(no="INV-884I")
    assert len(hard) == 1


def test_consecutive_numbers_not_flagged():
    hard, soft = dup(no="INV-8842", total=Decimal("912.00"), d=date(2026, 11, 20))
    assert hard == [] and soft == []


def test_different_vendors_same_number_no_flag():
    hard, soft = dup(name="Zenith Cleaning Ltd", total=Decimal("5.00"))
    assert hard == [] and soft == []


def test_same_file_hash_is_hard():
    row = dict(SEED, id="p1", file_hash="abc", invoice_number="OTHER")
    hard, _ = dup(name="Whoever", no="Z-1", fh="abc", ledger=[row])
    assert hard and hard[0][0] == "Same file already uploaded"


def test_soft_duplicate_within_and_beyond_14_days():
    row = dict(SEED, invoice_number="INV-1")
    _, near = dup(no="INV-2", total=Decimal("1368.00"), d=date(2026, 3, 28), ledger=[row])
    _, far = dup(no="INV-2", total=Decimal("1368.00"), d=date(2026, 3, 30), ledger=[row])
    assert len(near) == 1 and far == []


def test_rejected_rows_ignored():
    hard, soft = dup(ledger=[dict(SEED, status="rejected")])
    assert hard == [] and soft == []


def test_current_row_excluded_on_edit():
    hard, _ = dup(ledger=[dict(SEED, id="me", status="pending")], current_id="me")
    assert hard == []


def test_session_isolation_and_seed_visible_to_all():
    rows = [SEED, dict(SEED, id="a1", session_id="alice"), dict(SEED, id="b1", session_id="bob")]
    assert {r["id"] for r in visible_ledger(rows, "alice")} == {"s1", "a1"}
    assert {r["id"] for r in visible_ledger(rows, "carol")} == {"s1"}


def test_customer_tax_id_must_not_make_two_suppliers_duplicates():
    """Finding 8: the validation layer passes no tax id when it is uncertain, so only the names decide."""
    from tests.conftest import clean_values, run, tf, digital_ctx
    v = clean_values()
    v["vendor_name"] = tf("Zenith Cleaning Ltd")
    v["vendor_tax_id"] = tf("GB 999 8888 77", read="uncertain")
    v["invoice_number"] = tf("1001")
    other = {"id": "o1", "session_id": "SEED", "vendor_name": "Brightwater Stationery Ltd",
             "vendor_tax_id": "GB 999 8888 77", "invoice_number": "1001", "invoice_date": "2026-11-01",
             "total_amount": "50.00", "file_hash": None, "status": "paid"}
    r = run(v, digital_ctx(), [other])
    assert "DUPLICATE_CONFIRMED:invoice_number" not in {i.id for i in r.issues}
    # control: had the (customer's) id been trusted as the vendor's, the same data would be a false RED
    v["vendor_tax_id"] = tf("GB 999 8888 77", read="clear")
    assert "DUPLICATE_CONFIRMED:invoice_number" in {i.id for i in run(v, digital_ctx(), [other]).issues}
