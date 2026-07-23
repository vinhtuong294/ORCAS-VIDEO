"""Resolve and cache product/video artwork from trusted media providers.

Database reads and writes stay on the request thread.  Only provider HTTP calls
run in a bounded worker pool, and workers never receive a SQLAlchemy session.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Mapping, Optional
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from sqlalchemy import text


def _bounded_env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


MEDIA_RESOLVE_MAX_ITEMS = 24
MEDIA_BATCH_MAX_ITEMS = 500
MEDIA_HTTP_MAX_CONCURRENT_REQUESTS = _bounded_env_int(
    "MEDIA_CRAWLER_MAX_CONCURRENCY", 3, 1, 12
)
# All resolver requests share one process-wide executor. Provider work may
# queue behind it, but concurrent API requests cannot each create their own
# pool of worker threads while the crawler is busy.
MEDIA_HTTP_MAX_WORKERS = MEDIA_HTTP_MAX_CONCURRENT_REQUESTS
READY_CACHE_TTL = timedelta(hours=4)
STALE_IF_ERROR_TTL = timedelta(hours=24)
FAILED_CACHE_TTL = timedelta(minutes=2)
# TikTok pages are never fetched by this service.  The dedicated local crawler
# owns its residential proxy/cookie session and exposes a small JSON API.
DEFAULT_MEDIA_CRAWLER_BASE_URL = "http://localhost:3000"
LOCAL_CRAWLER_SOURCE = "local_crawler"
# Kept only to identify and replace legacy cache rows created by older builds.
TIKTOK_OEMBED_SOURCE = "tiktok_oembed"
PRODUCT_CATALOG_MISSING_SOURCE = "catalog_missing"
VALID_ENTITY_TYPES = {"product", "video"}
VALID_ASSET_STATUSES = {"ready", "failed"}
MAX_HTTP_RESPONSE_BYTES = 2 * 1024 * 1024

_media_schema_ready: set[Any] = set()
_media_schema_lock = threading.Lock()
_crawler_http_executor = ThreadPoolExecutor(
    max_workers=MEDIA_HTTP_MAX_WORKERS,
    thread_name_prefix="orcas-media-crawler",
)


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent the backend from ever following the crawler to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_text(value: Any, *, field: str, required: bool = False, max_length: int = 500) -> str:
    normalized = str(value or "").strip()
    if required and not normalized:
        raise ValueError(f"{field} is required")
    if len(normalized) > max_length:
        raise ValueError(f"{field} must be at most {max_length} characters")
    return normalized


def normalize_entity_type(value: Any) -> str:
    entity_type = _clean_text(value, field="entity_type", required=True, max_length=20).lower()
    if entity_type not in VALID_ENTITY_TYPES:
        raise ValueError("entity_type must be 'product' or 'video'")
    return entity_type


def normalize_http_url(value: Any, *, field: str = "url", required: bool = False) -> Optional[str]:
    """Return a canonical HTTP(S) URL and reject executable/relative schemes."""

    if value is None or not str(value).strip():
        if required:
            raise ValueError(f"{field} is required")
        return None

    raw = str(value).strip()
    if len(raw) > 4096:
        raise ValueError(f"{field} is too long")
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise ValueError(f"{field} must use an absolute http or https URL")
    if parsed.username or parsed.password:
        raise ValueError(f"{field} must not contain URL credentials")

    # Fragments are not sent to an HTTP server and would create duplicate cache
    # values for the same resource, so omit them during normalization.
    return urlunsplit((scheme, parsed.netloc, parsed.path or "", parsed.query, ""))


def _normalize_tiktok_username(value: Any) -> str:
    username = _clean_text(value, field="creator_name", required=True, max_length=200)
    if username.startswith(("http://", "https://")):
        path = urlsplit(username).path
        username = next((part[1:] for part in path.split("/") if part.startswith("@")), "")
    username = username.lstrip("@").strip()
    if not username:
        raise ValueError("creator_name is required to construct the TikTok URL")
    return username


def build_tiktok_video_url(creator_name: Any, video_id: Any) -> str:
    username = _normalize_tiktok_username(creator_name)
    normalized_video_id = _clean_text(video_id, field="video_id", required=True, max_length=200)
    return f"https://www.tiktok.com/@{quote(username, safe='._-')}/video/{quote(normalized_video_id, safe='')}"


def build_tiktok_product_url(product_id: Any) -> str:
    normalized_product_id = _clean_text(
        product_id,
        field="product_id",
        required=True,
        max_length=200,
    )
    if not normalized_product_id.isascii() or not normalized_product_id.isdigit():
        raise ValueError("product_id must contain ASCII digits only")
    return f"https://shop.tiktok.com/us/pdp/{normalized_product_id}"


def _crawler_timeout(timeout: Optional[float] = None) -> float:
    if timeout is None:
        timeout = float(os.getenv("MEDIA_CRAWLER_TIMEOUT_SECONDS", "20"))
    return max(1.0, min(float(timeout), 60.0))


def build_media_crawler_url(endpoint: str, params: Mapping[str, Any]) -> str:
    """Build one of the fixed Local Crawler API URLs without accepting a target URL."""

    if endpoint not in {"/api/shop", "/api/video"}:
        raise ValueError("Unsupported media crawler endpoint")
    base_url = normalize_http_url(
        os.getenv("MEDIA_CRAWLER_BASE_URL", DEFAULT_MEDIA_CRAWLER_BASE_URL),
        field="MEDIA_CRAWLER_BASE_URL",
        required=True,
    )
    parsed = urlsplit(base_url)
    if parsed.query:
        raise ValueError("MEDIA_CRAWLER_BASE_URL must not contain a query string")
    normalized_params = {
        str(key): _clean_text(value, field=str(key), required=True, max_length=500)
        for key, value in params.items()
    }
    return f"{base_url.rstrip('/')}{endpoint}?{urlencode(normalized_params)}"


def _open_crawler_request(request: urllib.request.Request, timeout: float):
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _RejectRedirectHandler(),
    )
    return opener.open(request, timeout=timeout)


def _fetch_crawler_json(
    endpoint: str,
    params: Mapping[str, Any],
    *,
    timeout: Optional[float] = None,
) -> dict[str, Any]:
    request_url = build_media_crawler_url(endpoint, params)
    request = urllib.request.Request(
        request_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "ORCAS-Media-Resolver/1.0",
        },
        method="GET",
    )
    request_timeout = _crawler_timeout(timeout)
    # ProxyHandler({}) guarantees this hop does not inherit HTTP(S)_PROXY;
    # the Local Crawler itself owns the residential proxy and cookies.
    with _open_crawler_request(request, request_timeout) as response:
        raw = response.read(MAX_HTTP_RESPONSE_BYTES + 1)
    if len(raw) > MAX_HTTP_RESPONSE_BYTES:
        raise ValueError("Local Crawler API response is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Local Crawler API returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("Local Crawler API returned an invalid payload")
    response_status = _clean_text(payload.get("status"), field="status", max_length=50).casefold()
    if response_status and response_status != "success":
        raise ValueError("Local Crawler API returned an unsuccessful status")
    return payload


def fetch_product_media(product_id: Any, *, timeout: Optional[float] = None) -> dict[str, Any]:
    """Fetch the product's first/main image from the dedicated local crawler."""

    normalized_product_id = _clean_text(
        product_id,
        field="product_id",
        required=True,
        max_length=200,
    )
    # Keep product URL and crawler identity rules aligned.
    build_tiktok_product_url(normalized_product_id)
    payload = _fetch_crawler_json(
        "/api/shop",
        {"productId": normalized_product_id},
        timeout=timeout,
    )
    return {
        "main_image_url": normalize_http_url(
            payload.get("mainImageUrl"),
            field="mainImageUrl",
            required=True,
        ),
    }


