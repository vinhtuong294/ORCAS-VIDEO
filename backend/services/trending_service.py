"""Managed channel monitoring and real-time TikTok trending ranking."""

from __future__ import annotations

import logging
import math
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text

from database import SessionLocal, engine
from services.media_service import (
    CaptchaDetectedError,
    crawler_safety_status,
    fetch_local_crawler_channel,
    fetch_local_crawler_video_details,
)
from services.rbac_service import ADMIN_SCOPE, set_database_scope


LOGGER = logging.getLogger(__name__)
US_REPORTING_ZONE = ZoneInfo("America/Los_Angeles")
US_FIXED_REPORTING_ZONE = timezone(timedelta(hours=-7))
TRENDING_GROUPS = ("ORCAS", "JAGUAR", "VIPER")
HANDLE_PATTERN = re.compile(r"^[A-Za-z0-9._]{2,64}$")
VIDEO_ID_PATTERN = re.compile(r"^[0-9]{8,32}$")
SCAN_ADVISORY_LOCK_ID = 761_924_513
SCHEMA_ADVISORY_LOCK_ID = 761_924_514

# The list is seeded once. Admin edits are never overwritten on later starts.
# Orange-highlighted spreadsheet rows are represented by is_large=True.
DEFAULT_TRENDING_CHANNELS = (
    ("ORCAS", "mabeteestore", False),
    ("ORCAS", "orcas.aff", False),
    ("ORCAS", "fieldgoal.wear", False),
    ("ORCAS", "fieldgoal.store", False),
    ("ORCAS", "teehee.store_", False),
    ("ORCAS", "sweetvibes_closet", False),
    ("ORCAS", "leafy.laughs", False),
    ("ORCAS", "leafylaughs_store", False),
    ("ORCAS", "thecoolclub106", False),
    ("ORCAS", "jennifer.lynn.sal", False),
    ("ORCAS", "kawaiitee127", False),
    ("ORCAS", "stitches115", False),
    ("ORCAS", "triplechime.shop", False),
    ("ORCAS", "havavintage668", False),
    ("ORCAS", "havavintage", False),
    ("ORCAS", "lalalia_clothing", False),
    ("ORCAS", "camouflagecloset", False),
    ("ORCAS", "kerfufflecrewstore", False),
    ("ORCAS", "oliviastore284", False),
    ("ORCAS", "faiththread.store", False),
    ("ORCAS", "faiththread04", False),
    ("ORCAS", "solvistore", False),
    ("ORCAS", "trendifyclosetshop_usa", False),
    ("ORCAS", "colorfullycomfy", False),
    ("ORCAS", "teetalktrendzusa", False),
    ("ORCAS", "cozycomfy.threads", False),
    ("ORCAS", "sundaytee.apparel", False),
    ("ORCAS", "sundayis_good", False),
    ("ORCAS", "cloudytee.apparel", False),
    ("ORCAS", "serenaclothing.shop", False),
    ("ORCAS", "v8vibesstore", False),
    ("ORCAS", "justsayit_clothing", False),
    ("ORCAS", "maisonkieru", False),
    ("ORCAS", "anniegirl.store", False),
    ("ORCAS", "sugarpop.clothing", False),
    ("ORCAS", "nudra.clothing.4u", False),
    ("ORCAS", "puffbun.store", False),
    ("ORCAS", "fleecehavenus", False),
    ("ORCAS", "merrymotion", False),
    ("ORCAS", "rusthaven", False),
    ("ORCAS", "tailandtales", False),
    ("JAGUAR", "retrovibesstore", False),
    ("JAGUAR", "keenstylestore0", False),
    ("JAGUAR", "ebonahomar145", True),
    ("JAGUAR", "veronica.198759", True),
    ("JAGUAR", "laurencdfre3", False),
    ("JAGUAR", "anavdzyf64", False),
    ("JAGUAR", "paul.d.horace", True),
    ("JAGUAR", "boldloom0", False),
    ("JAGUAR", "boldloomapparel", False),
    ("JAGUAR", "theurbanmuse0", True),
    ("JAGUAR", "christina.s.boyd", False),
    ("JAGUAR", "briandcalux", False),
    ("JAGUAR", "comfortvibecloset4", False),
    ("JAGUAR", "vibeindye", False),
    ("JAGUAR", "sunshinemodetees", False),
    ("JAGUAR", "sunshinemodedaily", False),
    ("JAGUAR", "georgecorreiastore", False),
    ("JAGUAR", "ronaldreisboutique", False),
    ("JAGUAR", "sunnythread03", False),
    ("JAGUAR", "jennifer.h.woman", False),
    ("JAGUAR", "softchaos.studios", False),
    ("JAGUAR", "unmintable26", False),
    ("JAGUAR", "slayvibetee", False),
    ("JAGUAR", "georgecorreia2store", False),
    ("JAGUAR", "orzelfink3x", False),
    ("JAGUAR", "chaoticwarrior", True),
    ("VIPER", "comfortheritageus", False),
    ("VIPER", "leafteehouse", False),
    ("VIPER", "comfycritters_usa", False),
    ("VIPER", "isaberv09pp", False),
    ("VIPER", "coastalbloomthread", False),
    ("VIPER", "sophiavibestudio", False),
    ("VIPER", "jobbyystore", True),
    ("VIPER", "hustlelabwear", False),
    ("VIPER", "softmuseapparel", False),
    ("VIPER", "paintedthread", False),
    ("VIPER", "wrybluestore", True),
    ("VIPER", "lysayszhd", True),
    ("VIPER", "almondsweatshirt", False),
    ("VIPER", "trendycomfortcolorstore", False),
    ("VIPER", "thepuffyclub6868", False),
    ("VIPER", "cozycandy.co", False),
    ("VIPER", "americanvxxk", False),
    ("VIPER", "comfylinestudio", False),
    ("VIPER", "softieteestore", False),
    ("VIPER", "comfortquotesboutique105", False),
    ("VIPER", "kudravdfep", False),
    ("VIPER", "teespacecolor", False),
    ("VIPER", "mautyees99", False),
    ("VIPER", "teecomfort.tee", False),
    ("VIPER", "willowcover", True),
)

