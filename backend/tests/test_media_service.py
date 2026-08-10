import json
import io
import os
import sys
import threading
import urllib.error
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import HTTPException
from pydantic import ValidationError


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.media_service as media_service
import routes.media as media_routes


NOW = datetime(2026, 7, 15, 8, 0, tzinfo=timezone.utc)
PRODUCT_ID = "1732106793849557053"


class FakeMappings:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def mappings(self):
        return FakeMappings(self.row)


class FakeDb:
    def __init__(self, *, cached=None, representatives=None):
        self.cached = cached or {}
        self.representatives = representatives or {}
        self.executed = []
        self.persisted = []
        self.execute_thread_ids = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        params = dict(params or {})
        self.executed.append((sql, params))
        self.execute_thread_ids.append(threading.get_ident())
        if "UPDATE media_assets" in sql and "SET last_refresh_attempt_at" in sql:
            key = (
                params["user_name"],
                params["shop_name"],
                params["entity_type"],
                params["entity_id"],
            )
            current = self.cached.get(key)
            if current is None:
                return FakeResult()
            attempted_at = params["last_refresh_attempt_at"]
            previous_attempt = current.get("last_refresh_attempt_at")
            if previous_attempt is None or previous_attempt < attempted_at:
                current["last_refresh_attempt_at"] = attempted_at
            return FakeResult(dict(current))
        if "FROM media_assets" in sql:
            key = (
                params["user_name"],
                params["shop_name"],
                params["entity_type"],
                params["entity_id"],
            )
            return FakeResult(self.cached.get(key))
        if "FROM tiktok_videos" in sql:
            return FakeResult(self.representatives.get(params["entity_id"]))
        if "INSERT INTO media_assets" in sql:
            self.persisted.append(params)
            key = (
                params["user_name"],
                params["shop_name"],
                params["entity_type"],
                params["entity_id"],
            )
            current = self.cached.get(key)
            incoming_ready = params.get("status") == "ready"
            current_ready = bool(current and current.get("status") == "ready")
            incoming_updated_at = media_service._as_utc(params.get("updated_at"))
            current_updated_at = media_service._as_utc((current or {}).get("updated_at"))
            newer_ready_wins = bool(
                incoming_ready
                and current_ready
                and incoming_updated_at is not None
                and current_updated_at is not None
                and incoming_updated_at < current_updated_at
            )
            compatible_ready_is_protected = bool(
                params.get("preserve_ready_on_failure")
                and not incoming_ready
                and current_ready
                and media_service._is_cache_compatible(params["entity_type"], current)
            )
            update_is_suppressed = newer_ready_wins or compatible_ready_is_protected
            if update_is_suppressed:
                return FakeResult()
            persisted = {
                name: value
                for name, value in params.items()
                if name != "preserve_ready_on_failure"
            }
            self.cached[key] = persisted
            return FakeResult(dict(persisted))
        return FakeResult()

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class ScopeDb:
    def __init__(self, *, shops=None, facts=None, memberships=None):
        self.shops = shops or {}
        self.facts = facts or {}
        self.memberships = set(memberships or [])
        self.executed = []
        self.rollbacks = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        params = dict(params or {})
        self.executed.append((sql, params))
        if "SELECT 1 AS found" in sql:
            membership = (
                params.get("user_name"),
                params.get("shop_name", ""),
                params.get("entity_id"),
            )
            return FakeResult({"found": 1} if membership in self.memberships else None)
        owners = self.shops if "FROM shops" in sql else self.facts
        candidates = owners.get(params.get("shop_name"), [])
        requested = str(params.get("requested_user") or "").strip().casefold()
        if requested:
            candidates = [owner for owner in candidates if str(owner).strip().casefold() == requested]
        owner = candidates[0] if candidates else None
        return FakeResult({"user_name": owner} if owner is not None else None)

    def rollback(self):
        self.rollbacks += 1


def _asset(**overrides):
    value = {
        "user_name": "Seller A",
        "shop_name": "Shop A",
        "entity_type": "video",
        "entity_id": "7653004314914475295",
        "status": "ready",
        "image_url": "https://cdn.example.com/cover.jpg",
        "thumbnail_url": "https://cdn.example.com/cover.jpg",
        "canonical_url": "https://www.tiktok.com/@creator/video/7653004314914475295",
        "video_url": "https://cdn.example.com/video.mp4",
        "source": "local_crawler",
        "source_video_id": "7653004314914475295",
        "width": 720,
        "height": 1280,
        "display_name": "A video",
        "last_refresh_attempt_at": NOW,
        "updated_at": NOW,
    }
    value.update(overrides)
    if value["entity_type"] == "product":
        if "width" not in overrides:
            value["width"] = 794
        if "height" not in overrides:
            value["height"] = 794
    return value


def _representative(video_id, *, product="Product A", shop="Shop A", user="Seller A"):
    return {
        "user_name": user,
        "shop_name": shop,
        "video_id": str(video_id),
        "creator_name": "@hypewave.clothing",
        "product": product,
        "rank_sold": 10,
        "rank_orders": 8,
        "rank_views": 1000,
        "latest_report_date": NOW.date(),
    }


def test_tiktok_display_url_and_local_crawler_queries_are_canonical(monkeypatch):
    canonical = media_service.build_tiktok_video_url(
        "https://www.tiktok.com/@hypewave.clothing",
        "7653004314914475295",
    )
    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://localhost:3000/")
    product_api = media_service.build_media_crawler_url(
        "/api/shop",
        {"productId": PRODUCT_ID},
    )
    video_api = media_service.build_media_crawler_url(
        "/api/video",
        {"username": "hypewave.clothing", "videoId": "7653004314914475295"},
    )

    assert canonical == "https://www.tiktok.com/@hypewave.clothing/video/7653004314914475295"
    parsed_product = urlsplit(product_api)
    assert parsed_product.scheme == "http"
    assert parsed_product.netloc == "localhost:3000"
    assert parsed_product.path == "/api/shop"
    assert parse_qs(parsed_product.query) == {"productId": [PRODUCT_ID]}
    parsed_video = urlsplit(video_api)
    assert parsed_video.path == "/api/video"
    assert parse_qs(parsed_video.query) == {
        "username": ["hypewave.clothing"],
        "videoId": ["7653004314914475295"],
    }


def test_tiktok_product_url_requires_ascii_digits():
    assert media_service.build_tiktok_product_url(f" {PRODUCT_ID} ") == (
        f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"
    )

    for invalid_id in ("", "product-1", "123/456", "١٢٣"):
        with pytest.raises(ValueError):
            media_service.build_tiktok_product_url(invalid_id)


