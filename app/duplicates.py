"""Duplicate and supplier-risk checks against invoices already in the tool.

`current` and `others` are dicts: {id, status, file_hash, data}. Pure functions.
"""
import re
from functools import lru_cache

from .money import show, to_minor
from .rules import block, parse_iso, review

NEAR_DAYS = 45
UNUSUAL_FACTOR = 3
MIN_HISTORY = 3
PAID = ("approved", "awaiting_second")
SUFFIXES = {"ltd", "limited", "pvt", "private", "inc", "llc", "llp", "plc", "co", "company", "corp", "gmbh"}


@lru_cache(maxsize=20000)
def vendor_key(name):
    words = re.sub(r"[^a-z0-9 ]", " ", str(name or "").lower().replace("&", " and ")).split()
    while words and words[-1] in SUFFIXES:
        words.pop()
    return " ".join(words)


@lru_cache(maxsize=20000)
def _alnum(text):
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


@lru_cache(maxsize=20000)
def number_key(number):
    """INV-00123, inv 123 and INV123 match. Separators are kept as boundaries for zero stripping."""
    groups = re.findall(r"[A-Z]+|\d+", str(number or "").upper())
    return "".join(str(int(g)) if g.isdigit() else g for g in groups)


def lookalike_key(number):
    """Treat classic scan confusions (O/0, I/L/1) as the same character."""
    return number_key(str(number or "").upper().replace("O", "0").replace("I", "1").replace("L", "1"))


def same_vendor(a, b):
    tax_a, tax_b = _alnum(a.get("vendor_tax_id")), _alnum(b.get("vendor_tax_id"))
    if tax_a and tax_a == tax_b:
        return True
    key = vendor_key(a.get("vendor_name"))
    return bool(key) and key == vendor_key(b.get("vendor_name"))


def _days_apart(a, b):
    first, second = parse_iso(a), parse_iso(b)
    return abs((first - second).days) if first and second else None


def _compare(current, other):
    """The single strongest reason `current` may repeat `other`, or None."""
    a, b = current["data"], other["data"]
    paid = other["status"] in PAID
    ref = f"record #{other['id']} ({other['status'].replace('_', ' ')})"

    def flag(code, text, strong=False):
        make = block if strong and paid else review
        return {**make(code, f"{text} {ref}."), "match_id": other["id"]}

    if current["file_hash"] == other["file_hash"]:
        return flag("same_file", "This exact file was already uploaded as", strong=True)

    vendor_matches = same_vendor(a, b)
    number = number_key(a.get("invoice_number"))
    if vendor_matches and number and number == number_key(b.get("invoice_number")):
        return flag("duplicate_number", "Same supplier and invoice number as", strong=True)
    if vendor_matches and number and lookalike_key(a.get("invoice_number")) == lookalike_key(b.get("invoice_number")):
        return flag("lookalike_number", "Invoice number differs only by look-alike characters from")

    total = to_minor(a.get("total"), a.get("currency"))
    if total is None or a.get("currency") != b.get("currency") or total != to_minor(b.get("total"), b.get("currency")):
        return None
    gap = _days_apart(a.get("invoice_date"), b.get("invoice_date"))
    if vendor_matches and gap is not None and gap <= NEAR_DAYS:
        return flag("same_amount_nearby", f"Same supplier and amount, {gap} day(s) apart from")
    if not vendor_matches and number and number == number_key(b.get("invoice_number")) and gap == 0:
        return flag("renamed_supplier", "Same number, amount and date under a different supplier name:")
    return None


def supplier_history(current, others):
    """What we have approved for this supplier in this currency. Integers only."""
    data = current["data"]
    past = [o for o in others if o["id"] != current["id"] and o["status"] == "approved"
            and same_vendor(data, o["data"]) and o["data"].get("currency") == data.get("currency")]
    totals = sorted(t for t in (to_minor(o["data"].get("total"), data.get("currency")) for o in past) if t is not None)
    dates = sorted(o["data"]["invoice_date"] for o in past if parse_iso(o["data"].get("invoice_date")))
    return {"approved_count": len(totals), "typical_minor": totals[(len(totals) - 1) // 2] if totals else None,
            "total_minor": sum(totals), "last_invoice_date": dates[-1] if dates else None}


def _keys(record):
    """Every way another record can be relevant: same file, supplier, tax ID or amount."""
    data = record["data"]
    keys = [("file", record["file_hash"]), ("vendor", vendor_key(data.get("vendor_name"))),
            ("tax", _alnum(data.get("vendor_tax_id"))),
            ("total", (data.get("currency"), to_minor(data.get("total"), data.get("currency"))))]
    return [k for k in keys if k[1] and k[1] != (data.get("currency"), None)]


def candidate_finder(records):
    """Index once, so listing does not compare every record with every other one."""
    index = {}
    for record in records:
        for key in _keys(record):
            index.setdefault(key, {})[record["id"]] = record

    def find(current):
        found = {}
        for key in _keys(current):
            found.update(index.get(key, {}))
        return [found[i] for i in sorted(found, reverse=True)]

    return find


def check_history(current, others):
    # Rejected records were never going to be paid, so a resubmission is not a duplicate of them.
    live = [o for o in others if o["id"] != current["id"] and o["status"] != "rejected"]
    issues = [found for found in (_compare(current, o) for o in live) if found]

    account = _alnum(current["data"].get("bank_account"))
    known = {_alnum(o["data"].get("bank_account")) for o in live
             if o["status"] in PAID and same_vendor(current["data"], o["data"])} - {""}
    if account and known and account not in known:
        issues.append(review("bank_changed", "Bank account differs from this supplier's approved invoices. "
                             "Phone the supplier on a number you already hold.", "bank_account"))

    history = supplier_history(current, live)
    total = to_minor(current["data"].get("total"), current["data"].get("currency"))
    if total is not None and history["approved_count"] >= MIN_HISTORY and total > UNUSUAL_FACTOR * history["typical_minor"]:
        issues.append(review("unusual_amount", f"More than {UNUSUAL_FACTOR} times this supplier's usual approved "
                             f"amount ({show(history['typical_minor'], current['data']['currency'])}).", "total"))
    return issues
