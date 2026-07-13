"""services.ai.context — tách từ ai_service.py (giữ nguyên logic)."""

import os
import re
import json
import logging
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from decimal import Decimal

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import text

from services.prediction_service import run_prediction
from services.anomaly_service import detect_anomalies

# _referenced_shop_name dùng _message_key/_has_phrase ở intent (intent không phụ thuộc ngược context).
from services.ai.intent import *  # noqa: F401,F403


__all__ = ['_json_safe', '_records', '_prediction_rows', '_daily_totals', '_seller_stats', '_latest_video_rows_cte', '_store_stats', '_product_order_stats', '_video_order_stats', '_referenced_shop_name', '_store_drilldown_context', '_store_lifetime_rows_cte', '_store_lifetime_stats', '_risk_products', '_decision_key', '_attach_prediction_labels', '_all_shops_from_table', 'ALERTS_PER_TYPE', 'ALERTS_CONTEXT_LIMIT', '_alerts_context', 'build_ai_context', '_light_data_quality']

def _json_safe(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if pd.isna(value) if not isinstance(value, (list, tuple, dict, str, bytes)) else False:
        return None
    return value

def _records(rows):
    return [
        {k: _json_safe(v) for k, v in row._mapping.items()}
        for row in rows
    ]

def _light_data_quality(db):
    """Data-quality NHẸ: chỉ 1 query MAX(report_date). Dùng cho daily/analyze để
    khỏi phải dựng cả build_ai_context (load bảng + ML) chỉ để lấy ngày mới nhất."""
    row = db.execute(text(
        "SELECT MAX(CAST(report_date AS DATE)) FROM tiktok_videos"
    )).fetchone()
    latest = row[0] if row else None
    days_since = None
    is_stale = False
    if latest:
        try:
            days_since = (date.today() - latest).days
            is_stale = days_since > 2
        except Exception:
            pass
    return {
        "latest_report_date": str(latest) if latest else None,
        "days_since_latest_report": days_since,
        "is_data_stale": is_stale,
    }

def _prediction_rows(db):
    # Giới hạn 45 ngày gần nhất: đủ cho quyết định hiện tại mà giảm mạnh tải pandas/ML.
    query = """
        SELECT user_name, shop_name, creator_name, product, video_id, time, vv, likes, orders,
               video_items_sold, click_through_rate, v_to_l_rate, video_finish_rate,
               click_to_order_rate, report_date
        FROM tiktok_videos
        WHERE CAST(report_date AS DATE) >= (
            SELECT MAX(CAST(report_date AS DATE)) FROM tiktok_videos
        ) - INTERVAL '45 days'
    """
    df = pd.read_sql(text(query), db.connection())
    if df.empty:
        return []

    df["product"] = df["product"].fillna("Unknown Product")
    result = run_prediction(df)
    if result.empty:
        return []

    result = result.sort_values(
        by=["final_decision", "avg_vv", "total_items_sold"],
        ascending=[True, False, False],
    )
    records = result.where(pd.notnull(result), None).to_dict(orient="records")
    return [{k: _json_safe(v) for k, v in item.items()} for item in records]

def _daily_totals(db):
    rows = db.execute(text("""
        SELECT
            CAST(report_date AS DATE) AS report_date,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(video_items_sold), 0) AS sold,
            COALESCE(SUM(vv), 0) AS vv
        FROM tiktok_videos
        GROUP BY CAST(report_date AS DATE)
        ORDER BY CAST(report_date AS DATE) DESC
        LIMIT 14
    """)).fetchall()
    return list(reversed(_records(rows)))

def _seller_stats(db, days=7, user_name=None):
    seller_filter = "AND user_name = :user_name" if user_name else ""
    rows = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT
            user_name,
            COUNT(DISTINCT shop_name) AS shops,
            COUNT(DISTINCT creator_name) AS creators,
            COUNT(DISTINCT video_id) FILTER (
                WHERE CAST(time AS DATE) BETWEEN max_day.d - INTERVAL '{int(days) - 1} days' AND max_day.d
            ) AS videos,
            COUNT(DISTINCT video_id) AS observed_videos,
            COALESCE(SUM(orders), 0) AS orders
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'
          {seller_filter}
        GROUP BY user_name
        ORDER BY orders DESC, videos DESC, creators DESC
        LIMIT 12
    """), {"user_name": user_name} if user_name else {}).fetchall()
    return _records(rows)

def _latest_video_rows_cte(days):
    return f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        latest_video AS (
            SELECT
                user_name,
                shop_name,
                creator_name,
                product,
                video_id,
                CAST(time AS DATE) AS post_date,
                CAST(report_date AS DATE) AS report_date,
                COALESCE(vv, 0) AS vv,
                COALESCE(likes, 0) AS likes,
                COALESCE(orders, 0) AS orders,
                COALESCE(video_items_sold, 0) AS sold,
                COALESCE(click_through_rate, 0) AS click_through_rate,
                COALESCE(v_to_l_rate, 0) AS v_to_l_rate,
                COALESCE(video_finish_rate, 0) AS video_finish_rate,
                ROW_NUMBER() OVER (
                    PARTITION BY user_name, shop_name, creator_name, product, video_id
                    ORDER BY CAST(report_date AS DATE) DESC
                ) AS rn
            FROM tiktok_videos, max_day
            WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'
        )
    """

def _store_stats(db, days=7, user_name=None, shop_name=None):
    # SUM theo cửa sổ `days` ngày. vv/orders/sold là số THEO NGÀY nên phải cộng dồn,
    # không lấy snapshot 1 ngày (rn=1). days=1 -> chỉ ngày mới nhất (Daily); days=7 -> tuần (Weekly).
    seller_filter = "AND user_name = :user_name" if user_name else ""
    shop_filter = "AND shop_name = :shop_name" if shop_name else ""
    params = {}
    if user_name:
        params["user_name"] = user_name
    if shop_name:
        params["shop_name"] = shop_name
    rows = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT
            user_name,
            shop_name,
            COUNT(DISTINCT creator_name) AS creators,
            COUNT(DISTINCT product) AS products,
            COUNT(DISTINCT video_id) FILTER (
                WHERE CAST(time AS DATE) BETWEEN max_day.d - INTERVAL '{int(days) - 1} days' AND max_day.d
            ) AS videos,
            COUNT(DISTINCT video_id) AS observed_videos,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(video_items_sold), 0) AS sold,
            COALESCE(SUM(vv), 0) AS vv,
            ROUND(COALESCE(AVG(vv), 0)::numeric, 2) AS avg_vv,
            MAX(CAST(report_date AS DATE)) AS latest_report_date
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'
          {seller_filter}
          {shop_filter}
        GROUP BY user_name, shop_name
        ORDER BY orders DESC, sold DESC, videos DESC, vv DESC
        LIMIT 20
    """), params).fetchall()
    return _records(rows)

def _product_order_stats(db, days=14):
    # SUM theo cửa sổ `days` ngày (số theo ngày -> cộng dồn).
    rows = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT
            user_name,
            shop_name,
            creator_name,
            product,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(video_items_sold), 0) AS sold,
            COALESCE(SUM(vv), 0) AS vv,
            ROUND(COALESCE(AVG(vv), 0)::numeric, 2) AS avg_vv,
            MAX(CAST(report_date AS DATE)) AS latest_report_date
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'
        GROUP BY user_name, shop_name, creator_name, product
        ORDER BY orders DESC, sold DESC, videos DESC, vv DESC
        LIMIT 30
    """)).fetchall()
    return _records(rows)