def fetch_video_media(
    username: Any,
    video_id: Any,
    *,
    timeout: Optional[float] = None,
) -> dict[str, Any]:
    """Fetch a video cover and direct MP4 URL from the dedicated local crawler."""

    normalized_username = _normalize_tiktok_username(username)
    normalized_video_id = _clean_text(
        video_id,
        field="video_id",
        required=True,
        max_length=200,
    )
    payload = _fetch_crawler_json(
        "/api/video",
        {"username": normalized_username, "videoId": normalized_video_id},
        timeout=timeout,
    )
    return {
        "cover_url": normalize_http_url(
            payload.get("coverUrl"),
            field="coverUrl",
            required=True,
        ),
        "video_url": normalize_http_url(
            payload.get("videoUrl"),
            field="videoUrl",
            required=True,
        ),
    }


def fetch_local_crawler_media(
    entity_type: Any,
    entity_id: Any,
    username: Any = "",
    *,
    timeout: Optional[float] = None,
) -> dict[str, Any]:
    normalized_type = normalize_entity_type(entity_type)
    if normalized_type == "product":
        return fetch_product_media(entity_id, timeout=timeout)
    return fetch_video_media(username, entity_id, timeout=timeout)


def make_media_key(user_name: Any, shop_name: Any, entity_type: Any, entity_id: Any) -> str:
    entity_type = normalize_entity_type(entity_type)
    parts = (
        _clean_text(user_name, field="user_name", max_length=200),
        _clean_text(shop_name, field="shop_name", max_length=200),
        entity_type,
        _clean_text(entity_id, field="entity_id", required=True, max_length=500),
    )
    return "media:" + ":".join(quote(part, safe="") for part in parts)


def _as_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_cached_asset_fresh(asset: Mapping[str, Any], *, now: Optional[datetime] = None) -> bool:
    status = str((asset or {}).get("status") or "").lower()
    source = str((asset or {}).get("source") or "").strip().lower()
    entity_type = str((asset or {}).get("entity_type") or "").strip().lower()
    # Curated/manual batch assets are authoritative and have no implicit
    # expiry for products. Video assets always refresh because their direct
    # MP4/cover URLs are commonly signed even when batch-ingested.
    if status == "ready" and entity_type != "video" and source and source not in {
        LOCAL_CRAWLER_SOURCE,
        TIKTOK_OEMBED_SOURCE,
    }:
        return True
    ttl = READY_CACHE_TTL if status == "ready" else FAILED_CACHE_TTL if status == "failed" else None
    updated_at = _as_utc((asset or {}).get("updated_at"))
    current = _as_utc(now) or utc_now()
    if ttl is None or updated_at is None:
        return False
    age = current - updated_at
    return timedelta(0) <= age < ttl


