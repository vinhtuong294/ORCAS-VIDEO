"""services.ai.api — tách từ ai_service.py (giữ nguyên logic)."""

import os
import re
import json
import logging
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import text

from services.prediction_service import run_prediction
from services.anomaly_service import detect_anomalies
from services.cache import cached_json


from services.ai.prompts import *  # noqa: F401,F403

from services.ai.privacy import *  # noqa: F401,F403

from services.ai.providers import *  # noqa: F401,F403

from services.ai.context import *  # noqa: F401,F403

from services.ai.intent import *  # noqa: F401,F403

from services.ai.panels import *  # noqa: F401,F403

from services.ai.trend_taxonomy import analyze_us_trend_keywords, trend_keyword_fallback_panel
from services.ai.trend_knowledge import (
    build_product_trend_knowledge,
    lookup_trend_knowledge,
    merge_trend_keyword_analysis,
    upsert_trend_knowledge,
)

__all__ = ['get_daily_insights', 'analyze_insight', '_chat_general_ai', 'chat_with_ai',
           'analyze_product_trend']

def get_daily_insights(db, period="weekly", user_name=None):
    """Return verified highlights from video-attributed order data.

    Gemini is deliberately not allowed to choose leaders here. It is used by
    ``analyze_insight`` after the user selects a fact that SQL already verified.
    """
    days = 1 if str(period).lower() == "daily" else 7
    period = "daily" if days == 1 else "weekly"
    stores = _store_stats(db, days=days, user_name=user_name) or []
    sellers = _seller_stats(db, days=days, user_name=user_name) or []
    insights = _notable_fallback_insights(
        stores,
        sellers,
        period=period,
        seller_scope=user_name,
    )

    # Gắn kỳ (daily/weekly) vào item để Analyze biết hiển thị "1 ngày" hay "7 ngày".
    period_label = "daily" if days == 1 else "weekly"
    for ins in insights:
        if isinstance(ins.get("item"), dict):
            ins["item"]["period"] = period_label

    questions = [
        "Shop nào đang dẫn đầu về đơn từ video?",
        "Sản phẩm nào có nhiều đơn từ video nhất ở shop nào?",
        "Shop nào nhiều lượt xem nhưng ít đơn từ video?",
        "Seller nào đang dẫn đầu về đơn từ video?",
        "Account nào đăng nhiều video nhưng ít đơn từ video?",
    ]

    return {
        "insights": insights,
        "quick_questions": questions,
        "period": "daily" if days == 1 else "weekly",
        "source": "orcas-analytics",
        "data_quality": _light_data_quality(db),
    }

def analyze_insight(db, insight):
    # NHẸ: không dựng build_ai_context. Chỉ lấy drilldown shop (query scoped) + data-quality nhẹ.
    insight = insight or {}
    item = dict(insight.get("item")) if isinstance(insight.get("item"), dict) else {}
    sentence = str(insight.get("sentence") or insight.get("title") or "").strip()
    days = 1 if item.get("period") == "daily" else 7

    # Recompute period metrics from the database so a stale browser/cache cannot
    # send an old observed-video count and have it described as new uploads.
    if item.get("shop_name"):
        fresh_rows = _store_stats(db, days=days, shop_name=item["shop_name"])
        if fresh_rows:
            item.update(fresh_rows[0])
        item.update({
            "type": "shop",
            "shop_name": item["shop_name"],
            "period": "daily" if days == 1 else "weekly",
            "video_orders": int(item.get("orders") or 0),
            "order_metric": "video_attributed",
            "uploaded_videos": int(item.get("videos") or 0),
            "video_metric": "uploaded",
        })
    elif item.get("user_name"):
        fresh_rows = _seller_stats(db, days=days, user_name=item["user_name"])
        if fresh_rows:
            item.update(fresh_rows[0])
        item.update({
            "type": "seller",
            "user_name": item["user_name"],
            "period": "daily" if days == 1 else "weekly",
            "video_orders": int(item.get("orders") or 0),
            "order_metric": "video_attributed",
            "uploaded_videos": int(item.get("videos") or 0),
            "video_metric": "uploaded",
        })
    insight = {**insight, "item": item}

    referenced_store = None
    nums = ""
    if item.get("type") == "shop" and item.get("shop_name"):
        focus_items = [item]
        try:
            referenced_store = _store_drilldown_context(db, item["shop_name"])
        except Exception:
            referenced_store = None
        nums = (f"{item.get('video_orders', 0)} đơn từ video · {item.get('sold', 0)} bán ra · "
                f"{item.get('products', 0)} sản phẩm · {item.get('videos', 0)} video mới đăng")
        if item.get("observed_videos") is not None:
            nums += f" · {item.get('observed_videos', 0)} video được theo dõi"
    elif item.get("type") == "seller" and item.get("user_name"):
        focus_items = [item]
        nums = (f"{item.get('video_orders', 0)} đơn từ video · {item.get('videos', 0)} video mới đăng · "
                f"{item.get('creators', 0)} account")
        if item.get("observed_videos") is not None:
            nums += f" · {item.get('observed_videos', 0)} video được theo dõi"
    else:
        focus_items = [item] if item else []

    # Nhãn cửa sổ theo kỳ của insight (Daily = 1 ngày, Weekly = 7 ngày).
    window_label = "1 ngày gần nhất" if item.get("period") == "daily" else "7 ngày gần nhất"
    # Fallback: 1 đoạn nói tự nhiên = câu nhận định + số liệu theo đúng kỳ.
    if sentence and nums:
        fb_answer = f"{sentence} Số liệu {window_label}: {nums}."
    elif nums:
        fb_answer = f"Số liệu {window_label}: {nums}."
    else:
        fb_answer = sentence or "Đang đọc dữ liệu cho mục này."
    fallback = {"title": "", "answer": fb_answer, "reasons": [], "top_items": [], "next_actions": []}

    data_quality = _light_data_quality(db)
    focused_context = {
        "selected_insight": insight,
        "focus_items": focus_items,
        "data_quality_notes": data_quality,
    }
    if referenced_store is not None:
        focused_context["referenced_store"] = referenced_store
    provider_aliases = {}
    provider_context = _provider_safe_payload(focused_context, provider_aliases)
    prompt = _analyst_prompt(
        task=(
            "Trả lời HOÀN TOÀN bằng tiếng Việt như đang nói chuyện: 2-3 câu liền mạch, tự nhiên, dễ hiểu. "
            f"Số liệu của focus_items là {window_label} — nói đúng kỳ này (đừng nói 'tuần' nếu là ngày). "
            "Bám đúng selected_insight (1 shop hoặc 1 người). Lồng số liệu cụ thể (đơn từ video, video, lượt xem, account) "
            "NGAY TRONG CÂU, rồi gợi ý ngắn nên làm gì. Nếu có referenced_store, dùng số liệu thật của shop đó. "
            "orders/video_orders là số đơn attributed từ video trong dữ liệu TikTok, KHÔNG phải tổng đơn của shop. "
            "Luôn gọi metric này là 'đơn từ video'; không được viết chung chung là 'đơn' hoặc 'đơn hàng'. "
            "Trong selected_insight, uploaded_videos/videos là VIDEO MỚI ĐĂNG trong kỳ; observed_videos chỉ là "
            "video được theo dõi trong snapshot. Không được nói observed_videos là số video đã đăng trong kỳ. "
            "KHÔNG dùng gạch đầu dòng, KHÔNG liệt kê tên sản phẩm dài, KHÔNG bịa số. "
            "Đặt TẤT CẢ vào trường 'answer'; để 'reasons', 'top_items', 'next_actions' rỗng."
        ),
        schema=PANEL_JSON_SCHEMA,
        context=provider_context,
    )
    payload, source = _call_ai_json(
        prompt,
        fallback,
        max_tokens=1800,
        allow_text_fallback=True,
    )
    if source != "local":
        payload = _restore_provider_aliases(payload, provider_aliases)
    payload = _normalize_panel_payload(payload, fallback)
    # Giữ dạng "1 đoạn nói": chỉ hiện answer, bỏ các khối rời cho gọn.
    payload["title"] = ""
    payload["reasons"] = []
    payload["top_items"] = []
    payload["next_actions"] = []
    payload["source"] = source
    payload["data_quality"] = data_quality
    return payload

def _chat_general_ai(message, intent):
    fallback = _general_chat_fallback(message, intent)
    prompt = _general_chat_prompt(message, fallback)
    payload, source = _call_ai_json(
        prompt,
        fallback,
        system_prompt=GENERAL_CHAT_SYSTEM_PROMPT,
        temperature=0.6,
        max_tokens=700,
        allow_text_fallback=True,
    )
    payload = _normalize_panel_payload(payload, fallback)
    payload["source"] = source
    payload["analysis_mode"] = "general_chat"
    payload["data_quality"] = {}
    return payload


def _known_people_context(db):
    try:
        rows = db.execute(text("""
            WITH max_day AS (
                SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
            )
            SELECT DISTINCT user_name, creator_name
            FROM tiktok_videos, max_day
            WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '44 days'
              AND (
                (user_name IS NOT NULL AND TRIM(user_name) <> '')
                OR (creator_name IS NOT NULL AND TRIM(creator_name) <> '')
              )
            ORDER BY user_name, creator_name
            LIMIT 2000
        """)).fetchall()
    except Exception as exc:
        logging.warning("known_people_context failed: %s", exc)
        return {"sellers": [], "creators": []}

    sellers, creators = set(), set()
    for row in rows:
        mapping = row._mapping
        if mapping.get("user_name"):
            sellers.add(str(mapping.get("user_name")))
        if mapping.get("creator_name"):
            creators.add(str(mapping.get("creator_name")))
    return {"sellers": sorted(sellers), "creators": sorted(creators)}


def _light_chat_context(db):
    """Context NHẸ cho chat: chỉ SQL aggregate (KHÔNG ML/anomaly) -> nhanh.
    Đủ trả lời phần lớn câu hỏi: shop/người mạnh-yếu, ai sở hữu shop nào, sản phẩm có đơn từ video."""
    people = _known_people_context(db)
    return {
        "store_stats_7d": _store_stats(db),
        "seller_stats_7d": _seller_stats(db),
        "shop_seller_map": _all_shops_from_table(db),   # {tên shop: tên người bán sở hữu}
        "top_products_14d": _product_order_stats(db)[:20],
        "known_sellers": people.get("sellers") or [],
        "known_creators": people.get("creators") or [],
        "data_quality": _light_data_quality(db),
    }


def _scoped_chat_context(ctx, user_name=None):
    if not user_name:
        return ctx
    scoped = dict(ctx or {})
    scoped["store_stats_7d"] = [
        row for row in (ctx.get("store_stats_7d") or [])
        if row.get("user_name") == user_name
    ]
    scoped["seller_stats_7d"] = [
        row for row in (ctx.get("seller_stats_7d") or [])
        if row.get("user_name") == user_name
    ]
    scoped["shop_seller_map"] = {
        shop: owner
        for shop, owner in (ctx.get("shop_seller_map") or {}).items()
        if owner == user_name
    }
    scoped["top_products_14d"] = [
        row for row in (ctx.get("top_products_14d") or [])
        if row.get("user_name") == user_name
    ]
    scoped["known_sellers"] = [user_name]
    scoped["known_creators"] = sorted({
        row.get("creator_name")
        for row in scoped["top_products_14d"]
        if row.get("creator_name")
    })
    return scoped


def _mentioned_shop_from_message(message, shop_map, stores=None):
    """Find a referenced shop/store code in a natural-language message."""
    msg_key = _message_key(message)
    if not msg_key:
        return None

    candidates = []
    seen = set()
    for shop_name in (shop_map or {}).keys():
        if shop_name and shop_name not in seen:
            candidates.append(str(shop_name))
            seen.add(shop_name)
    for store in stores or []:
        shop_name = store.get("shop_name") if isinstance(store, dict) else None
        if shop_name and shop_name not in seen:
            candidates.append(str(shop_name))
            seen.add(shop_name)

    matches = []
    for shop_name in candidates:
        key = _message_key(shop_name).strip()
        if len(key) < 2:
            continue
        if _has_phrase(msg_key, key) or (len(key) >= 4 and key in msg_key):
            matches.append((len(key), shop_name))

    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


def _store_stats_for_shop(stores, shop_name):
    target = _message_key(shop_name)
    for store in stores or []:
        if _message_key(store.get("shop_name")) == target:
            return store
    return {}


_SHOP_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,6}\d{2,6})(?![A-Za-z0-9])")


def _candidate_shop_code_from_message(message):
    match = _SHOP_CODE_RE.search(str(message or ""))
    return match.group(1).upper() if match else None


def _mentioned_seller_from_message(message, ctx):
    msg_key = _message_key(message)
    if not msg_key:
        return None

    shop_map = ctx.get("shop_seller_map") or {}
    sellers = ctx.get("seller_stats_7d") or []
    names = {n for n in shop_map.values() if n} | {
        s.get("user_name") for s in sellers if isinstance(s, dict) and s.get("user_name")
    } | {n for n in (ctx.get("known_sellers") or []) if n}
    matches = []
    for name in names:
        key = _message_key(name).strip()
        if len(key) >= 2 and (_has_phrase(msg_key, key) or (len(key) >= 4 and key in msg_key)):
            matches.append((len(key), name))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