def _video_order_stats(db):
    rows = db.execute(text(_latest_video_rows_cte(14) + """
        SELECT
            user_name,
            shop_name,
            creator_name,
            product,
            video_id,
            post_date,
            report_date AS latest_report_date,
            vv,
            likes,
            orders,
            sold,
            click_through_rate,
            v_to_l_rate,
            video_finish_rate
        FROM latest_video
        WHERE rn = 1
        ORDER BY orders DESC, sold DESC, vv DESC
        LIMIT 30
    """)).fetchall()
    return _records(rows)

def _referenced_shop_name(db, message):
    msg = _message_key(message)
    if not msg:
        return None

    # Primary source: shops master table (covers all registered stores, not just those with video data)
    shop_names = []
    try:
        rows = db.execute(text(
            "SELECT DISTINCT shop_name FROM shops WHERE shop_name IS NOT NULL ORDER BY shop_name"
        )).fetchall()
        shop_names = [r._mapping.get("shop_name") or r[0] for r in rows if r[0]]
    except Exception:
        pass

    # Fallback: also include any shop in tiktok_videos not yet in shops table
    try:
        rows = db.execute(text("""
            SELECT DISTINCT shop_name
            FROM tiktok_videos
            WHERE shop_name IS NOT NULL AND TRIM(CAST(shop_name AS TEXT)) <> ''
            ORDER BY shop_name
            LIMIT 5000
        """)).fetchall()
        seen = set(shop_names)
        for r in rows:
            sn = r._mapping.get("shop_name") or r[0]
            if sn and sn not in seen:
                shop_names.append(sn)
                seen.add(sn)
    except Exception:
        pass

    matches = []
    for shop_name in shop_names:
        key = _message_key(str(shop_name)).strip()
        if len(key) < 2:
            continue
        if _has_phrase(msg, key) or (len(key) >= 4 and key in msg):
            matches.append((len(key), str(shop_name)))

    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]