def test_serialize_legacy_product_derives_canonical_product_url():
    asset = _asset(
        entity_type="product",
        entity_id=PRODUCT_ID,
        source=media_service.PRODUCT_CATALOG_MISSING_SOURCE,
        canonical_url=None,
        image_url=None,
        thumbnail_url=None,
        video_url=None,
        source_video_id=None,
    )

    result = media_service.serialize_media_asset(asset)

    assert result["canonical_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"


def test_local_crawler_fetches_use_timeout_and_normalize_payload(monkeypatch):
    calls = []
    responses = [
        {
            "status": "success",
            "mainImageUrl": " HTTPS://cdn.example.com/main.jpg#preview ",
        },
        {
            "status": "success",
            "coverUrl": " HTTPS://cdn.example.com/cover.jpg#preview ",
            "videoUrl": "https://cdn.example.com/video.mp4#playback",
        },
    ]

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return json.dumps(self.payload).encode()

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return Response(responses.pop(0))

    monkeypatch.setattr(media_service, "_open_crawler_request", fake_urlopen)
    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://localhost:3000")
    monkeypatch.setenv("TIKTOK_SCRAPER_API_KEY", "test-api-key")
    product = media_service.fetch_product_media(PRODUCT_ID, timeout=3)
    video = media_service.fetch_video_media("@creator", "123", timeout=4)

    assert calls[0][1] == 3
    assert calls[1][1] == 4
    assert calls[0][0].get_header("Accept") == "application/json"
    assert calls[0][0].get_header("X-api-key") == "test-api-key"
    assert parse_qs(urlsplit(calls[0][0].full_url).query) == {"productId": [PRODUCT_ID]}
    assert parse_qs(urlsplit(calls[1][0].full_url).query) == {
        "username": ["creator"],
        "videoId": ["123"],
    }
    assert product == {"main_image_url": "https://cdn.example.com/main.jpg"}
    assert video == {
        "cover_url": "https://cdn.example.com/cover.jpg",
        "video_url": "https://cdn.example.com/video.mp4",
    }


def test_video_details_include_product_reference_without_changing_media_result(
    monkeypatch,
):
    monkeypatch.setattr(
        media_service,
        "_fetch_crawler_json",
        lambda *_args, **_kwargs: {
            "status": "success",
            "coverUrl": "https://cdn.example.com/cover.jpg",
            "videoUrl": "https://cdn.example.com/video.mp4",
            "title": "A selling video",
            "productId": PRODUCT_ID,
            "productName": f"Comfort Colors Tee ({PRODUCT_ID})",
            "productUrl": "https://untrusted.example.com/not-used",
        },
    )

    details = media_service.fetch_video_details("@creator", "123")
    media = media_service.fetch_video_media("@creator", "123")

    assert details == {
        "cover_url": "https://cdn.example.com/cover.jpg",
        "video_url": "https://cdn.example.com/video.mp4",
        "title": "A selling video",
        "product_id": PRODUCT_ID,
        "product_url": f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}",
        "product_name": f"Comfort Colors Tee ({PRODUCT_ID})",
    }
    assert media == {
        "cover_url": "https://cdn.example.com/cover.jpg",
        "video_url": "https://cdn.example.com/video.mp4",
    }


def test_channel_videos_map_product_name_and_canonical_shop_link(monkeypatch):
    monkeypatch.setattr(
        media_service,
        "_fetch_crawler_json",
        lambda *_args, **_kwargs: {
            "status": "success",
            "username": "creator",
            "videos": [{
                "videoId": "7659674886201281805",
                "title": "Selling video",
                "productId": PRODUCT_ID,
                "productName": "Comfort Colors Tee",
                "productUrl": "https://untrusted.example.com/not-used",
                "sellSignal": True,
            }],
        },
    )

    result = media_service.fetch_channel_videos("creator")
    video = result["videos"][0]

    assert video["product_id"] == PRODUCT_ID
    assert video["product_name"] == "Comfort Colors Tee"
    assert video["product_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"
    assert video["sell_signal"] is True


    assert video['view_count'] is None
    assert video['like_count'] is None
    assert video['comment_count'] is None
    assert video['share_count'] is None


def test_channel_videos_prefer_exact_product_id_from_tiktok_url(monkeypatch):
    exact_product_id = "1732525234758848871"
    monkeypatch.setattr(
        media_service,
        "_fetch_crawler_json",
        lambda *_args, **_kwargs: {
            "status": "success",
            "username": "creator",
            "videos": [{
                "videoId": "7670009078688615693",
                "productId": "1732525234758848800",
                "productUrl": (
                    f"https://www.tiktok.com/shop/pdp/{exact_product_id}?source=anchor"
                ),
            }],
        },
    )

    video = media_service.fetch_channel_videos("creator")["videos"][0]

    assert video["product_id"] == exact_product_id
    assert video["product_url"] == (
        f"https://shop.tiktok.com/us/pdp/{exact_product_id}"
    )


def test_channel_backfill_keeps_more_than_24_videos_and_forwards_mode(monkeypatch):
    captured = {}
    rows = [{
        "videoId": str(7659674886201281000 + index),
        "title": f"Video {index}",
    } for index in range(80)]

    def fake_fetch(endpoint, params, **kwargs):
        captured.update({"endpoint": endpoint, "params": params, **kwargs})
        return {
            "status": "success",
            "crawlMode": "backfill",
            "complete": True,
            "stopReason": "end_of_profile",
            "videos": rows,
        }

    monkeypatch.setattr(media_service, "_fetch_crawler_json", fake_fetch)

    result = media_service.fetch_channel_videos(
        "creator",
        limit=80,
        backfill=True,
        timeout=240,
    )

    assert captured["endpoint"] == "/api/channel"
    assert captured["params"] == {
        "username": "creator",
        "limit": 80,
        "mode": "backfill",
    }
    assert len(result["videos"]) == 80
    assert result["backfill_complete"] is True
    assert result["backfill_stop_reason"] == "end_of_profile"


def test_product_crawler_preserves_verified_image_dimensions(monkeypatch):
    monkeypatch.setattr(
        media_service,
        "_fetch_crawler_json",
        lambda *_args, **_kwargs: {
            "status": "success",
            "mainImageUrl": "https://cdn.example.com/product.webp",
            "width": 794,
            "height": 794,
        },
    )

    result = media_service.fetch_product_media(PRODUCT_ID)

    assert result == {
        "main_image_url": "https://cdn.example.com/product.webp",
        "width": 794,
        "height": 794,
    }


def test_product_crawler_rejects_captcha_puzzle_dimensions(monkeypatch):
    monkeypatch.setattr(
        media_service,
        "_fetch_crawler_json",
        lambda *_args, **_kwargs: {
            "status": "success",
            "mainImageUrl": "https://cdn.example.com/challenge.jpeg",
            "width": 552,
            "height": 344,
        },
    )

    with pytest.raises(media_service.CaptchaDetectedError, match="CAPTCHA_DETECTED"):
        media_service.fetch_product_media(PRODUCT_ID)


def test_product_crawler_rejects_known_cached_captcha_image(monkeypatch):
    monkeypatch.setattr(
        media_service,
        "_fetch_crawler_json",
        lambda *_args, **_kwargs: {
            "status": "success",
            "mainImageUrl": (
                "https://cdn.example.com/"
                "d90a67c54245420f8d15d32008da7e32.jpeg"
            ),
        },
    )

    with pytest.raises(media_service.CaptchaDetectedError, match="CAPTCHA_DETECTED"):
        media_service.fetch_product_media(PRODUCT_ID)


def test_known_captcha_cache_rows_are_invalidated_for_safe_retry(monkeypatch):
    class MappingResult:
        def mappings(self):
            return self

        def all(self):
            return [{"entity_id": "one"}, {"entity_id": "two"}]

    class Db:
        def __init__(self):
            self.executed = []
            self.commits = 0
            self.rollbacks = 0

        def execute(self, statement, params=None):
            self.executed.append((str(statement), params or {}))
            return MappingResult()

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    db = Db()
    monkeypatch.setattr(media_service, "ensure_media_schema", lambda _db: None)

    invalidated = media_service.invalidate_known_captcha_product_assets(db)

    sql, params = db.executed[0]
    assert invalidated == 2
    assert "DELETE FROM media_assets" in sql
    assert len([key for key in params if key.startswith("captcha_pattern_")]) == 3
    assert params["legacy_origin_jpeg_pattern"] == "%-origin-jpeg.jpeg%"
    assert params["legacy_shop_logo_pattern"] == "%/tiktok_shop_web_mono/%tts_logo%"
    assert "width IS NULL OR height IS NULL" in sql
    assert "width::DOUBLE PRECISION" in sql
    assert db.commits == 1
    assert db.rollbacks == 0


def test_captcha_403_opens_circuit_breaker_and_blocks_followup_requests(monkeypatch):
    calls = []
    gate = media_service.CrawlerBatchGate()

    def captcha_response(request, _timeout):
        calls.append(request.full_url)
        payload = io.BytesIO(json.dumps({
            "status": "error",
            "message": "CAPTCHA_DETECTED",
        }).encode())
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, payload)

    monkeypatch.setattr(media_service, "_crawler_batch_gate", gate)
    monkeypatch.setattr(media_service, "_open_crawler_request", captcha_response)
    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://localhost:3000")
    monkeypatch.delenv("TIKTOK_SCRAPER_BASE_URL", raising=False)
    monkeypatch.setenv("MEDIA_CRAWLER_BATCH_DELAY_MIN_SECONDS", "0")
    monkeypatch.setenv("MEDIA_CRAWLER_BATCH_DELAY_MAX_SECONDS", "0")

    with pytest.raises(media_service.CaptchaDetectedError, match="CAPTCHA_DETECTED"):
        media_service.fetch_local_crawler_media("product", PRODUCT_ID)
    with pytest.raises(media_service.CaptchaDetectedError, match="CAPTCHA_DETECTED"):
        media_service.fetch_local_crawler_media("product", PRODUCT_ID)

    assert len(calls) == 1
    assert gate.status()["captcha_detected"] is True

    gate.reset_captcha()

    assert gate.status()["captcha_detected"] is False
    assert gate.status()["captcha_detected_at"] is None