def is_stale_asset_usable(asset: Mapping[str, Any], *, now: Optional[datetime] = None) -> bool:
    if str((asset or {}).get("status") or "").strip().lower() != "ready":
        return False
    updated_at = _as_utc((asset or {}).get("updated_at"))
    current = _as_utc(now) or utc_now()
    if updated_at is None:
        return False
    age = current - updated_at
    return READY_CACHE_TTL <= age < STALE_IF_ERROR_TTL


def is_hard_expired_asset(asset: Mapping[str, Any], *, now: Optional[datetime] = None) -> bool:
    if str((asset or {}).get("status") or "").strip().lower() != "ready":
        return False
    updated_at = _as_utc((asset or {}).get("updated_at"))
    current = _as_utc(now) or utc_now()
    if updated_at is None:
        return False
    return current - updated_at >= STALE_IF_ERROR_TTL


def is_refresh_attempt_in_cooldown(
    asset: Mapping[str, Any],
    *,
    now: Optional[datetime] = None,
) -> bool:
    """Return whether a recent refresh attempt should suppress another crawl.

    This timestamp is deliberately independent from ``updated_at``.  A failed
    refresh can therefore cool down retries without extending the lifetime of
    stale content or signed crawler URLs.
    """

    attempted_at = _as_utc((asset or {}).get("last_refresh_attempt_at"))
    current = _as_utc(now) or utc_now()
    if attempted_at is None:
        return False
    age = current - attempted_at
    return timedelta(0) <= age < FAILED_CACHE_TTL


def _positive_dimension(value: Any, field: str) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a positive integer") from exc
    if normalized <= 0 or normalized > 100_000:
        raise ValueError(f"{field} must be between 1 and 100000")
    return normalized


def _normalize_status(value: Any) -> str:
    status = _clean_text(value or "ready", field="status", required=True, max_length=20).lower()
    if status not in VALID_ASSET_STATUSES:
        raise ValueError("status must be 'ready' or 'failed'")
    return status