def _store_drilldown_context(db, shop_name):
    params = {"shop_name": shop_name}
    summary_rows = db.execute(text(_latest_video_rows_cte(14) + """
        SELECT
            MIN(user_name) AS user_name,
            shop_name,
            COUNT(DISTINCT creator_name) AS creators,
            COUNT(DISTINCT product) AS products,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(sold), 0) AS sold,
            COALESCE(SUM(vv), 0) AS vv,
            ROUND(COALESCE(AVG(vv), 0)::numeric, 2) AS avg_vv,
            MAX(report_date) AS latest_report_date
        FROM latest_video
        WHERE rn = 1 AND shop_name = :shop_name
        GROUP BY shop_name
        ORDER BY orders DESC, sold DESC, videos DESC, vv DESC
        LIMIT 1
    """), params).fetchall()

    product_rows = db.execute(text(_latest_video_rows_cte(14) + """
        SELECT
            user_name,
            shop_name,
            creator_name,
            product,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(sold), 0) AS sold,
            COALESCE(SUM(vv), 0) AS vv,
            ROUND(COALESCE(AVG(vv), 0)::numeric, 2) AS avg_vv,
            MAX(report_date) AS latest_report_date
        FROM latest_video
        WHERE rn = 1 AND shop_name = :shop_name
        GROUP BY user_name, shop_name, creator_name, product
        ORDER BY orders DESC, sold DESC, videos DESC, vv DESC
        LIMIT 10
    """), params).fetchall()

    video_rows = db.execute(text(_latest_video_rows_cte(14) + """
        SELECT
            user_name,
            shop_name,
            creator_name,
            product,
            video_id,
            post_date,
            report_date AS latest_report_date,
            vv,
            likes,
            orders,
            sold,
            click_through_rate,
            v_to_l_rate,
            video_finish_rate
        FROM latest_video
        WHERE rn = 1 AND shop_name = :shop_name
        ORDER BY orders DESC, sold DESC, vv DESC
        LIMIT 10
    """), params).fetchall()

    daily_rows = db.execute(text("""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        )
        SELECT
            CAST(report_date AS DATE) AS report_date,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(video_items_sold), 0) AS sold,
            COALESCE(SUM(vv), 0) AS vv
        FROM tiktok_videos, max_day
        WHERE shop_name = :shop_name
          AND CAST(report_date AS DATE) >= max_day.d - INTERVAL '13 days'
        GROUP BY CAST(report_date AS DATE)
        ORDER BY CAST(report_date AS DATE) DESC
        LIMIT 14
    """), params).fetchall()

    summaries = _records(summary_rows)
    return {
        "shop_name": shop_name,
        "summary": summaries[0] if summaries else {},
        "products": _records(product_rows),
        "videos": _records(video_rows),
        "daily": list(reversed(_records(daily_rows))),
    }

def _store_lifetime_rows_cte():
    return """
        WITH latest_video AS (
            SELECT
                user_name,
                shop_name,
                creator_name,
                product,
                video_id,
                CAST(time AS DATE) AS post_date,
                CAST(report_date AS DATE) AS report_date,
                COALESCE(vv, 0) AS vv,
                COALESCE(likes, 0) AS likes,
                COALESCE(orders, 0) AS orders,
                COALESCE(video_items_sold, 0) AS sold,
                ROW_NUMBER() OVER (
                    PARTITION BY COALESCE(
                        CAST(video_id AS TEXT),
                        CONCAT_WS('|', user_name, shop_name, creator_name, product, CAST(time AS TEXT))
                    )
                    ORDER BY CAST(report_date AS DATE) DESC
                ) AS rn
            FROM tiktok_videos
            WHERE shop_name = :shop_name
        )
    """

