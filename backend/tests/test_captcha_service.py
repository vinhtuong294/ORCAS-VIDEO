import io
import json
import urllib.error

import pytest

from services import captcha_service


class FakeResponse:
    def __init__(self, payload, headers=None):
        self.payload = payload
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size):
        return self.payload


def test_status_uses_internal_scraper_and_api_key(monkeypatch):
    calls = []

    def fake_open(request, timeout):
        calls.append((request, timeout))
        return FakeResponse(json.dumps({"status": "required", "required": True}).encode())

    monkeypatch.setenv("TIKTOK_SCRAPER_BASE_URL", "http://tiktok-scraper-api:3000")
    monkeypatch.setenv("TIKTOK_SCRAPER_API_KEY", "secret")
    monkeypatch.setattr(captcha_service, "_open_control_request", fake_open)

    result = captcha_service.get_captcha_status()

    assert result["required"] is True
    assert calls[0][0].full_url == "http://tiktok-scraper-api:3000/api/captcha/status"
    assert calls[0][0].get_header("X-api-key") == "secret"


def test_drag_posts_normalized_points(monkeypatch):
    captured = {}

    def fake_open(request, _timeout):
        captured["method"] = request.method
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse(json.dumps({"status": "required"}).encode())

    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://localhost:3000")
    monkeypatch.delenv("TIKTOK_SCRAPER_BASE_URL", raising=False)
    monkeypatch.setattr(captcha_service, "_open_control_request", fake_open)

    captcha_service.send_captcha_drag([{"x": 0.1, "y": 0.2}, {"x": 0.8, "y": 0.2}])

    assert captured == {
        "method": "POST",
        "body": {"points": [{"x": 0.1, "y": 0.2}, {"x": 0.8, "y": 0.2}]},
    }


def test_frame_rejects_non_image_response(monkeypatch):
    def fake_open(_request, _timeout):
        return FakeResponse(b"not-an-image", {"Content-Type": "text/html"})

    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://localhost:3000")
    monkeypatch.delenv("TIKTOK_SCRAPER_BASE_URL", raising=False)
    monkeypatch.setattr(captcha_service, "_open_control_request", fake_open)

    with pytest.raises(captcha_service.CaptchaControlError, match="CAPTCHA_FRAME_INVALID_TYPE"):
        captcha_service.get_captcha_frame()


def test_http_error_preserves_scraper_message(monkeypatch):
    def fake_open(request, _timeout):
        payload = io.BytesIO(json.dumps({"message": "CAPTCHA_STILL_REQUIRED"}).encode())
        raise urllib.error.HTTPError(request.full_url, 409, "Conflict", {}, payload)

    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://localhost:3000")
    monkeypatch.delenv("TIKTOK_SCRAPER_BASE_URL", raising=False)
    monkeypatch.setattr(captcha_service, "_open_control_request", fake_open)

    with pytest.raises(captcha_service.CaptchaControlError) as exc_info:
        captcha_service.complete_captcha()

    assert exc_info.value.status_code == 409
    assert exc_info.value.message == "CAPTCHA_STILL_REQUIRED"