def validate_upsert_item(item: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize an admin/crawler media asset."""

    if not isinstance(item, Mapping):
        raise ValueError("Each media asset must be an object")
    status = _normalize_status(item.get("status"))
    entity_type = normalize_entity_type(item.get("entity_type"))
    entity_id = _clean_text(item.get("entity_id"), field="entity_id", required=True, max_length=500)
    source = _clean_text(item.get("source") or "crawler", field="source", required=True, max_length=100)
    if entity_type == "product" and source.casefold() == TIKTOK_OEMBED_SOURCE:
        raise ValueError("product assets cannot use the tiktok_oembed source")

    raw_main_images = item.get("main_images")
    normalized_main_images: list[str] = []
    if raw_main_images is not None:
        if entity_type == "video":
            raise ValueError("main_images is only supported for product assets")
        if not isinstance(raw_main_images, list):
            raise ValueError("main_images must be a list")
        normalized_main_images = [
            normalize_http_url(value, field=f"main_images[{index}]", required=True)
            for index, value in enumerate(raw_main_images)
        ]

    image_url = normalize_http_url(item.get("image_url"), field="image_url")
    if image_url is None and normalized_main_images:
        image_url = normalized_main_images[0]
    thumbnail_url = normalize_http_url(item.get("thumbnail_url"), field="thumbnail_url")
    if status == "ready" and not (image_url or thumbnail_url):
        raise ValueError("A ready media asset requires image_url or thumbnail_url")
    if image_url is None:
        image_url = thumbnail_url
    if thumbnail_url is None:
        thumbnail_url = image_url

    canonical_url = normalize_http_url(item.get("canonical_url"), field="canonical_url")
    video_url = normalize_http_url(item.get("video_url"), field="video_url")
    if entity_type == "product" and canonical_url is None:
        canonical_url = build_tiktok_product_url(entity_id)
    if entity_type == "product" and video_url is not None:
        raise ValueError("video_url is only supported for video assets")
    if entity_type == "video" and status == "ready" and video_url is None:
        raise ValueError("A ready video asset requires video_url")

    return {
        "user_name": _clean_text(item.get("user_name"), field="user_name", required=True, max_length=200),
        "shop_name": _clean_text(item.get("shop_name"), field="shop_name", required=True, max_length=200),
        "entity_type": entity_type,
        "entity_id": entity_id,
        "status": status,
        "image_url": image_url,
        "thumbnail_url": thumbnail_url,
        "canonical_url": canonical_url,
        "video_url": video_url,
        "source": source,
        "source_video_id": _clean_text(item.get("source_video_id"), field="source_video_id", max_length=200) or None,
        "width": _positive_dimension(item.get("width"), "width"),
        "height": _positive_dimension(item.get("height"), "height"),
        "display_name": _clean_text(item.get("display_name"), field="display_name", max_length=500) or None,
        "last_refresh_attempt_at": None,
    }


def _schema_cache_key(db: Any) -> Any:
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    url = getattr(bind, "url", None)
    if url is not None:
        render = getattr(url, "render_as_string", None)
        return str(render(hide_password=True) if callable(render) else url)
    return id(bind) if bind is not None else id(db)


def ensure_media_schema(db: Any) -> None:
    """Create the media dimension and indexes (RLS is wired by RBAC setup)."""

    key = _schema_cache_key(db)
    if key in _media_schema_ready:
        return
    with _media_schema_lock:
        if key in _media_schema_ready:
            return
        try:
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS media_assets (
                    user_name TEXT NOT NULL DEFAULT '',
                    shop_name TEXT NOT NULL DEFAULT '',
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'failed',
                    image_url TEXT,
                    thumbnail_url TEXT,
                    canonical_url TEXT,
                    video_url TEXT,
                    source TEXT NOT NULL DEFAULT 'local_crawler',
                    source_video_id TEXT,
                    width INTEGER,
                    height INTEGER,
                    display_name TEXT,
                    last_refresh_attempt_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (user_name, shop_name, entity_type, entity_id),
                    CONSTRAINT media_assets_entity_type_check
                        CHECK (entity_type IN ('product', 'video')),
                    CONSTRAINT media_assets_status_check
                        CHECK (status IN ('ready', 'failed')),
                    CONSTRAINT media_assets_width_check
                        CHECK (width IS NULL OR width > 0),
                    CONSTRAINT media_assets_height_check
                        CHECK (height IS NULL OR height > 0)
                )
            """))
            db.execute(text("""
                ALTER TABLE media_assets
                ADD COLUMN IF NOT EXISTS video_url TEXT
            """))
            db.execute(text("""
                ALTER TABLE media_assets
                ADD COLUMN IF NOT EXISTS last_refresh_attempt_at TIMESTAMPTZ
            """))
            db.execute(text("""
                ALTER TABLE media_assets
                ALTER COLUMN source SET DEFAULT 'local_crawler'
            """))
            db.execute(text("""
                CREATE INDEX IF NOT EXISTS ix_media_assets_scope_updated
                ON media_assets (user_name, shop_name, updated_at DESC)
            """))
            db.execute(text("""
                CREATE INDEX IF NOT EXISTS ix_media_assets_source_video
                ON media_assets (user_name, shop_name, source_video_id)
                WHERE source_video_id IS NOT NULL
            """))
            db.commit()
        except Exception:
            db.rollback()
            raise
        _media_schema_ready.add(key)


def _mapping_first(result: Any) -> Optional[dict[str, Any]]:
    mappings = result.mappings()
    row = mappings.first()
    return dict(row) if row is not None else None


def _load_cached_asset(
    db: Any,
    *,
    user_name: str,
    shop_name: str,
    entity_type: str,
    entity_id: str,
) -> Optional[dict[str, Any]]:
    result = db.execute(text("""
        SELECT user_name, shop_name, entity_type, entity_id, status,
               image_url, thumbnail_url, canonical_url, video_url, source,
               source_video_id, width, height, display_name,
               last_refresh_attempt_at, updated_at
        FROM media_assets
        WHERE user_name = :user_name
          AND shop_name = :shop_name
          AND entity_type = :entity_type
          AND entity_id = :entity_id
        LIMIT 1
    """), {
        "user_name": user_name,
        "shop_name": shop_name,
        "entity_type": entity_type,
        "entity_id": entity_id,
    })
    return _mapping_first(result)


def _find_representative_video(
    db: Any,
    *,
    entity_type: str,
    entity_id: str,
    user_name: str = "",
    shop_name: str = "",
) -> Optional[dict[str, Any]]:
    where = ["t.video_id IS NOT NULL", "TRIM(CAST(t.video_id AS TEXT)) <> ''"]
    params: dict[str, Any] = {"entity_id": entity_id}
    if entity_type == "video":
        where.append("CAST(t.video_id AS TEXT) = :entity_id")
    else:
        where.append("(CAST(t.product_id AS TEXT) = :entity_id OR t.product = :entity_id)")
    if user_name:
        where.append("TRIM(t.user_name) = :user_name")
        params["user_name"] = user_name
    if shop_name:
        where.append("TRIM(t.shop_name) = :shop_name")
        params["shop_name"] = shop_name

    result = db.execute(text(f"""
        SELECT
            TRIM(t.user_name) AS user_name,
            TRIM(t.shop_name) AS shop_name,
            CAST(t.video_id AS TEXT) AS video_id,
            MAX(NULLIF(TRIM(t.creator_name), '')) AS creator_name,
            MAX(NULLIF(TRIM(t.product), '')) AS product,
            COALESCE(MAX(t.video_items_sold), 0) AS rank_sold,
            COALESCE(MAX(t.orders), 0) AS rank_orders,
            COALESCE(MAX(t.vv), 0) AS rank_views,
            MAX(t.report_date) AS latest_report_date
        FROM tiktok_videos t
        WHERE {' AND '.join(where)}
        GROUP BY TRIM(t.user_name), TRIM(t.shop_name), t.video_id
        ORDER BY rank_sold DESC, rank_orders DESC, rank_views DESC,
                 latest_report_date DESC, video_id DESC
        LIMIT 1
    """), params)
    return _mapping_first(result)