def test_resolver_does_not_swallow_captcha(monkeypatch):
    db = FakeDb()

    with pytest.raises(media_service.CaptchaDetectedError, match="CAPTCHA_DETECTED"):
        media_service.resolve_media_assets(
            db,
            [{
                "user_name": "Seller A",
                "shop_name": "Shop A",
                "entity_type": "product",
                "entity_id": PRODUCT_ID,
            }],
            now=NOW,
            fetcher=lambda *_args: (_ for _ in ()).throw(
                media_service.CaptchaDetectedError("CAPTCHA_DETECTED")
            ),
        )

    assert db.persisted == []
    assert db.rollbacks >= 1


def test_captcha_marker_preserves_existing_ready_asset():
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    existing = _asset(
        user_name=key[0],
        shop_name=key[1],
        entity_type=key[2],
        entity_id=key[3],
    )
    db = FakeDb(cached={key: existing})

    result = media_service.mark_captcha_assets(db, [{
        "user_name": key[0],
        "shop_name": key[1],
        "entity_type": key[2],
        "entity_id": key[3],
    }])[0]

    assert result["status"] == "ready"
    assert result["source"] != media_service.CAPTCHA_DETECTED_SOURCE


def test_tiktok_scraper_base_url_requires_api_key(monkeypatch):
    monkeypatch.setenv("TIKTOK_SCRAPER_BASE_URL", "https://scraper.example.com")
    monkeypatch.delenv("TIKTOK_SCRAPER_API_KEY", raising=False)

    with pytest.raises(ValueError, match="TIKTOK_SCRAPER_API_KEY is required"):
        media_service.fetch_video_media("creator", "123", timeout=3)


def test_tiktok_scraper_uses_configured_base_url_and_api_key(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return json.dumps({
                "status": "success",
                "coverUrl": "https://cdn.example.com/cover.jpg",
                "videoUrl": "https://cdn.example.com/video.mp4",
            }).encode()

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(media_service, "_open_crawler_request", fake_urlopen)
    monkeypatch.setenv("TIKTOK_SCRAPER_BASE_URL", "https://scraper.example.com/")
    monkeypatch.setenv("MEDIA_CRAWLER_BASE_URL", "http://legacy.example.com")
    monkeypatch.setenv("TIKTOK_SCRAPER_API_KEY", "test-api-key")

    result = media_service.fetch_video_media("@creator", "123", timeout=4)

    assert urlsplit(captured["request"].full_url).netloc == "scraper.example.com"
    assert captured["request"].get_header("X-api-key") == "test-api-key"
    assert captured["timeout"] == 4
    assert result["video_url"] == "https://cdn.example.com/video.mp4"


@pytest.mark.parametrize(
    ("raw_payload", "message"),
    [
        (b"not-json", "invalid JSON"),
        (json.dumps(["not", "an", "object"]).encode(), "invalid payload"),
        (json.dumps({"status": "error"}).encode(), "unsuccessful status"),
    ],
)
def test_local_crawler_rejects_invalid_or_unsuccessful_json(
    monkeypatch,
    raw_payload,
    message,
):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return raw_payload

    monkeypatch.setattr(
        media_service,
        "_open_crawler_request",
        lambda _request, timeout: Response(),
    )

    with pytest.raises(ValueError, match=message):
        media_service.fetch_product_media(PRODUCT_ID, timeout=3)


def test_local_crawler_http_client_disables_proxy_and_redirects(monkeypatch):
    captured = {}
    sentinel = object()

    class Opener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return sentinel

    def fake_build_opener(*handlers):
        captured["handlers"] = handlers
        return Opener()

    monkeypatch.setattr(media_service.urllib.request, "build_opener", fake_build_opener)
    request = media_service.urllib.request.Request("http://localhost:3000/api/shop")

    assert media_service._open_crawler_request(request, 7) is sentinel
    proxy_handler = next(
        handler for handler in captured["handlers"]
        if isinstance(handler, media_service.urllib.request.ProxyHandler)
    )
    redirect_handler = next(
        handler for handler in captured["handlers"]
        if isinstance(handler, media_service._RejectRedirectHandler)
    )
    assert proxy_handler.proxies == {}
    assert redirect_handler.redirect_request(None, None, 302, "Found", {}, "https://www.tiktok.com") is None
    assert captured["timeout"] == 7


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:image/png;base64,AAAA",
        "ftp://cdn.example.com/image.jpg",
        "/relative/image.jpg",
        "https://user:password@cdn.example.com/image.jpg",
    ],
)
def test_url_validation_rejects_unsafe_or_non_http_schemes(url):
    with pytest.raises(ValueError):
        media_service.normalize_http_url(url, required=True)


def test_cache_ttl_distinguishes_provider_ready_failed_and_curated_assets():
    assert media_service.is_cached_asset_fresh(
        _asset(updated_at=NOW - timedelta(hours=3, minutes=59)), now=NOW
    )
    assert not media_service.is_cached_asset_fresh(
        _asset(updated_at=NOW - timedelta(hours=4)), now=NOW
    )
    assert media_service.is_cached_asset_fresh(
        _asset(status="failed", updated_at=NOW - timedelta(minutes=1, seconds=59)), now=NOW
    )
    assert not media_service.is_cached_asset_fresh(
        _asset(status="failed", updated_at=NOW - timedelta(minutes=2)), now=NOW
    )
    assert not media_service.is_cached_asset_fresh(
        _asset(source="crawler", updated_at=NOW - timedelta(days=365)), now=NOW
    )
    assert media_service.is_cached_asset_fresh(
        _asset(
            entity_type="product",
            entity_id=PRODUCT_ID,
            source="crawler",
            video_url=None,
            updated_at=NOW - timedelta(days=365),
        ),
        now=NOW,
    )