def _mentioned_creator_from_message(message, ctx):
    """Find a creator name mentioned in the message using top_products_14d as name source."""
    msg_key = _message_key(message)
    if not msg_key:
        return None
    products = ctx.get("top_products_14d") or []
    seen = set()
    matches = []
    for name in (ctx.get("known_creators") or []):
        if not name or name in seen:
            continue
        seen.add(name)
        key = _message_key(name).strip()
        if len(key) >= 2 and (_has_phrase(msg_key, key) or (len(key) >= 4 and key in msg_key)):
            matches.append((len(key), name))
    for p in products:
        if not isinstance(p, dict):
            continue
        name = p.get("creator_name")
        if not name or name in seen:
            continue
        seen.add(name)
        key = _message_key(name).strip()
        if len(key) >= 2 and (_has_phrase(msg_key, key) or (len(key) >= 4 and key in msg_key)):
            matches.append((len(key), name))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


def _message_uses_shop_reference(message):
    msg_key = _message_key(message)
    return _has_any(msg_key, [
        "shop nay", "store nay", "cua hang nay",
        "shop do", "store do", "cua hang do",
        "shop kia", "store kia", "cua hang kia",
    ])


def _message_uses_seller_reference(message):
    msg_key = _message_key(message)
    return _has_any(msg_key, [
        "nguoi nay", "nguoi ban nay", "seller nay", "user nay",
        "nguoi do", "nguoi ban do", "seller do", "user do",
    ])


def _top_store_by_orders(stores):
    rows = [s for s in (stores or []) if isinstance(s, dict)]
    return max(rows, key=lambda s: (s.get("orders") or 0, s.get("sold") or 0, s.get("videos") or 0), default=None)


def _top_seller_by_orders(sellers):
    rows = [s for s in (sellers or []) if isinstance(s, dict)]
    return max(rows, key=lambda s: (s.get("orders") or 0, s.get("videos") or 0), default=None)


def _chat_metric_hint(message):
    msg_key = _message_key(message)
    if _has_any(msg_key, ["view", "views", "vv", "luot xem", "reach", "traffic", "tuong tac"]):
        return "views"
    if _has_any(msg_key, [
        "don", "don hang", "orders", "order", "ra don", "keo don", "an don",
        "chot don", "ra tien", "ban chay", "chay don", "co sale", "ra sale",
    ]):
        return "orders"
    if _has_any(msg_key, ["sold", "ban ra", "san pham ban ra"]):
        return "sold"
    if _has_any(msg_key, ["video", "so video"]):
        return "videos"
    if _has_any(msg_key, ["chuyen doi", "conversion", "cvr", "ra don yeu", "it don"]):
        return "conversion"
    return None


def _chat_wants_video(message):
    msg_key = _message_key(message)
    return _has_any(msg_key, ["video", "clip", "content", "post", "bai dang", "bai nao"]) or bool(
        re.search(r"(?<!\d)\d{10,}(?!\d)", msg_key)
    )


def _chat_wants_product(message):
    msg_key = _message_key(message)
    return _has_any(msg_key, [
        "san pham", "sp", "mat hang", "hang hoa", "product", "sku",
        "mau nao", "ma nao", "item", "listing", "con nao", "hang nao",
        "ao nao", "tee nao", "cai nao", "mau nao keo", "con nao keo",
    ])


def _chat_wants_operational_ranking(message):
    msg_key = _message_key(message)
    return _has_any(msg_key, [
        "manh nhat", "tot nhat", "cao nhat", "nhieu nhat", "top", "xep hang",
        "ngon nhat", "on nhat", "dang ngon", "dang on", "chay nhat",
        "keo don", "keo tot", "ra tien", "ban chay", "chay don",
    ])


def _chat_wants_entity_summary(message):
    msg_key = _message_key(message)
    return _has_any(msg_key, [
        "dang sao", "the nao", "nhu the nao", "tinh hinh", "hieu suat",
        "on khong", "co on", "khoe khong", "yeu khong", "bao cao",
        "review", "phan tich", "check",
    ])


def _chat_date_range_hint(message):
    msg_key = _message_key(message)
    if _has_any(msg_key, ["hom nay", "today", "1 ngay", "hom gan nhat", "ngay gan nhat", "ngay hom nay"]):
        return "1 ngay gan nhat"
    if _has_any(msg_key, ["14 ngay", "2 tuan"]):
        return "14 ngay gan nhat"
    if _has_any(msg_key, ["30 ngay", "1 thang"]):
        return "30 ngay gan nhat"
    if _has_any(msg_key, ["7 ngay", "tuan nay", "gan nhat"]):
        return "7 ngay gan nhat"
    return None


def _needs_drill(message):
    """True khi câu hỏi liên quan đến video / sản phẩm cụ thể — cần gọi report_drilldown."""
    msg_key = _message_key(message)
    return _chat_wants_video(message) or _chat_wants_product(message) or _has_any(msg_key, [
        "video", "clip", "san pham", "sp", "mat hang", "hang hoa",
        "top san pham", "top video", "ban duoc gi", "ban nhieu",
        "ctr", "ctor", "vfr", "chuyen doi", "ti le click", "ti le chuyen",
        "click through", "video finish", "xem het",
        "mau nao", "ma nao", "con nao", "hang nao", "item nao", "listing nao",
        "keo don", "an don", "chot don", "ra tien", "ban chay", "chay don",
    ])


def _chat_scope_where(resolved_context, alias="t"):
    where, params = [], {}
    shop_name = resolved_context.get("resolved_shop_code")
    creator_name = resolved_context.get("explicit_creator_name")
    seller_name = resolved_context.get("resolved_seller_name")
    if shop_name:
        where.append(f"{alias}.shop_name = :scope_shop_name")
        params["scope_shop_name"] = shop_name
    if creator_name:
        where.append(f"{alias}.creator_name = :scope_creator_name")
        params["scope_creator_name"] = creator_name
    if seller_name:
        where.append(f"{alias}.user_name = :scope_seller_name")
        params["scope_seller_name"] = seller_name
    return ((" AND " + " AND ".join(where)) if where else ""), params


def _safe_query_records(db, sql, params=None, label="chat_tool"):
    try:
        rows = db.execute(text(sql), params or {}).fetchall()
        return _records(rows)
    except Exception as exc:
        logging.warning("%s failed: %s", label, exc)
        return []


def _selected_alert_types(message, intent):
    features = intent.get("features") or {}
    alert_types = list(features.get("alert_types") or [])
    msg_key = _message_key(message)
    if alert_types:
        return alert_types
    if _has_any(msg_key, ["bung view", "view bung", "dang bung view", "tang view dot bien", "view tang dot bien", "view tang manh", "dang hot", "video hot", "viral", "no view", "co tin hieu"]):
        return ["view_breakout"]
    if _has_any(msg_key, ["don", "don hang", "sale", "doanh so", "doanh thu", "ra tien"]) and _has_any(msg_key, ["yeu", "kem", "cham", "xau", "te", "giam", "mat", "toang", "xit", "het"]):
        return ["order_collapse"]
    if _has_any(msg_key, ["kenh", "account"]) and _has_any(msg_key, ["view", "reach", "tuong tac", "traffic"]) and _has_any(msg_key, ["yeu", "kem", "xau", "te", "giam", "mat", "flop", "fail", "chet", "toang", "xit"]):
        return ["account_stagnant", "account_overdue", "video_crash"]
    if _has_any(msg_key, ["view", "reach", "tuong tac", "traffic"]) and _has_any(msg_key, ["yeu", "kem", "xau", "te", "giam", "mat", "flop", "fail", "toang", "xit"]):
        return ["video_crash", "account_stagnant"]
    if _has_any(msg_key, ["xau nhat", "te nhat", "yeu nhat", "co gi la", "co gi sai sai", "check giup", "kiem tra giup", "hom nay xem gi", "hom nay can xem gi", "uu tien xu ly gi", "xem gi truoc", "uu tien cai nao", "soi gi truoc", "can soi gi"]):
        return [
            "order_collapse",
            "video_crash",
            "high_view_no_sold",
            "account_stagnant",
            "account_overdue",
            "view_breakout",
        ]
    if features.get("asks_alerts") or _has_any(msg_key, ALERT_GENERIC_HINTS):
        return [
            "video_crash",
            "order_collapse",
            "high_view_no_sold",
            "account_stagnant",
            "account_overdue",
            "view_breakout",
        ]
    return []


def _needs_alert_context(message, intent):
    return bool(_selected_alert_types(message, intent))


def _chat_video_crash_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        daily AS (
            SELECT
                t.user_name,
                t.shop_name,
                t.creator_name,
                t.product,
                t.video_id,
                MIN(CAST(t.time AS DATE)) AS post_date,
                CAST(t.report_date AS DATE) AS report_date,
                COALESCE(SUM(t.vv), 0) AS daily_views,
                COALESCE(SUM(t.orders), 0) AS daily_orders,
                COALESCE(SUM(t.video_items_sold), 0) AS daily_sold,
                AVG(t.click_through_rate) AS avg_ctr,
                AVG(t.video_finish_rate) AS avg_vfr,
                AVG(t.click_to_order_rate) AS avg_ctor
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '14 days'
              AND t.video_id IS NOT NULL{cond}
            GROUP BY t.user_name, t.shop_name, t.creator_name, t.product, t.video_id, CAST(t.report_date AS DATE)
        ),
        latest AS (
            SELECT DISTINCT ON (video_id) *
            FROM daily
            WHERE daily_views > 0
            ORDER BY video_id, report_date DESC
        ),
        prior_peak AS (
            SELECT d.video_id, MAX(d.daily_views) AS peak_views
            FROM daily d
            JOIN latest l ON d.video_id = l.video_id
            WHERE d.report_date < l.report_date
            GROUP BY d.video_id
        ),
        peak_rows AS (
            SELECT DISTINCT ON (d.video_id)
                d.video_id,
                d.report_date AS peak_date,
                d.daily_views AS peak_views
            FROM daily d
            JOIN prior_peak p
              ON d.video_id = p.video_id AND d.daily_views = p.peak_views
            ORDER BY d.video_id, d.report_date DESC
        )
        SELECT
            l.user_name,
            l.shop_name,
            l.creator_name,
            l.product,
            l.video_id,
            l.post_date,
            l.report_date AS latest_report_date,
            l.daily_views AS latest_daily_views,
            l.daily_orders AS latest_daily_orders,
            l.daily_sold AS latest_daily_sold,
            l.avg_ctr,
            l.avg_vfr,
            l.avg_ctor,
            p.peak_views,
            p.peak_date,
            ROUND((1 - (l.daily_views::numeric / NULLIF(p.peak_views, 0))) * 100, 1) AS drop_pct
        FROM latest l
        JOIN peak_rows p ON l.video_id = p.video_id
        JOIN max_day ON TRUE
        WHERE l.report_date >= max_day.d - INTERVAL '1 day'
          AND p.peak_views >= 500
          AND l.daily_views <= p.peak_views * 0.35
        ORDER BY (p.peak_views - l.daily_views) DESC, p.peak_views DESC
        LIMIT :limit
    """, params, "chat_video_crash")


def _chat_product_order_drop_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        daily AS (
            SELECT
                t.user_name,
                t.shop_name,
                t.creator_name,
                t.product,
                CAST(t.report_date AS DATE) AS report_date,
                COUNT(DISTINCT t.video_id) AS videos,
                COALESCE(SUM(t.vv), 0) AS daily_views,
                COALESCE(SUM(t.orders), 0) AS daily_orders,
                COALESCE(SUM(t.video_items_sold), 0) AS daily_sold
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '14 days'
              AND t.product IS NOT NULL
              AND TRIM(t.product) <> ''{cond}
            GROUP BY t.user_name, t.shop_name, t.creator_name, t.product, CAST(t.report_date AS DATE)
        ),
        latest AS (
            SELECT DISTINCT ON (user_name, shop_name, creator_name, product) *
            FROM daily
            ORDER BY user_name, shop_name, creator_name, product, report_date DESC
        ),
        prior_peak AS (
            SELECT
                d.user_name,
                d.shop_name,
                d.creator_name,
                d.product,
                MAX(d.daily_orders) AS peak_orders
            FROM daily d
            JOIN latest l
              ON d.user_name = l.user_name
             AND d.shop_name = l.shop_name
             AND d.creator_name = l.creator_name
             AND d.product = l.product
            WHERE d.report_date < l.report_date
            GROUP BY d.user_name, d.shop_name, d.creator_name, d.product
        ),
        peak_rows AS (
            SELECT DISTINCT ON (d.user_name, d.shop_name, d.creator_name, d.product)
                d.user_name,
                d.shop_name,
                d.creator_name,
                d.product,
                d.report_date AS peak_date,
                d.daily_orders AS peak_orders
            FROM daily d
            JOIN prior_peak p
              ON d.user_name = p.user_name
             AND d.shop_name = p.shop_name
             AND d.creator_name = p.creator_name
             AND d.product = p.product
             AND d.daily_orders = p.peak_orders
            ORDER BY d.user_name, d.shop_name, d.creator_name, d.product, d.report_date DESC
        )
        SELECT
            l.user_name,
            l.shop_name,
            l.creator_name,
            l.product,
            l.report_date AS latest_report_date,
            l.videos,
            l.daily_views AS latest_daily_views,
            l.daily_orders AS latest_daily_orders,
            l.daily_sold AS latest_daily_sold,
            p.peak_orders,
            p.peak_date,
            ROUND((1 - (l.daily_orders::numeric / NULLIF(p.peak_orders, 0))) * 100, 1) AS drop_pct
        FROM latest l
        JOIN peak_rows p
          ON l.user_name = p.user_name
         AND l.shop_name = p.shop_name
         AND l.creator_name = p.creator_name
         AND l.product = p.product
        JOIN max_day ON TRUE
        WHERE l.report_date >= max_day.d - INTERVAL '1 day'
          AND p.peak_orders >= 5
          AND l.daily_orders <= p.peak_orders * 0.35
        ORDER BY (p.peak_orders - l.daily_orders) DESC, p.peak_orders DESC
        LIMIT :limit
    """, params, "chat_product_order_drop")