def _persist_asset(
    db: Any,
    asset: Mapping[str, Any],
    *,
    preserve_ready_on_failure: bool = False,
) -> dict[str, Any]:
    params = dict(asset)
    params.setdefault("last_refresh_attempt_at", None)
    params["preserve_ready_on_failure"] = bool(preserve_ready_on_failure)
    result = db.execute(text("""
        INSERT INTO media_assets (
            user_name, shop_name, entity_type, entity_id, status,
            image_url, thumbnail_url, canonical_url, video_url, source,
            source_video_id, width, height, display_name,
            last_refresh_attempt_at, updated_at
        ) VALUES (
            :user_name, :shop_name, :entity_type, :entity_id, :status,
            :image_url, :thumbnail_url, :canonical_url, :video_url, :source,
            :source_video_id, :width, :height, :display_name,
            :last_refresh_attempt_at, :updated_at
        )
        ON CONFLICT (user_name, shop_name, entity_type, entity_id)
        DO UPDATE SET
            status = EXCLUDED.status,
            image_url = EXCLUDED.image_url,
            thumbnail_url = EXCLUDED.thumbnail_url,
            canonical_url = EXCLUDED.canonical_url,
            video_url = EXCLUDED.video_url,
            source = EXCLUDED.source,
            source_video_id = EXCLUDED.source_video_id,
            width = EXCLUDED.width,
            height = EXCLUDED.height,
            display_name = EXCLUDED.display_name,
            last_refresh_attempt_at = EXCLUDED.last_refresh_attempt_at,
            updated_at = EXCLUDED.updated_at
        WHERE (
            EXCLUDED.status = 'ready'
            AND (
                media_assets.status <> 'ready'
                OR EXCLUDED.updated_at >= media_assets.updated_at
            )
        ) OR (
            EXCLUDED.status <> 'ready'
            AND (
                NOT :preserve_ready_on_failure
                OR NOT (
                    media_assets.status = 'ready'
                    AND COALESCE(
                        NULLIF(BTRIM(media_assets.image_url), ''),
                        NULLIF(BTRIM(media_assets.thumbnail_url), '')
                    ) IS NOT NULL
                    AND LOWER(BTRIM(COALESCE(media_assets.source, ''))) <> 'tiktok_oembed'
                    AND NOT (
                        media_assets.entity_type = 'product'
                        AND LOWER(BTRIM(COALESCE(media_assets.source, ''))) = 'catalog_missing'
                    )
                    AND (
                        media_assets.entity_type <> 'video'
                        OR NULLIF(BTRIM(media_assets.video_url), '') IS NOT NULL
                    )
                )
            )
        )
        RETURNING user_name, shop_name, entity_type, entity_id, status,
                  image_url, thumbnail_url, canonical_url, video_url, source,
                  source_video_id, width, height, display_name,
                  last_refresh_attempt_at, updated_at
    """), params)
    persisted = _mapping_first(result)
    if persisted is not None:
        return persisted

    # PostgreSQL returns no row when the conditional conflict update is
    # suppressed.  Reload the winner so callers never serialize the losing
    # failed placeholder while a ready row is already stored.
    current = _load_cached_asset(
        db,
        user_name=str(params.get("user_name") or ""),
        shop_name=str(params.get("shop_name") or ""),
        entity_type=str(params.get("entity_type") or ""),
        entity_id=str(params.get("entity_id") or ""),
    )
    return current or {key: value for key, value in params.items() if key != "preserve_ready_on_failure"}


def _record_refresh_attempt(
    db: Any,
    asset: Mapping[str, Any],
    *,
    attempted_at: datetime,
) -> dict[str, Any]:
    """Record a refresh attempt without changing content freshness metadata."""

    params = {
        "user_name": str((asset or {}).get("user_name") or ""),
        "shop_name": str((asset or {}).get("shop_name") or ""),
        "entity_type": str((asset or {}).get("entity_type") or ""),
        "entity_id": str((asset or {}).get("entity_id") or ""),
        "last_refresh_attempt_at": attempted_at,
    }
    result = db.execute(text("""
        UPDATE media_assets
        SET last_refresh_attempt_at = CASE
            WHEN last_refresh_attempt_at IS NULL
              OR last_refresh_attempt_at < :last_refresh_attempt_at
            THEN :last_refresh_attempt_at
            ELSE last_refresh_attempt_at
        END
        WHERE user_name = :user_name
          AND shop_name = :shop_name
          AND entity_type = :entity_type
          AND entity_id = :entity_id
        RETURNING user_name, shop_name, entity_type, entity_id, status,
                  image_url, thumbnail_url, canonical_url, video_url, source,
                  source_video_id, width, height, display_name,
                  last_refresh_attempt_at, updated_at
    """), params)
    current = _mapping_first(result)
    if current is None:
        current = _load_cached_asset(db, **{
            key: params[key]
            for key in ("user_name", "shop_name", "entity_type", "entity_id")
        })
    if current is not None:
        return current
    fallback = dict(asset)
    fallback["last_refresh_attempt_at"] = attempted_at
    return fallback