def _store_lifetime_stats(db, shop_name):
    params = {"shop_name": shop_name}
    summary_rows = db.execute(text(_store_lifetime_rows_cte() + """
        SELECT
            MIN(user_name) AS user_name,
            shop_name,
            MIN(post_date) AS first_post_date,
            MAX(report_date) AS latest_report_date,
            COUNT(DISTINCT creator_name) AS creators,
            COUNT(DISTINCT product) AS products,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(vv), 0) AS vv,
            COALESCE(SUM(likes), 0) AS likes,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(sold), 0) AS sold
        FROM latest_video
        WHERE rn = 1
        GROUP BY shop_name
        LIMIT 1
    """), params).fetchall()

    product_rows = db.execute(text(_store_lifetime_rows_cte() + """
        SELECT
            user_name,
            shop_name,
            creator_name,
            product,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(vv), 0) AS vv,
            COALESCE(SUM(likes), 0) AS likes,
            COALESCE(SUM(orders), 0) AS orders,
            COALESCE(SUM(sold), 0) AS sold
        FROM latest_video
        WHERE rn = 1
        GROUP BY user_name, shop_name, creator_name, product
        ORDER BY vv DESC, orders DESC, sold DESC, videos DESC
        LIMIT 10
    """), params).fetchall()

    summary = (_records(summary_rows) or [{}])[0]
    top_products = _records(product_rows)
    for item in top_products:
        item["value"] = (
            f"{int(item.get('vv') or 0):,} lượt xem / "
            f"{int(item.get('orders') or 0):,} đơn / "
            f"{int(item.get('sold') or 0):,} bán ra"
        )

    return {
        "shop_name": shop_name,
        "summary": summary,
        "top_products_by_view": top_products,
    }

def _risk_products(db):
    rows = db.execute(text(_latest_video_rows_cte(14) + """
        SELECT
            user_name,
            shop_name,
            creator_name,
            product,
            COUNT(DISTINCT video_id) AS videos,
            COALESCE(SUM(vv), 0) AS vv,
            COALESCE(SUM(sold), 0) AS sold,
            COALESCE(SUM(orders), 0) AS orders,
            MAX(post_date) AS last_post_date
        FROM latest_video
        WHERE rn = 1
        GROUP BY user_name, shop_name, creator_name, product
        HAVING COALESCE(SUM(vv), 0) > 0 AND COALESCE(SUM(sold), 0) = 0
        ORDER BY vv DESC
        LIMIT 12
    """)).fetchall()
    return _records(rows)

def _decision_key(row):
    return tuple(str(row.get(field) or "") for field in ("user_name", "shop_name", "creator_name", "product"))

def _attach_prediction_labels(rows, predictions):
    decision_lookup = {
        _decision_key(row): {
            "final_decision": row.get("final_decision"),
            "avg_prob_push": row.get("avg_prob_push"),
            "total_videos": row.get("total_videos"),
            "pass_videos": row.get("pass_videos"),
            "total_items_sold": row.get("total_items_sold"),
            "avg_prediction_vv": row.get("avg_vv"),
            "decision_reason_code": row.get("decision_reason_code"),
            "decision_reason_text": row.get("decision_reason_text"),
        }
        for row in predictions
    }

    enriched = []
    for row in rows:
        item = dict(row)
        item.update({k: v for k, v in decision_lookup.get(_decision_key(row), {}).items() if v is not None})
        enriched.append(item)
    return enriched

def _all_shops_from_table(db):
    """Return complete shop→seller mapping from the shops master table."""
    try:
        rows = db.execute(text(
            "SELECT shop_name, user_name FROM shops WHERE status != 'die' ORDER BY shop_name"
        )).fetchall()
        return {r[0]: r[1] for r in rows if r[0] and r[1]}
    except Exception:
        return {}

ALERTS_PER_TYPE = 8

ALERTS_CONTEXT_LIMIT = 48

