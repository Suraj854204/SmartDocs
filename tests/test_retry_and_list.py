import httpx

from app import extract
from app.duplicates import candidate_finder, check_history


def reply(status):
    return httpx.Response(status, request=httpx.Request("POST", "http://test"))


def run(monkeypatch, statuses):
    calls = []
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(extract.httpx, "post", lambda url, **kw: calls.append(1) or reply(statuses[len(calls) - 1]))
    return extract._post("http://test").status_code, len(calls)


def test_retries_then_succeeds(monkeypatch):
    assert run(monkeypatch, [429, 503, 200]) == (200, 3)


def test_gives_up_after_three(monkeypatch):
    assert run(monkeypatch, [429, 429, 429]) == (429, 3)


def test_bad_request_is_not_retried(monkeypatch):
    assert run(monkeypatch, [400]) == (400, 1)


def test_indexed_list_finds_the_same_issues():
    def record(i, vendor, number, total, tax=None, account="1", status="approved", file=None):
        return {"id": i, "status": status, "file_hash": file or str(i),
                "data": {"vendor_name": vendor, "vendor_tax_id": tax, "invoice_number": number, "total": total,
                         "currency": "INR", "invoice_date": "2026-12-01", "bank_account": account}}

    records = [record(1, "Acme Ltd", "A-1", "10.00", tax="T1"), record(2, "ACME", "a 1", "10.00"),
               record(3, "Other Name", "A1", "10.00"), record(4, "Acme Trading", "Z9", "99.00", tax="T1", account="2"),
               record(5, "Beta", "B1", "5.00", file="same"), record(6, "Gamma", "G1", "7.00", file="same"),
               record(7, None, None, None, status="pending")]
    related = candidate_finder(records)
    for r in records:
        everything = sorted(check_history(r, records), key=str)
        assert sorted(check_history(r, related(r)), key=str) == everything