def serialize_media_asset(asset: Mapping[str, Any]) -> dict[str, Any]:
    updated_at = _as_utc((asset or {}).get("updated_at"))
    last_refresh_attempt_at = _as_utc((asset or {}).get("last_refresh_attempt_at"))
    image_url = (asset or {}).get("image_url") or (asset or {}).get("thumbnail_url")
    thumbnail_url = (asset or {}).get("thumbnail_url") or image_url
    user_name = str((asset or {}).get("user_name") or "")
    shop_name = str((asset or {}).get("shop_name") or "")
    entity_type = str((asset or {}).get("entity_type") or "")
    entity_id = str((asset or {}).get("entity_id") or "")
    canonical_url = (asset or {}).get("canonical_url")
    if entity_type == "product" and not canonical_url:
        try:
            canonical_url = build_tiktok_product_url(entity_id)
        except ValueError:
            canonical_url = None
    return {
        "key": make_media_key(user_name, shop_name, entity_type, entity_id),
        "user_name": user_name,
        "shop_name": shop_name,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "status": str((asset or {}).get("status") or "failed"),
        "image_url": image_url,
        "thumbnail_url": thumbnail_url,
        "canonical_url": canonical_url,
        "video_url": (asset or {}).get("video_url"),
        "source": (asset or {}).get("source"),
        "source_video_id": (asset or {}).get("source_video_id"),
        "width": (asset or {}).get("width"),
        "height": (asset or {}).get("height"),
        "display_name": (asset or {}).get("display_name"),
        "last_refresh_attempt_at": (
            last_refresh_attempt_at.isoformat() if last_refresh_attempt_at else None
        ),
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


def batch_upsert_media_assets(
    db: Any,
    items: Iterable[Mapping[str, Any]],
    *,
    now: Optional[datetime] = None,
    commit: bool = True,
) -> list[dict[str, Any]]:
    materialized = list(items or [])
    if not materialized:
        raise ValueError("items must contain at least one media asset")
    if len(materialized) > MEDIA_BATCH_MAX_ITEMS:
        raise ValueError(f"items must contain at most {MEDIA_BATCH_MAX_ITEMS} media assets")
    normalized = [validate_upsert_item(item) for item in materialized]
    ensure_media_schema(db)
    updated_at = _as_utc(now) or utc_now()
    try:
        persisted_assets = []
        for asset in normalized:
            asset["updated_at"] = updated_at
            persisted_assets.append(_persist_asset(db, asset))
        if commit:
            db.commit()
    except Exception:
        db.rollback()
        raise
    return [serialize_media_asset(asset) for asset in persisted_assets]


def _normalize_resolve_item(item: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(item, Mapping):
        raise ValueError("Each resolver item must be an object")
    return {
        "user_name": _clean_text(item.get("user_name"), field="user_name", max_length=200),
        "shop_name": _clean_text(item.get("shop_name"), field="shop_name", max_length=200),
        "entity_type": normalize_entity_type(item.get("entity_type")),
        "entity_id": _clean_text(item.get("entity_id"), field="entity_id", required=True, max_length=500),
    }


def _failed_asset(item: Mapping[str, str], representative: Optional[Mapping[str, Any]], now: datetime) -> dict[str, Any]:
    entity_type = item["entity_type"]
    entity_id = item["entity_id"]
    is_video = entity_type == "video"
    source_video_id = (
        str((representative or {}).get("video_id") or "") or entity_id
    ) if is_video else None
    display_name = str((representative or {}).get("product") or "").strip()
    if not display_name:
        display_name = f"{'Video' if entity_type == 'video' else 'Product'} {entity_id}"
    return {
        **item,
        "status": "failed",
        "image_url": None,
        "thumbnail_url": None,
        "canonical_url": None,
        "video_url": None,
        "source": LOCAL_CRAWLER_SOURCE,
        "source_video_id": source_video_id,
        "width": None,
        "height": None,
        "display_name": display_name,
        "last_refresh_attempt_at": now,
        "updated_at": now,
    }


def _is_cache_compatible(entity_type: str, asset: Mapping[str, Any]) -> bool:
    """Reject provider rows produced by the retired direct-TikTok flow."""

    source = str((asset or {}).get("source") or "").strip().casefold()
    if source == TIKTOK_OEMBED_SOURCE:
        return False
    if entity_type == "product" and source == PRODUCT_CATALOG_MISSING_SOURCE:
        return False
    status = str((asset or {}).get("status") or "").strip().casefold()
    if status == "ready":
        has_image = bool((asset or {}).get("image_url") or (asset or {}).get("thumbnail_url"))
        if not has_image:
            return False
        if entity_type == "video" and not (asset or {}).get("video_url"):
            return False
    return True


def _is_newer_compatible_ready_version(
    entity_type: str,
    current_asset: Mapping[str, Any],
    planned_asset: Mapping[str, Any],
) -> bool:
    """Return whether a concurrent writer replaced the version we planned from."""

    if str((current_asset or {}).get("status") or "").strip().casefold() != "ready":
        return False
    if not _is_cache_compatible(entity_type, current_asset):
        return False
    current_updated_at = _as_utc((current_asset or {}).get("updated_at"))
    planned_updated_at = _as_utc((planned_asset or {}).get("updated_at"))
    if current_updated_at is None:
        return False
    if planned_updated_at is None:
        return True
    return current_updated_at > planned_updated_at


def _hard_expired_placeholder(asset: Mapping[str, Any]) -> dict[str, Any]:
    """Build a non-persisted failed view without exposing expired signed URLs."""

    placeholder = dict(asset)
    placeholder.update({
        "status": "failed",
        "image_url": None,
        "thumbnail_url": None,
        "video_url": None,
    })
    return placeholder


def _plan_resolve_one(
    db: Any,
    item: Mapping[str, Any],
    *,
    now: datetime,
) -> dict[str, Any]:
    normalized = _normalize_resolve_item(item)
    cached: Optional[dict[str, Any]] = None
    stale_asset: Optional[dict[str, Any]] = None
    hard_expired_asset: Optional[dict[str, Any]] = None
    cache_scope: Optional[tuple[str, str, str, str]] = None
    if normalized["user_name"] and normalized["shop_name"]:
        cache_scope = (
            normalized["user_name"],
            normalized["shop_name"],
            normalized["entity_type"],
            normalized["entity_id"],
        )
        cached = _load_cached_asset(db, **normalized)
        if cached and _is_cache_compatible(normalized["entity_type"], cached):
            if is_cached_asset_fresh(cached, now=now):
                return {"result": serialize_media_asset(cached)}
            if is_stale_asset_usable(cached, now=now):
                if is_refresh_attempt_in_cooldown(cached, now=now):
                    return {"result": serialize_media_asset(cached)}
                stale_asset = cached
            elif is_hard_expired_asset(cached, now=now):
                if is_refresh_attempt_in_cooldown(cached, now=now):
                    return {
                        "result": serialize_media_asset(_hard_expired_placeholder(cached))
                    }
                hard_expired_asset = cached

    # Product artwork comes directly from /api/shop and never from a
    # representative video. The canonical TikTok URL below is returned to the
    # UI only; it is never fetched by this backend.
    if normalized["entity_type"] == "product":
        asset = _failed_asset(normalized, None, now)
        asset["canonical_url"] = build_tiktok_product_url(normalized["entity_id"])
        return {
            "asset": asset,
            "provider_request": ("product", normalized["entity_id"], ""),
            "stale_asset": stale_asset,
            "hard_expired_asset": hard_expired_asset,
        }

    representative = _find_representative_video(db, **normalized)
    if representative:
        normalized["user_name"] = str(
            representative.get("user_name") or normalized["user_name"] or ""
        ).strip()
        normalized["shop_name"] = str(
            representative.get("shop_name") or normalized["shop_name"] or ""
        ).strip()

    # A request without a complete scope can only address the cache after its
    # representative fact row has supplied the missing dimensions.
    resolved_scope = (
        normalized["user_name"],
        normalized["shop_name"],
        normalized["entity_type"],
        normalized["entity_id"],
    )
    if cache_scope != resolved_scope:
        stale_asset = None
        hard_expired_asset = None
        cached = _load_cached_asset(db, **normalized)
        if cached and _is_cache_compatible(normalized["entity_type"], cached):
            if is_cached_asset_fresh(cached, now=now):
                return {"result": serialize_media_asset(cached)}
            if is_stale_asset_usable(cached, now=now):
                if is_refresh_attempt_in_cooldown(cached, now=now):
                    return {"result": serialize_media_asset(cached)}
                stale_asset = cached
            elif is_hard_expired_asset(cached, now=now):
                if is_refresh_attempt_in_cooldown(cached, now=now):
                    return {
                        "result": serialize_media_asset(_hard_expired_placeholder(cached))
                    }
                hard_expired_asset = cached

    if not representative:
        asset = _failed_asset(normalized, None, now)
        return {
            "asset": asset,
            "provider_request": None,
            "stale_asset": stale_asset,
            "hard_expired_asset": hard_expired_asset,
        }

    asset = _failed_asset(normalized, representative, now)
    try:
        canonical_url = build_tiktok_video_url(
            representative.get("creator_name"),
            representative.get("video_id"),
        )
        asset["canonical_url"] = canonical_url
        return {
            "asset": asset,
            "provider_request": (
                "video",
                str(representative.get("video_id") or normalized["entity_id"]),
                _normalize_tiktok_username(representative.get("creator_name")),
            ),
            "stale_asset": stale_asset,
            "hard_expired_asset": hard_expired_asset,
        }
    except ValueError:
        return {
            "asset": asset,
            "provider_request": None,
            "stale_asset": stale_asset,
            "hard_expired_asset": hard_expired_asset,
        }


def _apply_crawler_media(asset: dict[str, Any], provider: Mapping[str, Any]) -> None:
    entity_type = asset.get("entity_type")
    if entity_type == "product":
        main_image_url = normalize_http_url(
            provider.get("main_image_url"),
            field="main_image_url",
            required=True,
        )
        asset.update({
            "status": "ready",
            "image_url": main_image_url,
            "thumbnail_url": main_image_url,
            "video_url": None,
        })
        return
    if entity_type != "video":
        raise ValueError("Unsupported crawler media entity_type")
    cover_url = normalize_http_url(
        provider.get("cover_url"),
        field="cover_url",
        required=True,
    )
    video_url = normalize_http_url(
        provider.get("video_url"),
        field="video_url",
        required=True,
    )
    asset.update({
        "status": "ready",
        "image_url": cover_url,
        "thumbnail_url": cover_url,
        "video_url": video_url,
    })


def resolve_media_assets(
    db: Any,
    items: Iterable[Mapping[str, Any]],
    *,
    now: Optional[datetime] = None,
    fetcher: Callable[..., Mapping[str, Any]] = fetch_local_crawler_media,
) -> list[dict[str, Any]]:
    materialized = list(items or [])
    if not materialized:
        raise ValueError("items must contain at least one resolver item")
    if len(materialized) > MEDIA_RESOLVE_MAX_ITEMS:
        raise ValueError(f"items must contain at most {MEDIA_RESOLVE_MAX_ITEMS} resolver items")

    # Validate the whole request before DDL, DB writes, or network calls.
    normalized = [_normalize_resolve_item(item) for item in materialized]
    ensure_media_schema(db)
    current = _as_utc(now) or utc_now()
    try:
        # Phase 1: all DB reads stay on the request thread.  Plans containing a
        # ready cache result never enter the network pool.
        plans = [_plan_resolve_one(db, item, now=current) for item in normalized]
        # Release the read transaction/connection while remote providers are
        # in flight. Session scope metadata remains and is reapplied when the
        # sequential upsert transaction begins.
        db.rollback()

        # Phase 2: worker functions receive only immutable crawler parameters. They never
        # close over or receive the SQLAlchemy session.
        provider_requests = list(dict.fromkeys(
            plan["provider_request"]
            for plan in plans
            if plan.get("provider_request")
        ))
        fetched: dict[tuple[str, str, str], Optional[Mapping[str, Any]]] = {}
        if provider_requests:
            futures = {
                _crawler_http_executor.submit(fetcher, *provider_request): provider_request
                for provider_request in provider_requests
            }
            for future in as_completed(futures):
                provider_request = futures[future]
                try:
                    payload = future.result()
                    fetched[provider_request] = payload if isinstance(payload, Mapping) else None
                except Exception as exc:
                    # Provider failures are intentionally negative-cached.
                    logging.warning(
                        "Local media crawler request failed for %s %s: %s",
                        provider_request[0],
                        provider_request[1],
                        exc,
                    )
                    fetched[provider_request] = None

        # Phase 3: apply provider results and perform every DB write on the
        # request thread, preserving session ownership and transaction scope.
        results: list[dict[str, Any]] = []
        for plan in plans:
            if "result" in plan:
                results.append(plan["result"])
                continue
            asset = plan["asset"]
            provider_payload = fetched.get(plan.get("provider_request"))
            if provider_payload is not None:
                try:
                    _apply_crawler_media(asset, provider_payload)
                except (TypeError, ValueError):
                    pass
            if asset["status"] != "ready" and plan.get("stale_asset") is not None:
                current_asset = _record_refresh_attempt(
                    db,
                    plan["stale_asset"],
                    attempted_at=current,
                )
                results.append(serialize_media_asset(current_asset))
                continue
            if asset["status"] != "ready" and plan.get("hard_expired_asset") is not None:
                current_asset = _record_refresh_attempt(
                    db,
                    plan["hard_expired_asset"],
                    attempted_at=current,
                )
                # A concurrent resolver may have replaced the expired row while
                # this crawler request was in flight. Compare it with the exact
                # version used by the plan instead of request-start time: a
                # legitimate winner can have an updated_at later than `current`.
                if _is_newer_compatible_ready_version(
                    asset["entity_type"],
                    current_asset,
                    plan["hard_expired_asset"],
                ):
                    results.append(serialize_media_asset(current_asset))
                else:
                    results.append(
                        serialize_media_asset(_hard_expired_placeholder(current_asset))
                    )
                continue
            persisted_asset = _persist_asset(db, asset, preserve_ready_on_failure=True)
            results.append(serialize_media_asset(persisted_asset))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return results