def _chat_store_order_drop_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        daily AS (
            SELECT
                t.user_name,
                t.shop_name,
                CAST(t.report_date AS DATE) AS report_date,
                COUNT(DISTINCT t.creator_name) AS creators,
                COUNT(DISTINCT t.video_id) AS videos,
                COALESCE(SUM(t.vv), 0) AS daily_views,
                COALESCE(SUM(t.orders), 0) AS daily_orders,
                COALESCE(SUM(t.video_items_sold), 0) AS daily_sold
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '14 days'
              AND t.shop_name IS NOT NULL
              AND TRIM(t.shop_name) <> ''{cond}
            GROUP BY t.user_name, t.shop_name, CAST(t.report_date AS DATE)
        ),
        latest AS (
            SELECT DISTINCT ON (user_name, shop_name) *
            FROM daily
            ORDER BY user_name, shop_name, report_date DESC
        ),
        prior_peak AS (
            SELECT
                d.user_name,
                d.shop_name,
                MAX(d.daily_orders) AS peak_orders
            FROM daily d
            JOIN latest l
              ON d.user_name = l.user_name
             AND d.shop_name = l.shop_name
            WHERE d.report_date < l.report_date
            GROUP BY d.user_name, d.shop_name
        ),
        peak_rows AS (
            SELECT DISTINCT ON (d.user_name, d.shop_name)
                d.user_name,
                d.shop_name,
                d.report_date AS peak_date,
                d.daily_orders AS peak_orders
            FROM daily d
            JOIN prior_peak p
              ON d.user_name = p.user_name
             AND d.shop_name = p.shop_name
             AND d.daily_orders = p.peak_orders
            ORDER BY d.user_name, d.shop_name, d.report_date DESC
        )
        SELECT
            l.user_name,
            l.shop_name,
            l.report_date AS latest_report_date,
            l.creators,
            l.videos,
            l.daily_views AS latest_daily_views,
            l.daily_orders AS latest_daily_orders,
            l.daily_sold AS latest_daily_sold,
            p.peak_orders,
            p.peak_date,
            ROUND((1 - (l.daily_orders::numeric / NULLIF(p.peak_orders, 0))) * 100, 1) AS drop_pct
        FROM latest l
        JOIN peak_rows p
          ON l.user_name = p.user_name
         AND l.shop_name = p.shop_name
        JOIN max_day ON TRUE
        WHERE l.report_date >= max_day.d - INTERVAL '1 day'
          AND p.peak_orders >= 5
          AND l.daily_orders <= p.peak_orders * 0.35
        ORDER BY (p.peak_orders - l.daily_orders) DESC, p.peak_orders DESC
        LIMIT :limit
    """, params, "chat_store_order_drop")


def _chat_view_breakout_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        daily AS (
            SELECT
                t.user_name,
                t.shop_name,
                t.creator_name,
                t.product,
                t.video_id,
                CAST(t.report_date AS DATE) AS report_date,
                COALESCE(SUM(t.vv), 0) AS daily_views,
                COALESCE(SUM(t.orders), 0) AS daily_orders,
                COALESCE(SUM(t.video_items_sold), 0) AS daily_sold
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '14 days'
              AND t.video_id IS NOT NULL{cond}
            GROUP BY t.user_name, t.shop_name, t.creator_name, t.product, t.video_id, CAST(t.report_date AS DATE)
        ),
        latest AS (
            SELECT DISTINCT ON (video_id) *
            FROM daily
            WHERE daily_views > 0
            ORDER BY video_id, report_date DESC
        ),
        prior_avg AS (
            SELECT d.video_id, AVG(d.daily_views) AS avg_prior_views
            FROM daily d
            JOIN latest l ON d.video_id = l.video_id
            WHERE d.report_date < l.report_date
            GROUP BY d.video_id
        )
        SELECT
            l.user_name,
            l.shop_name,
            l.creator_name,
            l.product,
            l.video_id,
            l.report_date AS latest_report_date,
            l.daily_views AS latest_daily_views,
            l.daily_orders AS latest_daily_orders,
            l.daily_sold AS latest_daily_sold,
            ROUND(p.avg_prior_views::numeric, 1) AS avg_prior_views,
            ROUND((l.daily_views::numeric / NULLIF(p.avg_prior_views, 0)), 1) AS multiplier
        FROM latest l
        JOIN prior_avg p ON l.video_id = p.video_id
        JOIN max_day ON TRUE
        WHERE l.report_date >= max_day.d - INTERVAL '1 day'
          AND l.daily_views >= 1000
          AND p.avg_prior_views > 0
          AND l.daily_views >= p.avg_prior_views * 3
        ORDER BY l.daily_views DESC
        LIMIT :limit
    """, params, "chat_view_breakout")


def _chat_high_view_no_order_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        )
        SELECT
            t.user_name,
            t.shop_name,
            t.creator_name,
            t.product,
            COUNT(DISTINCT t.video_id) AS videos,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_sold,
            MAX(CAST(t.report_date AS DATE)) AS latest_report_date
        FROM tiktok_videos t, max_day
        WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '13 days'
          AND t.product IS NOT NULL
          AND TRIM(t.product) <> ''{cond}
        GROUP BY t.user_name, t.shop_name, t.creator_name, t.product
        HAVING COALESCE(SUM(t.vv), 0) >= 5000
           AND COALESCE(SUM(t.orders), 0) = 0
           AND COALESCE(SUM(t.video_items_sold), 0) = 0
        ORDER BY total_views DESC
        LIMIT :limit
    """, params, "chat_high_view_no_order")


def _chat_account_overdue_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        latest AS (
            SELECT
                t.user_name,
                t.shop_name,
                t.creator_name,
                MAX(CAST(t.report_date AS DATE)) AS last_seen
            FROM tiktok_videos t
            WHERE t.creator_name IS NOT NULL{cond}
            GROUP BY t.user_name, t.shop_name, t.creator_name
        )
        SELECT
            l.user_name,
            l.shop_name,
            l.creator_name,
            l.last_seen,
            (max_day.d - l.last_seen) AS days_overdue,
            max_day.d AS latest_report_date
        FROM latest l, max_day
        WHERE (max_day.d - l.last_seen) >= 3
        ORDER BY days_overdue DESC, l.creator_name
        LIMIT :limit
    """, params, "chat_account_overdue")


def _chat_account_stagnant_rows(db, resolved_context, limit=5):
    cond, params = _chat_scope_where(resolved_context)
    params["limit"] = int(limit)
    return _safe_query_records(db, f"""
        WITH max_day AS (
            SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos
        ),
        daily AS (
            SELECT
                t.user_name,
                t.shop_name,
                t.creator_name,
                CAST(t.report_date AS DATE) AS report_date,
                COALESCE(SUM(t.vv), 0) AS daily_views,
                COUNT(DISTINCT t.video_id) AS videos
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '29 days'
              AND t.creator_name IS NOT NULL{cond}
            GROUP BY t.user_name, t.shop_name, t.creator_name, CAST(t.report_date AS DATE)
        ),
        scored AS (
            SELECT
                d.user_name,
                d.shop_name,
                d.creator_name,
                MAX(d.report_date) AS latest_report_date,
                SUM(CASE WHEN d.report_date >= max_day.d - INTERVAL '6 days' THEN d.daily_views ELSE 0 END) AS recent_views,
                AVG(CASE WHEN d.report_date >= max_day.d - INTERVAL '6 days' THEN d.daily_views END) AS recent_avg_views,
                AVG(CASE WHEN d.report_date < max_day.d - INTERVAL '6 days' THEN d.daily_views END) AS baseline_avg_views,
                SUM(CASE WHEN d.report_date >= max_day.d - INTERVAL '6 days' THEN d.videos ELSE 0 END) AS recent_videos,
                COUNT(CASE WHEN d.report_date >= max_day.d - INTERVAL '6 days' THEN 1 END) AS recent_days
            FROM daily d, max_day
            GROUP BY d.user_name, d.shop_name, d.creator_name
        )
        SELECT
            user_name,
            shop_name,
            creator_name,
            latest_report_date,
            recent_days,
            recent_videos,
            ROUND(recent_views::numeric, 0) AS recent_views,
            ROUND(recent_avg_views::numeric, 1) AS recent_avg_views,
            ROUND(baseline_avg_views::numeric, 1) AS baseline_avg_views,
            ROUND((1 - (recent_avg_views::numeric / NULLIF(baseline_avg_views, 0))) * 100, 1) AS drop_pct
        FROM scored
        WHERE recent_days >= 3
          AND baseline_avg_views >= 200
          AND recent_avg_views <= GREATEST(200, baseline_avg_views * 0.15)
        ORDER BY (baseline_avg_views - recent_avg_views) DESC, baseline_avg_views DESC
        LIMIT :limit
    """, params, "chat_account_stagnant")


def _chat_alert_context(db, message, resolved_context, limit=5):
    intent = {"features": resolved_context.get("intent_features") or {}}
    alert_types = _selected_alert_types(message, intent)
    if not alert_types:
        return None

    data_quality = _light_data_quality(db)
    payload = {
        "data_quality": data_quality,
        "selected_alert_types": alert_types,
        "definitions": {
            "video_crash": "Video co latest daily view <= 35% dinh view trong 14 ngay, dinh >= 500 view.",
            "order_collapse": "Don hang/san pham ban ra ngay moi nhat giam <= 35% so voi dinh gan day.",
            "view_breakout": "Video ngay moi nhat >= 3x trung binh gan day va >= 1,000 view.",
            "high_view_no_sold": "San pham 14 ngay >= 5,000 view nhung 0 don va 0 sold.",
            "account_stagnant": "Account recent average view thap hon nhieu so voi baseline gan day.",
            "account_overdue": "Account khong co report moi tu 3 ngay tro len.",
        },
    }
    if "video_crash" in alert_types:
        payload["video_crash"] = _chat_video_crash_rows(db, resolved_context, limit=limit)
    if "order_collapse" in alert_types:
        payload["store_order_drop"] = _chat_store_order_drop_rows(db, resolved_context, limit=limit)
        payload["product_order_drop"] = _chat_product_order_drop_rows(db, resolved_context, limit=limit)
    if "view_breakout" in alert_types:
        payload["view_breakout"] = _chat_view_breakout_rows(db, resolved_context, limit=limit)
    if "high_view_no_sold" in alert_types:
        payload["high_view_no_order"] = _chat_high_view_no_order_rows(db, resolved_context, limit=limit)
    if "account_stagnant" in alert_types:
        payload["account_stagnant"] = _chat_account_stagnant_rows(db, resolved_context, limit=limit)
    if "account_overdue" in alert_types:
        payload["account_overdue"] = _chat_account_overdue_rows(db, resolved_context, limit=limit)

    has_rows = any(isinstance(value, list) and value for value in payload.values())
    return payload if has_rows else None


def _short_product(value, limit=82):
    text_value = str(value or "").strip()
    if len(text_value) <= limit:
        return text_value
    return text_value[:limit - 1].rstrip() + "..."


def _entity_context(row):
    parts = []
    seller = row.get("user_name") or row.get("seller")
    creator = row.get("creator_name")
    shop = row.get("shop_name")
    if seller:
        parts.append(f"seller {seller}")
    if creator:
        parts.append(f"account {creator}")
    if shop:
        parts.append(f"shop {shop}")
    return ", ".join(parts)


def _product_context(row):
    product = _short_product(row.get("product"), limit=96)
    return f", sản phẩm '{product}'" if product else ""


def _full_context(row):
    text_parts = []
    entity = _entity_context(row)
    product = _short_product(row.get("product"), limit=96)
    if entity:
        text_parts.append(entity)
    if product:
        text_parts.append(f"sản phẩm '{product}'")
    return ", ".join(text_parts)


def _fmt_int(value):
    try:
        return f"{int(float(value or 0)):,}"
    except Exception:
        return str(value or 0)


def _fmt_pct(value):
    try:
        return f"{float(value):.1f}%"
    except Exception:
        return str(value or "")


_ALERT_KIND_ORDER = (
    "store_order_drop",
    "video_crash",
    "product_order_drop",
    "high_view_no_order",
    "account_stagnant",
    "account_overdue",
    "view_breakout",
)

_ALERT_KIND_LABELS = {
    "store_order_drop": "Shop tụt đơn",
    "video_crash": "Video tụt view",
    "product_order_drop": "Sản phẩm tụt đơn",
    "high_view_no_order": "View cao chưa có đơn từ video",
    "account_stagnant": "Account đứng/chết view",
    "account_overdue": "Account chưa cập nhật",
    "view_breakout": "Video bùng view",
}


def _is_generic_alert_question(message):
    msg_key = _message_key(message)
    generic = _has_any(msg_key, [
        "co gi la", "co gi la khong", "co gi sai sai", "co gi bat thuong",
        "check giup", "kiem tra giup", "xau nhat", "te nhat", "yeu nhat",
        "cai nao xau", "con nao xau", "cai nao can xu ly", "con nao can xu ly",
        "hom nay xem gi", "hom nay can xem gi", "uu tien xu ly gi",
    ])
    specific_entity = _has_any(msg_key, ["video", "clip", "shop", "store", "san pham", "sp", "account", "kenh"])
    return bool(generic and not specific_entity)


