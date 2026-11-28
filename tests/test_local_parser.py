import pytest

from services.local_parser import (classify_label, detect_title, find_money_tokens, parse_date_token, parse_document)
from tests.conftest import mk_lines


def parse(rows, **kw):
    return parse_document(mk_lines(rows), ocr=kw.get("ocr", False), document_quality="high")


def toks(text):
    return [t.raw for t in find_money_tokens(text)]


@pytest.mark.parametrize("text,expected", [
    ("£1,450.00", ["£1,450.00"]), ("Rs. 500.00", ["Rs. 500.00"]), ("₹1,45,000.50", ["₹1,45,000.50"]),
    ("(1,200.00)", ["(1,200.00)"]), ("1.140,00", ["1.140,00"]), ("VAT20%228.00", ["228.00"]),
    ("TotalDueGBP1,368.00", ["1,368.00"]), ("EUR1.140,00", ["1.140,00"]), ("INV8841", []),
    ("ABC1234.50", []), ("1" * 20, []), ("Invoice INV-5001", []), ("Total 50.00-", ["50.00-"]),
])
def test_money_re_ocr_tokens(text, expected):
    assert toks(text) == expected


@pytest.mark.parametrize("label,role", [
    ("Total incl. VAT", "t2"), ("Total excl. VAT", "subtotal"), ("VAT 20%", "tax"), ("TotalGBP", "t2"),
    ("Balance less payments", None), ("Total Due GBP", "t1"), ("Amount due", "t1"), ("Invoice total", "t2"),
    ("Balance brought forward", "competitor"), ("Discount", "discount"), ("Total", "t3"), ("Total VAT", "tax"),
    ("Tax Invoice", None), ("VAT No: GB 123 4567", None), ("Amount paid", "paid"),
])
def test_role_classification(label, role):
    assert classify_label(label) == role


def test_title_full_match_only():
    assert detect_title(mk_lines(["INVOICE"]))[0] == "invoice"
    assert detect_title(mk_lines(["Tax Invoice"]))[0] == "invoice"
    assert detect_title(mk_lines(["Credit Note"]))[0] == "credit_note"
    assert detect_title(mk_lines(["Statement of Account"]))[0] == "statement_or_other"
    assert detect_title(mk_lines(["Invoice Date: 01 Nov 2026"]))[2] is False
    assert detect_title(mk_lines(["See statement below"]))[2] is False


def test_pro_forma_is_not_an_invoice():
    assert detect_title(mk_lines(["Pro Forma Invoice"]))[0] == "statement_or_other"


def test_remittance_advice_late_in_document_does_not_turn_invoice_red():
    rows = ["INVOICE"] + [f"filler line {i}" for i in range(28)] + ["Remittance Advice"]
    cat, label, found, warns = detect_title(mk_lines(rows))
    assert cat == "invoice" and label == "INVOICE"


def test_second_title_inside_window_keeps_topmost():
    cat, _, _, warns = detect_title(mk_lines(["INVOICE", "Remittance Advice"]))
    assert cat == "invoice" and warns and warns[0].startswith("SECOND_TITLE")


def test_labels_without_spaces_and_header_over_value():
    out = parse([
        "Acme Supplies Ltd", "INVOICE",
        [("Invoice No", 40), ("Invoice Date", 200), ("Due Date", 360)],
        [("INV-77", 40), ("2026-11-02", 200), ("02 Dec 2026", 360)],
        "InvoiceDate:14Mar2026", "PONumber:PO-9",
    ]).schema
    assert out.invoice_number.value == "INV-77"
    assert out.invoice_date.raw_text == "2026-11-02" or out.invoice_date.raw_text == "14Mar2026"
    assert out.po_number.value == "PO-9"
    assert out.due_date.value == "2026-12-02"


def test_dates_numeric_ambiguity_rules():
    assert parse_date_token("14/03/2026") == ("2026-03-14", "ok")
    assert parse_date_token("03/14/2026") == ("2026-03-14", "ok")
    assert parse_date_token("03/04/2026") == (None, "ambiguous")
    assert parse_date_token("05/05/2026") == ("2026-05-05", "ok")
    assert parse_date_token("31/02/2026") == (None, "invalid")
    assert parse_date_token("14Mar2026") == ("2026-03-14", "ok")
    assert parse_date_token("March 3rd, 2026") == ("2026-03-03", "ok")


def test_ambiguous_invoice_date_is_uncertain_with_no_value():
    f = parse(["Acme Ltd", "INVOICE", "Invoice No: A-1", "Invoice Date: 03/04/2026"]).schema.invoice_date
    assert f.value is None and f.raw_text == "03/04/2026" and f.readability == "uncertain"


def test_po_box_and_portal_are_not_po_numbers():
    s = parse(["Acme Ltd", "INVOICE", "PO Box 12345", "Portal2024 reference"]).schema
    assert s.po_number.readability == "missing"


def test_tax_id_rules():
    def tax(line):
        return parse(["Acme Ltd", line]).schema.vendor_tax_id
    assert tax("VAT No: GB123456789 Invoice No: INV-1").value == "GB123456789"
    assert tax("Tinsley Road 12345").readability == "missing"
    assert tax("Tax Invoice INV-5001").readability == "missing"
    assert tax("VAT No: GB 123 4567 89").raw_text == "GB 123 4567 89"
    assert tax("VAT 20%  228.00").readability == "missing"


