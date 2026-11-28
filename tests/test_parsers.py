from datetime import date
from decimal import Decimal

import pytest

from services.parsers import (money_or_zero, normalize_money, normalize_quantity, parse_and_check_date,
                              parse_normalized, parse_printed, read_money, round_money)


@pytest.mark.parametrize("raw,expected", [
    ("1.140,00", "1140.00"), ("1,140.00", "1140.00"), ("1140,50", "1140.50"), ("1.140.000", "1140000"),
    ("Rs. 500.00", "500.00"), ("₹1,45,000.50", "145000.50"), ("(1,200.00)", "-1200.00"), ("£1,450.00", "1450.00"),
])
def test_parse_printed_cases(raw, expected):
    v, amb = parse_printed(raw)
    assert v == Decimal(expected) and not amb


@pytest.mark.parametrize("raw", ["1.140", "1,140"])
def test_parse_printed_ambiguous(raw):
    v, amb = parse_printed(raw)
    assert amb is True


def test_money_or_zero_absent_is_zero_without_issue():
    v, issues = money_or_zero({"normalized": None, "raw_text": None, "readability": "missing"})
    assert v == Decimal("0.00") and issues == []


def test_money_or_zero_present_is_read():
    v, issues = money_or_zero({"normalized": "228.00", "raw_text": "228.00", "readability": "clear"})
    assert v == Decimal("228.00") and issues == []


def test_quantity_not_rounded_to_two_dp():
    assert parse_normalized("0.125") == Decimal("0.125")
    assert normalize_quantity("0.125") == ("0.125", False)
    assert normalize_quantity("2,5") == ("2.5", False)
    assert normalize_quantity("1.250") == (None, True)


def test_round_half_up_comparison():
    assert round_money(Decimal("1.005")) == Decimal("1.01")
    assert round_money(Decimal("2.675")) == Decimal("2.68")


def test_read_money_messages_say_extracted_number():
    v, issues = read_money({"normalized": "100.00", "raw_text": "200.00", "readability": "clear"})
    assert issues and issues[0].startswith("extracted number")


def test_read_money_unreadable_and_ambiguous():
    assert read_money({"normalized": None, "raw_text": "abc"})[1] == ["unreadable amount"]
    v, issues = read_money({"normalized": None, "raw_text": "1.140"})
    assert issues and issues[0].startswith("ambiguous separator")


def test_normalize_money_never_guesses_locale():
    assert normalize_money("1.140,00") == ("1140.00", False)
    assert normalize_money("1.140") == (None, True)
    assert normalize_money("(50.00)") == ("-50.00", False)


def test_long_numeric_strings_are_not_numbers():
    assert parse_normalized("1" * 40) is None
    assert normalize_money("9" * 30) == (None, False)


def test_date_ambiguity_and_errors():
    assert parse_and_check_date("2026-04-03", "03/04/2026")[1] is True
    assert parse_and_check_date(None, "13/04/2026")[1] is False
    assert parse_and_check_date("2026-11-18", "18 Nov 2026") == (date(2026, 11, 18), False, None)
    assert parse_and_check_date("2026-02-31", "31 Feb 2026")[2] is not None
    # an edited ISO date is not flagged ambiguous
    assert parse_and_check_date("2026-03-04", "2026-03-04")[1] is False