def _generic_alert_categories(alert_ctx):
    categories = []
    for kind in _ALERT_KIND_ORDER:
        rows = alert_ctx.get(kind) or []
        if rows:
            categories.append({
                "kind": kind,
                "label": _ALERT_KIND_LABELS.get(kind, kind),
                "row": rows[0],
            })
    return categories


def _generic_alert_answer(alert_ctx):
    categories = _generic_alert_categories(alert_ctx or {})
    dq = (alert_ctx or {}).get("data_quality") or {}
    latest = dq.get("latest_report_date")
    latest_note = f"Dữ liệu mới nhất: {latest}. " if latest else ""
    if not categories:
        return latest_note + "Mình chưa thấy tín hiệu lạ rõ trong cửa sổ dữ liệu hiện tại."

    top = categories[0]
    item_name = _alert_item_name(top["kind"], top["row"])
    item_value = _alert_item_value(top["kind"], top["row"])
    return (
        latest_note +
        f"Mình thấy {len(categories)} nhóm tín hiệu đáng chú ý. Nặng nhất hiện là "
        f"{top['label'].lower()}: {item_name} ({item_value})."
    )


def _alert_rows_for_message(message, alert_ctx):
    msg_key = _message_key(message)
    if _has_any(msg_key, ["view cao khong don", "view cao khong ra don", "nhieu view khong don", "khong ra don du view", "view ao", "view rac", "nhieu view ma ban kem", "khong chot don", "khong chuyen doi"]):
        return "high_view_no_order", alert_ctx.get("high_view_no_order") or []
    if _has_any(msg_key, ["bung no", "bung view", "view bung", "dot bien", "tang dot bien", "tang view dot bien", "view tang dot bien", "vot len", "breakout", "dang hot", "video hot", "view len", "len view"]):
        return "view_breakout", alert_ctx.get("view_breakout") or []
    if (
        _has_any(msg_key, ["chet view", "view chet", "dung view", "khong len view", "view yeu", "bop view", "flop kenh", "kenh flop", "account flop", "kenh yeu"])
        or (_has_any(msg_key, ["kenh", "account"]) and _has_any(msg_key, ["view", "reach", "tuong tac"]) and _has_any(msg_key, ["yeu", "kem", "xau", "te", "giam", "mat", "flop", "fail", "chet"]))
    ):
        return "account_stagnant", alert_ctx.get("account_stagnant") or []
    if _has_any(msg_key, ["ngung upload", "ngung cap nhat", "qua han upload", "bo account", "khong upload", "mat tich", "quen upload", "account im", "kenh im", "khong co report"]):
        return "account_overdue", alert_ctx.get("account_overdue") or []
    if (
        _has_any(msg_key, ["tut don", "rot don", "sap don", "giam don", "mat don", "don yeu", "don dang yeu", "ban cham", "ban yeu", "ban kem", "sale drop", "doanh so giam", "doanh thu giam", "het don"])
        or (_has_any(msg_key, ["don", "don hang", "sale", "doanh so", "doanh thu"]) and _has_any(msg_key, ["yeu", "kem", "cham", "xau", "te", "giam", "mat"]))
    ):
        if _has_any(msg_key, ["shop", "store", "cua hang"]):
            return "store_order_drop", alert_ctx.get("store_order_drop") or []
        return "product_order_drop", alert_ctx.get("product_order_drop") or []
    if _has_any(msg_key, ["tut view", "rot view", "sut view", "crash", "giam view", "view giam", "mat view", "xuong view", "flop", "fail view", "video fail", "reach tut", "tuong tac giam"]):
        return "video_crash", alert_ctx.get("video_crash") or []
    if _has_any(msg_key, ["video", "clip"]) and _has_any(msg_key, ["xau", "te", "yeu", "flop", "fail", "chet"]):
        return "video_crash", alert_ctx.get("video_crash") or []
    if _has_any(msg_key, ["shop", "store", "cua hang"]) and _has_any(msg_key, ["xau", "te", "yeu", "fail", "kem"]):
        return "store_order_drop", alert_ctx.get("store_order_drop") or []

    for key in _ALERT_KIND_ORDER:
        rows = alert_ctx.get(key) or []
        if rows:
            return key, rows
    return None, []


def _alert_item_name(kind, row):
    if kind in {"video_crash", "view_breakout"}:
        suffix = _product_context(row)
        return f"Video {row.get('video_id')}{suffix}"
    if kind == "store_order_drop":
        return f"Shop {row.get('shop_name')}"
    if kind in {"account_stagnant", "account_overdue"}:
        return f"{row.get('creator_name')} / {row.get('shop_name')}"
    return _short_product(row.get("product") or row.get("shop_name") or row.get("creator_name"))


def _alert_item_value(kind, row):
    if kind == "video_crash":
        return f"-{_fmt_pct(row.get('drop_pct'))}: {_fmt_int(row.get('peak_views'))} -> {_fmt_int(row.get('latest_daily_views'))} view"
    if kind in {"store_order_drop", "product_order_drop"}:
        return f"-{_fmt_pct(row.get('drop_pct'))}: {_fmt_int(row.get('peak_orders'))} -> {_fmt_int(row.get('latest_daily_orders'))} don"
    if kind == "high_view_no_order":
        return f"{_fmt_int(row.get('total_views'))} view / 0 don"
    if kind == "view_breakout":
        return f"{_fmt_int(row.get('latest_daily_views'))} view, x{row.get('multiplier')}"
    if kind == "account_stagnant":
        return f"-{_fmt_pct(row.get('drop_pct'))}: TB {_fmt_int(row.get('baseline_avg_views'))} -> {_fmt_int(row.get('recent_avg_views'))} view/ngay"
    if kind == "account_overdue":
        return f"{_fmt_int(row.get('days_overdue'))} ngay chua cap nhat"
    return ""


def _local_alert_answer(message, alert_ctx):
    if _is_generic_alert_question(message):
        generic_answer = _generic_alert_answer(alert_ctx or {})
        if generic_answer:
            return generic_answer

    kind, rows = _alert_rows_for_message(message, alert_ctx or {})
    dq = (alert_ctx or {}).get("data_quality") or {}
    latest = dq.get("latest_report_date")
    latest_note = f"Dữ liệu mới nhất: {latest}. " if latest else ""
    if not rows:
        return latest_note + "Mình chưa thấy tín hiệu bất thường rõ cho câu hỏi này trong cửa sổ dữ liệu hiện tại."

    top = rows[0]
    if kind == "video_crash":
        return (
            latest_note +
            f"Video đang tụt view mạnh nhất là ID {top.get('video_id')} "
            f"({_full_context(top)}): từ đỉnh "
            f"{_fmt_int(top.get('peak_views'))} view/ngày ({top.get('peak_date')}) còn "
            f"{_fmt_int(top.get('latest_daily_views'))} view/ngày ({top.get('latest_report_date')}), "
            f"giảm {_fmt_pct(top.get('drop_pct'))}."
        )
    if kind == "store_order_drop":
        return (
            latest_note +
            f"Shop tụt đơn rõ nhất là {top.get('shop_name')}: từ đỉnh "
            f"{_fmt_int(top.get('peak_orders'))} đơn từ video/ngày ({top.get('peak_date')}) còn "
            f"{_fmt_int(top.get('latest_daily_orders'))} đơn từ video/ngày ({top.get('latest_report_date')}), "
            f"giảm {_fmt_pct(top.get('drop_pct'))}."
        )
    if kind == "product_order_drop":
        return (
            latest_note +
            f"Sản phẩm tụt đơn rõ nhất là '{_short_product(top.get('product'))}' "
            f"ở shop {top.get('shop_name')}: từ {_fmt_int(top.get('peak_orders'))} đơn từ video/ngày "
            f"({top.get('peak_date')}) còn {_fmt_int(top.get('latest_daily_orders'))} đơn từ video/ngày "
            f"({top.get('latest_report_date')}), giảm {_fmt_pct(top.get('drop_pct'))}."
        )
    if kind == "high_view_no_order":
        return (
            latest_note +
            f"Sản phẩm nhiều view nhưng chưa có đơn từ video nổi bật là '{_short_product(top.get('product'))}' "
            f"ở shop {top.get('shop_name')}: {_fmt_int(top.get('total_views'))} view trong 14 ngày, "
            "0 đơn và 0 sản phẩm bán ra."
        )
    if kind == "view_breakout":
        return (
            latest_note +
            f"Video đang bùng view là ID {top.get('video_id')} ({_full_context(top)}): "
            f"{_fmt_int(top.get('latest_daily_views'))} view/ngày, khoảng x{top.get('multiplier')} "
            "so với trung bình gần đây."
        )
    if kind == "account_stagnant":
        return (
            latest_note +
            f"Account đang đứng/chết view rõ nhất là {top.get('creator_name')} / shop {top.get('shop_name')}: "
            f"trung bình gần đây còn {_fmt_int(top.get('recent_avg_views'))} view/ngày, "
            f"trước đó khoảng {_fmt_int(top.get('baseline_avg_views'))} view/ngày, "
            f"giảm {_fmt_pct(top.get('drop_pct'))}."
        )
    if kind == "account_overdue":
        return (
            latest_note +
            f"Account cần kiểm tra cập nhật là {top.get('creator_name')} / shop {top.get('shop_name')}: "
            f"{_fmt_int(top.get('days_overdue'))} ngày chưa có report mới, lần cuối {top.get('last_seen')}."
        )
    return latest_note + "Mình đã tìm thấy tín hiệu bất thường, bạn hỏi cụ thể video, shop, sản phẩm hay account để mình khoanh đúng hơn."


def _alert_chat_payload(message, ctx, resolved_context):
    alert_ctx = ctx.get("alert_drilldown") or {}
    if _is_generic_alert_question(message):
        categories = _generic_alert_categories(alert_ctx)
        if categories:
            return {
                "title": "",
                "answer": _generic_alert_answer(alert_ctx),
                "reasons": [],
                "top_items": [
                    {
                        "name": f"{item['label']}: {_alert_item_name(item['kind'], item['row'])}",
                        "value": _alert_item_value(item["kind"], item["row"]),
                    }
                    for item in categories[:5]
                ],
                "next_actions": [],
                "suggestions": [
                    "Video nào đang tụt view?",
                    "Shop nào đang tụt đơn?",
                    "Sản phẩm nào view cao nhưng chưa có đơn từ video?",
                ],
                "source": "orcas-readonly-tools",
                "analysis_mode": "read_only_alert_drilldown",
                "data_quality": ctx.get("data_quality") or alert_ctx.get("data_quality"),
            }

    kind, rows = _alert_rows_for_message(message, alert_ctx)
    if not rows:
        return None

    top_items = [
        {"name": _alert_item_name(kind, row), "value": _alert_item_value(kind, row)}
        for row in rows[:5]
    ]
    suggestions = [
        "Shop nào đang tụt đơn?",
        "Video nào đang bùng view?",
        "Sản phẩm nào view cao nhưng chưa có đơn từ video?",
    ]
    return {
        "title": "",
        "answer": _local_alert_answer(message, alert_ctx),
        "reasons": [],
        "top_items": top_items,
        "next_actions": [],
        "suggestions": suggestions,
        "source": "orcas-readonly-tools",
        "analysis_mode": "read_only_alert_drilldown",
        "data_quality": ctx.get("data_quality") or alert_ctx.get("data_quality"),
    }


def _report_drilldown_payload(message, ctx, resolved_context):
    drilldown = ctx.get("report_drilldown") or {}
    if not drilldown:
        return None

    msg_key = _message_key(message)
    wants_video = _chat_wants_video(message)
    wants_product = _chat_wants_product(message)
    if not (wants_video or wants_product):
        return None

    if _has_any(msg_key, ["ctor", "chuyen doi", "ti le chuyen doi", "conversion", "don tren click", "convert"]):
        metric_key = "ctor"
    elif _has_any(msg_key, ["ctr", "click", "ti le click", "bam vao"]):
        metric_key = "ctr"
    elif _has_any(msg_key, ["vfr", "xem het", "xem tron", "video finish", "ti le xem het"]):
        metric_key = "vfr"
    elif _has_any(msg_key, ["view", "luot xem", "vv", "nhieu view", "xem nhieu", "reach", "traffic", "tuong tac"]):
        metric_key = "views"
    else:
        metric_key = "orders"

    if wants_video:
        rows = drilldown.get(f"top_videos_by_{metric_key}") or drilldown.get("top_videos_by_orders") or []
        top_items = []
        for row in rows[:5]:
            label_parts = []
            seller = row.get("seller") or row.get("user_name")
            creator = row.get("creator_name")
            product = _short_product(row.get("product"), limit=58)
            if seller:
                label_parts.append(str(seller))
            if creator:
                label_parts.append(str(creator))
            if product:
                label_parts.append(product)
            value = f"{_fmt_int(row.get('total_orders'))} đơn từ video / {_fmt_int(row.get('total_views'))} view"
            top_items.append({
                "name": f"Video {row.get('video_id')}",
                "value": f"{' · '.join(label_parts)} · {value}" if label_parts else value,
            })
    else:
        rows = drilldown.get(f"top_products_by_{metric_key}") or drilldown.get("top_products_by_orders") or []
        top_items = []
        for row in rows[:5]:
            seller = row.get("seller") or row.get("user_name")
            shop = row.get("shop_name")
            label = " · ".join(part for part in (seller, shop) if part)
            value = f"{_fmt_int(row.get('total_orders'))} đơn từ video / {_fmt_int(row.get('total_views'))} view"
            top_items.append({
                "name": _short_product(row.get("product"), limit=82),
                "value": f"{label} · {value}" if label else value,
            })

    if not top_items:
        return None

    return {
        "title": "",
        "answer": _local_chat_answer(message, ctx, resolved_context),
        "reasons": [],
        "top_items": top_items,
        "next_actions": [],
        "suggestions": [
            "Ai có video tạo nhiều đơn từ video nhất?",
            "Seller này có sản phẩm nào kéo đơn?",
            "Video nào view cao nhưng đơn thấp?",
        ],
        "source": "orcas-readonly-tools",
        "analysis_mode": "read_only_report_drilldown",
        "data_quality": ctx.get("data_quality"),
    }


