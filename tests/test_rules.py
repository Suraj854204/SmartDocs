from datetime import date

import pytest

from app.duplicates import check_history, number_key
from app.money import to_minor
from app.rules import ambiguous_date, line_product, validate, verdict

TODAY = date(2027, 1, 1)


def invoice(**changes):
    data = {"document_type": "invoice", "vendor_name": "Acme Traders Pvt Ltd", "invoice_number": "A-001",
            "invoice_date": "2026-12-01", "currency": "INR", "subtotal": "100.00", "total": "118.00",
            "taxes": [{"label": "GST", "amount": "18.00"}],
            "line_items": [{"quantity": "2", "unit_price": "50.00", "amount": "100.00"}]}
    return {**data, **changes}


def codes(data):
    return {i["code"] for i in validate(data, TODAY)}


def record(id=2, status="pending", file_hash="b", **changes):
    return {"id": id, "status": status, "file_hash": file_hash, "data": invoice(**changes)}


def history(current, *others):
    return {i["code"]: i["severity"] for i in check_history(current, list(others))}


@pytest.mark.parametrize("text,expected", [
    ("1234.50", 123450), ("1,234.50", 123450), ("1,23,456.50", 12345650), ("-5", -500), ("0.1", 10),
    ("1.710,03", None), ("12,50", None), ("1.005", None), ("₹100", None), ("", None), (None, None)])
def test_money_parsing_is_strict(text, expected):
    assert to_minor(text, "INR") == expected


def test_currency_decides_decimals():
    assert to_minor("1500", "JPY") == 1500
    assert to_minor("1500.5", "JPY") is None
    assert to_minor("10", "XYZ") is None


def test_clean_invoice_is_safe():
    assert verdict(validate(invoice(), TODAY)) == "safe"


def test_line_rounding_uses_integers():
    assert line_product("2.5", 333) == 833  # 832.5 rounds half up


@pytest.mark.parametrize("changes,code", [
    ({"total": "119.00"}, "total_mismatch"),
    ({"subtotal": "90.00"}, "subtotal_mismatch"),
    ({"invoice_number": " "}, "missing_field"),
    ({"currency": "BANANAS"}, "unknown_currency"),
    ({"total": "1.18,00"}, "unreadable_amount"),
    ({"invoice_date": "2027-02-01"}, "future_date"),
    ({"invoice_date": "2025-01-01"}, "old_invoice"),
    ({"invoice_date": "2026-02-30"}, "invalid_date"),
    ({"due_date": "2026-11-01"}, "due_before_invoice"),
    ({"total": "-118.00"}, "non_positive_total"),
    ({"line_items": []}, "no_line_items"),
    ({"confidence": {"total": "low"}}, "low_confidence"),
])
def test_each_rule_fires(changes, code):
    assert code in codes(invoice(**changes))


def test_discount_and_adjustment_are_applied():
    assert verdict(validate(invoice(discount="10.00", adjustment="-0.50", total="107.50"), TODAY)) == "safe"


def test_statement_is_blocked():
    assert verdict(validate(invoice(document_type="statement"), TODAY)) == "blocked"


def test_ambiguous_dates():
    assert ambiguous_date("03/04/2026")
    assert not ambiguous_date("25/03/2026")
    assert not ambiguous_date("05/05/2026")


def test_number_keys():
    assert number_key("INV-00123") == number_key("inv 123")
    assert number_key("LS/2026/0412") == number_key("LS-2026-412")
    assert number_key("INV-1203") != number_key("INV-123")


def test_duplicate_of_approved_is_blocked_but_of_pending_only_reviewed():
    twin = dict(file_hash="a", invoice_number="a 1", vendor_name="ACME TRADERS")
    assert history(record(), record(id=1, status="approved", **twin)) == {"duplicate_number": "block"}
    assert history(record(), record(id=1, **twin)) == {"duplicate_number": "review"}


def test_rejected_records_are_ignored():
    assert history(record(), record(id=1, status="rejected", file_hash="b")) == {}


def test_lookalike_number():
    found = history(record(invoice_number="A-OO1"), record(id=1, status="approved", file_hash="a"))
    assert "lookalike_number" in found


def test_same_amount_under_new_number():
    found = history(record(invoice_number="A-009"), record(id=1, status="approved", file_hash="a"))
    assert found == {"same_amount_nearby": "review"}


def test_renamed_supplier():
    found = history(record(vendor_name="Acme Global"), record(id=1, status="approved", file_hash="a"))
    assert found == {"renamed_supplier": "review"}


def test_changed_bank_account():
    old = record(id=1, status="approved", file_hash="a", invoice_number="Z-9", total="5.00", bank_account="111")
    assert "bank_changed" in history(record(bank_account="222"), old)


def test_tax_rate_must_match_label():
    good = invoice(taxes=[{"label": "CGST 9%", "amount": "9.00"}, {"label": "SGST 9%", "amount": "9.00"}])
    assert verdict(validate(good, TODAY)) == "safe"
    bad = invoice(taxes=[{"label": "GST 18%", "amount": "28.00"}], total="128.00")
    assert "tax_rate_mismatch" in codes(bad)


def test_cgst_sgst_must_be_equal_and_not_mixed_with_igst():
    uneven = invoice(taxes=[{"label": "CGST", "amount": "10.00"}, {"label": "SGST", "amount": "8.00"}])
    assert "cgst_sgst_unequal" in codes(uneven)
    mixed = invoice(taxes=[{"label": "CGST", "amount": "9.00"}, {"label": "IGST", "amount": "9.00"}])
    assert "gst_mixed" in codes(mixed)


def test_mixed_rates_are_not_misjudged():
    data = invoice(taxes=[{"label": "GST 5%", "amount": "3.00"}, {"label": "GST 18%", "amount": "15.00"}])
    assert "tax_rate_mismatch" not in codes(data)


def test_unusual_amount_needs_history():
    past = [record(id=i, status="approved", file_hash=f"h{i}", invoice_number=f"P-{i}",
                   invoice_date="2026-01-01", total="100.00") for i in (1, 3, 4)]
    big = record(invoice_number="N-1", total="301.00")
    assert "unusual_amount" in history(big, *past)
    assert "unusual_amount" not in history(big, *past[:2])
