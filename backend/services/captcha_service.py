"""Authenticated control channel for human TikTok CAPTCHA verification."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Mapping, Optional
from urllib.parse import urlsplit

from services.media_service import (
    DEFAULT_TIKTOK_SCRAPER_BASE_URL,
    normalize_http_url,
)


CAPTCHA_JSON_MAX_BYTES = 256 * 1024
CAPTCHA_FRAME_MAX_BYTES = 5 * 1024 * 1024
_ALLOWED_ENDPOINTS = {
    "/api/captcha/status",
    "/api/captcha/frame",
    "/api/captcha/drag",
    "/api/captcha/click",
    "/api/captcha/reload",
    "/api/captcha/complete",
}


class CaptchaControlError(RuntimeError):
    def __init__(self, status_code: int, message: str, payload: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = str(message)
        self.payload = payload or {}


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _scraper_base_url() -> str:
    configured = (
        os.getenv("TIKTOK_SCRAPER_BASE_URL")
        or os.getenv("MEDIA_CRAWLER_BASE_URL")
        or DEFAULT_TIKTOK_SCRAPER_BASE_URL
    )
    normalized = normalize_http_url(
        configured,
        field="TIKTOK_SCRAPER_BASE_URL",
        required=True,
    )
    if urlsplit(normalized).query:
        raise ValueError("TIKTOK_SCRAPER_BASE_URL must not contain a query string")
    return normalized.rstrip("/")


def _control_url(endpoint: str) -> str:
    if endpoint not in _ALLOWED_ENDPOINTS:
        raise ValueError("Unsupported CAPTCHA control endpoint")
    return f"{_scraper_base_url()}{endpoint}"


def _request_headers(*, json_body: bool = False) -> dict[str, str]:
    api_key = str(os.getenv("TIKTOK_SCRAPER_API_KEY") or "").strip()
    if os.getenv("TIKTOK_SCRAPER_BASE_URL") and not api_key:
        raise ValueError(
            "TIKTOK_SCRAPER_API_KEY is required when TIKTOK_SCRAPER_BASE_URL is configured"
        )
    headers = {
        "Accept": "application/json",
        "User-Agent": "ORCAS-Captcha-Control/1.0",
    }
    if api_key:
        headers["X-API-Key"] = api_key
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _open_control_request(request: urllib.request.Request, timeout: float):
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _RejectRedirectHandler(),
    )
    return opener.open(request, timeout=timeout)


def _decode_error(exc: urllib.error.HTTPError) -> dict[str, Any]:
    raw = exc.read(CAPTCHA_JSON_MAX_BYTES + 1)
    if len(raw) > CAPTCHA_JSON_MAX_BYTES:
        return {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _request_json(
    endpoint: str,
    *,
    method: str = "GET",
    body: Optional[Mapping[str, Any]] = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    encoded = None
    if body is not None:
        encoded = json.dumps(dict(body), separators=(",", ":")).encode("utf-8")
        if len(encoded) > CAPTCHA_JSON_MAX_BYTES:
            raise ValueError("CAPTCHA control request is too large")
    request = urllib.request.Request(
        _control_url(endpoint),
        data=encoded,
        headers=_request_headers(json_body=body is not None),
        method=method,
    )
    try:
        with _open_control_request(request, timeout) as response:
            raw = response.read(CAPTCHA_JSON_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        payload = _decode_error(exc)
        message = str(payload.get("message") or f"Scraper returned HTTP {exc.code}")
        raise CaptchaControlError(exc.code, message, payload) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise CaptchaControlError(503, "CAPTCHA_CONTROL_UNAVAILABLE") from exc

    if len(raw) > CAPTCHA_JSON_MAX_BYTES:
        raise CaptchaControlError(502, "CAPTCHA_CONTROL_RESPONSE_TOO_LARGE")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CaptchaControlError(502, "CAPTCHA_CONTROL_INVALID_JSON") from exc
    if not isinstance(payload, dict):
        raise CaptchaControlError(502, "CAPTCHA_CONTROL_INVALID_PAYLOAD")
    return payload


def get_captcha_status() -> dict[str, Any]:
    return _request_json("/api/captcha/status")


def send_captcha_drag(points: list[dict[str, float]]) -> dict[str, Any]:
    return _request_json(
        "/api/captcha/drag",
        method="POST",
        body={"points": points},
    )


def send_captcha_click(x: float, y: float) -> dict[str, Any]:
    return _request_json(
        "/api/captcha/click",
        method="POST",
        body={"x": x, "y": y},
    )


def reload_captcha() -> dict[str, Any]:
    return _request_json("/api/captcha/reload", method="POST", body={})


def complete_captcha() -> dict[str, Any]:
    return _request_json("/api/captcha/complete", method="POST", body={})


def get_captcha_frame() -> tuple[bytes, str, int, int]:
    request = urllib.request.Request(
        _control_url("/api/captcha/frame"),
        headers={
            **_request_headers(),
            "Accept": "image/jpeg",
        },
        method="GET",
    )
    try:
        with _open_control_request(request, 10.0) as response:
            frame = response.read(CAPTCHA_FRAME_MAX_BYTES + 1)
            content_type = str(response.headers.get("Content-Type") or "image/jpeg")
            width = int(response.headers.get("X-Captcha-Width") or 1280)
            height = int(response.headers.get("X-Captcha-Height") or 800)
    except urllib.error.HTTPError as exc:
        payload = _decode_error(exc)
        message = str(payload.get("message") or f"Scraper returned HTTP {exc.code}")
        raise CaptchaControlError(exc.code, message, payload) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise CaptchaControlError(503, "CAPTCHA_CONTROL_UNAVAILABLE") from exc

    if len(frame) > CAPTCHA_FRAME_MAX_BYTES:
        raise CaptchaControlError(502, "CAPTCHA_FRAME_TOO_LARGE")
    if content_type.split(";", 1)[0].strip().lower() not in {"image/jpeg", "image/png"}:
        raise CaptchaControlError(502, "CAPTCHA_FRAME_INVALID_TYPE")
    return frame, content_type, width, height