def _resolve_chat_context(message, ctx, state=None):
    state = state or {}
    shop_map = ctx.get("shop_seller_map") or {}
    stores = ctx.get("store_stats_7d") or []
    sellers = ctx.get("seller_stats_7d") or []
    data_quality = ctx.get("data_quality") or {}
    intent = _classify_chat_intent(message)
    msg_key = _message_key(message)

    explicit_shop = _mentioned_shop_from_message(message, shop_map, stores) or _candidate_shop_code_from_message(message)
    explicit_seller = _mentioned_seller_from_message(message, ctx)
    explicit_creator = _mentioned_creator_from_message(message, ctx)
    needs_drill = _needs_drill(message) or bool(explicit_shop) or bool(explicit_creator)
    shop_reference = _message_uses_shop_reference(message)
    seller_reference = _message_uses_seller_reference(message)

    leader_kw = _has_any(msg_key, ["dan dau", "manh nhat", "nhieu don", "top", "gioi nhat", "tot nhat"])
    top_store = _top_store_by_orders(stores) if (not explicit_shop and leader_kw and _has_any(msg_key, ["shop", "store", "cua hang"])) else None
    top_seller = _top_seller_by_orders(sellers) if (not explicit_seller and leader_kw and _has_any(msg_key, ["nguoi ban", "seller", "ai"])) else None

    resolved_shop = explicit_shop or (state.get("current_shop_code") if shop_reference else None)
    current_shop = explicit_shop or (top_store or {}).get("shop_name") or state.get("current_shop_code")
    resolved_seller = explicit_seller or (state.get("current_seller_name") if seller_reference else None)
    current_seller = explicit_seller or (top_seller or {}).get("user_name") or state.get("current_seller_name")

    owner = None
    stats = {}
    if resolved_shop:
        owner = shop_map.get(resolved_shop)
        stats = _store_stats_for_shop(stores, resolved_shop)
        if not owner and stats:
            owner = stats.get("user_name")
    if owner and not current_seller:
        current_seller = owner

    return {
        "current_shop_code": current_shop,
        "current_seller_name": current_seller,
        "current_product": state.get("current_product"),
        "current_creator_name": explicit_creator or state.get("current_creator_name"),
        "current_date_range": _chat_date_range_hint(message) or state.get("current_date_range") or "7 ngay gan nhat",
        "current_metric": _chat_metric_hint(message) or state.get("current_metric"),
        "latest_data_date": data_quality.get("latest_report_date") or state.get("latest_data_date"),
        "last_intent": intent.get("name"),
        "resolved_shop_code": resolved_shop,
        "resolved_shop_owner": owner,
        "resolved_shop_stats_7d": stats,
        "resolved_seller_name": resolved_seller,
        "explicit_shop_code": explicit_shop,
        "explicit_seller_name": explicit_seller,
        "used_shop_reference": shop_reference,
        "used_seller_reference": seller_reference,
        "needs_shop_clarification": bool(shop_reference and not resolved_shop),
        "explicit_creator_name": explicit_creator,
        "needs_drill": needs_drill,
        "needs_alert_context": _needs_alert_context(message, intent),
        "intent_features": intent.get("features") or {},
    }


def _clarification_chat_payload(message, ctx, resolved_context):
    return {
        "title": "",
        "answer": "Mình chưa biết bạn đang hỏi shop nào. Bạn cho mình mã shop cụ thể, ví dụ TF306, rồi mình kiểm tra tiếp nhé.",
        "reasons": [],
        "top_items": [],
        "next_actions": [],
        "suggestions": [
            "Shop TF306 của ai?",
            "Store nào đang mạnh nhất?",
            "Người bán nào đang dẫn đầu về đơn từ video?",
        ],
        "source": "local",
        "data_quality": ctx.get("data_quality"),
    }


def _is_seller_store_list_question(message, seller_name=None):
    if not seller_name:
        return False
    msg_key = _message_key(message)
    return _has_any(
        msg_key,
        [
            "store nao", "shop nao", "nhung store", "nhung shop", "cac store", "cac shop",
            "co store", "co shop", "co nhung store", "co nhung shop", "co cac store", "co cac shop",
            "quan ly store nao", "quan ly shop nao", "dang quan ly store", "dang quan ly shop",
            "phu trach store", "phu trach shop",
        ],
    )


def _seller_store_list_payload(message, ctx, resolved_context):
    seller = resolved_context.get("resolved_seller_name") or _mentioned_seller_from_message(message, ctx)
    if not _is_seller_store_list_question(message, seller):
        return None

    shop_map = ctx.get("shop_seller_map") or {}
    stores = ctx.get("store_stats_7d") or []
    seller_key = _message_key(seller)
    owned = sorted({str(shop).strip() for shop, owner in shop_map.items() if _message_key(owner) == seller_key and str(shop).strip()})
    if not owned:
        owned = sorted({
            str(row.get("shop_name")).strip()
            for row in stores
            if isinstance(row, dict)
            and row.get("shop_name")
            and _message_key(row.get("user_name")) == seller_key
        })

    stats_by_shop = {str(row.get("shop_name")).strip(): row for row in stores if isinstance(row, dict) and row.get("shop_name")}
    top_items = []
    total_orders = 0
    total_sold = 0
    for shop in owned:
        row = stats_by_shop.get(shop) or {}
        orders = int(row.get("orders") or 0)
        sold = int(row.get("sold") or 0)
        videos = int(row.get("videos") or 0)
        total_orders += orders
        total_sold += sold
        value = f"{orders} đơn từ video / {sold} bán ra"
        if videos:
            value += f" / {videos} video"
        top_items.append({"name": shop, "value": value})

    if owned:
        answer = (
            f"{seller} đang quản lý {len(owned)} store: {', '.join(owned)}. "
            f"Trong 7 ngày gần nhất, các store này có tổng {total_orders} đơn từ video và {total_sold} sản phẩm bán ra."
        )
    else:
        answer = f"Mình chưa thấy store nào gắn với {seller} trong dữ liệu hiện tại."

    return {
        "title": "",
        "answer": answer,
        "reasons": [],
        "top_items": top_items[:10],
        "next_actions": [],
        "suggestions": [
            f"{seller} có video nào đơn cao?",
            f"{seller} có sản phẩm nào đang nhiều đơn?",
            "Store nào đang mạnh nhất?",
        ],
        "source": "orcas-readonly-tools",
        "analysis_mode": "read_only_seller_store_lookup",
        "data_quality": ctx.get("data_quality"),
    }


def _leaderboard_chat_payload(message, ctx, resolved_context):
    if resolved_context.get("needs_alert_context"):
        return None
    if _chat_wants_video(message) or _chat_wants_product(message):
        return None
    if not _chat_wants_operational_ranking(message):
        return None

    msg_key = _message_key(message)
    stores = [s for s in (ctx.get("store_stats_7d") or []) if isinstance(s, dict)]
    sellers = [s for s in (ctx.get("seller_stats_7d") or []) if isinstance(s, dict)]
    asks_store = _has_any(msg_key, ["shop", "store", "cua hang"])
    asks_seller = _has_any(msg_key, ["seller", "nguoi ban", "user", "team", "ai", "nguoi nao", "ban nao"])

    if asks_store and stores:
        rows = sorted(stores, key=lambda s: (s.get("orders") or 0, s.get("sold") or 0, s.get("videos") or 0), reverse=True)
        top = rows[0]
        top_shop = str(top.get("shop_name") or "").strip()
        top_items = [
            {
                "name": str(row.get("shop_name") or "").strip(),
                "value": f"{_fmt_int(row.get('orders'))} đơn từ video / {_fmt_int(row.get('sold'))} bán ra / {_fmt_int(row.get('videos'))} video",
            }
            for row in rows[:5]
        ]
        return {
            "title": "",
            "answer": (
                f"Shop {top_shop} đang mạnh nhất trong 7 ngày gần nhất: "
                f"{_fmt_int(top.get('orders'))} đơn từ video, {_fmt_int(top.get('sold'))} sản phẩm bán ra, "
                f"{_fmt_int(top.get('videos'))} video."
            ),
            "reasons": [],
            "top_items": top_items,
            "next_actions": [],
            "suggestions": [
                f"Shop {top_shop} có sản phẩm nào kéo đơn?",
                f"Shop {top_shop} có video nào đơn cao?",
                "Store nào đang tụt đơn?",
            ],
            "source": "orcas-readonly-tools",
            "analysis_mode": "read_only_leaderboard",
            "data_quality": ctx.get("data_quality"),
        }

    if asks_seller and sellers:
        rows = sorted(sellers, key=lambda s: (s.get("orders") or 0, s.get("videos") or 0), reverse=True)
        top = rows[0]
        top_items = [
            {
                "name": str(row.get("user_name") or ""),
                "value": f"{_fmt_int(row.get('orders'))} đơn từ video / {_fmt_int(row.get('videos'))} video / {_fmt_int(row.get('shops'))} shop",
            }
            for row in rows[:5]
        ]
        return {
            "title": "",
            "answer": (
                f"{top.get('user_name')} đang kéo đơn tốt nhất trong 7 ngày gần nhất: "
                f"{_fmt_int(top.get('orders'))} đơn từ video, với {_fmt_int(top.get('videos'))} video mới đăng."
            ),
            "reasons": [],
            "top_items": top_items,
            "next_actions": [],
            "suggestions": [
                f"{top.get('user_name')} có những store nào?",
                f"{top.get('user_name')} có video nào đơn cao?",
                "Seller nào đang tụt đơn?",
            ],
            "source": "orcas-readonly-tools",
            "analysis_mode": "read_only_leaderboard",
            "data_quality": ctx.get("data_quality"),
        }

    return None


def _entity_summary_payload(message, ctx, resolved_context):
    if resolved_context.get("needs_alert_context"):
        return None
    if _chat_wants_video(message) or _chat_wants_product(message):
        return None
    if not _chat_wants_entity_summary(message):
        return None

    stores = ctx.get("store_stats_7d") or []
    sellers = ctx.get("seller_stats_7d") or []
    shop_map = ctx.get("shop_seller_map") or {}
    shop = resolved_context.get("resolved_shop_code")
    seller = resolved_context.get("resolved_seller_name")

    if shop:
        stats = resolved_context.get("resolved_shop_stats_7d") or _store_stats_for_shop(stores, shop)
        owner = resolved_context.get("resolved_shop_owner") or shop_map.get(shop) or stats.get("user_name")
        if not stats:
            return None
        answer = (
            f"Shop {shop} hiện do {owner or 'chưa rõ người phụ trách'} quản lý. "
            f"Trong 7 ngày gần nhất: {_fmt_int(stats.get('orders'))} đơn từ video, "
            f"{_fmt_int(stats.get('sold'))} sản phẩm bán ra, {_fmt_int(stats.get('videos'))} video."
        )
        return {
            "title": "",
            "answer": answer,
            "reasons": [],
            "top_items": [
                {"name": "Đơn", "value": _fmt_int(stats.get("orders"))},
                {"name": "Bán ra", "value": _fmt_int(stats.get("sold"))},
                {"name": "Video", "value": _fmt_int(stats.get("videos"))},
            ],
            "next_actions": [],
            "suggestions": [
                f"Shop {shop} có sản phẩm nào kéo đơn?",
                f"Shop {shop} có video nào đơn cao?",
                f"Shop {shop} có gì bất thường?",
            ],
            "source": "orcas-readonly-tools",
            "analysis_mode": "read_only_entity_summary",
            "data_quality": ctx.get("data_quality"),
        }

    if seller:
        seller_key = _message_key(seller)
        row = next((s for s in sellers if _message_key(s.get("user_name")) == seller_key), None)
        owned = sorted({str(shop_name).strip() for shop_name, owner in shop_map.items() if _message_key(owner) == seller_key and str(shop_name).strip()})
        if not row and not owned:
            return None
        row = row or {}
        answer = (
            f"{seller} trong 7 ngày gần nhất có {_fmt_int(row.get('orders'))} đơn từ video, "
            f"{_fmt_int(row.get('videos'))} video, đang gắn với {len(owned) or _fmt_int(row.get('shops'))} store"
            f"{': ' + ', '.join(owned[:8]) if owned else ''}."
        )
        return {
            "title": "",
            "answer": answer,
            "reasons": [],
            "top_items": [
                {"name": "Đơn", "value": _fmt_int(row.get("orders"))},
                {"name": "Video", "value": _fmt_int(row.get("videos"))},
                {"name": "Store", "value": ", ".join(owned[:8]) if owned else _fmt_int(row.get("shops"))},
            ],
            "next_actions": [],
            "suggestions": [
                f"{seller} có những store nào?",
                f"{seller} có sản phẩm nào kéo đơn?",
                f"{seller} có video nào đơn cao?",
            ],
            "source": "orcas-readonly-tools",
            "analysis_mode": "read_only_entity_summary",
            "data_quality": ctx.get("data_quality"),
        }

    return None