def test_cache_first_returns_old_ready_asset_without_crawler(monkeypatch):
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    cached = _asset(
        user_name=key[0],
        shop_name=key[1],
        entity_type=key[2],
        entity_id=key[3],
        updated_at=NOW - timedelta(days=30),
    )
    db = FakeDb(cached={key: cached})
    monkeypatch.setenv("MEDIA_CACHE_FIRST_READY", "1")

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": key[0],
            "shop_name": key[1],
            "entity_type": key[2],
            "entity_id": key[3],
        }],
        now=NOW,
        fetcher=lambda *_args: (_ for _ in ()).throw(
            AssertionError("cache-first ready asset must not call TikTok")
        ),
    )[0]

    assert result["status"] == "ready"
    assert result["image_url"] == cached["image_url"]
    assert db.persisted == []


def test_unscoped_product_cache_hit_avoids_repeated_crawler_request(monkeypatch):
    key = ("", "", "product", PRODUCT_ID)
    cached = _asset(
        user_name="",
        shop_name="",
        entity_type="product",
        entity_id=PRODUCT_ID,
        updated_at=NOW - timedelta(days=30),
    )
    db = FakeDb(cached={key: cached})
    monkeypatch.setenv("MEDIA_CACHE_FIRST_READY", "1")

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "",
            "shop_name": "",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=lambda *_args: (_ for _ in ()).throw(
            AssertionError("unscoped ready cache must avoid crawler calls")
        ),
    )[0]

    assert result["status"] == "ready"
    assert result["image_url"] == cached["image_url"]
    assert db.persisted == []


def test_cache_first_still_refreshes_expired_video_signed_urls(monkeypatch):
    video_id = "7653004314914475295"
    key = ("Seller A", "Shop A", "video", video_id)
    cached = _asset(
        entity_id=video_id,
        image_url="https://cdn.example.com/expired-cover.jpg",
        thumbnail_url="https://cdn.example.com/expired-cover.jpg",
        video_url="https://cdn.example.com/expired-video.mp4",
        last_refresh_attempt_at=NOW - timedelta(days=30),
        updated_at=NOW - timedelta(days=30),
    )
    db = FakeDb(
        cached={key: cached},
        representatives={video_id: _representative(video_id)},
    )
    crawler_calls = []
    monkeypatch.setenv("MEDIA_CACHE_FIRST_READY", "1")

    def fetcher(entity_type, entity_id, username):
        crawler_calls.append((entity_type, entity_id, username))
        return {
            "cover_url": "https://cdn.example.com/fresh-cover.jpg",
            "video_url": "https://cdn.example.com/fresh-video.mp4",
        }

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": key[0],
            "shop_name": key[1],
            "entity_type": key[2],
            "entity_id": key[3],
        }],
        now=NOW,
        fetcher=fetcher,
    )[0]

    assert crawler_calls == [("video", video_id, "hypewave.clothing")]
    assert result["status"] == "ready"
    assert result["thumbnail_url"] == "https://cdn.example.com/fresh-cover.jpg"
    assert result["video_url"] == "https://cdn.example.com/fresh-video.mp4"


def test_legacy_unverified_origin_jpeg_is_not_a_compatible_product_cache():
    legacy = _asset(
        entity_type="product",
        entity_id=PRODUCT_ID,
        image_url="https://cdn.example.com/challenge-origin-jpeg.jpeg",
        thumbnail_url="https://cdn.example.com/challenge-origin-jpeg.jpeg",
        video_url=None,
        source=media_service.LOCAL_CRAWLER_SOURCE,
        source_video_id=None,
        width=None,
        height=None,
    )
    verified = {
        **legacy,
        "image_url": "https://cdn.example.com/product-origin-jpeg.jpeg",
        "thumbnail_url": "https://cdn.example.com/product-origin-jpeg.jpeg",
        "width": 683,
        "height": 683,
    }

    assert media_service._is_cache_compatible("product", legacy) is False
    assert media_service._is_cache_compatible("product", verified) is True


def test_batch_item_normalizes_urls_and_requires_ready_image():
    normalized = media_service.validate_upsert_item({
        "user_name": " Seller A ",
        "shop_name": " Shop A ",
        "entity_type": "PRODUCT",
        "entity_id": " product-1 ",
        "thumbnail_url": "HTTPS://cdn.example.com/a.jpg#fragment",
        "canonical_url": "https://shop.example.com/products/1",
        "source": "crawler",
        "width": "640",
        "height": 640,
    })

    assert normalized["entity_type"] == "product"
    assert normalized["image_url"] == "https://cdn.example.com/a.jpg"
    assert normalized["thumbnail_url"] == normalized["image_url"]
    assert normalized["width"] == 640

    with pytest.raises(ValueError, match="requires image_url or thumbnail_url"):
        media_service.validate_upsert_item({
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": "1",
            "status": "ready",
        })

    with pytest.raises(ValueError, match="ready video asset requires video_url"):
        media_service.validate_upsert_item({
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": "1",
            "thumbnail_url": "https://cdn.example.com/cover.jpg",
        })

    with pytest.raises(ValueError, match="product assets cannot use the tiktok_oembed source"):
        media_service.validate_upsert_item({
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": "product-1",
            "thumbnail_url": "https://cdn.example.com/video-cover.jpg",
            "source": " TikTok_OEmbed ",
        })

    with pytest.raises(ValueError, match="video_url is only supported for video assets"):
        media_service.validate_upsert_item({
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
            "image_url": "https://cdn.example.com/main.jpg",
            "video_url": "https://cdn.example.com/video.mp4",
        })


def test_product_main_images_selects_first_image_and_thumbnail_fallback():
    normalized = media_service.validate_upsert_item({
        "user_name": "Seller A",
        "shop_name": "Shop A",
        "entity_type": "product",
        "entity_id": PRODUCT_ID,
        "main_images": [
            " HTTPS://cdn.example.com/main.jpg#preview ",
            "https://cdn.example.com/alternate.jpg",
        ],
        "canonical_url": "https://shop.example.com/products/main",
    })

    assert normalized["image_url"] == "https://cdn.example.com/main.jpg"
    assert normalized["thumbnail_url"] == normalized["image_url"]


