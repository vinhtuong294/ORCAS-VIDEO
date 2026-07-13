import logging
import os
import time
from datetime import datetime, timezone
from threading import Lock, Timer

from sqlalchemy import bindparam, text

from database import SessionLocal
from services.cache import cache_generation, clear_cache
from services.rbac_service import ADMIN_SCOPE, set_database_scope


_SCHEMA_LOCK = Lock()
_SCHEMA_READY = False
_SCHEDULE_LOCK = Lock()
_RUN_LOCK = Lock()
_REFRESH_TIMER = None
_LOGGER = logging.getLogger("uvicorn.error")

PREDICTION_COLUMNS = [
    "user_name", "shop_name", "creator_name", "product", "avg_prob_push",
    "last_report_date", "days_observed", "total_videos", "total_items_sold",
    "avg_vv", "final_decision", "product_id", "score", "confidence", "ctr",
    "ctor", "best_video_vv", "bottleneck_stage", "reason", "activity_state",
    "is_revived", "recent_vv", "recent_sold", "spike_adjusted",
]


def _utc_now():
    return datetime.now(timezone.utc)


def ensure_prediction_schema(db):
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return

    with _SCHEMA_LOCK:
        if _SCHEMA_READY:
            return
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS prediction_state (
                id SMALLINT PRIMARY KEY CHECK (id = 1),
                data_version BIGINT NOT NULL DEFAULT 0,
                generated_version BIGINT NOT NULL DEFAULT -1,
                status TEXT NOT NULL DEFAULT 'scheduled',
                reason TEXT NOT NULL DEFAULT 'initial',
                scheduled_at TIMESTAMPTZ,
                started_at TIMESTAMPTZ,
                finished_at TIMESTAMPTZ,
                generated_at TIMESTAMPTZ,
                duration_ms DOUBLE PRECISION,
                result_count INTEGER NOT NULL DEFAULT 0,
                error TEXT
            )
        """))
        db.execute(text("""
            INSERT INTO prediction_state (id, status, reason, scheduled_at)
            VALUES (1, 'scheduled', 'initial', NOW())
            ON CONFLICT (id) DO NOTHING
        """))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS prediction_results (
                id BIGSERIAL PRIMARY KEY,
                user_name TEXT NOT NULL,
                shop_name TEXT NOT NULL,
                creator_name TEXT NOT NULL,
                product TEXT NOT NULL,
                avg_prob_push DOUBLE PRECISION NOT NULL DEFAULT 0,
                last_report_date DATE,
                days_observed INTEGER NOT NULL DEFAULT 0,
                total_videos INTEGER NOT NULL DEFAULT 0,
                total_items_sold INTEGER NOT NULL DEFAULT 0,
                avg_vv DOUBLE PRECISION NOT NULL DEFAULT 0,
                final_decision TEXT NOT NULL,
                product_id TEXT NOT NULL DEFAULT '',
                score DOUBLE PRECISION NOT NULL DEFAULT 0,
                confidence TEXT NOT NULL DEFAULT 'low',
                ctr DOUBLE PRECISION NOT NULL DEFAULT 0,
                ctor DOUBLE PRECISION NOT NULL DEFAULT 0,
                best_video_vv INTEGER NOT NULL DEFAULT 0,
                bottleneck_stage TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL DEFAULT '',
                activity_state TEXT NOT NULL DEFAULT 'active',
                is_revived BOOLEAN NOT NULL DEFAULT FALSE,
                recent_vv DOUBLE PRECISION NOT NULL DEFAULT 0,
                recent_sold DOUBLE PRECISION NOT NULL DEFAULT 0,
                spike_adjusted BOOLEAN NOT NULL DEFAULT FALSE,
                generated_version BIGINT NOT NULL,
                generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_prediction_results_user ON prediction_results (user_name)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_prediction_results_shop ON prediction_results (shop_name)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_prediction_results_creator ON prediction_results (creator_name)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_prediction_results_decision ON prediction_results (final_decision)"))
        db.commit()
        _SCHEMA_READY = True


def _state_row(db):
    ensure_prediction_schema(db)
    return db.execute(text("SELECT * FROM prediction_state WHERE id = 1")).mappings().one()


def prediction_status(db):
    state = dict(_state_row(db))
    generated_at = state.get("generated_at")
    generated_version = state.get("generated_version")
    return {
        "status": state.get("status") or "scheduled",
        "updating": state.get("status") in {"scheduled", "running"},
        "data_version": int(state.get("data_version") or 0),
        "generated_version": int(generated_version if generated_version is not None else -1),
        "generated_at": generated_at.isoformat() if generated_at else None,
        "duration_ms": float(state["duration_ms"]) if state.get("duration_ms") is not None else None,
        "result_count": int(state.get("result_count") or 0),
        "error": state.get("error"),
    }


def get_stored_predictions(db, creator_name=None, shop_name=None, user_name=None, include_dormant=False):
    status = prediction_status(db)
    where = []
    params = {}

    if creator_name and creator_name != "ALL":
        where.append("creator_name = :creator_name")
        params["creator_name"] = creator_name
    if shop_name and shop_name != "ALL":
        where.append("shop_name = :shop_name")
        params["shop_name"] = shop_name
    if user_name:
        users = tuple(value.strip() for value in user_name.split(",") if value.strip())
        if users:
            where.append("user_name IN :user_names")
            params["user_names"] = users
    if not include_dormant:
        where.append("activity_state <> 'dormant'")

    select_columns = ", ".join(PREDICTION_COLUMNS)
    sql = f"SELECT {select_columns} FROM prediction_results"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY CASE WHEN final_decision = 'STOPPED_PUSHING' THEN 1 ELSE 0 END, id"
    query = text(sql)
    if "user_names" in params:
        query = query.bindparams(bindparam("user_names", expanding=True))

    rows = db.execute(query, params).mappings().all()
    results = []
    for row in rows:
        item = {column: row.get(column) for column in PREDICTION_COLUMNS}
        if item.get("last_report_date") is not None:
            item["last_report_date"] = str(item["last_report_date"])
        results.append(item)
    return {"results": results, **status}


def _replace_results(db, results, version, duration_ms):
    ensure_prediction_schema(db)
    current = db.execute(text(
        "SELECT data_version FROM prediction_state WHERE id = 1 FOR UPDATE"
    )).mappings().one()
    if int(current["data_version"]) != version:
        db.rollback()
        return False

    generated_at = _utc_now()
    db.execute(text("DELETE FROM prediction_results"))
    if results:
        values = []
        for item in results:
            row = {column: item.get(column) for column in PREDICTION_COLUMNS}
            row["generated_version"] = version
            row["generated_at"] = generated_at
            values.append(row)
        columns = PREDICTION_COLUMNS + ["generated_version", "generated_at"]
        db.execute(
            text(
                f"INSERT INTO prediction_results ({', '.join(columns)}) "
                f"VALUES ({', '.join(':' + column for column in columns)})"
            ),
            values,
        )

    db.execute(text("""
        UPDATE prediction_state
        SET generated_version = :version,
            status = 'ready',
            finished_at = :generated_at,
            generated_at = :generated_at,
            duration_ms = :duration_ms,
            result_count = :result_count,
            error = NULL
        WHERE id = 1
    """), {
        "version": version,
        "generated_at": generated_at,
        "duration_ms": duration_ms,
        "result_count": len(results),
    })
    db.commit()
    return True


def refresh_prediction_results(reason="manual"):
    if not _RUN_LOCK.acquire(blocking=False):
        schedule_prediction_refresh(reason="refresh_already_running")
        return False

    started = time.perf_counter()
    version = None
    try:
        with SessionLocal() as db:
            set_database_scope(db, ADMIN_SCOPE)
            state = _state_row(db)
            version = int(state["data_version"])
            db.execute(text("""
                UPDATE prediction_state
                SET status = 'running', reason = :reason, started_at = NOW(), error = NULL
                WHERE id = 1
            """), {"reason": reason})
            db.commit()

        from routes.predictions import _predict_by_creator

        with SessionLocal() as db:
            set_database_scope(db, ADMIN_SCOPE)
            payload = _predict_by_creator(None, None, None, None, None, None, True, db)
        results = payload.get("results", [])
        duration_ms = (time.perf_counter() - started) * 1000

        with SessionLocal() as db:
            set_database_scope(db, ADMIN_SCOPE)
            stored = _replace_results(db, results, version, duration_ms)
        if stored:
            _LOGGER.info(
                "Predict snapshot ready: version=%s results=%s duration_ms=%.1f cache_generation=%s",
                version,
                len(results),
                duration_ms,
                cache_generation(),
            )
            return True

        _LOGGER.info("Predict snapshot superseded while computing: version=%s", version)
        schedule_prediction_refresh(delay_seconds=1, reason="superseded")
        return False
    except Exception as exc:
        _LOGGER.exception("Predict snapshot refresh failed")
        with SessionLocal() as db:
            set_database_scope(db, ADMIN_SCOPE)
            ensure_prediction_schema(db)
            db.execute(text("""
                UPDATE prediction_state
                SET status = 'failed', finished_at = NOW(), error = :error
                WHERE id = 1
            """), {"error": str(exc)[:1000]})
            db.commit()
        return False
    finally:
        _RUN_LOCK.release()


def _run_scheduled_refresh(reason):
    global _REFRESH_TIMER
    with _SCHEDULE_LOCK:
        _REFRESH_TIMER = None
    refresh_prediction_results(reason=reason)


def schedule_prediction_refresh(delay_seconds=None, reason="data_changed"):
    global _REFRESH_TIMER
    if delay_seconds is None:
        delay_seconds = float(os.getenv("PREDICT_REFRESH_DEBOUNCE_SECONDS", "20"))

    with _SCHEDULE_LOCK:
        if _REFRESH_TIMER is not None:
            _REFRESH_TIMER.cancel()
        _REFRESH_TIMER = Timer(delay_seconds, _run_scheduled_refresh, args=(reason,))
        _REFRESH_TIMER.daemon = True
        _REFRESH_TIMER.start()


def invalidate_prediction_data(reason="data_changed", clear_shared_cache=True):
    if clear_shared_cache:
        clear_cache()
    with SessionLocal() as db:
        set_database_scope(db, ADMIN_SCOPE)
        ensure_prediction_schema(db)
        db.execute(text("""
            UPDATE prediction_state
            SET data_version = data_version + 1,
                status = 'scheduled',
                reason = :reason,
                scheduled_at = NOW(),
                error = NULL
            WHERE id = 1
        """), {"reason": reason})
        db.commit()
    schedule_prediction_refresh(reason=reason)


def initialize_prediction_refresh():
    with SessionLocal() as db:
        set_database_scope(db, ADMIN_SCOPE)
        status = prediction_status(db)
    if status["result_count"] == 0 or status["generated_version"] < status["data_version"]:
        schedule_prediction_refresh(delay_seconds=1, reason="startup")
