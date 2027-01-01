"""End-to-end through HTTP. The extractor is a stand-in: these tests say nothing about AI accuracy."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.extract import ExtractionError, normalise
from app.main import create_app
from tests.test_rules import invoice


@pytest.fixture
def make(tmp_path):
    def build(data=None, error=None):
        def fake(content, mime):
            if error:
                raise ExtractionError(error)
            return normalise(data or invoice())
        return TestClient(create_app(tmp_path, fake, date(2027, 1, 1)))
    return build


def upload(client, content=b"%PDF-1.4 a"):
    return client.post("/api/invoices", files={"file": ("x.pdf", content)}).json()


def decide(client, record, action="approve", **extra):
    body = {"version": record["version"], "actor": "Asha", "action": action, **extra}
    return client.post(f"/api/invoices/{record['id']}/decision", json=body)


def test_safe_invoice_can_be_approved_once_then_locked(make):
    client = make()
    first = upload(client)
    assert first["verdict"] == "safe"
    assert decide(client, first).status_code == 200
    locked = client.get(f"/api/invoices/{first['id']}").json()
    assert decide(client, locked).status_code == 409


def test_second_copy_cannot_be_approved_even_if_uploaded_first(make):
    client = make()
    first, second = upload(client, b"%PDF- one"), upload(client, b"%PDF- two")
    # both copies are pending, so even the first one asks the clerk to confirm
    assert decide(client, first, acknowledged=True, note="original").status_code == 200
    response = decide(client, second, acknowledged=True, note="looks fine")
    assert response.status_code == 409


def test_review_needs_acknowledgement_and_note(make):
    client = make(invoice(total="500.00"))
    record = upload(client)
    assert decide(client, record).status_code == 400
    assert decide(client, record, acknowledged=True, note="phoned supplier").status_code == 200


def test_edit_keeps_ai_reading_and_is_logged(make):
    client = make(invoice(total="500.00"))
    record = upload(client)
    edited = client.patch(f"/api/invoices/{record['id']}",
                          json={"version": 1, "actor": "Asha", "changes": {"total": "118.00"}}).json()
    assert edited["ai_data"]["total"] == "500.00" and edited["data"]["total"] == "118.00"
    assert edited["verdict"] == "review"  # an edit is never silently "safe"
    assert edited["events"][-1]["action"] == "corrected"


def test_stale_screen_cannot_overwrite(make):
    client = make()
    record = upload(client)
    body = {"version": 1, "actor": "Asha", "changes": {"total": "1.00"}}
    assert client.patch(f"/api/invoices/{record['id']}", json=body).status_code == 200
    assert client.patch(f"/api/invoices/{record['id']}", json=body).status_code == 409


def test_ai_failure_still_creates_a_reviewable_record(make):
    record = upload(make(error="AI service error HTTP 429."))
    assert record["verdict"] == "review"
    assert record["issues"][0]["code"] == "extraction_failed"


def test_hold_and_reject_need_a_reason(make):
    client = make()
    record = upload(client)
    assert decide(client, record, "reject").status_code == 400
    assert decide(client, record, "needs_human", note="check PO").json()["status"] == "needs_human"


def test_bad_uploads_and_missing_name(make):
    client = make()
    assert client.post("/api/invoices", files={"file": ("x.pdf", b"hello")}).status_code == 415
    record = upload(client)
    body = {"version": 1, "actor": "  ", "action": "approve"}
    assert client.post(f"/api/invoices/{record['id']}/decision", json=body).status_code == 400


def test_export_neutralises_formulas(make):
    client = make(invoice(vendor_name="=HYPERLINK(1)"))
    decide(client, upload(client))
    assert "'=HYPERLINK(1)" in client.get("/api/export.csv").text


def test_password(make, monkeypatch):
    client = make()
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    assert client.get("/api/invoices").status_code == 401
    assert client.get("/api/invoices", auth=("any", "s3cret")).status_code == 200
    assert client.get("/health").status_code == 200


LARGE = {"subtotal": "1000000.00", "total": "1000000.00", "taxes": [],
         "line_items": [{"quantity": "1", "unit_price": "1000000.00", "amount": "1000000.00"}]}


def sign(client, record, actor):
    body = {"version": record["version"], "actor": actor, "action": "approve", "note": "checked", "acknowledged": True}
    return client.post(f"/api/invoices/{record['id']}/decision", json=body)


def test_large_invoice_needs_two_different_people(make):
    client = make(invoice(**LARGE))
    first = sign(client, upload(client), "Asha").json()
    assert first["status"] == "awaiting_second"
    assert sign(client, first, "  asha ").status_code == 409
    assert sign(client, first, "Ravi").json()["status"] == "approved"


def test_correction_cancels_first_approval(make):
    client = make(invoice(**LARGE))
    first = sign(client, upload(client), "Asha").json()
    body = {"version": first["version"], "actor": "Ravi", "changes": {"purchase_order": "PO-1"}}
    edited = client.patch(f"/api/invoices/{first['id']}", json=body).json()
    assert edited["status"] == "pending" and edited["first_approver"] is None


def test_copy_of_half_approved_invoice_is_blocked(make):
    client = make(invoice(**LARGE))
    sign(client, upload(client, b"%PDF- one"), "Asha")
    assert upload(client, b"%PDF- two")["verdict"] == "blocked"