def test_tax_id_merged_cells_cut_at_cell_boundary():
    s = parse(["Acme Ltd", [("VAT No: GB123456789", 40), ("Invoice No: INV-1", 300)]]).schema
    assert s.vendor_tax_id.value == "GB123456789" and s.invoice_number.value == "INV-1"


def test_customer_tax_id_is_not_the_vendor_tax_id():
    rows = ["Acme Ltd", "VAT No: GB 246 8101 35", "INVOICE",
            [("Invoice No: A-7", 40), ("Bill To:", 340)],
            [("Invoice Date: 01 Nov 2026", 40), ("City Council", 340)],
            [("Customer VAT No: GB 999 8888 77", 340)]]
    assert parse(rows).schema.vendor_tax_id.value == "GB 246 8101 35"
    only_customer = ["Acme Ltd", "INVOICE", [("Bill To:", 340)], [("VAT No: GB 999 8888 77", 340)]]
    assert parse(only_customer).schema.vendor_tax_id.readability == "missing"


def test_two_supplier_tax_ids_are_uncertain():
    s = parse(["Acme Ltd", "VAT No: GB 246 8101 35", "Tax ID: GB 111 2222 33"]).schema
    assert s.vendor_tax_id.readability == "uncertain"


def test_vendor_letterhead_legal_suffix_and_label_words():
    s = parse(["Hotel Supplies Ltd", "Tel: 0113 000", "INVOICE"]).schema
    assert s.vendor_name.value == "Hotel Supplies Ltd" and s.vendor_name.readability == "clear"
    s = parse(["Plain Name Without Suffix", "INVOICE"]).schema
    assert s.vendor_name.readability == "uncertain"


def test_competing_totals_keep_amount_due_and_flag():
    out = parse(["Acme Ltd", "INVOICE", "Subtotal  920.00", "VAT 20%  184.00", "Invoice total  1,104.00",
                 "Balance brought forward  2,310.00", "Amount due  3,414.00"])
    t = out.schema.total_amount
    assert t.normalized == "3414.00" and t.readability == "uncertain"
    assert {c["normalized"] for c in out.candidates["total_amount"]} == {"3414.00", "1104.00", "2310.00"}


def test_single_total_is_clear_and_has_no_candidates():
    out = parse(["Acme Ltd", "INVOICE", "Subtotal  1,260.00", "Total Due GBP  1,260.00"])
    assert out.schema.total_amount.readability == "clear" and "total_amount" not in out.candidates
    assert out.schema.currency == "GBP"


def test_currency_code_glued_to_label_by_ocr():
    s = parse(["Acme Ltd", "INVOICE", "Subtotal  288.00", "TotalDueGBP  288.00"], ocr=True).schema
    assert s.currency == "GBP" and s.total_amount.normalized == "288.00"


def test_eu_numbers_and_ambiguous_separator():
    s = parse(["Acme GmbH", "INVOICE", "Subtotal  1.140,00", "Total Due EUR  1.140,00"]).schema
    assert s.total_amount.normalized == "1140.00" and s.currency == "EUR"
    s = parse(["Acme Ltd", "INVOICE", "Total Due  1.140"]).schema
    assert s.total_amount.normalized is None and s.total_amount.readability == "uncertain"


def test_discount_keeps_its_sign_and_multiple_taxes_are_uncertain():
    s = parse(["Acme Ltd", "INVOICE", "Discount  -50.00", "CGST 9%  90.00", "SGST 9%  91.00",
               "Total Due  1,000.00"]).schema
    assert s.discount_amount.normalized == "-50.00"
    assert s.tax_amount.readability == "uncertain" and s.tax_amount.normalized is None


def test_line_items_columns_regex_fallback_and_continuation():
    rows = ["Acme Ltd", "INVOICE",
            [("Description", 40), ("Qty", 300), ("Unit Price", 380), ("Amount", 480)],
            [("Pipe 15mm", 40), ("2", 300), ("4.50", 380), ("9.00", 480)],
            [("(long description continues)", 40)],
            [("Total Station Survey", 40), ("1", 300), ("500.00", 380), ("500.00", 480)],
            "Subtotal  509.00", "Total Due GBP  509.00"]
    items = parse(rows).schema.line_items
    assert [i.line_total_normalized for i in items] == ["9.00", "500.00"]
    assert "continues" in items[0].description and items[1].description == "Total Station Survey"
    fb = parse(["Acme Ltd", "INVOICE", "Description Qty Unit Price Amount", "Bolts M8 box  10  0.50  5.00",
                "Subtotal  5.00"]).schema.line_items
    assert fb[0].quantity == "10" and fb[0].unit_price == "0.50" and fb[0].line_total_normalized == "5.00"


def test_quantity_0_125_is_kept():
    rows = ["Acme Ltd", "INVOICE", [("Description", 40), ("Qty", 300), ("Unit Price", 380), ("Amount", 480)],
            [("Saffron (kg)", 40), ("0.125", 300), ("800.00", 380), ("100.00", 480)], "Subtotal  100.00"]
    assert parse(rows).schema.line_items[0].quantity == "0.125"


def test_nothing_recognised_has_no_title_and_missing_fields():
    out = parse(["hello world", "random words"])
    assert not out.found_title and out.schema.total_amount.readability == "missing"