def test_product_upsert_auto_fills_tiktok_shop_canonical_url():
    normalized = media_service.validate_upsert_item({
        "user_name": "Seller A",
        "shop_name": "Shop A",
        "entity_type": "product",
        "entity_id": PRODUCT_ID,
        "image_url": "https://cdn.example.com/main.jpg",
    })

    assert normalized["canonical_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"


def test_main_images_rejects_non_lists_invalid_urls_and_video_assets():
    base = {
        "user_name": "Seller A",
        "shop_name": "Shop A",
        "entity_type": "product",
        "entity_id": PRODUCT_ID,
    }

    with pytest.raises(ValueError, match="main_images must be a list"):
        media_service.validate_upsert_item({
            **base,
            "main_images": "https://cdn.example.com/main.jpg",
        })

    with pytest.raises(ValueError, match=r"main_images\[1\]"):
        media_service.validate_upsert_item({
            **base,
            "main_images": [
                "https://cdn.example.com/main.jpg",
                "javascript:alert(1)",
            ],
        })

    with pytest.raises(ValueError, match="only supported for product"):
        media_service.validate_upsert_item({
            **base,
            "entity_type": "video",
            "main_images": ["https://cdn.example.com/main.jpg"],
        })


def test_batch_validates_all_items_before_any_database_write():
    db = FakeDb()

    with pytest.raises(ValueError, match="thumbnail_url"):
        media_service.batch_upsert_media_assets(db, [
            {
                "user_name": "Seller A",
                "shop_name": "Shop A",
                "entity_type": "video",
                "entity_id": "1",
                "thumbnail_url": "https://cdn.example.com/1.jpg",
                "video_url": "https://cdn.example.com/1.mp4",
            },
            {
                "user_name": "Seller A",
                "shop_name": "Shop A",
                "entity_type": "video",
                "entity_id": "2",
                "thumbnail_url": "file:///etc/passwd",
            },
        ])

    assert db.executed == []


def test_ready_cache_hit_avoids_fact_lookup_network_and_write():
    cached = _asset(updated_at=NOW - timedelta(minutes=5))
    key = ("Seller A", "Shop A", "video", cached["entity_id"])
    db = FakeDb(cached={key: cached})

    def unexpected_fetch(_url):
        raise AssertionError("fresh cache must avoid network")

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": cached["entity_id"],
        }],
        now=NOW,
        fetcher=unexpected_fetch,
    )

    assert len(result) == 1
    assert result[0]["key"].startswith("media:Seller%20A:Shop%20A:video:")
    assert result[0]["user_name"] == "Seller A"
    assert result[0]["shop_name"] == "Shop A"
    assert not any("FROM tiktok_videos" in sql for sql, _params in db.executed)
    assert db.persisted == []


def test_stale_ready_video_failure_sets_retry_cooldown_without_extending_content_age():
    video_id = "7653004314914475295"
    content_fetched_at = NOW - timedelta(hours=5)
    stale = _asset(
        entity_id=video_id,
        last_refresh_attempt_at=content_fetched_at,
        updated_at=content_fetched_at,
    )
    key = ("Seller A", "Shop A", "video", video_id)
    db = FakeDb(
        cached={key: stale},
        representatives={video_id: _representative(video_id)},
    )
    crawler_calls = []

    def failing_fetcher(*args):
        crawler_calls.append(args)
        raise RuntimeError("crawler down")

    first_result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW,
        fetcher=failing_fetcher,
    )[0]

    second_result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW + timedelta(minutes=1),
        fetcher=lambda *_args: (_ for _ in ()).throw(
            AssertionError("retry cooldown must avoid another crawler request")
        ),
    )[0]

    assert crawler_calls == [("video", video_id, "hypewave.clothing")]
    assert first_result["status"] == "ready"
    assert first_result["image_url"] == stale["image_url"]
    assert first_result["video_url"] == stale["video_url"]
    assert first_result["updated_at"] == content_fetched_at.isoformat()
    assert first_result["last_refresh_attempt_at"] == NOW.isoformat()
    assert second_result == first_result
    assert db.cached[key]["updated_at"] == content_fetched_at
    assert db.cached[key]["last_refresh_attempt_at"] == NOW
    assert db.persisted == []


def test_failed_conditional_upsert_returns_concurrent_ready_winner():
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    db = FakeDb()
    concurrent_ready = _asset(
        user_name="Seller A",
        shop_name="Shop A",
        entity_type="product",
        entity_id=PRODUCT_ID,
        status="ready",
        image_url="https://cdn.example.com/concurrent-main.jpg",
        thumbnail_url="https://cdn.example.com/concurrent-main.jpg",
        canonical_url=f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}",
        video_url=None,
        source_video_id=None,
        display_name="Concurrent product",
        last_refresh_attempt_at=NOW,
        updated_at=NOW,
    )

    def racing_fetcher(*_args):
        db.cached[key] = dict(concurrent_ready)
        raise RuntimeError("losing crawler request failed")

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=racing_fetcher,
    )[0]

    assert db.persisted[-1]["status"] == "failed"
    assert db.persisted[-1]["preserve_ready_on_failure"] is True
    assert result["status"] == "ready"
    assert result["image_url"] == concurrent_ready["image_url"]
    assert result["display_name"] == "Concurrent product"


def test_crawler_failure_replaces_incompatible_legacy_product_ready_row():
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    legacy = _asset(
        user_name="Seller A",
        shop_name="Shop A",
        entity_type="product",
        entity_id=PRODUCT_ID,
        image_url="https://cdn.example.com/wrong-video-cover.jpg",
        thumbnail_url="https://cdn.example.com/wrong-video-cover.jpg",
        canonical_url="https://www.tiktok.com/@creator/video/1",
        video_url=None,
        source=media_service.TIKTOK_OEMBED_SOURCE,
        source_video_id="1",
        last_refresh_attempt_at=NOW - timedelta(days=1),
        updated_at=NOW - timedelta(days=1),
    )
    db = FakeDb(cached={key: legacy})

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=lambda *_args: (_ for _ in ()).throw(RuntimeError("crawler down")),
    )[0]

    assert result["status"] == "failed"
    assert result["source"] == media_service.LOCAL_CRAWLER_SOURCE
    assert result["image_url"] is None
    assert result["canonical_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"
    assert db.cached[key]["status"] == "failed"
    assert db.cached[key]["source"] == media_service.LOCAL_CRAWLER_SOURCE


def test_crawler_failure_replaces_incompatible_ready_video_without_mp4():
    video_id = "7653004314914475295"
    key = ("Seller A", "Shop A", "video", video_id)
    incomplete = _asset(
        entity_id=video_id,
        video_url=None,
        last_refresh_attempt_at=NOW - timedelta(minutes=10),
        updated_at=NOW - timedelta(minutes=10),
    )
    db = FakeDb(
        cached={key: incomplete},
        representatives={video_id: _representative(video_id)},
    )

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW,
        fetcher=lambda *_args: (_ for _ in ()).throw(RuntimeError("crawler down")),
    )[0]

    assert result["status"] == "failed"
    assert result["image_url"] is None
    assert result["video_url"] is None
    assert db.cached[key]["status"] == "failed"


def test_older_success_cannot_overwrite_newer_curated_ready_winner():
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    db = FakeDb()
    newer = _asset(
        user_name="Seller A",
        shop_name="Shop A",
        entity_type="product",
        entity_id=PRODUCT_ID,
        image_url="https://cdn.example.com/newer-curated-main.jpg",
        thumbnail_url="https://cdn.example.com/newer-curated-main.jpg",
        canonical_url=f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}",
        video_url=None,
        source="curated_catalog",
        source_video_id=None,
        display_name="Newer curated product",
        last_refresh_attempt_at=None,
        updated_at=NOW + timedelta(seconds=1),
    )

    def older_success(*_args):
        db.cached[key] = dict(newer)
        return {"main_image_url": "https://cdn.example.com/older-crawler-main.jpg"}

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=older_success,
    )[0]

    assert result["status"] == "ready"
    assert result["source"] == "curated_catalog"
    assert result["image_url"] == newer["image_url"]
    assert result["updated_at"] == newer["updated_at"].isoformat()
    assert db.cached[key]["image_url"] == newer["image_url"]
    assert db.cached[key]["updated_at"] == newer["updated_at"]