def _local_chat_answer(message, ctx, resolved_context=None):
    """Trả lời TỪ DỮ LIỆU khi AI lỗi/giới hạn — để AI Partner LUÔN trả lời được."""
    resolved_context = resolved_context or {}
    msg = str(message or "").lower()
    msg_key = _message_key(message)
    shop_map = ctx.get("shop_seller_map") or {}          # {shop: seller}
    sellers = ctx.get("seller_stats_7d") or []
    stores = ctx.get("store_stats_7d") or []
    names = (
        {n for n in shop_map.values() if n}
        | {s.get("user_name") for s in sellers if s.get("user_name")}
        | {n for n in (ctx.get("known_sellers") or []) if n}
    )
    mentioned = next((n for n in names if n and (n.lower() in msg or _has_phrase(msg_key, _message_key(n)))), None)

    # Drill-on-demand fallback: video/sản phẩm từ report_drilldown khi AI lỗi
    drilldown = ctx.get("report_drilldown") or {}
    alert_drilldown = ctx.get("alert_drilldown") or {}
    if alert_drilldown:
        return _local_alert_answer(message, alert_drilldown)

    if drilldown:
        # Detect rank: thứ 2/hai=2, thứ 3/ba=3, thứ 4/bốn=4, thứ 5/năm=5, còn lại=1
        rank = 1
        if _has_any(msg_key, ["thu 5", "thu nam"]):
            rank = 5
        elif _has_any(msg_key, ["thu 4", "thu bon"]):
            rank = 4
        elif _has_any(msg_key, ["thu 3", "thu ba"]):
            rank = 3
        elif _has_any(msg_key, ["thu 2", "thu hai"]):
            rank = 2

        # Detect metric
        if _has_any(msg_key, ["ctor", "chuyen doi", "ti le chuyen doi", "conversion", "don tren click"]):
            metric_key, metric_label = "ctor", "chuyển đổi (CTOR) cao nhất"
        elif _has_any(msg_key, ["ctr", "click", "ti le click", "bam vao"]):
            metric_key, metric_label = "ctr", "CTR cao nhất"
        elif _has_any(msg_key, ["vfr", "xem het", "xem tron", "video finish", "ti le xem het"]):
            metric_key, metric_label = "vfr", "VFR cao nhất"
        elif _has_any(msg_key, ["view", "luot xem", "vv", "nhieu view", "xem nhieu", "reach", "traffic", "tuong tac"]):
            metric_key, metric_label = "views", "lượt xem nhiều nhất"
        else:
            metric_key, metric_label = "orders", "ra đơn nhiều nhất"
        rank_str = f" thứ {rank}" if rank > 1 else ""

        def _fmt_rate(val):
            if val is None:
                return ""
            try:
                return f"{float(val)*100:.1f}%"
            except Exception:
                return str(val)

        if _chat_wants_video(message):
            videos_list = drilldown.get(f"top_videos_by_{metric_key}") or drilldown.get("top_videos_by_orders") or []
            if rank <= len(videos_list):
                v = videos_list[rank - 1]
                vid_id = str(v.get("video_id") or "")
                creator = v.get("creator_name") or ""
                seller = v.get("seller") or v.get("user_name") or ""
                shop = v.get("shop_name") or ""
                product = _short_product(v.get("product"), limit=96)
                orders = int(v.get("total_orders") or 0)
                views = int(v.get("total_views") or 0)
                ctr = _fmt_rate(v.get("avg_ctr"))
                ctor = _fmt_rate(v.get("avg_ctor"))
                vfr = _fmt_rate(v.get("avg_vfr"))
                who_parts = []
                if seller:
                    who_parts.append(f"seller {seller}")
                if creator:
                    who_parts.append(f"account {creator}")
                if shop:
                    who_parts.append(f"shop {shop}")
                if product:
                    who_parts.append(f"sản phẩm '{product}'")
                who_str = f" ({', '.join(who_parts)})" if who_parts else ""
                period = drilldown.get("period") or "14 ngày"
                stats = f"{orders} đơn từ video, {views:,} lượt xem"
                if ctr:
                    stats += f", CTR {ctr}"
                if ctor:
                    stats += f", CTOR {ctor}"
                if vfr:
                    stats += f", VFR {vfr}"
                return (f"Video {metric_label}{rank_str}{who_str} ({period}): "
                        f"ID {vid_id} — {stats}.")
            if not videos_list:
                return "Chưa có dữ liệu video trong cửa sổ hiện tại."
            return f"Chỉ có {len(videos_list)} video trong dữ liệu, không đủ để lấy thứ {rank}."

        if _chat_wants_product(message):
            prods_list = drilldown.get(f"top_products_by_{metric_key}") or drilldown.get("top_products_by_orders") or []
            if rank <= len(prods_list):
                p = prods_list[rank - 1]
                name = str(p.get("product") or "").strip()
                orders = int(p.get("total_orders") or 0)
                sold = int(p.get("total_items_sold") or 0)
                views = int(p.get("total_views") or 0)
                ctr = _fmt_rate(p.get("avg_ctr"))
                period = drilldown.get("period") or "14 ngày"
                if metric_key == "views":
                    return f"Sản phẩm {metric_label}{rank_str} ({period}): '{name}' ({views:,} lượt xem, {orders} đơn từ video)."
                if metric_key == "ctr":
                    return f"Sản phẩm {metric_label}{rank_str} ({period}): '{name}' (CTR {ctr}, {orders} đơn từ video)."
                return f"Sản phẩm {metric_label}{rank_str} ({period}): '{name}' ({orders} đơn từ video, {sold} bán ra)."
            if not prods_list:
                return "Chưa có dữ liệu sản phẩm trong cửa sổ hiện tại."
            return f"Chỉ có {len(prods_list)} sản phẩm trong dữ liệu, không đủ để lấy thứ {rank}."

    # Câu hỏi về sở hữu/quản lý shop -> trả lời theo người, KHÔNG rơi nhánh khác.
    ownership = any(k in msg for k in ("sở hữu", "so huu", "quản lý", "quan ly", "của ai", "cua ai")) or _has_any(
        msg_key,
        [
            "so huu", "quan ly", "cua ai", "thuoc ai", "thuoc ve ai", "ai so huu",
            "ai quan ly", "ai phu trach", "chu store", "chu shop", "seller nao",
            "user nao", "cua seller nao", "thuoc seller", "thuoc user",
        ],
    )
    if ownership:
        mentioned_shop = _mentioned_shop_from_message(message, shop_map, stores) or resolved_context.get("resolved_shop_code")
        if not mentioned_shop and resolved_context.get("needs_shop_clarification"):
            return "Mình chưa biết bạn đang hỏi shop nào. Bạn cho mình mã shop cụ thể rồi mình kiểm tra tiếp nhé."
        if mentioned_shop:
            owner = resolved_context.get("resolved_shop_owner") or shop_map.get(mentioned_shop)
            if not owner:
                owner = next(
                    (s.get("user_name") for s in stores if _message_key(s.get("shop_name")) == _message_key(mentioned_shop)),
                    None,
                )
            stats = resolved_context.get("resolved_shop_stats_7d") or _store_stats_for_shop(stores, mentioned_shop)
            if owner and stats:
                return (
                    f"Shop {mentioned_shop} thuộc quản lý của {owner}. Trong 7 ngày qua, "
                    f"shop này có {int(stats.get('orders') or 0)} đơn từ video và bán được {int(stats.get('sold') or 0)} sản phẩm."
                )
            if owner:
                return f"Shop {mentioned_shop} thuộc quản lý của {owner}."
            return f"Mình tìm thấy shop {mentioned_shop}, nhưng chưa thấy người quản lý trong dữ liệu."
        if mentioned:
            owned = [sh for sh, se in shop_map.items() if se == mentioned]
            if owned:
                return f"{mentioned} đang quản lý {len(owned)} shop: {', '.join(sorted(owned))}."
            return f"{mentioned} hiện chưa có shop nào trong dữ liệu."
        return "Mình chưa tìm thấy người bán nào khớp tên trong câu hỏi. Bạn kiểm tra lại tên giúp mình nhé."

    leader_kw = _has_any(msg_key, ["dan dau", "manh nhat", "nhieu don", "top", "gioi nhat"])

    # "shop nào mạnh nhất" -> ưu tiên shop khi câu hỏi nhắc shop/store
    if stores and leader_kw and ("shop" in msg or "store" in msg):
        top = max(stores, key=lambda s: s.get("orders") or 0)
        return (f"Shop {top.get('shop_name')} đang dẫn đầu với {int(top.get('orders') or 0)} đơn từ video, "
                f"{int(top.get('sold') or 0)} bán ra.")

    # "ai/người dẫn đầu về đơn"
    if sellers and leader_kw:
        top = max(sellers, key=lambda s: s.get("orders") or 0)
        return (f"{top.get('user_name')} đang dẫn đầu về đơn từ video với {int(top.get('orders') or 0)} đơn từ video, "
                f"{int(top.get('videos') or 0)} video trong 7 ngày gần nhất.")

    # Tổng quan mặc định
    if sellers:
        top = max(sellers, key=lambda s: s.get("orders") or 0)
        return (f"Hiện có {len(shop_map)} shop. Người bán dẫn đầu là {top.get('user_name')} "
                f"({int(top.get('orders') or 0)} đơn từ video). Bạn hỏi cụ thể hơn (shop nào, người nào) để mình phân tích sâu nhé.")
    return "Hiện dữ liệu còn trống nên mình chưa có gì để phân tích. Hãy upload dữ liệu rồi hỏi lại nhé."


def _uploaded_video_count_payload(db, message, user_name=None):
    """Answer simple shop upload-count questions directly from PostgreSQL."""
    msg_key = _message_key(message)
    if not _has_any(msg_key, ["video", "clip"]):
        return None
    if not _has_any(msg_key, ["bao nhieu", "so luong", "tong so", "co may", "may video"]):
        return None
    if _has_any(msg_key, [
        "don", "order", "ban ra", "sold", "view", "luot xem", "gmv", "doanh thu",
        "account", "kenh", "creator", "san pham", "product", "ctr", "ctor", "vfr",
    ]):
        # Multi-metric questions belong to the semantic router so every requested
        # metric is answered together instead of being truncated to video count.
        return None

    shop_map = _all_shops_from_table(db)
    shop_name = (
        _mentioned_shop_from_message(message, shop_map)
        or _candidate_shop_code_from_message(message)
    )
    if not shop_name:
        return None

    matched_shop = next(
        (name for name in shop_map if _message_key(name) == _message_key(shop_name)),
        shop_name,
    )
    owner = next(
        (value for name, value in shop_map.items() if _message_key(name) == _message_key(matched_shop)),
        None,
    )
    if user_name and owner and _message_key(owner) != _message_key(user_name):
        return {
            "title": "",
            "answer": f"Bạn không có quyền xem dữ liệu của shop {matched_shop}.",
            "reasons": [], "top_items": [], "next_actions": [], "suggestions": [],
            "source": "orcas-readonly-tools",
            "analysis_mode": "read_only_uploaded_video_count",
            "data_quality": _light_data_quality(db),
        }

    date_hint = _chat_date_range_hint(message) or "7 ngay gan nhat"
    days = 1 if date_hint.startswith("1 ngay") else 14 if date_hint.startswith("14 ngay") else 30 if date_hint.startswith("30 ngay") else 7
    rows = _store_stats(
        db,
        days=days,
        user_name=user_name,
        shop_name=matched_shop,
    )
    data_quality = _light_data_quality(db)
    if not rows:
        answer = f"Mình chưa tìm thấy dữ liệu của shop {matched_shop} trong {days} ngày dữ liệu gần nhất."
        uploaded = observed = 0
    else:
        stats = rows[0]
        uploaded = int(stats.get("videos") or 0)
        observed = int(stats.get("observed_videos") or 0)
        latest_text = str(data_quality.get("latest_report_date") or "")[:10]
        period_text = f"{days} ngày dữ liệu gần nhất"
        if latest_text:
            try:
                end_date = date.fromisoformat(latest_text)
                start_date = end_date - timedelta(days=days - 1)
                period_text += f" ({start_date.isoformat()} đến {end_date.isoformat()})"
            except ValueError:
                pass
        answer = f"Trong {period_text}, shop {matched_shop} đã đăng mới {uploaded} video."
        if observed != uploaded:
            answer += (
                f" Hệ thống theo dõi {observed} video trong cùng kỳ, gồm cả video cũ; "
                f"vì vậy {observed} không phải số video mới đăng."
            )

    return {
        "title": "",
        "answer": answer,
        "reasons": [],
        "top_items": [
            {"name": "Video mới đăng", "value": str(uploaded)},
            {"name": "Video được theo dõi", "value": str(observed)},
        ],
        "next_actions": [],
        "suggestions": [
            f"Shop {matched_shop} có bao nhiêu đơn trong {days} ngày?",
            f"Shop {matched_shop} có video nào kéo đơn tốt?",
            f"Shop {matched_shop} có sản phẩm nào đang mạnh?",
        ],
        "source": "orcas-readonly-tools",
        "analysis_mode": "read_only_uploaded_video_count",
        "resolved_entities": {"shop_name": matched_shop},
        "data_quality": data_quality,
    }


