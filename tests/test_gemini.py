import httpx
import pytest

from app import extract
from app.env import load_env
from app.service import second_approval_reasons


def reply(status, body):
    return httpx.Response(status, json=body, request=httpx.Request("POST", "https://x"))


OK = {"candidates": [{"content": {"parts": [{"text": '{"total": "10.00"}'}]}}]}


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODEL", raising=False)
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)


def test_falls_back_when_model_missing(monkeypatch):
    monkeypatch.setattr(extract.httpx, "post", lambda url, **k: reply(404, {}) if "3.8" in url else reply(200, OK))
    assert extract.gemini_extract(b"x", "image/png")["total"] == "10.00"


def test_bad_key_is_explained(monkeypatch):
    body = {"error": {"message": "API key not valid."}}
    monkeypatch.setattr(extract.httpx, "post", lambda url, **k: reply(400, body))
    result = extract.gemini_check()
    assert not result["ok"] and "API key" in result["message"]


def test_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    (tmp_path / ".env").write_text('# c\nGEMINI_API_KEY="abc"\n', encoding="utf-8-sig")
    load_env(tmp_path / ".env")
    assert extract.settings()[0] == "abc"


def test_hand_changed_total_needs_second_person():
    record = {"ai_data": {"total": "10.00"}, "data": {"total": "90.00", "currency": "INR"}}
    assert second_approval_reasons(record, []) == ["total changed by hand"]


def test_read_again_after_failure(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    calls = []

    def flaky(content, mime):
        calls.append(1)
        if len(calls) == 1:
            raise extract.ExtractionError("busy")
        return extract.normalise({"document_type": "invoice", "total": "10.00"})

    client = TestClient(create_app(tmp_path, extractor=flaky))
    first = client.post("/api/invoices", files={"file": ("a.png", b"\x89PNG\r\n\x1a\nx")}).json()
    url = f"/api/invoices/{first['id']}/reread"
    second = client.post(url, json={"version": first["version"], "actor": "A"}).json()
    assert second["extract_error"] is None and second["data"]["total"] == "10.00"
    assert client.post(url, json={"version": second["version"], "actor": "A"}).status_code == 409