def test_hard_expired_ready_failure_returns_placeholder_and_cools_down_retries():
    video_id = "7653004314914475295"
    content_fetched_at = NOW - timedelta(hours=25)
    expired = _asset(
        entity_id=video_id,
        last_refresh_attempt_at=content_fetched_at,
        updated_at=content_fetched_at,
    )
    key = ("Seller A", "Shop A", "video", video_id)
    db = FakeDb(
        cached={key: expired},
        representatives={video_id: _representative(video_id)},
    )
    crawler_calls = []

    def failing_fetcher(*args):
        crawler_calls.append(args)
        raise RuntimeError("crawler down")

    first_result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW,
        fetcher=failing_fetcher,
    )[0]
    second_result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW + timedelta(minutes=1),
        fetcher=lambda *_args: (_ for _ in ()).throw(
            AssertionError("hard-expired retry cooldown must avoid the crawler")
        ),
    )[0]

    assert crawler_calls == [("video", video_id, "hypewave.clothing")]
    assert first_result["status"] == "failed"
    assert first_result["image_url"] is None
    assert first_result["thumbnail_url"] is None
    assert first_result["video_url"] is None
    assert first_result["updated_at"] == content_fetched_at.isoformat()
    assert first_result["last_refresh_attempt_at"] == NOW.isoformat()
    assert second_result == first_result
    assert db.cached[key]["status"] == "ready"
    assert db.cached[key]["image_url"] == expired["image_url"]
    assert db.cached[key]["video_url"] == expired["video_url"]
    assert db.cached[key]["updated_at"] == content_fetched_at
    assert db.cached[key]["last_refresh_attempt_at"] == NOW
    assert db.persisted == []


def test_hard_expired_failure_returns_concurrent_fresh_ready_winner():
    expired_at = NOW - timedelta(hours=25)
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    expired = _asset(
        user_name="Seller A",
        shop_name="Shop A",
        entity_type="product",
        entity_id=PRODUCT_ID,
        image_url="https://cdn.example.com/expired-main.jpg",
        thumbnail_url="https://cdn.example.com/expired-main.jpg",
        canonical_url=f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}",
        video_url=None,
        source_video_id=None,
        last_refresh_attempt_at=expired_at,
        updated_at=expired_at,
    )
    db = FakeDb(cached={key: expired})
    concurrent_ready = {
        **expired,
        "image_url": "https://cdn.example.com/fresh-concurrent-main.jpg",
        "thumbnail_url": "https://cdn.example.com/fresh-concurrent-main.jpg",
        # This writer completes after the request's fixed `now`. The resolver
        # must compare row versions instead of treating the negative age as
        # evidence that the winner is stale.
        "last_refresh_attempt_at": NOW + timedelta(milliseconds=1),
        "updated_at": NOW + timedelta(milliseconds=1),
    }

    def racing_fetcher(*_args):
        db.cached[key] = dict(concurrent_ready)
        raise RuntimeError("losing crawler request failed")

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=racing_fetcher,
    )[0]

    assert result["status"] == "ready"
    assert result["image_url"] == concurrent_ready["image_url"]
    assert result["updated_at"] == concurrent_ready["updated_at"].isoformat()
    assert db.cached[key]["status"] == "ready"
    assert db.persisted == []


def test_ready_video_cache_without_mp4_is_refetched_immediately():
    video_id = "7653004314914475295"
    incomplete = _asset(
        entity_id=video_id,
        video_url=None,
        updated_at=NOW - timedelta(minutes=5),
    )
    key = ("Seller A", "Shop A", "video", video_id)
    db = FakeDb(
        cached={key: incomplete},
        representatives={video_id: _representative(video_id)},
    )
    calls = []

    def fetcher(entity_type, entity_id, username):
        calls.append((entity_type, entity_id, username))
        return {
            "cover_url": "https://cdn.example.com/complete-cover.jpg",
            "video_url": "https://cdn.example.com/complete-video.mp4",
        }

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW,
        fetcher=fetcher,
    )[0]

    assert calls == [("video", video_id, "hypewave.clothing")]
    assert result["video_url"] == "https://cdn.example.com/complete-video.mp4"


def test_product_resolves_main_image_from_local_crawler_without_video_lookup():
    representative = _representative("7653004314914475295", product="Professional Tee")
    db = FakeDb(representatives={PRODUCT_ID: representative})
    calls = []

    def fetcher(entity_type, entity_id, username):
        calls.append((entity_type, entity_id, username))
        return {"main_image_url": "https://cdn.example.com/product-main.jpg"}

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=fetcher,
    )[0]

    assert result["status"] == "ready"
    assert result["source"] == media_service.LOCAL_CRAWLER_SOURCE
    assert result["source_video_id"] is None
    assert result["image_url"] == "https://cdn.example.com/product-main.jpg"
    assert result["thumbnail_url"] == result["image_url"]
    assert result["video_url"] is None
    assert result["canonical_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"
    assert result["user_name"] == "Seller A"
    assert result["shop_name"] == "Shop A"
    assert calls == [("product", PRODUCT_ID, "")]
    assert not any("FROM tiktok_videos" in sql for sql, _params in db.executed)
    assert set(db.execute_thread_ids) == {threading.get_ident()}
    assert db.persisted[0]["entity_type"] == "product"


def test_legacy_product_oembed_cache_is_replaced_with_local_crawler_image():
    legacy = _asset(
        entity_type="product",
        entity_id=PRODUCT_ID,
        display_name="Professional Tee",
        source_video_id="7653004314914475295",
        source=media_service.TIKTOK_OEMBED_SOURCE,
    )
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    db = FakeDb(
        cached={key: legacy},
        representatives={PRODUCT_ID: _representative("7653004314914475295")},
    )

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=lambda entity_type, entity_id, username: {
            "main_image_url": "https://cdn.example.com/fresh-main.jpg"
        },
    )[0]

    assert result["status"] == "ready"
    assert result["source"] == media_service.LOCAL_CRAWLER_SOURCE
    assert result["image_url"] == "https://cdn.example.com/fresh-main.jpg"
    assert result["thumbnail_url"] == result["image_url"]
    assert result["canonical_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"
    assert result["source_video_id"] is None
    assert not any("FROM tiktok_videos" in sql for sql, _params in db.executed)
    assert db.persisted[-1]["source"] == media_service.LOCAL_CRAWLER_SOURCE


def test_local_crawler_failure_is_negative_cached_without_tiktok_fallback():
    db = FakeDb()
    calls = []

    def failing_fetcher(entity_type, entity_id, username):
        calls.append((entity_type, entity_id, username))
        raise RuntimeError("crawler unavailable")

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=failing_fetcher,
    )[0]

    assert calls == [("product", PRODUCT_ID, "")]
    assert result["status"] == "failed"
    assert result["source"] == media_service.LOCAL_CRAWLER_SOURCE
    assert result["image_url"] is None
    assert result["canonical_url"] == f"https://shop.tiktok.com/us/pdp/{PRODUCT_ID}"
    assert db.persisted[-1]["preserve_ready_on_failure"] is True


