"""Background cache warm-up for TikTok product and video media."""

from __future__ import annotations

import logging
import os
import time
from collections import OrderedDict
from datetime import datetime, timezone
from threading import Event, Lock, Thread
from typing import Any, Iterable, Mapping

from sqlalchemy import text

from database import SessionLocal, engine
from services.media_service import (
    CAPTCHA_DETECTED_SOURCE,
    CaptchaDetectedError,
    FAILED_CACHE_TTL,
    MEDIA_RESOLVE_MAX_ITEMS,
    READY_CACHE_TTL,
    ensure_media_schema,
    invalidate_known_captcha_product_assets,
    mark_captcha_assets,
    resolve_media_assets,
)
from services.rbac_service import ADMIN_SCOPE, set_database_scope


_LOGGER = logging.getLogger("uvicorn.error")
_STATE_LOCK = Lock()
_RUN_LOCK = Lock()
_STOP_EVENT = Event()
_WORKER: Thread | None = None
_PENDING_REASON: str | None = None
_ADVISORY_LOCK_ID = 6_742_061_317

_STATE: dict[str, Any] = {
    "status": "idle",
    "reason": None,
    "entity_types": [],
    "total": 0,
    "processed": 0,
    "ready": 0,
    "failed": 0,
    "started_at": None,
    "finished_at": None,
    "duration_ms": None,
    "error": None,
    "captcha_detected": False,
    "pending_reason": None,
    "invalidated_captcha_images": 0,
}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _configured_entity_types() -> tuple[str, ...]:
    requested = {
        value.strip().lower()
        for value in os.getenv("MEDIA_WARMUP_ENTITY_TYPES", "product,video").split(",")
        if value.strip()
    }
    return tuple(value for value in ("product", "video") if value in requested)


def _update_state(**changes: Any) -> None:
    with _STATE_LOCK:
        _STATE.update(changes)


def media_warmup_status() -> dict[str, Any]:
    with _STATE_LOCK:
        return dict(_STATE)


def _candidate_sql(entity_types: Iterable[str], *, limited: bool) -> str:
    selects: list[str] = []
    if "product" in entity_types:
        selects.append("""
            SELECT
                'product'::TEXT AS entity_type,
                TRIM(CAST(t.product_id AS TEXT)) AS entity_id,
                TRIM(t.user_name) AS user_name,
                TRIM(t.shop_name) AS shop_name,
                MAX(t.report_date) AS latest_report_date
            FROM tiktok_videos t
            WHERE NULLIF(TRIM(CAST(t.product_id AS TEXT)), '') IS NOT NULL
              AND TRIM(CAST(t.product_id AS TEXT)) ~ '^[0-9]+$'
              AND NULLIF(TRIM(t.user_name), '') IS NOT NULL
              AND NULLIF(TRIM(t.shop_name), '') IS NOT NULL
            GROUP BY TRIM(CAST(t.product_id AS TEXT)), TRIM(t.user_name), TRIM(t.shop_name)
        """)
    if "video" in entity_types:
        selects.append("""
            SELECT
                'video'::TEXT AS entity_type,
                TRIM(CAST(t.video_id AS TEXT)) AS entity_id,
                TRIM(t.user_name) AS user_name,
                TRIM(t.shop_name) AS shop_name,
                MAX(t.report_date) AS latest_report_date
            FROM tiktok_videos t
            WHERE NULLIF(TRIM(CAST(t.video_id AS TEXT)), '') IS NOT NULL
              AND TRIM(CAST(t.video_id AS TEXT)) ~ '^[0-9]+$'
              AND NULLIF(TRIM(t.user_name), '') IS NOT NULL
              AND NULLIF(TRIM(t.shop_name), '') IS NOT NULL
            GROUP BY TRIM(CAST(t.video_id AS TEXT)), TRIM(t.user_name), TRIM(t.shop_name)
        """)
    if not selects:
        return ""

    limit_clause = "LIMIT :max_items" if limited else ""
    return f"""
        WITH candidates AS (
            {' UNION ALL '.join(selects)}
        )
        SELECT c.entity_type, c.entity_id, c.user_name, c.shop_name,
               c.latest_report_date
        FROM candidates c
        LEFT JOIN media_assets m
          ON m.user_name = c.user_name
         AND m.shop_name = c.shop_name
         AND m.entity_type = c.entity_type
         AND m.entity_id = c.entity_id
        WHERE m.entity_id IS NULL
           OR (
                m.status = 'ready'
                AND (
                    COALESCE(
                        NULLIF(TRIM(m.thumbnail_url), ''),
                        NULLIF(TRIM(m.image_url), '')
                    ) IS NULL
                    OR (c.entity_type = 'video' AND NULLIF(TRIM(m.video_url), '') IS NULL)
                    OR (
                        :refresh_ready_assets
                        AND m.updated_at < NOW() - (:ready_ttl_seconds * INTERVAL '1 second')
                    )
                )
           )
           OR (
                :retry_failed_assets
                AND m.status <> 'ready'
                AND m.updated_at < NOW() - (:failed_ttl_seconds * INTERVAL '1 second')
           )
           OR (
                :retry_captcha_assets
                AND m.status <> 'ready'
                AND m.source = :captcha_source
           )
        ORDER BY
            CASE c.entity_type WHEN 'product' THEN 0 ELSE 1 END,
            CASE WHEN m.entity_id IS NULL THEN 0 WHEN m.status <> 'ready' THEN 1 ELSE 2 END,
            c.latest_report_date DESC NULLS LAST,
            c.entity_id,
            c.user_name,
            c.shop_name
        {limit_clause}
    """