def _alerts_context(db):
    """Run the same anomaly detectors that power the Alerts tab and return a
    compact, LLM-friendly view so the AI Partner can answer questions like
    "account nào đang đứng view" or "video nào tụt mạnh" from the live system."""
    try:
        payload = detect_anomalies(db)
    except Exception as exc:
        logging.exception("Alerts context failed")
        return {
            "status": "error",
            "error": str(exc),
            "data_latest_date": None,
            "summary": {"total": None, "by_type": {}, "by_severity": {}},
            "alerts": [],
        }

    # Keep up to ALERTS_PER_TYPE examples of EACH type, preserving the global
    # severity/rank order, so the model sees a sample of every category instead
    # of only the single highest-severity one.
    per_type = {}
    trimmed = []
    for alert in (payload.get("alerts") or []):
        atype = alert.get("type")
        if per_type.get(atype, 0) >= ALERTS_PER_TYPE:
            continue
        per_type[atype] = per_type.get(atype, 0) + 1
        trimmed.append({
            "type": alert.get("type"),
            "kind": alert.get("kind"),
            "severity": alert.get("severity"),
            "title": alert.get("title"),
            "detail": alert.get("detail"),
            "entity": alert.get("entity"),
            "metrics": alert.get("metrics"),
            "report_date": alert.get("report_date"),
        })
        if len(trimmed) >= ALERTS_CONTEXT_LIMIT:
            break
    return {
        "status": "ok",
        "data_latest_date": payload.get("data_latest_date"),
        "summary": payload.get("summary") or {"total": 0, "by_type": {}, "by_severity": {}},
        "alerts": trimmed,
    }

def build_ai_context(db):
    predictions = _prediction_rows(db)
    daily = _daily_totals(db)
    sellers = _seller_stats(db)
    risks = _risk_products(db)
    stores = _store_stats(db)
    shop_seller_map = _all_shops_from_table(db)
    alerts = _alerts_context(db)
    product_orders = _attach_prediction_labels(_product_order_stats(db), predictions)
    video_orders = _video_order_stats(db)

    decision_counts = {}
    for row in predictions:
        key = row.get("final_decision") or "UNKNOWN"
        decision_counts[key] = decision_counts.get(key, 0) + 1

    top_push = [
        row for row in predictions
        if row.get("final_decision") == "CONTINUE_UP_VIDEO"
    ][:8]
    watch = [
        row for row in predictions
        if row.get("final_decision") in ("ITERATE_MORE_VIDEO", "PENDING", "TEST_BY_MAX_VIEW")
    ][:8]
    stop_or_warning = [
        row for row in predictions
        if row.get("final_decision") in ("STOP_UP_VIDEO", "WARNING_UNDER_UPLOADED")
    ][:8]
    decision_groups = {
        key: [row for row in predictions if row.get("final_decision") == key][:12]
        for key in (
            "CONTINUE_UP_VIDEO",
            "ITERATE_MORE_VIDEO",
            "PENDING",
            "STOP_UP_VIDEO",
            "WARNING_UNDER_UPLOADED",
            "TEST_BY_MAX_VIEW",
        )
    }

    latest_report_date = daily[-1].get("report_date") if daily else None
    earliest_report_date = daily[0].get("report_date") if daily else None
    total_products = len(predictions)
    current_date = date.today().isoformat()
    days_since_latest = None
    is_stale = False
    if latest_report_date:
        try:
            latest_date_obj = date.fromisoformat(str(latest_report_date)[:10])
            days_since_latest = (date.today() - latest_date_obj).days
            is_stale = days_since_latest > 2
        except ValueError:
            days_since_latest = None

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "data_quality_notes": {
            "current_date": current_date,
            "latest_report_date": latest_report_date,
            "earliest_report_date_in_context": earliest_report_date,
            "daily_points_in_context": len(daily),
            "products_in_prediction_result": total_products,
            "days_since_latest_report": days_since_latest,
            "is_data_stale": is_stale,
            "known_caveats": [
                "AI output is advisory; backend final_decision remains the controlling operational label.",
                "Predictions depend on uploaded TikTok snapshot data and can be incomplete if shops missed uploads.",
                "High view without sold should be treated as conversion risk, not automatic push potential.",
            ],
        },
        "decision_counts": decision_counts,
        "top_push": top_push,
        "watch": watch,
        "stop_or_warning": stop_or_warning,
        "decision_groups": decision_groups,
        "daily_totals_14d": daily,
        "seller_stats_7d": sellers,
        "store_stats_7d": stores,
        "shop_seller_map": shop_seller_map,
        "alerts": alerts,
        "product_order_stats_14d": product_orders,
        "video_order_stats_14d": video_orders,
        "high_view_no_sold_14d": risks,
    }