_schema_lock = threading.Lock()
_schema_ready: set[int] = set()
_scan_lock = threading.Lock()
_scan_thread: Optional[threading.Thread] = None
_scheduler_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_state_lock = threading.Lock()
_state: dict[str, Any] = {
    "status": "idle",
    "reason": None,
    "total": 0,
    "processed": 0,
    "succeeded": 0,
    "failed": 0,
    "captcha_detected": False,
    "started_at": None,
    "finished_at": None,
    "last_error": None,
    "products_processed": 0,
    "products_ready": 0,
    "products_failed": 0,
    "products_pending": 0,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _update_state(**values: Any) -> None:
    with _state_lock:
        _state.update(values)


def _bounded_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def _normalize_group(value: Any) -> str:
    group = str(value or "").strip().upper()
    if group not in TRENDING_GROUPS:
        raise ValueError(f"group_name must be one of {', '.join(TRENDING_GROUPS)}")
    return group


def normalize_channel_handle(value: Any) -> str:
    handle = str(value or "").strip().lstrip("@")
    if not HANDLE_PATTERN.fullmatch(handle):
        raise ValueError("channel_handle must contain only letters, numbers, dots, or underscores")
    return handle


class ChannelAlreadyExistsError(ValueError):
    """Raised when a create request targets an existing normalized handle."""

    def __init__(self, handles: Any):
        values = [handles] if isinstance(handles, str) else list(handles or [])
        unique_handles = []
        seen = set()
        for value in values:
            handle = str(value or "").strip().lstrip("@")
            key = handle.casefold()
            if not handle or key in seen:
                continue
            seen.add(key)
            unique_handles.append(handle)

        self.handles = tuple(unique_handles)
        if not unique_handles:
            message = "Channel already exists."
        elif len(unique_handles) == 1:
            message = f"Channel @{unique_handles[0]} already exists."
        else:
            formatted = ", ".join(f"@{handle}" for handle in unique_handles)
            message = f"Channels {formatted} already exist."
        super().__init__(message)


def _mapping_rows(result: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in result.mappings().all()]


def ensure_trending_schema(db: Any) -> None:
    bind = db.get_bind()
    bind_key = id(bind)
    if bind_key in _schema_ready:
        return

    with _schema_lock:
        if bind_key in _schema_ready:
            return
        db.execute(
            text('SELECT pg_advisory_xact_lock(:lock_id)'),
            {'lock_id': SCHEMA_ADVISORY_LOCK_ID},
        )
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS trending_channels (
                id BIGSERIAL PRIMARY KEY,
                group_name VARCHAR(16) NOT NULL,
                channel_handle VARCHAR(128) NOT NULL,
                normalized_handle VARCHAR(128) NOT NULL UNIQUE,
                display_name VARCHAR(160),
                is_large BOOLEAN NOT NULL DEFAULT FALSE,
                active BOOLEAN NOT NULL DEFAULT TRUE,
                scan_status VARCHAR(32) NOT NULL DEFAULT 'pending',
                last_scanned_at TIMESTAMPTZ,
                last_success_at TIMESTAMPTZ,
                last_error VARCHAR(200),
                last_video_count INTEGER NOT NULL DEFAULT 0,
                created_by VARCHAR(100),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT trending_channels_group_check
                    CHECK (group_name IN ('ORCAS', 'JAGUAR', 'VIPER'))
            )
        """))
        db.execute(text("""
            ALTER TABLE trending_channels
                ADD COLUMN IF NOT EXISTS backfill_status VARCHAR(32)
                    NOT NULL DEFAULT 'pending',
                ADD COLUMN IF NOT EXISTS backfill_video_count INTEGER
                    NOT NULL DEFAULT 0,
                ADD COLUMN IF NOT EXISTS backfill_last_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS backfill_completed_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS backfill_error VARCHAR(200)
        """))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS trending_videos (
                channel_id BIGINT NOT NULL REFERENCES trending_channels(id) ON DELETE CASCADE,
                video_id VARCHAR(40) NOT NULL,
                title TEXT,
                thumbnail_url TEXT,
                canonical_url TEXT,
                posted_at TIMESTAMPTZ,
                view_count BIGINT NOT NULL DEFAULT 0,
                like_count BIGINT NOT NULL DEFAULT 0,
                comment_count BIGINT NOT NULL DEFAULT 0,
                share_count BIGINT NOT NULL DEFAULT 0,
                previous_view_count BIGINT NOT NULL DEFAULT 0,
                previous_like_count BIGINT NOT NULL DEFAULT 0,
                previous_comment_count BIGINT NOT NULL DEFAULT 0,
                previous_share_count BIGINT NOT NULL DEFAULT 0,
                previous_captured_at TIMESTAMPTZ,
                product_id VARCHAR(80),
                product_name TEXT,
                product_status VARCHAR(32) NOT NULL DEFAULT 'pending',
                product_checked_at TIMESTAMPTZ,
                sell_signal BOOLEAN NOT NULL DEFAULT FALSE,
                first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (channel_id, video_id)
            )
        """))
        db.execute(text("""
            ALTER TABLE trending_videos
                ADD COLUMN IF NOT EXISTS product_name TEXT,
                ADD COLUMN IF NOT EXISTS product_status VARCHAR(32)
                    NOT NULL DEFAULT 'pending',
                ADD COLUMN IF NOT EXISTS product_checked_at TIMESTAMPTZ
        """))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS trending_video_snapshots (
                channel_id BIGINT NOT NULL,
                video_id VARCHAR(40) NOT NULL,
                captured_at TIMESTAMPTZ NOT NULL,
                view_count BIGINT NOT NULL DEFAULT 0,
                like_count BIGINT NOT NULL DEFAULT 0,
                comment_count BIGINT NOT NULL DEFAULT 0,
                share_count BIGINT NOT NULL DEFAULT 0,
                PRIMARY KEY (channel_id, video_id, captured_at),
                FOREIGN KEY (channel_id, video_id)
                    REFERENCES trending_videos(channel_id, video_id)
                    ON DELETE CASCADE
            )
        """))
        db.execute(text("""
            INSERT INTO trending_video_snapshots (
                channel_id, video_id, captured_at,
                view_count, like_count, comment_count, share_count
            )
            SELECT
                channel_id, video_id, captured_at,
                view_count, like_count, comment_count, share_count
            FROM trending_videos
            ON CONFLICT (channel_id, video_id, captured_at) DO NOTHING
        """))
        db.execute(text("""
            INSERT INTO trending_video_snapshots (
                channel_id, video_id, captured_at,
                view_count, like_count, comment_count, share_count
            )
            SELECT
                channel_id, video_id, previous_captured_at,
                previous_view_count, previous_like_count,
                previous_comment_count, previous_share_count
            FROM trending_videos
            WHERE previous_captured_at IS NOT NULL
            ON CONFLICT (channel_id, video_id, captured_at) DO NOTHING
        """))
        db.execute(text("""
            UPDATE trending_videos
            SET product_status = 'ready',
                product_checked_at = COALESCE(product_checked_at, last_seen_at)
            WHERE product_id IS NOT NULL
        """))
        db.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_trending_channels_scan_order
            ON trending_channels (active, last_scanned_at, is_large)
        """))
        db.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_trending_channels_backfill
            ON trending_channels (active, backfill_status, last_scanned_at)
        """))
        db.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_trending_videos_posted
            ON trending_videos (posted_at DESC)
        """))
        db.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_trending_videos_captured
            ON trending_videos (captured_at DESC)
        """))
        db.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_trending_videos_product_queue
            ON trending_videos (sell_signal, product_status, product_checked_at)
        """))
        db.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_trending_video_snapshots_period
            ON trending_video_snapshots (captured_at, channel_id, video_id)
        """))
        for group_name, channel_handle, is_large in DEFAULT_TRENDING_CHANNELS:
            db.execute(text("""
                INSERT INTO trending_channels (
                    group_name, channel_handle, normalized_handle, is_large,
                    active, scan_status, created_by
                )
                VALUES (
                    :group_name, :channel_handle, :normalized_handle, :is_large,
                    TRUE, 'pending', 'spreadsheet_seed'
                )
                ON CONFLICT (normalized_handle) DO NOTHING
            """), {
                "group_name": group_name,
                "channel_handle": channel_handle,
                "normalized_handle": channel_handle.casefold(),
                "is_large": is_large,
            })
        db.execute(text('''
            ALTER TABLE trending_video_snapshots
                ADD COLUMN IF NOT EXISTS is_valid BOOLEAN
                    NOT NULL DEFAULT TRUE,
                ADD COLUMN IF NOT EXISTS invalid_reason VARCHAR(80)
        '''))
        db.execute(text('''
            UPDATE trending_video_snapshots suspect
            SET is_valid = FALSE,
                invalid_reason = 'missing_stats_zero_baseline'
            FROM trending_videos video
            WHERE suspect.channel_id = video.channel_id
              AND suspect.video_id = video.video_id
              AND suspect.is_valid = TRUE
              AND suspect.view_count = 0
              AND suspect.like_count = 0
              AND suspect.comment_count = 0
              AND suspect.share_count = 0
              AND video.posted_at IS NOT NULL
              AND video.posted_at < suspect.captured_at - INTERVAL '24 hours'
              AND EXISTS (
                  SELECT 1
                  FROM trending_video_snapshots later
                  WHERE later.channel_id = suspect.channel_id
                    AND later.video_id = suspect.video_id
                    AND later.captured_at > suspect.captured_at
                    AND later.captured_at <= suspect.captured_at + INTERVAL '48 hours'
                    AND later.view_count > 0
              )
        '''))
        db.execute(text('''
            CREATE INDEX IF NOT EXISTS ix_trending_snapshots_valid_period
            ON trending_video_snapshots (captured_at, channel_id, video_id)
            WHERE is_valid = TRUE
        '''))
        db.commit()
        _schema_ready.add(bind_key)


def list_trending_channels(db: Any, include_inactive: bool = True) -> list[dict[str, Any]]:
    ensure_trending_schema(db)
    where = "" if include_inactive else "WHERE active = TRUE"
    rows = _mapping_rows(db.execute(text(f"""
        SELECT
            id, group_name, channel_handle, display_name, is_large, active,
            scan_status, last_scanned_at, last_success_at, last_error,
            last_video_count, backfill_status, backfill_video_count,
            backfill_last_at, backfill_completed_at, backfill_error,
            created_by, created_at, updated_at
        FROM trending_channels
        {where}
        ORDER BY
            CASE group_name WHEN 'ORCAS' THEN 1 WHEN 'JAGUAR' THEN 2 ELSE 3 END,
            is_large DESC,
            LOWER(channel_handle)
    """)))
    for row in rows:
        for key in (
            "last_scanned_at",
            "last_success_at",
            "backfill_last_at",
            "backfill_completed_at",
            "created_at",
            "updated_at",
        ):
            row[key] = _iso(row.get(key))
    return rows


def _insert_trending_channel(db: Any, values: Mapping[str, Any]) -> Optional[int]:
    return db.execute(text("""
        INSERT INTO trending_channels (
            group_name, channel_handle, normalized_handle, display_name,
            is_large, active, scan_status, created_by, updated_at
        )
        VALUES (
            :group_name, :channel_handle, :normalized_handle, :display_name,
            :is_large, :active, 'pending', :created_by, NOW()
        )
        ON CONFLICT (normalized_handle) DO NOTHING
        RETURNING id
    """), dict(values)).scalar()


def add_trending_channel(
    db: Any,
    *,
    group_name: Any,
    channel_handle: Any,
    display_name: Any = "",
    is_large: bool = False,
    active: bool = True,
    created_by: Any = "",
) -> dict[str, Any]:
    ensure_trending_schema(db)
    group = _normalize_group(group_name)
    handle = normalize_channel_handle(channel_handle)
    values = {
        "group_name": group,
        "channel_handle": handle,
        "normalized_handle": handle.casefold(),
        "display_name": str(display_name or "").strip()[:160] or None,
        "is_large": bool(is_large),
        "active": bool(active),
        "created_by": str(created_by or "").strip()[:100] or None,
    }
    row_id = _insert_trending_channel(db, values)
    if not row_id:
        raise ChannelAlreadyExistsError(handle)

    db.commit()
    return next(channel for channel in list_trending_channels(db) if channel["id"] == row_id)


def bulk_upsert_trending_channels(
    db: Any,
    items: Iterable[Mapping[str, Any]],
    *,
    created_by: Any = "",
) -> list[dict[str, Any]]:
    ensure_trending_schema(db)
    actor = str(created_by or "").strip()[:100] or None
    prepared = []
    seen = set()
    duplicate_handles = []

    for item in items:
        group = _normalize_group(item.get("group_name"))
        handle = normalize_channel_handle(item.get("channel_handle"))
        normalized_handle = handle.casefold()
        if normalized_handle in seen:
            duplicate_handles.append(handle)
            continue
        seen.add(normalized_handle)
        prepared.append({
            "group_name": group,
            "channel_handle": handle,
            "normalized_handle": normalized_handle,
            "display_name": str(item.get("display_name") or "").strip()[:160] or None,
            "is_large": bool(item.get("is_large")),
            "active": item.get("active", True) is not False,
            "created_by": actor,
        })

    if duplicate_handles:
        formatted = ", ".join(f"@{handle}" for handle in duplicate_handles)
        label = "Duplicate channel" if len(duplicate_handles) == 1 else "Duplicate channels"
        raise ValueError(f"{label} in import list: {formatted}.")
    if not prepared:
        return []

    existing_rows = _mapping_rows(db.execute(text("""
        SELECT normalized_handle
        FROM trending_channels
        WHERE normalized_handle = ANY(:normalized_handles)
    """), {
        "normalized_handles": [item["normalized_handle"] for item in prepared],
    }))
    existing_keys = {str(row["normalized_handle"]).casefold() for row in existing_rows}
    existing_handles = [
        item["channel_handle"]
        for item in prepared
        if item["normalized_handle"] in existing_keys
    ]
    if existing_handles:
        raise ChannelAlreadyExistsError(existing_handles)

    saved_ids = []
    for values in prepared:
        row_id = _insert_trending_channel(db, values)
        if not row_id:
            raise ChannelAlreadyExistsError(values["channel_handle"])
        saved_ids.append(row_id)

    db.commit()
    channels_by_id = {channel["id"]: channel for channel in list_trending_channels(db)}
    return [channels_by_id[row_id] for row_id in saved_ids]

def update_trending_channel(
    db: Any,
    channel_id: int,
    *,
    group_name: Any,
    channel_handle: Any,
    display_name: Any = "",
    is_large: bool = False,
    active: bool = True,
) -> dict[str, Any]:
    ensure_trending_schema(db)
    group = _normalize_group(group_name)
    handle = normalize_channel_handle(channel_handle)
    display = str(display_name or "").strip()[:160] or None
    updated = db.execute(text("""
        UPDATE trending_channels
        SET
            group_name = :group_name,
            channel_handle = :channel_handle,
            normalized_handle = :normalized_handle,
            display_name = :display_name,
            is_large = :is_large,
            active = :active,
            scan_status = CASE
                WHEN :active AND NOT active THEN 'pending'
                ELSE scan_status
            END,
            backfill_status = CASE
                WHEN normalized_handle <> :normalized_handle THEN 'pending'
                WHEN :active AND NOT active THEN 'pending'
                ELSE backfill_status
            END,
            backfill_video_count = CASE
                WHEN normalized_handle <> :normalized_handle THEN 0
                ELSE backfill_video_count
            END,
            backfill_completed_at = CASE
                WHEN normalized_handle <> :normalized_handle THEN NULL
                ELSE backfill_completed_at
            END,
            backfill_error = CASE
                WHEN normalized_handle <> :normalized_handle THEN NULL
                ELSE backfill_error
            END,
            updated_at = NOW()
        WHERE id = :channel_id
        RETURNING id
    """), {
        "channel_id": int(channel_id),
        "group_name": group,
        "channel_handle": handle,
        "normalized_handle": handle.casefold(),
        "display_name": display,
        "is_large": bool(is_large),
        "active": bool(active),
    }).scalar()
    if not updated:
        raise LookupError("Channel not found")
    db.commit()
    return next(channel for channel in list_trending_channels(db) if channel["id"] == updated)


def deactivate_trending_channel(db: Any, channel_id: int) -> dict[str, Any]:
    ensure_trending_schema(db)
    updated = db.execute(text("""
        UPDATE trending_channels
        SET active = FALSE, scan_status = 'inactive', updated_at = NOW()
        WHERE id = :channel_id
        RETURNING id
    """), {"channel_id": int(channel_id)}).scalar()
    if not updated:
        raise LookupError("Channel not found")
    db.commit()
    return {"status": "success", "id": updated, "active": False}


def _safe_count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _optional_count(value: Any) -> Optional[int]:
    if value is None or value == '':
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _parse_datetime(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _persist_channel_scan(
    db: Any,
    channel: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> int:
    ensure_trending_schema(db)
    captured_at = _parse_datetime(payload.get("scanned_at")) or _utc_now()
    videos = payload.get("videos") if isinstance(payload.get("videos"), list) else []
    saved = 0
    for video in videos:
        if not isinstance(video, Mapping):
            continue
        video_id = str(video.get("video_id") or "").strip()
        if not VIDEO_ID_PATTERN.fullmatch(video_id):
            continue
        if _optional_count(video.get('view_count')) is None:
            continue
        title = str(video.get("title") or "").strip()[:2000] or None
        thumbnail_url = str(video.get("thumbnail_url") or "").strip()[:4000] or None
        canonical_url = str(video.get("canonical_url") or "").strip()[:2000] or None
        product_id = str(video.get("product_id") or "").strip()[:80] or None
        product_name = str(video.get("product_name") or "").strip()[:2000] or None
        product_ready = bool(product_id)
        db.execute(text("""
            INSERT INTO trending_videos (
                channel_id, video_id, title, thumbnail_url, canonical_url,
                posted_at, view_count, like_count, comment_count, share_count,
                product_id, product_name, product_status, product_checked_at,
                sell_signal, first_seen_at, last_seen_at, captured_at
            )
            VALUES (
                :channel_id, :video_id, :title, :thumbnail_url, :canonical_url,
                :posted_at, :view_count, :like_count, :comment_count, :share_count,
                :product_id, :product_name, :product_status, :product_checked_at,
                :sell_signal, :captured_at, :captured_at, :captured_at
            )
            ON CONFLICT (channel_id, video_id) DO UPDATE SET
                title = COALESCE(EXCLUDED.title, trending_videos.title),
                thumbnail_url = COALESCE(EXCLUDED.thumbnail_url, trending_videos.thumbnail_url),
                canonical_url = COALESCE(EXCLUDED.canonical_url, trending_videos.canonical_url),
                posted_at = COALESCE(EXCLUDED.posted_at, trending_videos.posted_at),
                previous_view_count = CASE
                    WHEN EXCLUDED.captured_at > trending_videos.captured_at
                    THEN trending_videos.view_count ELSE trending_videos.previous_view_count END,
                previous_like_count = CASE
                    WHEN EXCLUDED.captured_at > trending_videos.captured_at
                    THEN trending_videos.like_count ELSE trending_videos.previous_like_count END,
                previous_comment_count = CASE
                    WHEN EXCLUDED.captured_at > trending_videos.captured_at
                    THEN trending_videos.comment_count ELSE trending_videos.previous_comment_count END,
                previous_share_count = CASE
                    WHEN EXCLUDED.captured_at > trending_videos.captured_at
                    THEN trending_videos.share_count ELSE trending_videos.previous_share_count END,
                previous_captured_at = CASE
                    WHEN EXCLUDED.captured_at > trending_videos.captured_at
                    THEN trending_videos.captured_at ELSE trending_videos.previous_captured_at END,
                view_count = GREATEST(trending_videos.view_count, EXCLUDED.view_count),
                like_count = GREATEST(trending_videos.like_count, EXCLUDED.like_count),
                comment_count = GREATEST(trending_videos.comment_count, EXCLUDED.comment_count),
                share_count = GREATEST(trending_videos.share_count, EXCLUDED.share_count),
                product_id = COALESCE(EXCLUDED.product_id, trending_videos.product_id),
                product_name = COALESCE(EXCLUDED.product_name, trending_videos.product_name),
                product_status = CASE
                    WHEN EXCLUDED.product_id IS NOT NULL
                    THEN 'ready' ELSE trending_videos.product_status END,
                product_checked_at = CASE
                    WHEN EXCLUDED.product_id IS NOT NULL
                    THEN COALESCE(EXCLUDED.product_checked_at, EXCLUDED.captured_at)
                    ELSE trending_videos.product_checked_at
                END,
                sell_signal = trending_videos.sell_signal OR EXCLUDED.sell_signal,
                last_seen_at = EXCLUDED.last_seen_at,
                captured_at = GREATEST(trending_videos.captured_at, EXCLUDED.captured_at)
        """), {
            "channel_id": int(channel["id"]),
            "video_id": video_id,
            "title": title,
            "thumbnail_url": thumbnail_url,
            "canonical_url": canonical_url,
            "posted_at": _parse_datetime(video.get("posted_at")),
            "view_count": _safe_count(video.get("view_count")),
            "like_count": _safe_count(video.get("like_count")),
            "comment_count": _safe_count(video.get("comment_count")),
            "share_count": _safe_count(video.get("share_count")),
            "product_id": product_id,
            "product_name": product_name,
            "product_status": "ready" if product_ready else "pending",
            "product_checked_at": captured_at if product_ready else None,
            "sell_signal": bool(video.get("sell_signal") or product_id),
            "captured_at": captured_at,
        })
        db.execute(text("""
            INSERT INTO trending_video_snapshots (
                channel_id, video_id, captured_at,
                view_count, like_count, comment_count, share_count,
                is_valid, invalid_reason
            )
            VALUES (
                :channel_id, :video_id, :captured_at,
                :view_count, :like_count, :comment_count, :share_count,
                TRUE, NULL
            )
            ON CONFLICT (channel_id, video_id, captured_at) DO UPDATE SET
                view_count = GREATEST(
                    trending_video_snapshots.view_count,
                    EXCLUDED.view_count
                ),
                like_count = GREATEST(
                    trending_video_snapshots.like_count,
                    EXCLUDED.like_count
                ),
                comment_count = GREATEST(
                    trending_video_snapshots.comment_count,
                    EXCLUDED.comment_count
                ),
                share_count = GREATEST(
                    trending_video_snapshots.share_count,
                    EXCLUDED.share_count
                ),
                is_valid = TRUE,
                invalid_reason = NULL
        """), {
            "channel_id": int(channel["id"]),
            "video_id": video_id,
            "captured_at": captured_at,
            "view_count": _safe_count(video.get("view_count")),
            "like_count": _safe_count(video.get("like_count")),
            "comment_count": _safe_count(video.get("comment_count")),
            "share_count": _safe_count(video.get("share_count")),
        })
        saved += 1

    is_backfill = str(payload.get("crawl_mode") or "").casefold() == "backfill"
    backfill_complete = bool(payload.get("backfill_complete"))
    backfill_stop_reason = str(
        payload.get("backfill_stop_reason") or ""
    ).strip()[:200] or None
    db.execute(text("""
        UPDATE trending_channels
        SET
            scan_status = 'ready',
            last_scanned_at = :captured_at,
            last_success_at = :captured_at,
            last_error = NULL,
            last_video_count = :video_count,
            backfill_status = CASE
                WHEN :is_backfill AND :backfill_complete THEN 'ready'
                WHEN :is_backfill THEN 'partial'
                ELSE backfill_status
            END,
            backfill_video_count = CASE
                WHEN :is_backfill
                THEN GREATEST(backfill_video_count, :video_count)
                ELSE backfill_video_count
            END,
            backfill_last_at = CASE
                WHEN :is_backfill THEN :captured_at
                ELSE backfill_last_at
            END,
            backfill_completed_at = CASE
                WHEN :is_backfill AND :backfill_complete THEN :captured_at
                ELSE backfill_completed_at
            END,
            backfill_error = CASE
                WHEN :is_backfill AND NOT :backfill_complete
                THEN :backfill_stop_reason
                WHEN :is_backfill THEN NULL
                ELSE backfill_error
            END,
            updated_at = NOW()
        WHERE id = :channel_id
    """), {
        "channel_id": int(channel["id"]),
        "captured_at": captured_at,
        "video_count": saved,
        "is_backfill": is_backfill,
        "backfill_complete": backfill_complete,
        "backfill_stop_reason": backfill_stop_reason,
    })
    db.commit()
    return saved


def _mark_channel_scan_error(
    db: Any,
    channel_id: int,
    message: str,
    *,
    status: str = "failed",
) -> None:
    ensure_trending_schema(db)
    db.execute(text("""
        UPDATE trending_channels
        SET
            scan_status = :status,
            last_scanned_at = NOW(),
            last_error = :last_error,
            backfill_status = CASE
                WHEN backfill_status = 'ready' THEN backfill_status
                ELSE :status
            END,
            backfill_error = CASE
                WHEN backfill_status = 'ready' THEN backfill_error
                ELSE :last_error
            END,
            updated_at = NOW()
        WHERE id = :channel_id
    """), {
        "channel_id": int(channel_id),
        "status": status[:32],
        "last_error": str(message or "SCAN_FAILED")[:200],
    })
    db.commit()


def _fetch_one_channel(channel: Mapping[str, Any]) -> dict[str, Any]:
    backfill_status = str(channel.get("backfill_status") or "pending").casefold()
    needs_backfill = backfill_status != "ready"
    if needs_backfill:
        initial_limit = _bounded_int(
            "TRENDING_BACKFILL_INITIAL_VIDEOS",
            500,
            50,
            5000,
        )
        maximum_limit = _bounded_int(
            "TRENDING_BACKFILL_MAX_VIDEOS",
            5000,
            initial_limit,
            5000,
        )
        previous_count = _safe_count(channel.get("backfill_video_count"))
        limit = min(maximum_limit, max(initial_limit, previous_count * 2))
        timeout = float(os.getenv("TRENDING_BACKFILL_TIMEOUT_SECONDS", "300"))
    else:
        limit = _bounded_int("TRENDING_VIDEOS_PER_CHANNEL", 12, 4, 24)
        timeout = float(os.getenv("TRENDING_CHANNEL_TIMEOUT_SECONDS", "35"))

    payload = fetch_local_crawler_channel(
        channel["channel_handle"],
        limit=limit,
        backfill=needs_backfill,
        timeout=timeout,
    )
    return {
        "scanned_at": payload.get("scanned_at"),
        "crawl_mode": payload.get("crawl_mode"),
        "backfill_complete": payload.get("backfill_complete"),
        "backfill_stop_reason": payload.get("backfill_stop_reason"),
        "videos": payload.get("videos") or [],
    }


def _load_product_enrichment_candidates(
    db: Any,
    *,
    max_items: int,
) -> list[dict[str, Any]]:
    ensure_trending_schema(db)
    if max_items <= 0:
        return []
    return _mapping_rows(db.execute(text("""
        SELECT
            v.channel_id,
            v.video_id,
            v.product_name,
            v.product_status,
            v.product_checked_at,
            v.posted_at,
            v.view_count,
            c.channel_handle
        FROM trending_videos v
        JOIN trending_channels c ON c.id = v.channel_id
        WHERE c.active = TRUE
          AND v.sell_signal = TRUE
          AND v.product_id IS NULL
          AND (
                v.product_status IN ('pending', 'captcha_detected')
                OR (
                    v.product_status = 'failed'
                    AND (
                        v.product_checked_at IS NULL
                        OR v.product_checked_at <= NOW() - INTERVAL '24 hours'
                    )
                )
                OR (
                    v.product_status = 'not_found'
                    AND (
                        v.product_checked_at IS NULL
                        OR v.product_checked_at <= NOW() - INTERVAL '7 days'
                    )
                )
          )
        ORDER BY
            CASE v.product_status
                WHEN 'captcha_detected' THEN 0
                WHEN 'pending' THEN 1
                WHEN 'failed' THEN 2
                ELSE 3
            END,
            v.posted_at DESC NULLS LAST,
            v.view_count DESC,
            v.video_id DESC
        LIMIT :max_items
    """), {"max_items": int(max_items)}))


def _persist_product_enrichment(
    db: Any,
    candidate: Mapping[str, Any],
    details: Mapping[str, Any],
) -> str:
    product_id = str(details.get("product_id") or "").strip()[:80] or None
    if product_id and (not product_id.isascii() or not product_id.isdigit()):
        product_id = None
    product_name = str(details.get("product_name") or "").strip()[:2000] or None
    status = "ready" if product_id else "not_found"
    db.execute(text("""
        UPDATE trending_videos
        SET
            product_id = COALESCE(:product_id, product_id),
            product_name = COALESCE(:product_name, product_name),
            product_status = :product_status,
            product_checked_at = NOW()
        WHERE channel_id = :channel_id AND video_id = :video_id
    """), {
        "channel_id": int(candidate["channel_id"]),
        "video_id": str(candidate["video_id"]),
        "product_id": product_id,
        "product_name": product_name,
        "product_status": status,
    })
    db.commit()
    return status


def _mark_product_enrichment_error(
    db: Any,
    candidate: Mapping[str, Any],
    *,
    status: str,
) -> None:
    db.execute(text("""
        UPDATE trending_videos
        SET product_status = :product_status, product_checked_at = NOW()
        WHERE channel_id = :channel_id AND video_id = :video_id
          AND product_id IS NULL
    """), {
        "channel_id": int(candidate["channel_id"]),
        "video_id": str(candidate["video_id"]),
        "product_status": str(status or "failed")[:32],
    })
    db.commit()


def _fetch_one_product(candidate: Mapping[str, Any]) -> dict[str, Any]:
    return fetch_local_crawler_video_details(
        candidate["channel_handle"],
        candidate["video_id"],
        timeout=float(os.getenv("TRENDING_PRODUCT_TIMEOUT_SECONDS", "35")),
    )


def _run_product_enrichment() -> dict[str, Any]:
    max_items = _bounded_int("TRENDING_PRODUCT_ENRICH_MAX_PER_RUN", 6, 0, 24)
    result = {
        "processed": 0,
        "ready": 0,
        "failed": 0,
        "pending": 0,
        "captcha_detected": False,
    }
    if max_items <= 0:
        return result
    if crawler_safety_status().get("captcha_detected"):
        result["captcha_detected"] = True
        return result

    with SessionLocal() as db:
        set_database_scope(db, ADMIN_SCOPE)
        candidates = _load_product_enrichment_candidates(db, max_items=max_items)
        db.rollback()
    result["pending"] = len(candidates)
    if not candidates:
        return result

    batch_size = _bounded_int("TRENDING_PRODUCT_BATCH_SIZE", 2, 1, 3)
    LOGGER.info(
        "Trending product enrichment started: videos=%s batch_size=%s",
        len(candidates),
        batch_size,
    )
    with ThreadPoolExecutor(
        max_workers=batch_size,
        thread_name_prefix="orcas-trending-product",
    ) as executor:
        for offset in range(0, len(candidates), batch_size):
            if _stop_event.is_set():
                break
            batch = candidates[offset:offset + batch_size]
            futures = {
                executor.submit(_fetch_one_product, candidate): candidate
                for candidate in batch
            }
            for future in as_completed(futures):
                candidate = futures[future]
                result["processed"] += 1
                try:
                    details = future.result()
                    with SessionLocal() as db:
                        set_database_scope(db, ADMIN_SCOPE)
                        status = _persist_product_enrichment(db, candidate, details)
                    if status == "ready":
                        result["ready"] += 1
                    else:
                        result["failed"] += 1
                except CaptchaDetectedError:
                    result["captcha_detected"] = True
                    result["failed"] += 1
                    with SessionLocal() as db:
                        set_database_scope(db, ADMIN_SCOPE)
                        _mark_product_enrichment_error(
                            db,
                            candidate,
                            status="captcha_detected",
                        )
                except Exception as exc:
                    result["failed"] += 1
                    LOGGER.warning(
                        "Trending product enrichment failed: video=%s error=%s",
                        candidate["video_id"],
                        type(exc).__name__,
                    )
                    with SessionLocal() as db:
                        set_database_scope(db, ADMIN_SCOPE)
                        _mark_product_enrichment_error(db, candidate, status="failed")

            if result["captcha_detected"]:
                remaining = candidates[offset + len(batch):]
                if remaining:
                    with SessionLocal() as db:
                        set_database_scope(db, ADMIN_SCOPE)
                        for candidate in remaining:
                            _mark_product_enrichment_error(
                                db,
                                candidate,
                                status="captcha_detected",
                            )
                LOGGER.error(
                    "CAPTCHA_DETECTED: product enrichment stopped with %s videos remaining",
                    len(remaining),
                )
                break
            # CrawlerBatchGate enforces the random 2-3 second pause before
            # the next two-video wave can start.

    result["pending"] = max(0, len(candidates) - result["processed"])
    LOGGER.info(
        "Trending product enrichment finished: processed=%s ready=%s failed=%s pending=%s",
        result["processed"],
        result["ready"],
        result["failed"],
        result["pending"],
    )
    return result


def _load_scan_channels(
    db: Any,
    *,
    channel_ids: Optional[Iterable[int]] = None,
    max_channels: Optional[int] = None,
) -> list[dict[str, Any]]:
    ensure_trending_schema(db)
    params: dict[str, Any] = {}
    conditions = ["active = TRUE"]
    ids = [int(value) for value in (channel_ids or []) if int(value) > 0]
    if ids:
        conditions.append("id = ANY(:channel_ids)")
        params["channel_ids"] = ids
    limit_sql = ""
    if max_channels and max_channels > 0:
        limit_sql = "LIMIT :max_channels"
        params["max_channels"] = max_channels
    return _mapping_rows(db.execute(text(f"""
        SELECT
            id, group_name, channel_handle, is_large, last_scanned_at,
            backfill_status, backfill_video_count, backfill_last_at
        FROM trending_channels
        WHERE {' AND '.join(conditions)}
        ORDER BY
            CASE WHEN last_scanned_at IS NULL THEN 0 ELSE 1 END,
            ROW_NUMBER() OVER (
                PARTITION BY group_name
                ORDER BY
                    CASE WHEN last_scanned_at IS NULL THEN 0 ELSE 1 END,
                    is_large DESC,
                    last_scanned_at ASC NULLS FIRST,
                    id
            ),
            CASE group_name
                WHEN 'ORCAS' THEN 0
                WHEN 'JAGUAR' THEN 1
                WHEN 'VIPER' THEN 2
                ELSE 3
            END,
            id
        {limit_sql}
    """), params))


def _run_scan(
    *,
    reason: str,
    channel_ids: Optional[list[int]],
    max_channels: Optional[int],
) -> None:
    started = _utc_now()
    lock_connection = None
    advisory_lock = False
    processed = succeeded = failed = 0
    captcha_detected = False
    try:
        lock_connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        advisory_lock = bool(lock_connection.execute(
            text("SELECT pg_try_advisory_lock(:lock_id)"),
            {"lock_id": SCAN_ADVISORY_LOCK_ID},
        ).scalar())
        if not advisory_lock:
            _update_state(
                status="skipped",
                reason="another_worker_is_running",
                finished_at=_iso(_utc_now()),
            )
            return

        with SessionLocal() as db:
            set_database_scope(db, ADMIN_SCOPE)
            channels = _load_scan_channels(
                db,
                channel_ids=channel_ids,
                max_channels=max_channels,
            )
            db.rollback()

        _update_state(
            status="running",
            reason=reason,
            total=len(channels),
            processed=0,
            succeeded=0,
            failed=0,
            captcha_detected=False,
            started_at=_iso(started),
            finished_at=None,
            last_error=None,
            products_processed=0,
            products_ready=0,
            products_failed=0,
            products_pending=0,
        )
        has_backfill = any(
            str(channel.get("backfill_status") or "pending").casefold() != "ready"
            for channel in channels
        )
        batch_size = (
            1
            if has_backfill
            else _bounded_int("TRENDING_SCAN_BATCH_SIZE", 2, 1, 3)
        )
        LOGGER.info(
            "Trending scan started: reason=%s channels=%s batch_size=%s",
            reason,
            len(channels),
            batch_size,
        )

        with ThreadPoolExecutor(
            max_workers=batch_size,
            thread_name_prefix="orcas-trending-channel",
        ) as executor:
            for offset in range(0, len(channels), batch_size):
                if _stop_event.is_set():
                    _update_state(status="stopped")
                    break
                batch = channels[offset:offset + batch_size]
                futures = {
                    executor.submit(_fetch_one_channel, channel): channel
                    for channel in batch
                }
                for future in as_completed(futures):
                    channel = futures[future]
                    try:
                        result = future.result()
                        with SessionLocal() as db:
                            set_database_scope(db, ADMIN_SCOPE)
                            _persist_channel_scan(db, channel, result)
                        succeeded += 1
                    except CaptchaDetectedError:
                        captcha_detected = True
                        failed += 1
                        with SessionLocal() as db:
                            set_database_scope(db, ADMIN_SCOPE)
                            _mark_channel_scan_error(
                                db,
                                channel["id"],
                                "CAPTCHA_DETECTED",
                                status="captcha_detected",
                            )
                    except Exception as exc:
                        failed += 1
                        LOGGER.warning(
                            "Trending channel scan failed: channel=%s error=%s",
                            channel["channel_handle"],
                            type(exc).__name__,
                        )
                        with SessionLocal() as db:
                            set_database_scope(db, ADMIN_SCOPE)
                            _mark_channel_scan_error(
                                db,
                                channel["id"],
                                str(exc) or "SCAN_FAILED",
                            )
                    processed += 1
                    _update_state(
                        processed=processed,
                        succeeded=succeeded,
                        failed=failed,
                    )

                if captcha_detected:
                    remaining = channels[offset + len(batch):]
                    with SessionLocal() as db:
                        set_database_scope(db, ADMIN_SCOPE)
                        for pending_channel in remaining:
                            _mark_channel_scan_error(
                                db,
                                pending_channel["id"],
                                "CAPTCHA_DETECTED",
                                status="captcha_detected",
                            )
                    _update_state(
                        status="captcha_detected",
                        captcha_detected=True,
                        last_error="CAPTCHA_DETECTED",
                    )
                    LOGGER.error(
                        "CAPTCHA_DETECTED: trending scan stopped with %s channels remaining",
                        len(remaining),
                    )
                    break
                # The process-wide crawler gate enforces the mandatory random
                # 2-3 second pause before this next batch can acquire a slot.

        if not captcha_detected and not _stop_event.is_set():
            product_result = _run_product_enrichment()
            _update_state(
                products_processed=product_result["processed"],
                products_ready=product_result["ready"],
                products_failed=product_result["failed"],
                products_pending=product_result["pending"],
            )
            if product_result["captcha_detected"]:
                captcha_detected = True
                _update_state(
                    status="captcha_detected",
                    captcha_detected=True,
                    last_error="CAPTCHA_DETECTED",
                )
                LOGGER.error(
                    "CAPTCHA_DETECTED: trending scan stopped during product enrichment"
                )

        final_status = _state.get("status")
        if final_status == "running":
            final_status = "ready"
        _update_state(
            status=final_status,
            finished_at=_iso(_utc_now()),
        )
        LOGGER.info(
            "Trending scan finished: status=%s processed=%s succeeded=%s failed=%s "
            "products_ready=%s products_failed=%s",
            final_status,
            processed,
            succeeded,
            failed,
            _state.get("products_ready"),
            _state.get("products_failed"),
        )
    except Exception as exc:
        LOGGER.exception("Trending scan failed")
        _update_state(
            status="failed",
            last_error=str(exc)[:200],
            finished_at=_iso(_utc_now()),
        )
    finally:
        if lock_connection is not None:
            if advisory_lock:
                try:
                    lock_connection.execute(
                        text("SELECT pg_advisory_unlock(:lock_id)"),
                        {"lock_id": SCAN_ADVISORY_LOCK_ID},
                    )
                except Exception:
                    LOGGER.exception("Unable to release trending advisory lock")
            lock_connection.close()
        _scan_lock.release()


def initialize_trending_scan(
    *,
    reason: str = "manual",
    channel_ids: Optional[Iterable[int]] = None,
    max_channels: Optional[int] = None,
) -> bool:
    global _scan_thread
    if not _scan_lock.acquire(blocking=False):
        return False

    ids = [int(value) for value in (channel_ids or []) if int(value) > 0]
    if max_channels is None:
        max_channels = _bounded_int("TRENDING_SCAN_MAX_CHANNELS_PER_RUN", 24, 1, 500)
    _scan_thread = threading.Thread(
        target=_run_scan,
        kwargs={
            "reason": str(reason or "manual")[:80],
            "channel_ids": ids or None,
            "max_channels": max_channels,
        },
        daemon=True,
        name="orcas-trending-scan",
    )
    _scan_thread.start()
    return True


def _scheduler_loop() -> None:
    startup_delay = _bounded_int("TRENDING_BOT_STARTUP_DELAY_SECONDS", 12, 0, 300)
    if _stop_event.wait(startup_delay):
        return
    initialize_trending_scan(reason="startup")
    interval = _bounded_int("TRENDING_BOT_INTERVAL_SECONDS", 900, 300, 86400)
    while not _stop_event.wait(interval):
        initialize_trending_scan(reason="scheduled")


def initialize_trending_bot() -> bool:
    global _scheduler_thread
    enabled = os.getenv("TRENDING_BOT_ENABLED", "0").strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        _update_state(status="disabled")
        return False
    if _scheduler_thread and _scheduler_thread.is_alive():
        return False
    _stop_event.clear()
    _scheduler_thread = threading.Thread(
        target=_scheduler_loop,
        daemon=True,
        name="orcas-trending-scheduler",
    )
    _scheduler_thread.start()
    return True


def stop_trending_bot() -> None:
    _stop_event.set()
    for thread in (_scan_thread, _scheduler_thread):
        if thread and thread.is_alive():
            thread.join(timeout=5)


def trending_bot_status(db: Any = None) -> dict[str, Any]:
    with _state_lock:
        status = dict(_state)
    scan_interval_seconds = _bounded_int(
        "TRENDING_BOT_INTERVAL_SECONDS",
        900,
        300,
        86400,
    )
    channels_per_run = _bounded_int(
        "TRENDING_SCAN_MAX_CHANNELS_PER_RUN",
        24,
        1,
        500,
    )
    status.update({
        "crawler_safety": crawler_safety_status(),
        "scan_interval_seconds": scan_interval_seconds,
        "channels_per_run": channels_per_run,
        "sampling_target_minutes": 60,
    })
    if db is not None:
        ensure_trending_schema(db)
        counts = db.execute(text("""
            SELECT
                COUNT(*) FILTER (WHERE active) AS active_channels,
                COUNT(*) FILTER (
                    WHERE active AND last_success_at >= NOW() - INTERVAL '24 hours'
                ) AS scanned_24h,
                COUNT(*) FILTER (
                    WHERE active AND scan_status = 'captcha_detected'
                ) AS captcha_channels,
                COUNT(*) FILTER (
                    WHERE active AND backfill_status = 'ready'
                ) AS backfill_ready_channels,
                COUNT(*) FILTER (
                    WHERE active AND backfill_status <> 'ready'
                ) AS backfill_pending_channels,
                COALESCE(SUM(backfill_video_count) FILTER (WHERE active), 0)
                    AS backfill_videos
            FROM trending_channels
        """)).mappings().one()
        active_channels = int(counts["active_channels"] or 0)
        estimated_refresh_minutes = (
            math.ceil(active_channels / channels_per_run)
            * scan_interval_seconds
            / 60
            if active_channels
            else 0
        )
        status.update({
            "active_channels": active_channels,
            "scanned_24h": int(counts["scanned_24h"] or 0),
            "captcha_channels": int(counts["captcha_channels"] or 0),
            "backfill_ready_channels": int(counts["backfill_ready_channels"] or 0),
            "backfill_pending_channels": int(counts["backfill_pending_channels"] or 0),
            "backfill_videos": int(counts["backfill_videos"] or 0),
            "estimated_channel_refresh_minutes": estimated_refresh_minutes,
        })
        product_counts = db.execute(text("""
            SELECT
                COUNT(*) FILTER (
                    WHERE sell_signal AND product_id IS NOT NULL
                ) AS product_videos_ready,
                COUNT(*) FILTER (
                    WHERE sell_signal AND product_id IS NULL
                ) AS product_videos_pending
            FROM trending_videos
        """)).mappings().one()
        status.update({
            "product_videos_ready": int(
                product_counts["product_videos_ready"] or 0
            ),
            "product_videos_pending": int(
                product_counts["product_videos_pending"] or 0
            ),
        })
    return status


def get_trending_video_history(
    db: Any,
    *,
    video_id: Any,
    channel_id: Any = None,
    hours: Any = 168,
) -> dict[str, Any]:
    """Return hourly points for short ranges and US-calendar daily points otherwise."""

    ensure_trending_schema(db)
    normalized_video_id = str(video_id or "").strip()
    if not VIDEO_ID_PATTERN.fullmatch(normalized_video_id):
        raise ValueError("video_id must contain 8 to 32 digits")

    normalized_channel_id: Optional[int] = None
    if channel_id not in (None, ""):
        normalized_channel_id = int(channel_id)
        if normalized_channel_id <= 0:
            raise ValueError("channel_id must be a positive integer")

    normalized_hours = int(hours or 0)
    if normalized_hours < 0 or normalized_hours > 2160:
        raise ValueError("hours must be between 0 and 2160")

    params: dict[str, Any] = {"video_id": normalized_video_id}
    channel_sql = ""
    if normalized_channel_id is not None:
        params["channel_id"] = normalized_channel_id
        channel_sql = " AND v.channel_id = :channel_id"

    metadata_rows = _mapping_rows(db.execute(text(f"""
        SELECT
            v.channel_id,
            v.video_id,
            v.title,
            v.thumbnail_url,
            v.canonical_url,
            v.posted_at,
            v.product_id,
            v.product_name,
            v.captured_at,
            c.channel_handle,
            c.display_name,
            c.group_name,
            c.is_large
        FROM trending_videos v
        JOIN trending_channels c ON c.id = v.channel_id
        WHERE v.video_id = :video_id
          {channel_sql}
        ORDER BY v.captured_at DESC
        LIMIT 1
    """), params))
    if not metadata_rows:
        raise LookupError("Tracked video was not found")

    video = metadata_rows[0]
    resolved_channel_id = int(video["channel_id"])
    now = _utc_now()
    bucket_kind = "hour" if 0 < normalized_hours <= 48 else "day"
    calendar_start_day: Optional[date] = None
    if normalized_hours and bucket_kind == "day":
        calendar_days = max(1, math.ceil(normalized_hours / 24))
        calendar_start_day = (
            now.astimezone(US_FIXED_REPORTING_ZONE).date()
            - timedelta(days=calendar_days - 1)
        )
        start_at = datetime.combine(
            calendar_start_day,
            datetime.min.time(),
            tzinfo=US_FIXED_REPORTING_ZONE,
        ).astimezone(timezone.utc)
    else:
        start_at = now - timedelta(hours=normalized_hours) if normalized_hours else None
    snapshot_params = {
        "channel_id": resolved_channel_id,
        "video_id": normalized_video_id,
    }

    baseline_rows: list[dict[str, Any]] = []
    if start_at is not None:
        snapshot_params["start_at"] = start_at
        baseline_rows = _mapping_rows(db.execute(text("""
            SELECT captured_at, view_count, like_count, comment_count, share_count
            FROM trending_video_snapshots
            WHERE channel_id = :channel_id
              AND video_id = :video_id
              AND is_valid = TRUE
              AND captured_at < :start_at
            ORDER BY captured_at DESC
            LIMIT 1
        """), snapshot_params))
        period_sql = """
            SELECT captured_at, view_count, like_count, comment_count, share_count
            FROM trending_video_snapshots
            WHERE channel_id = :channel_id
              AND video_id = :video_id
              AND is_valid = TRUE
              AND captured_at >= :start_at
            ORDER BY captured_at ASC
        """
    else:
        period_sql = """
            SELECT captured_at, view_count, like_count, comment_count, share_count
            FROM trending_video_snapshots
            WHERE channel_id = :channel_id
              AND video_id = :video_id
              AND is_valid = TRUE
            ORDER BY captured_at ASC
        """

    raw_rows = _mapping_rows(db.execute(text(period_sql), snapshot_params))
    bucket_rows: dict[Any, dict[str, Any]] = {}
    for row in raw_rows:
        captured_at = _parse_datetime(row.get("captured_at"))
        if captured_at is None:
            continue
        reporting_time = captured_at.astimezone(US_FIXED_REPORTING_ZONE)
        bucket = (
            reporting_time.replace(minute=0, second=0, microsecond=0)
            if bucket_kind == "hour"
            else reporting_time.date()
        )
        bucket_rows[bucket] = {**row, "captured_at": captured_at, "bucket": bucket}

    selected_rows = [bucket_rows[key] for key in sorted(bucket_rows)]
    baseline = baseline_rows[0] if baseline_rows else None
    first_row = selected_rows[0] if selected_rows else None
    last_row = selected_rows[-1] if selected_rows else None
    comparison_row = baseline or first_row
    first_total = (
        _safe_count(comparison_row.get("view_count"))
        if comparison_row
        else 0
    )
    start_observed_at = (
        _parse_datetime(comparison_row.get("captured_at"))
        if comparison_row
        else None
    )
    previous = baseline
    points: list[dict[str, Any]] = []
    interval_values: list[float] = []

    for row in selected_rows:
        captured_at = _parse_datetime(row.get("captured_at"))
        previous_at = _parse_datetime(previous.get("captured_at")) if previous else None
        interval_hours = (
            (captured_at - previous_at).total_seconds() / 3600
            if captured_at and previous_at and captured_at > previous_at
            else None
        )
        if interval_hours is not None:
            interval_values.append(interval_hours)

        current_views = _safe_count(row.get("view_count"))
        previous_views = _safe_count(previous.get("view_count")) if previous else None
        raw_view_change = (
            current_views - previous_views
            if previous_views is not None
            else None
        )
        positive_view_growth = (
            max(raw_view_change, 0)
            if raw_view_change is not None
            else None
        )
        point = {
            "captured_at": captured_at,
            "view_count": current_views,
            "like_count": _safe_count(row.get("like_count")),
            "comment_count": _safe_count(row.get("comment_count")),
            "share_count": _safe_count(row.get("share_count")),
            "view_change": raw_view_change,
            "views_gained": positive_view_growth,
            "view_velocity": (
                positive_view_growth / interval_hours
                if positive_view_growth is not None and interval_hours
                else None
            ),
            "growth_from_start": current_views - first_total,
            "interval_hours": round(interval_hours, 3) if interval_hours else None,
            "is_missing": False,
        }
        if bucket_kind == "hour":
            point["hour"] = row["bucket"]
        else:
            point["day"] = row["bucket"].isoformat()
        points.append(point)
        previous = row

    observed_point_count = len(points)
    missing_bucket_count = 0
    if bucket_kind == "day" and selected_rows:
        first_calendar_day = calendar_start_day or selected_rows[0]["bucket"]
        last_calendar_day = now.astimezone(US_FIXED_REPORTING_ZONE).date()
        observed_by_day = {point["day"]: point for point in points}
        calendar_points: list[dict[str, Any]] = []
        day_cursor = first_calendar_day
        while day_cursor <= last_calendar_day:
            day_key = day_cursor.isoformat()
            observed_point = observed_by_day.get(day_key)
            if observed_point is not None:
                calendar_points.append(observed_point)
            else:
                missing_bucket_count += 1
                calendar_points.append({
                    "day": day_key,
                    "captured_at": datetime.combine(
                        day_cursor,
                        datetime.min.time(),
                        tzinfo=US_FIXED_REPORTING_ZONE,
                    ),
                    "view_count": None,
                    "like_count": None,
                    "comment_count": None,
                    "share_count": None,
                    "view_change": None,
                    "views_gained": None,
                    "view_velocity": None,
                    "growth_from_start": None,
                    "interval_hours": None,
                    "is_missing": True,
                })
            day_cursor += timedelta(days=1)
        points = calendar_points

    latest_total = _safe_count(last_row.get("view_count")) if last_row else 0
    net_view_change = latest_total - first_total if last_row and comparison_row else 0
    freshness_minutes = (
        (now - _parse_datetime(last_row.get("captured_at"))).total_seconds() / 60
        if last_row and _parse_datetime(last_row.get("captured_at"))
        else None
    )
    average_interval = (
        sum(interval_values) / len(interval_values)
        if interval_values
        else None
    )
    maximum_gap = max(interval_values) if interval_values else None
    if observed_point_count == 0:
        coverage_status = "empty"
    elif observed_point_count < 2 and baseline is None:
        coverage_status = "single_point"
    elif freshness_minutes is not None and freshness_minutes > 120:
        coverage_status = "stale"
    elif missing_bucket_count:
        coverage_status = "partial"
    elif maximum_gap is not None and maximum_gap > (2.5 if bucket_kind == "hour" else 36):
        coverage_status = "partial"
    else:
        coverage_status = "complete"

    canonical_url = str(video.get("canonical_url") or "").strip() or (
        f"https://www.tiktok.com/@{video['channel_handle']}/video/{normalized_video_id}"
    )
    return {
        "video": {
            **video,
            "canonical_url": canonical_url,
        },
        "range": {
            "hours": normalized_hours,
            "start_at": start_at,
            "end_at": now,
            "bucket": bucket_kind,
            "bucket_timezone": "GMT-07:00",
            "storage_timezone": "UTC",
        },
        "summary": {
            "start_views": first_total,
            "end_views": latest_total,
            'current_views': latest_total,
            "net_view_change": net_view_change,
            "positive_view_growth": max(net_view_change, 0),
            "view_corrections": sum(
                min(int(point.get("view_change") or 0), 0)
                for point in points
            ),
            "start_observed_at": start_observed_at,
            "end_observed_at": (
                _parse_datetime(last_row.get("captured_at"))
                if last_row
                else None
            ),
            "first_observed_at": (
                _parse_datetime(first_row.get("captured_at"))
                if first_row
                else None
            ),
            "last_observed_at": (
                _parse_datetime(last_row.get("captured_at"))
                if last_row
                else None
            ),
        },
        "data_quality": {
            "status": coverage_status,
            "raw_snapshots": len(raw_rows),
            "point_count": observed_point_count,
            "hourly_points": observed_point_count if bucket_kind == "hour" else 0,
            "daily_points": observed_point_count if bucket_kind == "day" else 0,
            "calendar_points": len(points),
            "missing_buckets": missing_bucket_count,
            "has_boundary_baseline": baseline is not None,
            "average_interval_hours": (
                round(average_interval, 2)
                if average_interval is not None
                else None
            ),
            "max_gap_hours": (
                round(maximum_gap, 2)
                if maximum_gap is not None
                else None
            ),
            "freshness_minutes": (
                round(freshness_minutes, 1)
                if freshness_minutes is not None
                else None
            ),
            "sampling_target_minutes": 60 if bucket_kind == "hour" else 1440,
        },
        "points": points,
    }


def _date_bounds(start_date: Any, end_date: Any) -> tuple[str, str]:
    today = datetime.now(US_REPORTING_ZONE).date()
    try:
        start = date.fromisoformat(str(start_date)) if start_date else today
        end = date.fromisoformat(str(end_date)) if end_date else start
    except ValueError as exc:
        raise ValueError("start_date and end_date must use YYYY-MM-DD") from exc
    if end < start:
        raise ValueError("end_date must be on or after start_date")
    if (end - start).days > 366:
        raise ValueError("date range must not exceed 367 days")
    return start.isoformat(), end.isoformat()


def _group_condition(group_name: Any, params: dict[str, Any]) -> str:
    group = str(group_name or "ALL").strip().upper()
    if group in {"", "ALL"}:
        return ""
    params["group_name"] = _normalize_group(group)
    return " AND c.group_name = :group_name"


def _channel_condition(channel: Any, params: dict[str, Any]) -> str:
    value = str(channel or "").strip().lstrip("@")
    if not value or value.upper() == "ALL":
        return ""
    params["channel_handle"] = value.casefold()
    return " AND c.normalized_handle = :channel_handle"


def _load_live_feed_rows(
    db: Any,
    *,
    start_date: str,
    end_date: str,
    window_hours: Optional[int],
    group_name: Any,
    channel: Any,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "start_date": start_date,
        "end_date": end_date,
        "window_hours": window_hours,
    }
    group_sql = _group_condition(group_name, params)
    channel_sql = _channel_condition(channel, params)
    return _mapping_rows(db.execute(text(f"""
        WITH bounds AS (
            SELECT
                CASE
                    WHEN :window_hours IS NOT NULL
                    THEN NOW() - (:window_hours * INTERVAL '1 hour')
                    ELSE CAST(:start_date AS date)::timestamp
                        AT TIME ZONE 'America/Los_Angeles'
                END AS start_at,
                CASE
                    WHEN :window_hours IS NOT NULL THEN NOW()
                    ELSE (CAST(:end_date AS date) + 1)::timestamp
                        AT TIME ZONE 'America/Los_Angeles'
                END AS end_at
        ),
        period_snapshots AS (
            SELECT s.*
            FROM trending_video_snapshots s
            CROSS JOIN bounds b
            WHERE s.captured_at >= b.start_at
              AND s.captured_at < b.end_at
              AND s.is_valid = TRUE
        ),
        period_snapshot_counts AS (
            SELECT channel_id, video_id, COUNT(*) AS data_points
            FROM period_snapshots
            GROUP BY channel_id, video_id
        ),
        first_in_period AS (
            SELECT DISTINCT ON (channel_id, video_id) *
            FROM period_snapshots
            ORDER BY channel_id, video_id, captured_at ASC
        ),
        latest_in_period AS (
            SELECT DISTINCT ON (channel_id, video_id) *
            FROM period_snapshots
            ORDER BY channel_id, video_id, captured_at DESC
        ),
        baseline_before_period AS (
            SELECT DISTINCT ON (s.channel_id, s.video_id) s.*
            FROM trending_video_snapshots s
            JOIN latest_in_period latest
              ON latest.channel_id = s.channel_id
             AND latest.video_id = s.video_id
            CROSS JOIN bounds b
            WHERE s.captured_at < b.start_at
              AND s.captured_at >= b.start_at - INTERVAL '6 hours'
              AND s.is_valid = TRUE
            ORDER BY s.channel_id, s.video_id, s.captured_at DESC
        )
        SELECT
            c.id AS channel_id,
            c.group_name,
            c.channel_handle,
            c.display_name,
            c.is_large,
            c.scan_status,
            c.last_success_at,
            v.video_id,
            v.title,
            v.thumbnail_url,
            v.canonical_url,
            v.posted_at,
            GREATEST(
                latest.view_count - COALESCE(
                    baseline.view_count,
                    CASE WHEN first.captured_at < latest.captured_at
                        THEN first.view_count END,
                    CASE WHEN v.posted_at >= b.start_at THEN 0 END,
                    latest.view_count
                ),
                0
            ) AS view_count,
            GREATEST(
                latest.like_count - COALESCE(
                    baseline.like_count,
                    CASE WHEN first.captured_at < latest.captured_at
                        THEN first.like_count END,
                    CASE WHEN v.posted_at >= b.start_at THEN 0 END,
                    latest.like_count
                ),
                0
            ) AS like_count,
            GREATEST(
                latest.comment_count - COALESCE(
                    baseline.comment_count,
                    CASE WHEN first.captured_at < latest.captured_at
                        THEN first.comment_count END,
                    CASE WHEN v.posted_at >= b.start_at THEN 0 END,
                    latest.comment_count
                ),
                0
            ) AS comment_count,
            GREATEST(
                latest.share_count - COALESCE(
                    baseline.share_count,
                    CASE WHEN first.captured_at < latest.captured_at
                        THEN first.share_count END,
                    CASE WHEN v.posted_at >= b.start_at THEN 0 END,
                    latest.share_count
                ),
                0
            ) AS share_count,
            latest.view_count AS total_view_count,
            latest.like_count AS total_like_count,
            latest.comment_count AS total_comment_count,
            latest.share_count AS total_share_count,
            COALESCE(
                baseline.view_count,
                CASE WHEN first.captured_at < latest.captured_at
                    THEN first.view_count END,
                0
            ) AS previous_view_count,
            COALESCE(
                baseline.like_count,
                CASE WHEN first.captured_at < latest.captured_at
                    THEN first.like_count END,
                0
            ) AS previous_like_count,
            COALESCE(
                baseline.comment_count,
                CASE WHEN first.captured_at < latest.captured_at
                    THEN first.comment_count END,
                0
            ) AS previous_comment_count,
            COALESCE(
                baseline.share_count,
                CASE WHEN first.captured_at < latest.captured_at
                    THEN first.share_count END,
                0
            ) AS previous_share_count,
            COALESCE(
                baseline.captured_at,
                CASE WHEN first.captured_at < latest.captured_at
                    THEN first.captured_at END
            ) AS previous_captured_at,
            CASE
                WHEN (
                      baseline.captured_at IS NOT NULL
                      AND NOT (
                          v.posted_at < b.start_at
                          AND baseline.view_count = 0
                          AND latest.view_count > 0
                      )
                  )
                  OR (
                      v.posted_at >= b.start_at
                      AND v.posted_at < b.end_at
                  )
                  OR (
                      first.captured_at <= b.start_at + INTERVAL '6 hours'
                      AND first.captured_at < latest.captured_at
                      AND NOT (
                          v.posted_at < b.start_at
                          AND first.view_count = 0
                          AND latest.view_count > 0
                      )
                  )
                THEN TRUE ELSE FALSE
            END AS period_data_complete,
            snapshot_counts.data_points AS period_data_points,
            v.product_id,
            v.product_name,
            v.product_status,
            v.product_checked_at,
            v.sell_signal,
            latest.captured_at AS captured_at
        FROM trending_videos v
        JOIN trending_channels c ON c.id = v.channel_id
        JOIN latest_in_period latest
          ON latest.channel_id = v.channel_id
         AND latest.video_id = v.video_id
        JOIN first_in_period first
          ON first.channel_id = latest.channel_id
         AND first.video_id = latest.video_id
        JOIN period_snapshot_counts snapshot_counts
          ON snapshot_counts.channel_id = latest.channel_id
         AND snapshot_counts.video_id = latest.video_id
        LEFT JOIN baseline_before_period baseline
          ON baseline.channel_id = latest.channel_id
         AND baseline.video_id = latest.video_id
        CROSS JOIN bounds b
        WHERE c.active = TRUE
          {group_sql}
          {channel_sql}
        ORDER BY latest.captured_at DESC, view_count DESC
    """), params))


def _load_fact_feed_rows(
    db: Any,
    *,
    start_date: str,
    end_date: str,
    group_name: Any,
    channel: Any,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"start_date": start_date, "end_date": end_date}
    group_sql = _group_condition(group_name, params)
    channel_sql = _channel_condition(channel, params)
    return _mapping_rows(db.execute(text(f"""
        SELECT
            c.id AS channel_id,
            c.group_name,
            c.channel_handle,
            c.display_name,
            c.is_large,
            c.scan_status,
            c.last_success_at,
            (ARRAY_AGG(NULLIF(TRIM(t.user_name), '')
                ORDER BY t.report_date DESC)
                FILTER (WHERE NULLIF(TRIM(t.user_name), '') IS NOT NULL))[1] AS user_name,
            (ARRAY_AGG(NULLIF(TRIM(t.shop_name), '')
                ORDER BY t.report_date DESC)
                FILTER (WHERE NULLIF(TRIM(t.shop_name), '') IS NOT NULL))[1] AS shop_name,
            TRIM(t.video_id) AS video_id,
            (ARRAY_AGG(NULLIF(TRIM(t.video_info), '')
                ORDER BY t.report_date DESC)
                FILTER (WHERE NULLIF(TRIM(t.video_info), '') IS NOT NULL))[1] AS title,
            MAX(t.time) AS posted_at,
            COALESCE(SUM(t.vv), 0) AS view_count,
            COALESCE(SUM(t.likes), 0) AS like_count,
            COALESCE(SUM(t.comments), 0) AS comment_count,
            COALESCE(SUM(t.shares), 0) AS share_count,
            COALESCE(SUM(t.orders), 0) AS orders,
            COALESCE(SUM(t.video_items_sold), 0) AS sold,
            COALESCE(SUM(t.product_clicks), 0) AS product_clicks,
            (ARRAY_AGG(NULLIF(TRIM(t.product_id), '')
                ORDER BY t.report_date DESC)
                FILTER (WHERE NULLIF(TRIM(t.product_id), '') IS NOT NULL))[1] AS product_id,
            (ARRAY_AGG(NULLIF(TRIM(t.product), '')
                ORDER BY t.report_date DESC)
                FILTER (WHERE NULLIF(TRIM(t.product), '') IS NOT NULL))[1] AS product_name,
            MAX(t.report_date) AS data_as_of
        FROM tiktok_videos t
        JOIN trending_channels c
          ON c.normalized_handle = LOWER(TRIM(t.creator_name))
        WHERE c.active = TRUE
          AND t.report_date BETWEEN :start_date AND :end_date
          AND NULLIF(TRIM(t.video_id), '') IS NOT NULL
          {group_sql}
          {channel_sql}
        GROUP BY
            c.id, c.group_name, c.channel_handle, c.display_name,
            c.is_large, c.scan_status, c.last_success_at, TRIM(t.video_id)
        ORDER BY COALESCE(SUM(t.video_items_sold), 0) DESC,
                 COALESCE(SUM(t.vv), 0) DESC
    """), params))


def _number(value: Any) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _merge_feed_rows(
    live_rows: list[dict[str, Any]],
    fact_rows: list[dict[str, Any]],
    *,
    prefer_live_period_metrics: bool = False,
) -> list[dict[str, Any]]:
    merged: dict[tuple[int, str], dict[str, Any]] = {}
    for row in fact_rows:
        key = (int(row["channel_id"]), str(row["video_id"]))
        merged[key] = {
            **row,
            "total_view_count": _safe_count(row.get("view_count")),
            "total_like_count": _safe_count(row.get("like_count")),
            "total_comment_count": _safe_count(row.get("comment_count")),
            "total_share_count": _safe_count(row.get("share_count")),
            "period_metrics": True,
            "period_data_complete": False,
            "period_data_points": 1,
            "thumbnail_url": None,
            "canonical_url": (
                f"https://www.tiktok.com/@{row['channel_handle']}/video/{row['video_id']}"
            ),
            "previous_view_count": 0,
            "previous_like_count": 0,
            "previous_comment_count": 0,
            "previous_share_count": 0,
            "previous_captured_at": None,
            "captured_at": None,
            "sell_signal": bool(
                row.get("product_id")
                or _number(row.get("sold")) > 0
                or _number(row.get("product_clicks")) > 0
            ),
            "product_status": (
                "ready" if row.get("product_id") else "pending"
            ),
            "product_checked_at": None,
            "sold_data_available": True,
            "source": "orcas",
        }

    for row in live_rows:
        key = (int(row["channel_id"]), str(row["video_id"]))
        current = merged.get(key, {})
        product_id = row.get("product_id") or current.get("product_id")
        product_name = row.get("product_name") or current.get("product_name")
        product_ready = bool(product_id)
        merged[key] = {
            **current,
            **row,
            "title": row.get("title") or current.get("title"),
            "thumbnail_url": row.get("thumbnail_url") or current.get("thumbnail_url"),
            "canonical_url": row.get("canonical_url") or current.get("canonical_url"),
            "posted_at": row.get("posted_at") or current.get("posted_at"),
            "view_count": (
                _safe_count(row.get("view_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("view_count")),
                    _safe_count(current.get("view_count")),
                )
            ),
            "like_count": (
                _safe_count(row.get("like_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("like_count")),
                    _safe_count(current.get("like_count")),
                )
            ),
            "comment_count": (
                _safe_count(row.get("comment_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("comment_count")),
                    _safe_count(current.get("comment_count")),
                )
            ),
            "share_count": (
                _safe_count(row.get("share_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("share_count")),
                    _safe_count(current.get("share_count")),
                )
            ),
            "total_view_count": (
                _safe_count(row.get("total_view_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("total_view_count")),
                    _safe_count(current.get("total_view_count")),
                )
            ),
            "total_like_count": (
                _safe_count(row.get("total_like_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("total_like_count")),
                    _safe_count(current.get("total_like_count")),
                )
            ),
            "total_comment_count": (
                _safe_count(row.get("total_comment_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("total_comment_count")),
                    _safe_count(current.get("total_comment_count")),
                )
            ),
            "total_share_count": (
                _safe_count(row.get("total_share_count"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("total_share_count")),
                    _safe_count(current.get("total_share_count")),
                )
            ),
            "period_metrics": True,
            "period_data_complete": bool(
                row.get("period_data_complete")
                if prefer_live_period_metrics
                else row.get("period_data_complete")
                    or current.get("period_data_complete")
            ),
            "period_data_points": (
                _safe_count(row.get("period_data_points"))
                if prefer_live_period_metrics
                else max(
                    _safe_count(row.get("period_data_points")),
                    _safe_count(current.get("period_data_points")),
                )
            ),
            "orders": _safe_count(current.get("orders")),
            "sold": _safe_count(current.get("sold")),
            "sold_data_available": bool(current.get("sold_data_available")),
            "product_clicks": _safe_count(current.get("product_clicks")),
            "product_id": product_id,
            "product_name": product_name,
            "product_status": (
                "ready" if product_ready
                else row.get("product_status") or current.get("product_status") or "pending"
            ),
            "product_checked_at": row.get("product_checked_at") or current.get("product_checked_at"),
            "sell_signal": bool(row.get("sell_signal") or current.get("sell_signal")),
            "data_as_of": current.get("data_as_of"),
            "source": "live+orcas" if current else "live",
        }
    return list(merged.values())


def _hours_between(start: Any, end: Any) -> float:
    start_time = _parse_datetime(start)
    end_time = _parse_datetime(end)
    if not start_time or not end_time or end_time <= start_time:
        return 0.0
    return (end_time - start_time).total_seconds() / 3600


def rank_trending_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        views = _number(row.get("view_count"))
        likes = _number(row.get("like_count"))
        comments = _number(row.get("comment_count"))
        shares = _number(row.get("share_count"))
        interactions = likes + comments + shares
        row["interaction_count"] = interactions
        row["engagement_rate"] = interactions / views if views else 0.0

        elapsed = _hours_between(row.get("previous_captured_at"), row.get("captured_at"))
        delta_views = (
            views
            if row.get("period_metrics")
            else max(0.0, views - _number(row.get("previous_view_count")))
        )
        if elapsed > 0:
            velocity = delta_views / max(elapsed, 1 / 12)
        else:
            now = _utc_now()
            posted_at = _parse_datetime(row.get("posted_at"))
            age_hours = max(
                1.0,
                (now - posted_at).total_seconds() / 3600,
            ) if posted_at else 24.0
            velocity = delta_views / age_hours
        row["view_velocity"] = velocity

    max_log_views = max((math.log1p(_number(row.get("view_count"))) for row in rows), default=1)
    max_log_views = max(max_log_views, 1)
    score_reference_views = max(
        1,
        _safe_count(os.getenv('TRENDING_SCORE_REFERENCE_VIEWS', '1000000')),
    )
    max_log_views = math.log1p(score_reference_views)

    for row in rows:
        views_score = math.log1p(_number(row.get("view_count"))) / max_log_views
        row["trend_score"] = round(min(max(views_score * 100, 0), 100), 1)
        row["recommendation"] = (
            "PUSH"
            if row["sell_signal"] and row["trend_score"] >= 65
            else "WATCH"
            if row["trend_score"] >= 40
            else "TRACK"
        )

        for key in (
            "posted_at",
            "captured_at",
            "previous_captured_at",
            "last_success_at",
            "product_checked_at",
            "data_as_of",
        ):
            row[key] = _iso(row.get(key))
        row["engagement_rate"] = round(_number(row["engagement_rate"]), 6)
        row["view_velocity"] = round(_number(row["view_velocity"]), 1)
        for key in (
            "view_count",
            "like_count",
            "comment_count",
            "share_count",
            "total_view_count",
            "total_like_count",
            "total_comment_count",
            "total_share_count",
            "interaction_count",
            "period_data_points",
            "orders",
            "sold",
            "product_clicks",
        ):
            row[key] = _safe_count(row.get(key))

    return sorted(
        rows,
        key=lambda row: (
            _number(row.get("view_count")),
            _number(row.get("total_view_count")),
        ),
        reverse=True,
    )


TRENDING_SORT_FIELDS = frozenset({
    "posted_at",
    "product_name",
    "channel_handle",
    "view_count",
    "view_velocity",
    "interaction_count",
    "engagement_rate",
    "sold",
    "trend_score",
})
TRENDING_TEXT_SORT_FIELDS = frozenset({"product_name", "channel_handle"})


def _trending_sort_value(row: Mapping[str, Any], sort_by: str) -> Any:
    if sort_by == "posted_at":
        return _parse_datetime(row.get(sort_by))
    if sort_by in TRENDING_TEXT_SORT_FIELDS:
        value = str(row.get(sort_by) or "").strip().casefold()
        return value or None
    if sort_by == "sold" and not row.get("sold_data_available"):
        return None
    return _number(row.get(sort_by))


def _sort_trending_rows(
    rows: list[dict[str, Any]],
    *,
    sort_by: Any = "view_count",
    sort_direction: Any = "desc",
) -> tuple[list[dict[str, Any]], str, str]:
    field = str(sort_by or "view_count").strip().casefold()
    if field not in TRENDING_SORT_FIELDS:
        allowed = ", ".join(sorted(TRENDING_SORT_FIELDS))
        raise ValueError(f"sort_by must be one of {allowed}")
    direction = str(sort_direction or "desc").strip().casefold()
    if direction not in {"asc", "desc"}:
        raise ValueError("sort_direction must be asc or desc")

    populated: list[tuple[Any, dict[str, Any]]] = []
    missing: list[dict[str, Any]] = []
    for row in rows:
        value = _trending_sort_value(row, field)
        if value is None:
            missing.append(row)
        else:
            populated.append((value, row))
    populated.sort(key=lambda item: item[0], reverse=direction == "desc")
    return [row for _, row in populated] + missing, field, direction


def _paginate_trending_rows(
    rows: list[dict[str, Any]],
    *,
    page: Any = 1,
    page_size: Any = 25,
    max_page_size: int = 100,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    size = max(1, min(int(page_size or 25), max(1, int(max_page_size))))
    total = len(rows)
    total_pages = max(1, math.ceil(total / size))
    current_page = min(max(1, int(page or 1)), total_pages)
    start_index = (current_page - 1) * size
    page_rows = rows[start_index:start_index + size]
    return page_rows, {
        "page": current_page,
        "page_size": size,
        "page_start": start_index + 1 if total else 0,
        "page_end": start_index + len(page_rows),
        "total_pages": total_pages,
    }


def get_trending_feed(
    db: Any,
    *,
    start_date: Any = None,
    end_date: Any = None,
    group_name: Any = "ALL",
    channel: Any = "",
    selling_only: bool = True,
    large_only: bool = False,
    search: Any = "",
    limit: int = 100,
    page: Any = None,
    page_size: Any = None,
    sort_by: Any = "view_count",
    sort_direction: Any = "desc",
    window_hours: Any = None,
) -> dict[str, Any]:
    ensure_trending_schema(db)
    start, end = _date_bounds(start_date, end_date)
    normalized_window_hours: Optional[int] = None
    if window_hours is not None:
        normalized_window_hours = int(window_hours)
        if not 1 <= normalized_window_hours <= 168:
            raise ValueError("window_hours must be between 1 and 168")
    live_rows = _load_live_feed_rows(
        db,
        start_date=start,
        end_date=end,
        window_hours=normalized_window_hours,
        group_name=group_name,
        channel=channel,
    )
    fact_rows = _load_fact_feed_rows(
        db,
        start_date=start,
        end_date=end,
        group_name=group_name,
        channel=channel,
    )
    live_keys = {
        (int(row["channel_id"]), str(row["video_id"]))
        for row in live_rows
    }
    fact_rows = [
        row for row in fact_rows
        if (int(row["channel_id"]), str(row["video_id"])) in live_keys
    ]
    rows = _merge_feed_rows(
        live_rows,
        fact_rows,
        prefer_live_period_metrics=True,
    )
    query = str(search or "").strip().casefold()
    if selling_only:
        rows = [row for row in rows if row.get("sell_signal")]
    if large_only:
        rows = [row for row in rows if row.get("is_large")]
    if query:
        rows = [
            row for row in rows
            if query in " ".join([
                str(row.get("channel_handle") or ""),
                str(row.get("title") or ""),
                str(row.get("product_name") or ""),
                str(row.get("video_id") or ""),
            ]).casefold()
        ]
    measurement_candidates = len(rows)
    rows = [row for row in rows if bool(row.get("period_data_complete"))]
    excluded_incomplete = measurement_candidates - len(rows)
    ranked = rank_trending_rows(rows)
    sorted_rows, normalized_sort_by, normalized_sort_direction = _sort_trending_rows(
        ranked,
        sort_by=sort_by,
        sort_direction=sort_direction,
    )
    effective_page_size = (
        page_size
        if page_size is not None
        else max(1, min(int(limit or 100), 250))
    )
    page_rows, pagination = _paginate_trending_rows(
        sorted_rows,
        page=page or 1,
        page_size=effective_page_size,
        max_page_size=100 if page_size is not None else 250,
    )
    recommendations = {
        "push": sum(row["recommendation"] == "PUSH" for row in ranked),
        "watch": sum(row["recommendation"] == "WATCH" for row in ranked),
        "track": sum(row["recommendation"] == "TRACK" for row in ranked),
    }
    return {
        "period": {
            "start_date": start,
            "end_date": end,
            "window_hours": normalized_window_hours,
            "type": "rolling" if normalized_window_hours is not None else "calendar",
        },
        "summary": {
            "videos": len(ranked),
            "selling_videos": sum(bool(row.get("sell_signal")) for row in ranked),
            "large_channel_videos": sum(bool(row.get("is_large")) for row in ranked),
            "sold_data_available": any(
                bool(row.get("sold_data_available")) for row in ranked
            ),
            "sold_report_videos": sum(
                bool(row.get("sold_data_available")) for row in ranked
            ),
            "measurement_candidates": measurement_candidates,
            "measurable_videos": len(ranked),
            "excluded_incomplete": excluded_incomplete,
            "total_sold": sum(
                _safe_count(row.get("sold"))
                for row in ranked
                if row.get("sold_data_available")
            ),
            **recommendations,
        },
        "videos": page_rows,
        "total": len(ranked),
        "live_rows": len(live_rows),
        "fact_rows": len(fact_rows),
        "bot": trending_bot_status(db),
        "sort_by": normalized_sort_by,
        "sort_direction": normalized_sort_direction,
        **pagination,
    }
