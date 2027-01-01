"""Deterministic checks. The AI reads the invoice; this file decides how much to trust it.

Pure functions: no database, no network. Every issue has a code, a severity
("block" or "review"), the field it points at, and a sentence a clerk can act on.
"""
import re
from datetime import date

from .money import CURRENCIES, show, to_minor

REQUIRED = ["vendor_name", "invoice_number", "invoice_date", "currency", "total"]
CONFIDENCE_FIELDS = REQUIRED + ["due_date", "subtotal", "bank_account"]
TOLERANCE = 1            # minor units, for supplier rounding
STALE_DAYS = 365
MAX_QUANTITY_PLACES = 3
# Above this a second person should look. A placeholder until the council gives a real limit.
REVIEW_LIMIT = {"INR": 100_000_000, "GBP": 1_000_000, "USD": 1_000_000, "EUR": 1_000_000}


def issue(code, severity, message, field=None):
    return {"code": code, "severity": severity, "field": field, "message": message}


def review(code, message, field=None):
    return issue(code, "review", message, field)


def block(code, message, field=None):
    return issue(code, "block", message, field)


def present(value):
    return value is not None and str(value).strip() != ""


def parse_iso(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def ambiguous_date(printed):
    """03/04/2026 may be 3 April or 4 March. 25/03/2026 and 05/05/2026 may not."""
    match = re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}\s*$", str(printed or ""))
    if not match:
        return False
    first, second = int(match[1]), int(match[2])
    return first <= 12 and second <= 12 and first != second


def line_product(quantity, unit_price_minor):
    """quantity x price in integers, rounded half up. None if quantity is unreadable."""
    text = str(quantity).strip().replace(",", "")
    match = re.match(rf"^(\d+)(?:\.(\d{{1,{MAX_QUANTITY_PLACES}}}))?$", text)
    if not match:
        return None
    fraction = match[2] or ""
    scale = 10 ** len(fraction)
    numerator = int(match[1] + fraction) * abs(unit_price_minor)
    rounded = (2 * numerator + scale) // (2 * scale)
    return rounded if unit_price_minor >= 0 else -rounded


def check_taxes(data, currency, taxes, taxable):
    """GST/VAT sanity. Only applied when each tax name appears once (mixed-rate bills are skipped)."""
    rows = {}
    for tax, value in zip(data.get("taxes") or [], taxes):
        match = re.match(r"\s*([A-Za-z]+)", str(tax.get("label") or ""))
        if not match or value is None:
            return []
        name = match[1].upper()
        if name in rows:
            return []
        rate = re.search(r"(\d+(?:\.\d{1,2})?)\s*%", str(tax.get("label")))
        rows[name] = (value, rate[1] if rate else None)
    issues = []
    if "CGST" in rows and "SGST" in rows and abs(rows["CGST"][0] - rows["SGST"][0]) > TOLERANCE:
        issues.append(review("cgst_sgst_unequal", "CGST and SGST should be equal.", "taxes"))
    if "IGST" in rows and ("CGST" in rows or "SGST" in rows):
        issues.append(review("gst_mixed", "IGST and CGST/SGST should not appear together.", "taxes"))
    if taxable is not None:
        for name, (value, rate) in rows.items():
            if rate is None:
                continue
            expected = line_product(rate, taxable)  # taxable x rate, still in integers
            expected = (expected + 50) // 100 if expected >= 0 else -((-expected + 50) // 100)
            # suppliers often round tax to a whole unit of currency
            if abs(expected - value) > 10 ** CURRENCIES[currency]:
                issues.append(review("tax_rate_mismatch", f"{name} {rate}% of {show(taxable, currency)} is "
                                     f"{show(expected, currency)}, but the invoice says {show(value, currency)}.", "taxes"))
    return issues


def needs_second_approval(data):
    total = to_minor(data.get("total"), data.get("currency"))
    return total is not None and total >= REVIEW_LIMIT.get(data.get("currency"), float("inf"))


def _amount(data, key, currency, issues, label=None):
    """Read one money field; report it if it is there but unreadable."""
    raw = data.get(key)
    value = to_minor(raw, currency)
    if present(raw) and value is None and currency in CURRENCIES:
        issues.append(review("unreadable_amount", f"{label or key} '{raw}' cannot be read safely as money.", key))
    return value


def check_required(data):
    issues = [review("missing_field", f"{f.replace('_', ' ').capitalize()} was not found.", f)
              for f in REQUIRED if not present(data.get(f))]
    confidence = data.get("confidence") or {}
    issues += [review("low_confidence", f"The AI was not sure about {f.replace('_', ' ')}.", f)
               for f in CONFIDENCE_FIELDS if confidence.get(f) == "low" and present(data.get(f))]
    if present(data.get("currency")) and data["currency"] not in CURRENCIES:
        issues.append(review("unknown_currency", f"'{data['currency']}' is not a supported currency.", "currency"))
    return issues