def _load_candidates(
    db: Any,
    entity_types: tuple[str, ...],
    max_items: int,
    *,
    retry_captcha_assets: bool = False,
) -> list[dict[str, str]]:
    ensure_media_schema(db)
    sql = _candidate_sql(entity_types, limited=max_items > 0)
    if not sql:
        return []
    params = {
        "ready_ttl_seconds": int(READY_CACHE_TTL.total_seconds()),
        "failed_ttl_seconds": int(FAILED_CACHE_TTL.total_seconds()),
        "refresh_ready_assets": os.getenv(
            "MEDIA_WARMUP_REFRESH_READY", "0"
        ).strip().lower() in {"1", "true", "yes", "on"},
        "retry_failed_assets": os.getenv(
            "MEDIA_WARMUP_RETRY_FAILED", "0"
        ).strip().lower() in {"1", "true", "yes", "on"},
        "retry_captcha_assets": retry_captcha_assets,
        "captcha_source": CAPTCHA_DETECTED_SOURCE,
    }
    if max_items > 0:
        params["max_items"] = max_items
    rows = db.execute(text(sql), params).mappings().all()
    return [
        {
            "entity_type": str(row["entity_type"]),
            "entity_id": str(row["entity_id"]),
            "user_name": str(row["user_name"]),
            "shop_name": str(row["shop_name"]),
        }
        for row in rows
    ]


def _candidate_batches(
    candidates: Iterable[Mapping[str, str]],
    *,
    max_unique_entities: int,
    max_items: int = MEDIA_RESOLVE_MAX_ITEMS,
) -> list[list[dict[str, str]]]:
    grouped: OrderedDict[tuple[str, str], list[dict[str, str]]] = OrderedDict()
    for candidate in candidates:
        item = dict(candidate)
        key = (item["entity_type"], item["entity_id"])
        grouped.setdefault(key, []).append(item)

    batches: list[list[dict[str, str]]] = []
    current: list[dict[str, str]] = []
    current_unique = 0
    for scoped_items in grouped.values():
        offset = 0
        while offset < len(scoped_items):
            if current and (
                current_unique >= max_unique_entities or len(current) >= max_items
            ):
                batches.append(current)
                current = []
                current_unique = 0

            available = max_items - len(current)
            chunk = scoped_items[offset:offset + available]
            current.extend(chunk)
            current_unique += 1
            offset += len(chunk)
            if offset < len(scoped_items):
                batches.append(current)
                current = []
                current_unique = 0

    if current:
        batches.append(current)
    return batches


