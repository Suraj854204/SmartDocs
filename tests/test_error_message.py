import httpx
import pytest

from app import extract


@pytest.mark.parametrize("status", [401, 429])
def test_screen_message_has_no_status_code(monkeypatch, status):
    response = httpx.Response(status, request=httpx.Request("POST", "http://test"))
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(extract, "_post", lambda url, **kw: response)
    with pytest.raises(extract.ExtractionError) as failure:
        extract.gemini_extract(b"x", "application/pdf")
    assert str(status) not in str(failure.value)
    assert "AI reading" in str(failure.value)