def test_legacy_video_oembed_cache_is_replaced_with_crawler_cover_and_mp4():
    video_id = "7653004314914475295"
    legacy = _asset(
        entity_id=video_id,
        source=media_service.TIKTOK_OEMBED_SOURCE,
        video_url=None,
    )
    key = ("Seller A", "Shop A", "video", video_id)
    db = FakeDb(
        cached={key: legacy},
        representatives={video_id: _representative(video_id)},
    )
    calls = []

    def fetcher(entity_type, entity_id, username):
        calls.append((entity_type, entity_id, username))
        return {
            "cover_url": "https://cdn.example.com/new-cover.jpg",
            "video_url": "https://cdn.example.com/new-video.mp4",
        }

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW,
        fetcher=fetcher,
    )[0]

    assert calls == [("video", video_id, "hypewave.clothing")]
    assert result["status"] == "ready"
    assert result["source"] == media_service.LOCAL_CRAWLER_SOURCE
    assert result["thumbnail_url"] == "https://cdn.example.com/new-cover.jpg"
    assert result["video_url"] == "https://cdn.example.com/new-video.mp4"


def test_crawler_product_cache_remains_authoritative_without_video_lookup():
    cached = _asset(
        entity_type="product",
        entity_id=PRODUCT_ID,
        source="crawler",
        source_video_id=None,
        canonical_url="https://shop.example.com/products/product-1",
        image_url="https://cdn.example.com/product-main.jpg",
        thumbnail_url="https://cdn.example.com/product-main-thumb.jpg",
        video_url=None,
        updated_at=NOW - timedelta(days=365),
    )
    key = ("Seller A", "Shop A", "product", PRODUCT_ID)
    db = FakeDb(cached={key: cached})

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "product",
            "entity_id": PRODUCT_ID,
        }],
        now=NOW,
        fetcher=lambda *_args: (_ for _ in ()).throw(
            AssertionError("curated product cache must avoid provider calls")
        ),
    )[0]

    assert result["status"] == "ready"
    assert result["source"] == "crawler"
    assert result["image_url"] == "https://cdn.example.com/product-main.jpg"
    assert result["thumbnail_url"] == "https://cdn.example.com/product-main-thumb.jpg"
    assert not any("FROM tiktok_videos" in sql for sql, _params in db.executed)
    assert db.persisted == []


def test_representative_lookup_trims_legacy_owner_and_shop_values():
    representative = _representative(
        "7653004314914475295",
        shop=" Shop A ",
        user=" Seller A ",
    )
    db = FakeDb(representatives={"7653004314914475295": representative})

    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": "7653004314914475295",
        }],
        now=NOW,
        fetcher=lambda entity_type, entity_id, username: {
            "cover_url": "https://cdn.example.com/trimmed.jpg",
            "video_url": "https://cdn.example.com/trimmed.mp4",
        },
    )[0]

    representative_sql = next(sql for sql, _params in db.executed if "rank_sold" in sql)
    assert "TRIM(t.user_name) = :user_name" in representative_sql
    assert "TRIM(t.shop_name) = :shop_name" in representative_sql
    assert "TRIM(t.user_name) AS user_name" in representative_sql
    assert "TRIM(t.shop_name) AS shop_name" in representative_sql
    assert result["user_name"] == "Seller A"
    assert result["shop_name"] == "Shop A"
    assert result["video_url"] == "https://cdn.example.com/trimmed.mp4"


def test_local_crawler_fetches_run_in_bounded_pool_without_db_session_in_workers():
    representatives = {
        str(index): _representative(str(index), product=f"Product {index}")
        for index in range(1, 8)
    }
    db = FakeDb(representatives=representatives)
    lock = threading.Lock()
    six_started = threading.Event()
    active = 0
    max_active = 0

    def fetcher(entity_type, entity_id, username):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
            if active == media_service.MEDIA_HTTP_MAX_WORKERS:
                six_started.set()
        assert six_started.wait(timeout=2)
        with lock:
            active -= 1
        return {
            "cover_url": f"https://cdn.example.com/{entity_id}.jpg",
            "video_url": f"https://cdn.example.com/{entity_id}.mp4",
        }

    assets = media_service.resolve_media_assets(
        db,
        [
            {
                "user_name": "Seller A",
                "shop_name": "Shop A",
                "entity_type": "video",
                "entity_id": str(index),
            }
            for index in range(1, 8)
        ],
        now=NOW,
        fetcher=fetcher,
    )

    assert len(assets) == 7
    assert max_active == media_service.MEDIA_HTTP_MAX_WORKERS
    assert set(db.execute_thread_ids) == {threading.get_ident()}
    assert all(asset["status"] == "ready" for asset in assets)
    assert all(asset["video_url"].endswith(".mp4") for asset in assets)


def test_resolver_reuses_process_global_crawler_executor(monkeypatch):
    video_id = "7653004314914475295"
    db = FakeDb(representatives={video_id: _representative(video_id)})

    def unexpected_per_request_pool(*_args, **_kwargs):
        raise AssertionError("resolver must not create a per-request executor")

    monkeypatch.setattr(media_service, "ThreadPoolExecutor", unexpected_per_request_pool)
    result = media_service.resolve_media_assets(
        db,
        [{
            "user_name": "Seller A",
            "shop_name": "Shop A",
            "entity_type": "video",
            "entity_id": video_id,
        }],
        now=NOW,
        fetcher=lambda *_args: {
            "cover_url": "https://cdn.example.com/global-cover.jpg",
            "video_url": "https://cdn.example.com/global-video.mp4",
        },
    )[0]

    assert result["status"] == "ready"
    assert result["video_url"] == "https://cdn.example.com/global-video.mp4"


def test_media_schema_creation_does_not_enable_rls():
    db = FakeDb()
    media_service._media_schema_ready.clear()
    media_service.ensure_media_schema(db)

    ddl = "\n".join(sql for sql, _params in db.executed).upper()
    assert "CREATE TABLE IF NOT EXISTS MEDIA_ASSETS" in ddl
    assert "ADD COLUMN IF NOT EXISTS VIDEO_URL" in ddl
    assert "ADD COLUMN IF NOT EXISTS LAST_REFRESH_ATTEMPT_AT" in ddl
    assert "DEFAULT 'LOCAL_CRAWLER'" in ddl
    assert "ROW LEVEL SECURITY" not in ddl
    assert "CREATE POLICY" not in ddl


def test_resolver_route_uses_assets_response_contract(monkeypatch):
    db = FakeDb()
    expected = [_asset()]
    monkeypatch.setattr(media_routes, "resolve_media_assets", lambda _db, _items: expected)
    monkeypatch.setattr(
        media_routes,
        "create_video_playback_path",
        lambda _asset: "/media/video/play?token=signed",
    )

    response = media_routes.resolve_media(
        media_routes.MediaResolveRequest(items=[
            media_routes.MediaResolveItem(entity_type="video", entity_id="1", user_name="Seller A")
        ]),
        payload={"sub": "admin", "role": "admin", "seller_name": ""},
        db=db,
    )

    assert response == {
        "assets": [{**expected[0], "playback_url": "/media/video/play?token=signed"}]
    }