def refresh_media_cache(reason: str = "manual") -> bool:
    if not _RUN_LOCK.acquire(blocking=False):
        return False

    started = time.perf_counter()
    lock_connection = None
    acquired_advisory_lock = False
    try:
        entity_types = _configured_entity_types()
        if not entity_types:
            _update_state(status="disabled", entity_types=[], finished_at=_utc_iso())
            return False

        # Keep a dedicated autocommit connection pinned for the complete run.
        # A Session rollback returns its connection to the pool while a
        # session-level PostgreSQL advisory lock remains attached to that
        # physical connection, which can leak the lock between warm-up runs.
        lock_connection = engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        )
        acquired_advisory_lock = bool(lock_connection.execute(
            text("SELECT pg_try_advisory_lock(:lock_id)"),
            {"lock_id": _ADVISORY_LOCK_ID},
        ).scalar())
        if not acquired_advisory_lock:
            _update_state(status="skipped", reason="another_worker_is_running", finished_at=_utc_iso())
            return False

        max_items = _env_int("MEDIA_WARMUP_MAX_ITEMS", 0)
        with SessionLocal() as metadata_db:
            set_database_scope(metadata_db, ADMIN_SCOPE)
            invalidated_captcha_images = invalidate_known_captcha_product_assets(
                metadata_db
            )
            candidates = _load_candidates(
                metadata_db,
                entity_types,
                max_items,
                retry_captcha_assets=(
                    reason == "captcha_resolved"
                    or invalidated_captcha_images > 0
                ),
            )
            metadata_db.rollback()
        max_unique = min(
            MEDIA_RESOLVE_MAX_ITEMS,
            max(1, _env_int("MEDIA_WARMUP_BATCH_UNIQUE_ENTITIES", 3, 1)),
        )
        batches = _candidate_batches(candidates, max_unique_entities=max_unique)
        _update_state(
            status="running",
            reason=reason,
            entity_types=list(entity_types),
            total=len(candidates),
            processed=0,
            ready=0,
            failed=0,
            started_at=_utc_iso(),
            finished_at=None,
            duration_ms=None,
            error=None,
            captcha_detected=False,
            invalidated_captcha_images=invalidated_captcha_images,
        )
        _LOGGER.info(
            "Media warm-up started: reason=%s candidates=%s batches=%s types=%s",
            reason,
            len(candidates),
            len(batches),
            ",".join(entity_types),
        )

        processed = ready = failed = 0
        pause_seconds = _env_float("MEDIA_WARMUP_BATCH_PAUSE_SECONDS", 0.5)
        log_every = max(1, _env_int("MEDIA_WARMUP_LOG_EVERY_BATCHES", 25, 1))
        for batch_index, batch in enumerate(batches, start=1):
            if _STOP_EVENT.is_set():
                _update_state(status="stopped")
                break
            try:
                with SessionLocal() as db:
                    set_database_scope(db, ADMIN_SCOPE)
                    results = resolve_media_assets(db, batch)
                batch_ready = sum(
                    1
                    for asset in results
                    if asset.get("status") == "ready" and asset.get("thumbnail_url")
                )
                ready += batch_ready
                failed += len(results) - batch_ready
            except CaptchaDetectedError:
                remaining = [
                    item
                    for pending_batch in batches[batch_index - 1:]
                    for item in pending_batch
                ]
                marked = 0
                for offset in range(0, len(remaining), 500):
                    with SessionLocal() as db:
                        set_database_scope(db, ADMIN_SCOPE)
                        marked += len(mark_captcha_assets(db, remaining[offset:offset + 500]))
                processed += len(remaining)
                failed += len(remaining)
                _update_state(
                    status=CAPTCHA_DETECTED_SOURCE,
                    processed=processed,
                    failed=failed,
                    captcha_detected=True,
                    error="CAPTCHA_DETECTED",
                )
                _LOGGER.error(
                    "CAPTCHA_DETECTED: media warm-up stopped; marked %s remaining assets as Lỗi Captcha",
                    marked,
                )
                break
            except Exception:
                failed += len(batch)
                _LOGGER.exception(
                    "Media warm-up batch failed: batch=%s size=%s",
                    batch_index,
                    len(batch),
                )
            processed += len(batch)
            _update_state(processed=processed, ready=ready, failed=failed)
            if batch_index % log_every == 0 or batch_index == len(batches):
                _LOGGER.info(
                    "Media warm-up progress: processed=%s/%s ready=%s failed=%s",
                    processed,
                    len(candidates),
                    ready,
                    failed,
                )
            if pause_seconds and batch_index < len(batches):
                _STOP_EVENT.wait(pause_seconds)

        final_status = media_warmup_status().get("status")
        if final_status == "running":
            final_status = "ready"
        duration_ms = (time.perf_counter() - started) * 1000
        _update_state(
            status=final_status,
            finished_at=_utc_iso(),
            duration_ms=duration_ms,
        )
        _LOGGER.info(
            "Media warm-up finished: status=%s processed=%s ready=%s failed=%s duration_ms=%.1f",
            final_status,
            processed,
            ready,
            failed,
            duration_ms,
        )
        return final_status == "ready"
    except Exception as exc:
        _LOGGER.exception("Media warm-up failed")
        _update_state(
            status="failed",
            error=str(exc)[:1000],
            finished_at=_utc_iso(),
            duration_ms=(time.perf_counter() - started) * 1000,
        )
        return False
    finally:
        if lock_connection is not None:
            try:
                if acquired_advisory_lock:
                    lock_connection.execute(
                        text("SELECT pg_advisory_unlock(:lock_id)"),
                        {"lock_id": _ADVISORY_LOCK_ID},
                    )
            finally:
                lock_connection.close()
        _RUN_LOCK.release()