def check_amounts(data):
    issues = []
    currency = data.get("currency")
    if currency not in CURRENCIES:
        return issues
    total = _amount(data, "total", currency, issues, "Total")
    subtotal = _amount(data, "subtotal", currency, issues, "Subtotal")
    discount = _amount(data, "discount", currency, issues, "Discount")
    adjustment = _amount(data, "adjustment", currency, issues, "Shipping or rounding")

    taxes = []
    for index, tax in enumerate(data.get("taxes") or []):
        value = to_minor(tax.get("amount"), currency)
        if value is None:
            issues.append(review("unreadable_amount", f"Tax line {index + 1} amount cannot be read.", "taxes"))
        taxes.append(value)

    lines = data.get("line_items") or []
    amounts = []
    if not lines:
        issues.append(review("no_line_items", "No line items were read, so totals cannot be cross-checked.", "line_items"))
    for number, line in enumerate(lines, 1):
        field = f"line_items.{number}"
        amount = to_minor(line.get("amount"), currency)
        amounts.append(amount)
        if amount is None:
            issues.append(review("unreadable_amount", f"Line {number}: amount is missing or unreadable.", field))
            continue
        price = to_minor(line.get("unit_price"), currency)
        if price is None or not present(line.get("quantity")):
            continue
        expected = line_product(line["quantity"], price)
        if expected is not None and abs(expected - amount) > TOLERANCE:
            issues.append(review("line_math", f"Line {number}: {line['quantity']} x {show(price, currency)} is "
                                 f"{show(expected, currency)}, but the line says {show(amount, currency)}.", field))

    lines_sum = sum(amounts) if amounts and None not in amounts else None
    if lines_sum is not None and subtotal is not None and abs(lines_sum - subtotal) > TOLERANCE:
        issues.append(review("subtotal_mismatch", f"Lines add to {show(lines_sum, currency)}, but the subtotal is "
                             f"{show(subtotal, currency)}.", "subtotal"))

    net = subtotal if subtotal is not None else lines_sum
    if net is not None:
        issues += check_taxes(data, currency, taxes, net - abs(discount or 0))
    if total is not None and net is not None and None not in taxes:
        expected = net - abs(discount or 0) + sum(taxes) + (adjustment or 0)
        if abs(expected - total) > TOLERANCE:
            issues.append(review("total_mismatch", f"Parts add to {show(expected, currency)}, but the invoice total is "
                                 f"{show(total, currency)} (difference {show(total - expected, currency)}).", "total"))

    if total is not None:
        if total <= 0:
            issues.append(review("non_positive_total", "Total is zero or negative (possible credit note).", "total"))
        elif total >= REVIEW_LIMIT.get(currency, float("inf")):
            issues.append(review("large_amount", f"{show(total, currency)} needs two different people to approve.", "total"))
    return issues


def check_dates(data, today):
    issues = []
    invoice_date = parse_iso(data.get("invoice_date"))
    due_date = parse_iso(data.get("due_date"))
    for key, parsed in (("invoice_date", invoice_date), ("due_date", due_date)):
        if present(data.get(key)) and parsed is None:
            issues.append(review("invalid_date", f"'{data[key]}' is not a real YYYY-MM-DD date.", key))
        if ambiguous_date(data.get(f"{key}_printed")):
            issues.append(review("ambiguous_date", f"Printed date '{data[f'{key}_printed']}' could be day/month or "
                                 "month/day. Confirm it.", key))
    if invoice_date and invoice_date > today:
        issues.append(review("future_date", "Invoice date is in the future.", "invoice_date"))
    if invoice_date and (today - invoice_date).days > STALE_DAYS:
        issues.append(review("old_invoice", f"Invoice is more than {STALE_DAYS} days old.", "invoice_date"))
    if invoice_date and due_date and due_date < invoice_date:
        issues.append(review("due_before_invoice", "Due date is before the invoice date.", "due_date"))
    return issues


def validate(data, today):
    kind = data.get("document_type")
    if kind and kind != "invoice":
        return [block("not_an_invoice", f"This looks like a {str(kind).replace('_', ' ')}, not an invoice to pay.",
                      "document_type")]
    issues = check_required(data) + check_amounts(data) + check_dates(data, today)
    issues += [review("reader_note", f"AI note: {note}") for note in data.get("warnings") or []]
    return issues


def verdict(issues):
    severities = {i["severity"] for i in issues}
    if "block" in severities:
        return "blocked"
    return "review" if severities else "safe"