def test_video_prefetch_route_verifies_tokens_and_queues_three_items(monkeypatch):
    captured = {}
    token_payloads = {
        f"token-{index}": {
            "username": f"creator{index}",
            "video_id": str(7659572980258721038 + index),
        }
        for index in range(3)
    }
    monkeypatch.setattr(
        media_routes,
        "verify_video_playback_token",
        lambda token: token_payloads[token],
    )

    def fake_enqueue(items):
        captured["items"] = items
        return {"status": "accepted", "items": []}

    monkeypatch.setattr(media_routes, "enqueue_video_prefetch", fake_enqueue)
    response = media_routes.prefetch_videos(
        media_routes.VideoPrefetchRequest(tokens=list(token_payloads)),
        _payload={"sub": "admin", "role": "admin"},
    )

    assert response.status_code == 202
    assert json.loads(response.body) == {"status": "accepted", "items": []}
    assert captured["items"] == [
        {"username": payload["username"], "videoId": payload["video_id"]}
        for payload in token_payloads.values()
    ]


def test_video_prefetch_route_rejects_more_than_three_tokens():
    with pytest.raises(HTTPException) as exc_info:
        media_routes.prefetch_videos(
            media_routes.VideoPrefetchRequest(tokens=["token"] * 4),
            _payload={"sub": "admin", "role": "admin"},
        )

    assert exc_info.value.status_code == 400


def test_media_asset_upsert_route_model_accepts_main_images():
    model = media_routes.MediaAssetUpsertItem(
        user_name="Seller A",
        shop_name="Shop A",
        entity_type="product",
        entity_id=PRODUCT_ID,
        main_images=[
            "https://cdn.example.com/main.jpg",
            "https://cdn.example.com/alternate.jpg",
        ],
    )

    assert media_routes._model_dict(model)["main_images"] == [
        "https://cdn.example.com/main.jpg",
        "https://cdn.example.com/alternate.jpg",
    ]

    with pytest.raises(ValidationError):
        media_routes.MediaAssetUpsertItem(
            user_name="Seller A",
            shop_name="Shop A",
            entity_type="product",
            entity_id=PRODUCT_ID,
            main_images="https://cdn.example.com/main.jpg",
        )

    video_model = media_routes.MediaAssetUpsertItem(
        user_name="Seller A",
        shop_name="Shop A",
        entity_type="video",
        entity_id="123",
        thumbnail_url="https://cdn.example.com/cover.jpg",
        video_url="https://cdn.example.com/video.mp4",
    )
    assert media_routes._model_dict(video_model)["video_url"] == (
        "https://cdn.example.com/video.mp4"
    )


def test_resolver_accepts_trimmed_fact_scope_when_shop_dimension_is_missing(monkeypatch):
    db = ScopeDb(facts={"TF106": [" DuyenNTM "]})

    def missing_shop(*_args):
        raise HTTPException(status_code=404, detail="Shop not found")

    monkeypatch.setattr(media_routes, "require_shop_access", missing_shop)
    scoped = media_routes._scope_resolver_item(
        db,
        {"sub": "admin", "role": "admin", "seller_name": ""},
        media_routes.MediaResolveItem(
            entity_type="video",
            entity_id="1",
            user_name="DuyenNTM",
            shop_name=" TF106 ",
        ),
    )

    assert scoped["user_name"] == "DuyenNTM"
    assert scoped["shop_name"] == "TF106"
    assert any("TRIM(shop_name) = :shop_name" in sql for sql, _params in db.executed)


def test_seller_resolver_requires_entity_membership_before_crawler_use(monkeypatch):
    payload = {"sub": "seller01", "role": "user", "seller_name": "Seller A"}
    valid_db = ScopeDb(
        memberships={("Seller A", "Shop A", PRODUCT_ID)},
    )
    monkeypatch.setattr(media_routes, "require_shop_access", lambda *_args: "Seller A")

    scoped = media_routes._scope_resolver_item(
        valid_db,
        payload,
        media_routes.MediaResolveItem(
            entity_type="product",
            entity_id=PRODUCT_ID,
            shop_name="Shop A",
        ),
    )

    assert scoped["user_name"] == "Seller A"
    assert scoped["shop_name"] == "Shop A"
    membership_sql = next(
        sql for sql, _params in valid_db.executed if "SELECT 1 AS found" in sql
    )
    assert "CAST(product_id AS TEXT) = :entity_id" in membership_sql

    invalid_db = ScopeDb()
    with pytest.raises(HTTPException) as exc:
        media_routes._scope_resolver_item(
            invalid_db,
            payload,
            media_routes.MediaResolveItem(
                entity_type="product",
                entity_id="1732479416426860999",
                shop_name="Shop A",
            ),
        )

    assert exc.value.status_code == 404


def test_resolver_fact_fallback_preserves_seller_isolation(monkeypatch):
    db = ScopeDb(facts={"TF106": ["DuyenNTM"]})

    def missing_shop(*_args):
        raise HTTPException(status_code=404, detail="Shop not found")

    monkeypatch.setattr(media_routes, "require_shop_access", missing_shop)

    with pytest.raises(HTTPException) as exc:
        media_routes._scope_resolver_item(
            db,
            {"sub": "seller-b", "role": "seller", "seller_name": "Seller B"},
            media_routes.MediaResolveItem(
                entity_type="video",
                entity_id="1",
                shop_name="TF106",
            ),
        )

    assert exc.value.status_code == 403


def test_admin_batch_accepts_trimmed_fact_owner_pair_without_shop_dimension(monkeypatch):
    db = ScopeDb(facts={"TF106": [" DuyenNTM "]})
    captured = []

    def missing_shop(*_args):
        raise HTTPException(status_code=404, detail="Shop not found")

    def capture_upsert(_db, items, **kwargs):
        captured.extend(items)
        assert kwargs == {"commit": False}
        return [{"entity_type": "video"}]

    monkeypatch.setattr(media_routes, "require_shop_access", missing_shop)
    monkeypatch.setattr(media_routes, "batch_upsert_media_assets", capture_upsert)
    monkeypatch.setattr(media_routes, "record_audit", lambda *_args, **_kwargs: None)

    response = media_routes.batch_upsert_media(
        media_routes.MediaBatchUpsertRequest(items=[
            media_routes.MediaAssetUpsertItem(
                user_name="DuyenNTM",
                shop_name=" TF106 ",
                entity_type="video",
                entity_id="1",
                thumbnail_url="https://cdn.example.com/1.jpg",
                video_url="https://cdn.example.com/1.mp4",
            )
        ]),
        payload={"sub": "admin", "role": "admin", "seller_name": ""},
        db=db,
    )

    assert response["count"] == 1
    assert captured[0]["user_name"] == "DuyenNTM"
    assert captured[0]["shop_name"] == "TF106"


def test_admin_batch_rejects_shop_owner_mismatch_before_upsert(monkeypatch):
    db = FakeDb()
    called = False

    def unexpected_upsert(_db, _items, **_kwargs):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(media_routes, "require_shop_access", lambda *_args: "Actual Owner")
    monkeypatch.setattr(media_routes, "batch_upsert_media_assets", unexpected_upsert)
    body = media_routes.MediaBatchUpsertRequest(items=[
        media_routes.MediaAssetUpsertItem(
            user_name="Wrong Owner",
            shop_name="Shop A",
            entity_type="video",
            entity_id="1",
            thumbnail_url="https://cdn.example.com/1.jpg",
            video_url="https://cdn.example.com/1.mp4",
        )
    ])

    with pytest.raises(HTTPException) as exc:
        media_routes.batch_upsert_media(
            body,
            payload={"sub": "admin", "role": "admin", "seller_name": ""},
            db=db,
        )

    assert exc.value.status_code == 400
    assert called is False