def chat_with_ai(db, message, session_id=None, prev_context=None, user_name=None):
    """Chat: thử Gemini Function Calling trước (tự chọn tool, query DB thật, không hallucinate).
    Nếu Gemini không khả dụng -> fallback về legacy keyword-routing."""
    intent = _classify_chat_intent(message)
    features = intent.get("features") or {}
    if intent.get("name") in {"greeting", "help", "thanks", "general_chat"} and not features.get("analytics_context_requested"):
        if _has_any(_message_key(message), ["thoi tiet", "mua", "nang", "nhiet do", "du bao"]):
            payload = _general_chat_fallback(message, intent)
            payload["source"] = "orcas-local"
            payload["data_quality"] = {}
            return payload
        return _chat_general_ai(message, intent)

    if user_name:
        try:
            from services.ai.tool_chat import scoped_chat_guard_response
            scope_guard = scoped_chat_guard_response(db, message, user_name)
            if scope_guard is not None:
                return scope_guard
        except Exception as scope_err:
            logging.warning("AI scope preflight failed; database RLS remains active: %s", scope_err)

    direct_upload_count = _uploaded_video_count_payload(db, message, user_name=user_name)
    if direct_upload_count:
        if session_id:
            try:
                from services.ai.tool_chat import _save_session_ctx
                shop_name = (direct_upload_count.get("resolved_entities") or {}).get("shop_name")
                _save_session_ctx(
                    session_id,
                    "get_entity_detail",
                    {"entity_type": "shop", "name": shop_name, "days": 7},
                    direct_upload_count.get("answer") or "",
                    {
                        "entity_type": "shop",
                        "queried": shop_name,
                        "stats": {"shop_name": shop_name},
                    },
                )
            except Exception:
                pass
        return direct_upload_count

    try:
        from services.ai.tool_chat import chat_with_ai_tools
        result = chat_with_ai_tools(
            db,
            message,
            session_id=session_id,
            prev_context=prev_context,
            user_name=user_name,
        )
        if result is not None:
            return result
    except Exception as _tool_err:
        logging.warning("chat_with_ai_tools failed, falling back to legacy: %s", _tool_err)

    # ── Legacy fallback (keyword routing) ──────────────────────────────────────
    ctx = cached_json(
        ("ai_light_chat_ctx", "people-v5", user_name or "all", date.today().isoformat()),
        24 * 60 * 60,
        lambda: _scoped_chat_context(_light_chat_context(db), user_name),
    )
    resolved_context = _resolve_chat_context(message, ctx, {})
    if user_name:
        resolved_context["current_seller_name"] = user_name
        resolved_context["resolved_seller_name"] = user_name

    if resolved_context.get("needs_shop_clarification"):
        return _clarification_chat_payload(message, ctx, resolved_context)

    seller_store_payload = _seller_store_list_payload(message, ctx, resolved_context)
    if seller_store_payload:
        return seller_store_payload

    leaderboard_payload = _leaderboard_chat_payload(message, ctx, resolved_context)
    if leaderboard_payload:
        return leaderboard_payload

    entity_payload = _entity_summary_payload(message, ctx, resolved_context)
    if entity_payload:
        return entity_payload

    # Drill-on-demand: load chi tiết video/sản phẩm khi câu hỏi cần
    report_drilldown = None
    alert_drilldown = None
    if resolved_context.get("needs_drill"):
        try:
            from services.report_service import get_report_summary
            dq = ctx.get("data_quality") or {}
            latest_str = dq.get("latest_report_date")
            if latest_str:
                end_date = date.fromisoformat(str(latest_str)[:10])
                # Scope window from date range hint
                date_range = resolved_context.get("current_date_range") or "14 ngay gan nhat"
                if "1 ngay" in date_range:
                    start_date = end_date
                elif "7 ngay" in date_range:
                    start_date = end_date - timedelta(days=6)
                elif "30 ngay" in date_range:
                    start_date = end_date - timedelta(days=29)
                else:
                    start_date = end_date - timedelta(days=13)
                rpt = get_report_summary(
                    db,
                    start_date=start_date.isoformat(),
                    end_date=end_date.isoformat(),
                    user_name=user_name or resolved_context.get("resolved_seller_name"),
                    shop_name=resolved_context.get("resolved_shop_code"),
                    creator_name=resolved_context.get("explicit_creator_name"),
                    product_limit=15,
                    video_limit=15,
                )
                videos = rpt.get("top_videos") or []
                products = rpt.get("top_products") or []
                report_drilldown = {
                    "period": (f"{start_date}" if start_date == end_date
                               else f"{start_date} → {end_date}"),
                    "summary": rpt.get("summary"),
                    "deltas": rpt.get("deltas"),
                    "top_videos_by_orders": sorted(
                        videos, key=lambda v: int(v.get("total_orders") or 0), reverse=True)[:5],
                    "top_videos_by_views": sorted(
                        videos, key=lambda v: int(v.get("total_views") or 0), reverse=True)[:5],
                    "top_videos_by_ctr": sorted(
                        videos, key=lambda v: float(v.get("avg_ctr") or 0), reverse=True)[:5],
                    "top_videos_by_ctor": sorted(
                        videos, key=lambda v: float(v.get("avg_ctor") or 0), reverse=True)[:5],
                    "top_videos_by_vfr": sorted(
                        videos, key=lambda v: float(v.get("avg_vfr") or 0), reverse=True)[:5],
                    "top_products_by_orders": sorted(
                        products, key=lambda p: int(p.get("total_orders") or 0), reverse=True)[:5],
                    "top_products_by_views": sorted(
                        products, key=lambda p: int(p.get("total_views") or 0), reverse=True)[:5],
                    "top_products_by_ctr": sorted(
                        products, key=lambda p: float(p.get("avg_ctr") or 0), reverse=True)[:5],
                }
        except Exception as _drill_err:
            logging.warning("report_drilldown failed: %s", _drill_err)

    ctx_enriched = dict(ctx)
    if report_drilldown:
        ctx_enriched["report_drilldown"] = report_drilldown
    if resolved_context.get("needs_alert_context"):
        alert_drilldown = _chat_alert_context(db, message, resolved_context)
        if alert_drilldown:
            ctx_enriched["alert_drilldown"] = alert_drilldown

    features = resolved_context.get("intent_features") or {}
    if alert_drilldown and not features.get("asks_causal"):
        direct_payload = _alert_chat_payload(message, ctx_enriched, resolved_context)
        if direct_payload:
            return direct_payload
    if report_drilldown and not features.get("asks_causal"):
        direct_payload = _report_drilldown_payload(message, ctx_enriched, resolved_context)
        if direct_payload:
            return direct_payload

    current_request_context = {
        "resolved_references": {
            "shop_this_refers_to": resolved_context.get("resolved_shop_code"),
            "shop_owner": resolved_context.get("resolved_shop_owner"),
            "seller_this_refers_to": resolved_context.get("resolved_seller_name"),
        },
        "date_range": resolved_context.get("current_date_range"),
        "metric": resolved_context.get("current_metric"),
    }
    ctx_for_prompt = dict(ctx_enriched)
    ctx_for_prompt["current_request_context"] = current_request_context
    fallback = {
        "title": "",
        "answer": _local_chat_answer(message, ctx_enriched, resolved_context),
        "reasons": [], "top_items": [], "next_actions": [],
    }
    drill_note = (
        "- report_drilldown.period: khoảng thời gian dữ liệu drill.\n"
        "- report_drilldown.top_videos_by_orders/views/ctr/ctor/vfr: top 5 video theo từng metric.\n"
        "- report_drilldown.top_products_by_orders/views/ctr: top 5 sản phẩm theo từng metric.\n"
        "  Video có: video_id, creator_name, total_orders, total_views, avg_ctr, avg_vfr, avg_ctor.\n"
        "  Sản phẩm có: product, total_orders, total_views, total_items_sold, avg_ctr.\n"
        "  Dùng list phù hợp: hỏi view → by_views, hỏi CTR → by_ctr, hỏi chuyển đổi → by_ctor, VFR → by_vfr.\n"
        "  'thứ 2' = index 1 của list đó. Hiển thị đầy đủ avg_ctr/avg_ctor/avg_vfr theo %.\n"
    ) if report_drilldown else ""
    alert_note = (
        "- alert_drilldown.video_crash: video dang bi tut view; dung list nay cho cau hoi 'video nao tut view/rot view', KHONG dung top_videos_by_views.\n"
        "- alert_drilldown.store_order_drop/product_order_drop: shop hoac san pham dang tut don so voi dinh gan day.\n"
        "- alert_drilldown.high_view_no_order: san pham nhieu view nhung 0 don/0 sold.\n"
        "- alert_drilldown.view_breakout: video dang bung view, co the day them.\n"
        "- alert_drilldown.account_stagnant: account/kenh dung view, chet view, hoac view yeu hon baseline.\n"
        "- alert_drilldown.account_overdue: account lau chua co report moi.\n"
        "Khi co alert_drilldown, uu tien no hon bang top/ranking thong thuong neu cau hoi noi ve tut/giam/bat thuong/bung/no order.\n"
    ) if alert_drilldown else ""
    prompt = (
        "Bạn là AI Partner của hệ thống phân tích bán hàng TikTok ORCAS. "
        "Trả lời câu hỏi của người vận hành HOÀN TOÀN bằng tiếng Việt, ngắn gọn tự nhiên (2-4 câu), "
        "lồng số liệu cụ thể khi cần. CHỈ dùng DỮ LIỆU bên dưới, KHÔNG bịa số hay tên.\n"
        "Quy ước dữ liệu:\n"
        "- store_stats_7d: số liệu theo shop (shop_name, orders, sold, videos, products, vv...).\n"
        "- seller_stats_7d: số liệu theo người bán (user_name, orders, videos, creators, shops...).\n"
        "- shop_seller_map: object {tên shop: tên người bán sở hữu}.\n"
        "- top_products_14d: sản phẩm có nhiều đơn từ video (product, shop_name, user_name, orders, sold...).\n"
        + drill_note +
        alert_note +
        "Hướng dẫn: hỏi 'người X sở hữu/quản lý shop nào' -> liệt kê các shop trong shop_seller_map có chủ là X. "
        "Hỏi 'shop/store X là của ai/của seller nào/thuộc ai' hoặc 'X là của ai' với X là mã shop -> tìm X trong KEY của shop_seller_map và trả tên người bán sở hữu shop đó. "
        "Hỏi 'shop/người mạnh nhất' -> chọn theo orders cao nhất. "
        "Nếu dữ liệu KHÔNG có thông tin được hỏi -> nói thẳng là chưa có, KHÔNG đoán.\n"
        "Trả JSON: {\"answer\":\"câu trả lời\", \"suggestions\":[\"3 câu hỏi TIẾP THEO gợi ý, "
        "liên quan tới câu vừa hỏi + dữ liệu, để người dùng hỏi tiếp\"]}.\n\n"
        "CÂU HỎI: " + str(message) + "\n\nDỮ LIỆU:\n"
        + json.dumps(ctx_for_prompt, ensure_ascii=False, default=str)
    )
    payload, source = _call_ai_json(prompt, fallback, max_tokens=700, allow_text_fallback=True)
    raw = payload if isinstance(payload, dict) else {}
    suggestions = [str(q).strip() for q in (raw.get("suggestions") or []) if str(q).strip()][:4]
    payload = _normalize_panel_payload(payload, fallback)
    payload["title"] = ""
    payload["reasons"] = []
    payload["top_items"] = []
    payload["next_actions"] = []
    payload["suggestions"] = suggestions   # chip gợi ý tiếp theo dựa trên câu vừa hỏi
    payload["source"] = source
    payload["data_quality"] = ctx.get("data_quality")
    return payload


# =====================================================================
# Phân tích TÊN SẢN PHẨM để giải thích vì sao đang trend (AI Analysis)
# ---------------------------------------------------------------------
# Theo yêu cầu: phân tích keyword từ TÊN sản phẩm là nguồn chính. Nếu tên nghèo
# keyword, bổ sung TOP HASHTAG trích từ video_info (chỉ lấy token #hashtag,
# không đọc caption/hook) để tăng recall.
# =====================================================================

_HASHTAG_RE = re.compile(r"#([A-Za-z0-9_]{2,80})")

