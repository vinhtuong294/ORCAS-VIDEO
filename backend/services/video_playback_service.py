"""Short-lived playback URLs and streaming bridge to the local scraper."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, BinaryIO, Mapping, Optional
from urllib.parse import unquote, urlencode, urlsplit

from services.media_service import DEFAULT_TIKTOK_SCRAPER_BASE_URL, normalize_http_url


PLAYBACK_TOKEN_TTL_SECONDS = 30 * 60
PLAYBACK_TOKEN_MAX_LENGTH = 4096
PLAYBACK_ERROR_MAX_BYTES = 64 * 1024
PLAYBACK_CHUNK_BYTES = 64 * 1024
VIDEO_PREFETCH_MAX_ITEMS = 3
VIDEO_ID_PATTERN = re.compile(r"^\d{10,30}$")
TIKTOK_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
TIKTOK_VIDEO_PATH_PATTERN = re.compile(r"^/@([^/]+)/video/(\d{10,30})(?:/|$)")
RANGE_PATTERN = re.compile(r"^bytes=\d*-\d*$", re.IGNORECASE)
_FALLBACK_SIGNING_KEY = secrets.token_bytes(32)


@dataclass
class VideoPlaybackUpstream:
    response: BinaryIO
    status_code: int
    headers: dict[str, str]


class VideoPlaybackError(RuntimeError):
    def __init__(self, status_code: int, message: str, headers: Optional[dict[str, str]] = None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = str(message)
        self.headers = headers or {}


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _signing_key(secret: Optional[str | bytes] = None) -> bytes:
    if isinstance(secret, bytes) and secret:
        return secret
    if isinstance(secret, str) and secret:
        return secret.encode("utf-8")
    configured = os.getenv("MEDIA_PLAYBACK_SIGNING_KEY") or os.getenv("SECRET_KEY")
    if configured:
        return configured.encode("utf-8")
    logging.warning(
        "MEDIA_PLAYBACK_SIGNING_KEY/SECRET_KEY is not set; playback links expire on restart."
    )
    return _FALLBACK_SIGNING_KEY


def _base64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _base64url_decode(value: str) -> bytes:
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("VIDEO_PLAYBACK_TOKEN_INVALID")
    return base64.urlsafe_b64decode(value + ("=" * (-len(value) % 4)))


def _creator_from_asset(asset: Mapping[str, Any]) -> tuple[str, str]:
    video_id = str(asset.get("entity_id") or "").strip()
    if not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("VIDEO_PLAYBACK_ID_INVALID")
    canonical_url = normalize_http_url(
        asset.get("canonical_url"),
        field="canonical_url",
        required=True,
    )
    parsed = urlsplit(canonical_url)
    if parsed.hostname not in {"tiktok.com", "www.tiktok.com"}:
        raise ValueError("VIDEO_PLAYBACK_CANONICAL_URL_INVALID")
    match = TIKTOK_VIDEO_PATH_PATTERN.match(parsed.path)
    if not match or match.group(2) != video_id:
        raise ValueError("VIDEO_PLAYBACK_CANONICAL_URL_INVALID")
    username = unquote(match.group(1)).strip().replace("@", "")
    if not TIKTOK_USERNAME_PATTERN.fullmatch(username):
        raise ValueError("VIDEO_PLAYBACK_USERNAME_INVALID")
    return username, video_id


def create_video_playback_token(
    asset: Mapping[str, Any],
    *,
    now: Optional[int] = None,
    secret: Optional[str | bytes] = None,
) -> str:
    username, video_id = _creator_from_asset(asset)
    issued_at = int(time.time() if now is None else now)
    payload = {
        "aud": "orcas-video",
        "exp": issued_at + PLAYBACK_TOKEN_TTL_SECONDS,
        "iat": issued_at,
        "username": username,
        "video_id": video_id,
    }
    raw_payload = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded_payload = _base64url_encode(raw_payload)
    signature = hmac.new(_signing_key(secret), encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{_base64url_encode(signature)}"


def create_video_playback_path(asset: Mapping[str, Any], **kwargs) -> Optional[str]:
    if str(asset.get("entity_type") or "").strip().lower() != "video":
        return None
    if str(asset.get("status") or "").strip().lower() != "ready":
        return None
    try:
        token = create_video_playback_token(asset, **kwargs)
    except (TypeError, ValueError):
        return None
    return f"/media/video/play?{urlencode({'token': token})}"


def verify_video_playback_token(
    token: str,
    *,
    now: Optional[int] = None,
    secret: Optional[str | bytes] = None,
) -> dict[str, Any]:
    normalized = str(token or "").strip()
    if not normalized or len(normalized) > PLAYBACK_TOKEN_MAX_LENGTH or normalized.count(".") != 1:
        raise ValueError("VIDEO_PLAYBACK_TOKEN_INVALID")
    encoded_payload, encoded_signature = normalized.split(".", 1)
    expected = hmac.new(
        _signing_key(secret), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    supplied = _base64url_decode(encoded_signature)
    if not hmac.compare_digest(expected, supplied):
        raise ValueError("VIDEO_PLAYBACK_TOKEN_INVALID")
    try:
        payload = json.loads(_base64url_decode(encoded_payload).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("VIDEO_PLAYBACK_TOKEN_INVALID") from exc
    if not isinstance(payload, dict) or payload.get("aud") != "orcas-video":
        raise ValueError("VIDEO_PLAYBACK_TOKEN_INVALID")
    current = int(time.time() if now is None else now)
    if not isinstance(payload.get("exp"), int) or payload["exp"] < current:
        raise ValueError("VIDEO_PLAYBACK_TOKEN_EXPIRED")
    username = str(payload.get("username") or "")
    video_id = str(payload.get("video_id") or "")
    if not TIKTOK_USERNAME_PATTERN.fullmatch(username) or not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("VIDEO_PLAYBACK_TOKEN_INVALID")
    return payload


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


def _scraper_headers(range_header: str = "") -> dict[str, str]:
    api_key = str(os.getenv("TIKTOK_SCRAPER_API_KEY") or "").strip()
    if os.getenv("TIKTOK_SCRAPER_BASE_URL") and not api_key:
        raise ValueError(
            "TIKTOK_SCRAPER_API_KEY is required when TIKTOK_SCRAPER_BASE_URL is configured"
        )
    headers = {
        "Accept": "video/mp4,video/*;q=0.9,*/*;q=0.1",
        "User-Agent": "ORCAS-Video-Playback/1.0",
    }
    if api_key:
        headers["X-API-Key"] = api_key
    if range_header:
        if not RANGE_PATTERN.fullmatch(range_header) or range_header == "bytes=-":
            raise ValueError("VIDEO_RANGE_INVALID")
        headers["Range"] = range_header
    return headers


def _scraper_json_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "ORCAS-Video-Prefetch/1.0",
    }
    api_key = str(os.getenv("TIKTOK_SCRAPER_API_KEY") or "").strip()
    if os.getenv("TIKTOK_SCRAPER_BASE_URL") and not api_key:
        raise ValueError(
            "TIKTOK_SCRAPER_API_KEY is required when TIKTOK_SCRAPER_BASE_URL is configured"
        )
    if api_key:
        headers["X-API-Key"] = api_key
    return headers


def _decode_upstream_error(exc: urllib.error.HTTPError) -> str:
    raw = exc.read(PLAYBACK_ERROR_MAX_BYTES + 1)
    if len(raw) > PLAYBACK_ERROR_MAX_BYTES:
        return f"VIDEO_UPSTREAM_HTTP_{exc.code}"
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return f"VIDEO_UPSTREAM_HTTP_{exc.code}"
    return str(payload.get("message") or f"VIDEO_UPSTREAM_HTTP_{exc.code}")


def open_video_playback_stream(
    username: str,
    video_id: str,
    *,
    range_header: str = "",
    method: str = "GET",
) -> VideoPlaybackUpstream:
    if not TIKTOK_USERNAME_PATTERN.fullmatch(str(username or "")):
        raise ValueError("VIDEO_PLAYBACK_USERNAME_INVALID")
    if not VIDEO_ID_PATTERN.fullmatch(str(video_id or "")):
        raise ValueError("VIDEO_PLAYBACK_ID_INVALID")
    normalized_method = str(method or "GET").upper()
    if normalized_method not in {"GET", "HEAD"}:
        raise ValueError("VIDEO_PLAYBACK_METHOD_INVALID")
    query = urlencode({"username": username, "videoId": video_id})
    request = urllib.request.Request(
        f"{_scraper_base_url()}/api/video-file?{query}",
        headers=_scraper_headers(range_header),
        method=normalized_method,
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _RejectRedirectHandler(),
    )
    timeout = float(os.getenv("VIDEO_PLAYBACK_UPSTREAM_TIMEOUT_SECONDS", "150"))
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        headers = {
            key: str(exc.headers.get(key))
            for key in ("Content-Range", "Accept-Ranges")
            if exc.headers.get(key)
        }
        raise VideoPlaybackError(exc.code, _decode_upstream_error(exc), headers) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise VideoPlaybackError(503, "VIDEO_PLAYBACK_UNAVAILABLE") from exc

    content_type = str(response.headers.get("Content-Type") or "").split(";", 1)[0].lower()
    if content_type != "video/mp4":
        response.close()
        raise VideoPlaybackError(502, "VIDEO_PLAYBACK_INVALID_CONTENT_TYPE")
    headers = {
        key: str(response.headers.get(key))
        for key in (
            "Accept-Ranges",
            "Cache-Control",
            "Content-Disposition",
            "Content-Length",
            "Content-Range",
            "Content-Type",
            "X-Content-Type-Options",
        )
        if response.headers.get(key)
    }
    return VideoPlaybackUpstream(
        response=response,
        status_code=int(getattr(response, "status", 200)),
        headers=headers,
    )


def enqueue_video_prefetch(items: list[Mapping[str, str]]) -> dict[str, Any]:
    if not isinstance(items, list) or not 1 <= len(items) <= VIDEO_PREFETCH_MAX_ITEMS:
        raise ValueError(
            f"items must contain 1-{VIDEO_PREFETCH_MAX_ITEMS} video prefetch items"
        )

    normalized_items = []
    seen_video_ids = set()
    for item in items:
        username = str(item.get("username") or "").strip()
        video_id = str(item.get("videoId") or "").strip()
        if not TIKTOK_USERNAME_PATTERN.fullmatch(username):
            raise ValueError("VIDEO_PLAYBACK_USERNAME_INVALID")
        if not VIDEO_ID_PATTERN.fullmatch(video_id):
            raise ValueError("VIDEO_PLAYBACK_ID_INVALID")
        if video_id in seen_video_ids:
            continue
        seen_video_ids.add(video_id)
        normalized_items.append({"username": username, "videoId": video_id})

    raw_body = json.dumps(
        {"items": normalized_items},
        separators=(",", ":"),
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{_scraper_base_url()}/api/video-prefetch",
        data=raw_body,
        headers=_scraper_json_headers(),
        method="POST",
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _RejectRedirectHandler(),
    )
    timeout = float(os.getenv("VIDEO_PREFETCH_UPSTREAM_TIMEOUT_SECONDS", "10"))
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise VideoPlaybackError(exc.code, _decode_upstream_error(exc)) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise VideoPlaybackError(503, "VIDEO_PREFETCH_UNAVAILABLE") from exc

    try:
        raw_response = response.read(PLAYBACK_ERROR_MAX_BYTES + 1)
    finally:
        response.close()
    if len(raw_response) > PLAYBACK_ERROR_MAX_BYTES:
        raise VideoPlaybackError(502, "VIDEO_PREFETCH_RESPONSE_TOO_LARGE")
    try:
        payload = json.loads(raw_response.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VideoPlaybackError(502, "VIDEO_PREFETCH_INVALID_RESPONSE") from exc
    if not isinstance(payload, dict) or payload.get("status") != "accepted":
        raise VideoPlaybackError(502, "VIDEO_PREFETCH_INVALID_RESPONSE")
    return payload