def _set_scheduled_state_locked(reason: str) -> None:
    _STATE.update({
        "status": "scheduled",
        "reason": reason,
        "entity_types": list(_configured_entity_types()),
        "total": 0,
        "processed": 0,
        "ready": 0,
        "failed": 0,
        "started_at": None,
        "finished_at": None,
        "duration_ms": None,
        "error": None,
        "captcha_detected": False,
        "pending_reason": None,
        "invalidated_captcha_images": 0,
    })


def _run_after_delay(reason: str, delay_seconds: float) -> None:
    global _PENDING_REASON, _WORKER
    current_reason = reason
    current_delay = delay_seconds

    while not _STOP_EVENT.wait(current_delay):
        refresh_media_cache(reason=current_reason)
        with _STATE_LOCK:
            if _STOP_EVENT.is_set():
                _PENDING_REASON = None
                _STATE["pending_reason"] = None
                _WORKER = None
                return

            next_reason = _PENDING_REASON
            _PENDING_REASON = None
            if not next_reason:
                _WORKER = None
                return

            _set_scheduled_state_locked(next_reason)
        current_reason = next_reason
        current_delay = 0.0 if next_reason == "captcha_resolved" else _env_float(
            "MEDIA_WARMUP_START_DELAY_SECONDS",
            5.0,
        )

    with _STATE_LOCK:
        _PENDING_REASON = None
        _STATE["pending_reason"] = None
        _WORKER = None


def initialize_media_warmup(reason: str = "startup") -> bool:
    global _PENDING_REASON, _WORKER
    with _STATE_LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            if reason == "captcha_resolved":
                if _STATE.get("reason") != reason:
                    _PENDING_REASON = reason
                    _STATE["pending_reason"] = reason
                return True
            return False
        _STOP_EVENT.clear()
        _PENDING_REASON = None
        delay_seconds = 0.0 if reason == "captcha_resolved" else _env_float(
            "MEDIA_WARMUP_START_DELAY_SECONDS",
            5.0,
        )
        _set_scheduled_state_locked(reason)
        _WORKER = Thread(
            target=_run_after_delay,
            args=(reason, delay_seconds),
            name="orcas-media-warmup",
            daemon=True,
        )
        _WORKER.start()
    return True


def stop_media_warmup() -> None:
    global _PENDING_REASON
    with _STATE_LOCK:
        _PENDING_REASON = None
        _STATE["pending_reason"] = None
    _STOP_EVENT.set()