def _trend_product_stats(db, product=None, product_id=None, shop_name=None,
                         user_name=None, days=14):
    """Số liệu gộp của 1 sản phẩm trong `days` ngày (ngữ cảnh độ 'hot')."""
    where, params = [], {}
    if product_id:
        where.append("product_id = :pid"); params["pid"] = product_id
    elif product:
        where.append("product = :product"); params["product"] = product
    if shop_name:
        where.append("shop_name = :shop"); params["shop"] = shop_name
    if user_name:
        where.append("user_name = :usr"); params["usr"] = user_name
    cond = (" AND " + " AND ".join(where)) if where else ""
    row = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT MAX(product)                      AS product,
               COUNT(DISTINCT video_id)          AS videos,
               COUNT(DISTINCT creator_name)      AS creators,
               SUM(COALESCE(vv, 0))              AS vv,
               SUM(COALESCE(video_items_sold,0)) AS sold,
               MAX(shop_name)                    AS shop_name
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'{cond}
    """), params).fetchone()
    d = dict(row._mapping) if row else None
    # Aggregate luôn trả 1 dòng — coi như rỗng nếu sản phẩm không có video nào.
    return d if (d and d.get("videos")) else None


def _extract_hashtags(text_value):
    """Extract hashtag tokens only; never pass full captions/hooks downstream."""
    tags = []
    for match in _HASHTAG_RE.findall(str(text_value or "")):
        tag = match.strip("_").lower()
        if 2 <= len(tag) <= 80:
            tags.append(tag)
    return tags


def _trend_top_hashtags(db, product=None, product_id=None, shop_name=None,
                        user_name=None, days=14, limit=5):
    """Top hashtags from videos of the selected product, scoped like stats.

    Only hashtag tokens are returned. Full video_info/caption text is not sent to
    the trend analyzer.
    """
    where, params = [], {}
    if product_id:
        where.append("product_id = :pid"); params["pid"] = product_id
    elif product:
        where.append("product = :product"); params["product"] = product
    if shop_name:
        where.append("shop_name = :shop"); params["shop"] = shop_name
    if user_name:
        where.append("user_name = :usr"); params["usr"] = user_name
    cond = (" AND " + " AND ".join(where)) if where else ""

    rows = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT video_info,
               COALESCE(orders, 0) AS orders,
               COALESCE(video_items_sold, 0) AS sold,
               COALESCE(vv, 0) AS vv
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'
          AND video_info IS NOT NULL AND TRIM(video_info) <> ''{cond}
        ORDER BY COALESCE(orders, 0) DESC,
                 COALESCE(video_items_sold, 0) DESC,
                 COALESCE(vv, 0) DESC
        LIMIT 30
    """), params).fetchall()

    counts = Counter()
    for row in rows:
        mapping = row._mapping
        weight = 1 + min(int(mapping.get("orders") or 0), 5)
        for tag in _extract_hashtags(mapping.get("video_info")):
            counts[tag] += weight

    return [
        {"tag": tag, "count": int(count)}
        for tag, count in counts.most_common(limit)
    ]


def _trend_pick_top_product(db, days=14):
    """Sản phẩm 'hot' nhất (tổng vv trong `days` ngày) — dùng cho chip AI Partner
    khi không chỉ định sản phẩm cụ thể."""
    row = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT product,
               MAX(product_id) AS product_id,
               MAX(shop_name)  AS shop_name,
               MAX(user_name)  AS user_name
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{int(days) - 1} days'
          AND product IS NOT NULL AND TRIM(product) <> ''
        GROUP BY product
        ORDER BY SUM(COALESCE(vv, 0)) DESC
        LIMIT 1
    """)).fetchone()
    return dict(row._mapping) if row else None


def _clean_product_name(name):
    """Bỏ phần '(product_id)' ở cuối tên cho gọn khi hiển thị / đưa vào prompt."""
    return re.sub(r"\s*\(\d+\)\s*$", "", str(name or "")).strip()


def _trend_name_fallback(clean_name):
    """Không dùng AI: tách TÊN sản phẩm theo dấu phẩy/gạch thành các cụm từ khóa."""
    keyword_analysis = analyze_us_trend_keywords(clean_name)
    fallback = trend_keyword_fallback_panel(clean_name, keyword_analysis)
    fallback["title"] = "✨ Phân tích keyword trend Mỹ"
    fallback["product_display_name"] = clean_name
    return fallback


def analyze_product_trend(db, product=None, product_id=None, shop_name=None, user_name=None):
    """Phân tích keyword trend Mỹ từ tên sản phẩm, có bổ sung hashtag đã trích.

    Trả dict dạng PANEL (title/answer/reasons/top_items/next_actions) để FE render
    bằng widget AI Partner sẵn có, kèm suggestions + data_quality.
    """
    # Không chỉ định sản phẩm -> chọn sản phẩm hot nhất (cho chip AI Partner).
    if not product and not product_id:
        top = _trend_pick_top_product(db)
        if top:
            product = top.get("product")
            product_id = top.get("product_id")
            shop_name = shop_name or top.get("shop_name")
            user_name = user_name or top.get("user_name")

    stats = _trend_product_stats(db, product=product, product_id=product_id,
                                 shop_name=shop_name, user_name=user_name)
    dq = _light_data_quality(db)
    raw_name = (stats or {}).get("product") or product or "sản phẩm"
    clean_name = _clean_product_name(raw_name)

    if not stats:
        keyword_analysis = analyze_us_trend_keywords(clean_name)
        trend_knowledge = None
        try:
            trend_knowledge = lookup_trend_knowledge(db, clean_name, product_id=product_id)
            if trend_knowledge:
                keyword_analysis = merge_trend_keyword_analysis(
                    keyword_analysis,
                    trend_knowledge.get("keyword_analysis"),
                )
        except Exception as exc:
            logging.warning("Trend knowledge lookup fallback: %s", exc)
        return {"title": "✨ Phân tích keyword trend Mỹ",
                "answer": "Chưa đủ dữ liệu cho sản phẩm này để phân tích.",
                "reasons": [], "top_items": [], "next_actions": [], "suggestions": [],
                "source": "local", "data_quality": dq, "video_count": 0,
                "product_display_name": clean_name,
                "top_hashtags": [],
                "keyword_analysis": keyword_analysis,
                "analysis_mode": "us_trend_keyword_intelligence",
                "trend_knowledge": {
                    "source": trend_knowledge.get("source") if trend_knowledge else "none",
                    "updated_at": trend_knowledge.get("updated_at") if trend_knowledge else None,
                    "labels": trend_knowledge.get("final_labels") if trend_knowledge else [],
                }}

    top_hashtags = _trend_top_hashtags(
        db, product=product, product_id=product_id,
        shop_name=shop_name, user_name=user_name,
    )
    hashtag_terms = [item["tag"] for item in top_hashtags]
    keyword_analysis = analyze_us_trend_keywords(clean_name, supplemental_terms=hashtag_terms)
    trend_knowledge = None
    try:
        trend_knowledge = lookup_trend_knowledge(db, clean_name, product_id=product_id)
        if trend_knowledge:
            keyword_analysis = merge_trend_keyword_analysis(
                keyword_analysis,
                trend_knowledge.get("keyword_analysis"),
            )
        else:
            stats_for_knowledge = {
                "vv_14_ngay": int(stats.get("vv") or 0),
                "ban_14_ngay": int(stats.get("sold") or 0),
                "so_video": int(stats.get("videos") or 0),
            }
            record = build_product_trend_knowledge(
                clean_name,
                supplemental_terms=hashtag_terms,
                stats=stats_for_knowledge,
                use_ai=False,
            )
            upsert_trend_knowledge(
                db,
                record,
                product_id=product_id or "",
                shop_name=shop_name or "",
                user_name=user_name or "",
            )
            trend_knowledge = {
                "source": "runtime_saved",
                "updated_at": None,
                "final_labels": record.get("final_labels") or [],
                "keyword_analysis": record.get("keyword_analysis") or {},
            }
            keyword_analysis = merge_trend_keyword_analysis(
                keyword_analysis,
                trend_knowledge.get("keyword_analysis"),
            )
    except Exception as exc:
        logging.warning("Trend knowledge integration fallback: %s", exc)
    fallback = trend_keyword_fallback_panel(clean_name, keyword_analysis)
    fallback["title"] = "✨ Phân tích keyword trend Mỹ"
    fallback["product_display_name"] = clean_name

    ctx = {"ten_san_pham": clean_name,
           "vv_14_ngay": int(stats.get("vv") or 0),
           "ban_14_ngay": int(stats.get("sold") or 0),
           "so_video": int(stats.get("videos") or 0),
           "top_hashtags_bo_tro": top_hashtags,
           "us_trend_keyword_analysis": keyword_analysis}
    schema = (
        '{"summary":"2 câu tiếng Việt dễ hiểu cho seller: keyword nào được phát hiện, nó liên quan trend Mỹ nào, nên hiểu sản phẩm theo nhóm người mua/dịp nào",'
        '"keywords":[{"term":"keyword/cụm từ trong tên sản phẩm",'
        '"matched_keyword":"keyword chuẩn trong taxonomy",'
        '"group":"nhóm trend Mỹ",'
        '"match_type":"exact|typo|typo_fuzzy|semantic",'
        '"confidence":0.0,'
        '"overall_score":0.0,'
        '"freshness_label":"đang trong mùa cao điểm|gần mùa|xa mùa|evergreen",'
        '"evidence":"bằng chứng match ngắn",'
        '"note":"giải thích keyword liên quan sự kiện/mùa/niche nào ở Mỹ"}],'
        '"reasons":["tối đa 3 lý do ngắn, chỉ dựa trên keyword đã phát hiện"],'
        '"seasonal_window":"mùa/sự kiện nên chú ý nếu có",'
        '"what_customers_like":"khách Mỹ có thể bị thu hút bởi intent gì (1 câu)",'
        '"suggestion":"1 gợi ý hành động cho người vận hành"}'
    )
    prompt = (
        "Bạn là US Trend Keyword Analyst cho sản phẩm POD/apparel/gift/TikTok Shop. "
        "Nguồn chính là TÊN SẢN PHẨM. Nguồn phụ là TOP HASHTAG đã được backend trích riêng từ video_info; "
        "KHÔNG dùng caption/hook/full video_info và KHÔNG suy luận ngoài keyword/hashtag đã match. "
        "Nhiệm vụ: phân tích các keyword/cụm từ trong tên đang liên quan đến sự kiện, mùa vụ, văn hoá, tôn giáo, outdoor, "
        "national parks, hunting/fishing, book lover, cute/coquette, nữ quyền, ngày của mẹ/ba và các niche ở Mỹ. "
        "Viết cho seller dễ hiểu, tránh thuật ngữ kỹ thuật như taxonomy/source/score trong summary. "
        "Trong summary hãy nói thẳng: keyword nào bắt được, trend Mỹ nào liên quan, người mua có thể mua vì dịp/sở thích/nhóm nào. "
        "Ưu tiên keyword source=product_name. Nếu source=video_hashtag, nói rõ đó là tín hiệu bổ trợ từ hashtag. "
        "Ưu tiên các match có overall_score và confidence_label cao. Nếu match_type là semantic thì nói là cụm gần nghĩa, không nói như keyword exact. "
        "Nếu match_type là typo hoặc typo_fuzzy, nói rõ đó là khả năng viết sai/gần đúng của keyword chuẩn, không khẳng định quá mức. "
        "Nếu không có match rõ trong us_trend_keyword_analysis, hãy nói thẳng là chưa thấy keyword trend Mỹ đủ rõ, không bịa trend mới. "
        "Các số liệu vv/ban/so_video chỉ là tín hiệu độ hot trong dữ liệu ORCAS, KHÔNG phải nguồn để suy ra keyword.\n"
        "Trả lời TIẾNG VIỆT, CHỈ trả JSON đúng schema:\n" + schema +
        "\n\nDỮ LIỆU:\n" + json.dumps(ctx, ensure_ascii=False)
    )
    payload, source = _call_ai_json(prompt, None, max_tokens=700)

    if not isinstance(payload, dict):
        result = dict(fallback)            # AI lỗi/giới hạn -> fallback tách tên
        source = "local"
    else:
        top_items = []
        for k in (payload.get("keywords") or [])[:6]:
            if not isinstance(k, dict):
                continue
            term = str(k.get("term") or "").strip()
            group = str(k.get("group") or "").strip()
            match_type = str(k.get("match_type") or "").strip()
            freshness = str(k.get("freshness_label") or "").strip()
            source_name = str(k.get("source") or "").strip()
            note = str(k.get("note") or "").strip()
            score = k.get("overall_score")
            score_label = f"score {float(score):.2f}" if isinstance(score, (int, float)) else ""
            note_parts = [part for part in (source_name, group, match_type, freshness, score_label, note) if part]
            if term:
                top_items.append({"name": term, "value": " · ".join(note_parts)})
        reasons = [str(r).strip() for r in (payload.get("reasons") or []) if str(r).strip()][:3]
        summary = str(payload.get("summary") or "").strip()
        season = str(payload.get("seasonal_window") or "").strip()
        likes_pt = str(payload.get("what_customers_like") or "").strip()
        suggestion = str(payload.get("suggestion") or "").strip()
        answer_parts = [summary, season and f"Thời điểm nên chú ý: {season}.", likes_pt]
        result = {
            "title": "✨ Phân tích keyword trend Mỹ",
            "answer": " ".join(part for part in answer_parts if part).strip() or fallback["answer"],
            "reasons": reasons or fallback["reasons"],
            "top_items": top_items or fallback["top_items"],
            "next_actions": ([suggestion] if suggestion else []),
        }

    result["suggestions"] = ["Nên nhân thêm video cho sản phẩm này không?", "Sản phẩm nào khác đang trend?"]
    result["source"] = source
    result["data_quality"] = dq
    result["video_count"] = int(stats.get("videos") or 0)
    result["top_hashtags"] = top_hashtags
    result["keyword_analysis"] = keyword_analysis
    result["analysis_mode"] = "us_trend_keyword_intelligence"
    result["product_display_name"] = clean_name
    result["trend_knowledge"] = {
        "source": trend_knowledge.get("source") if trend_knowledge else "none",
        "updated_at": trend_knowledge.get("updated_at") if trend_knowledge else None,
        "labels": trend_knowledge.get("final_labels") if trend_knowledge else [],
    }
    result["feedback_target"] = {
        "type": "product_trend_keyword",
        "product": clean_name,
        "product_id": product_id or "",
        "shop_name": shop_name or "",
        "user_name": user_name or "",
        "matched_keywords": [
            {
                "keyword": item.get("keyword"),
                "matched_text": item.get("matched_text"),
                "match_type": item.get("match_type"),
                "source": item.get("source"),
                "overall_score": item.get("overall_score"),
            }
            for item in (keyword_analysis.get("matches") or [])[:8]
        ],
    }
    return result
