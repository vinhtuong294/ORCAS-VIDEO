"""services.ai.panels — tách từ ai_service.py (giữ nguyên logic)."""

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


from services.ai.prompts import *  # noqa: F401,F403

from services.ai.privacy import *  # noqa: F401,F403

from services.ai.context import *  # noqa: F401,F403

from services.ai.intent import *  # noqa: F401,F403

__all__ = ['_as_list', '_normalize_panel_payload', '_quality_summary', '_local_daily_payload', '_shop_insight_row', '_seller_insight_row', '_notable_fallback_insights', '_insight_focus_items', '_short_item_name', '_item_metric', '_top_items', '_num', '_compact_label', '_chart_name', '_ranking_chart', '_daily_chart', '_store_daily_chart', '_decision_chart', '_chart_for_mode', '_normalize_chart', '_FACT_NAME_FIELDS', '_FACT_METRIC_FIELDS', '_fact_number', '_build_fact_index', '_facts_for_name', '_quality_reasons', '_locked_panel', '_wants_chart', '_store_drilldown_chart_panel', '_store_drilldown_overview_panel', '_store_metric_panel', '_store_scoped_ranking_panel', '_store_owner_panel', '_alerts_chart', '_alert_error_panel', '_alerts_panel', '_decision_group_panel', '_chart_request_panel', '_local_chat_payload', '_general_chat_fallback']

def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]

def _normalize_panel_payload(payload, fallback, fact_index=None):
    base = fallback if isinstance(fallback, dict) else {}
    data = payload if isinstance(payload, dict) else {}

    title = data.get("title") or base.get("title") or "AI Partner"
    answer = data.get("answer") or data.get("summary") or base.get("answer") or ""

    reasons = [
        str(item).strip()
        for item in _as_list(data.get("reasons") or data.get("why") or base.get("reasons"))
        if str(item).strip()
    ][:4]

    raw_items = _as_list(data.get("top_items") or data.get("items") or base.get("top_items"))
    top_items = []
    for item in raw_items[:5]:
        if isinstance(item, dict):
            top_items.append({
                "name": str(item.get("name") or item.get("product") or item.get("shop_name") or item.get("user_name") or "N/A"),
                "value": str(item.get("value") or item.get("metric") or _item_metric(item) or ""),
            })
        else:
            top_items.append({"name": str(item), "value": ""})

    next_actions = [
        str(item).strip()
        for item in _as_list(data.get("next_actions") or data.get("actions") or base.get("next_actions"))
        if str(item).strip()
    ][:4]
    # Chart đã tắt: chỉ phân tích + alert, không sinh biểu đồ.
    payload = {
        "title": str(title).strip(),
        "answer": str(answer).strip(),
        "reasons": reasons,
        "top_items": top_items,
        "next_actions": next_actions,
    }
    return payload

def _quality_summary(context):
    quality = context.get("data_quality_notes", {})
    latest = quality.get("latest_report_date") or "N/A"
    if quality.get("is_data_stale"):
        return f"Lưu ý: dữ liệu mới nhất đang là {latest}, chưa phải dữ liệu hôm nay."
    return f"Dữ liệu mới nhất là {latest}."

def _local_daily_payload(context):
    counts = context["decision_counts"]
    push_count = counts.get("CONTINUE_UP_VIDEO", 0)
    watch_count = (
        counts.get("ITERATE_MORE_VIDEO", 0)
        + counts.get("PENDING", 0)
        + counts.get("TEST_BY_MAX_VIEW", 0)
    )
    risk_count = counts.get("STOP_UP_VIDEO", 0) + counts.get("WARNING_UNDER_UPLOADED", 0)
    breakout_count = counts.get("TEST_BY_MAX_VIEW", 0)
    best_seller = context["seller_stats_7d"][0]["user_name"] if context["seller_stats_7d"] else "N/A"
    quality_note = _quality_summary(context)

    return {
        "insights": [
            {
                "id": "growth",
                "tone": "positive",
                "icon": "fire",
                "metric": push_count,
                "title": "sản phẩm nên quay thêm video",
                "summary": "Nhóm đang có tín hiệu tốt để quay thêm video.",
            },
            {
                "id": "risk",
                "tone": "warning",
                "icon": "warning",
                "metric": risk_count,
                "title": "sản phẩm cần dừng hoặc cảnh báo",
                "summary": "Nhóm cần tạm dừng, kiểm tra lại hoặc bổ sung dữ liệu.",
            },
            {
                "id": "breakout",
                "tone": "purple",
                "icon": "rocket",
                "metric": breakout_count,
                "title": "sản phẩm có tín hiệu từ lượt xem",
                "summary": "Đây là nhóm chỉ nên thử thêm khi chưa có ứng viên bán tốt rõ ràng.",
            },
            {
                "id": "seller",
                "tone": "blue",
                "icon": "target",
                "metric": best_seller,
                "title": "đang dẫn đầu về đơn từ video",
                "summary": "Xếp theo đơn attributed từ video trước, sau đó mới xét số video trong 7 ngày dữ liệu gần nhất.",
            },
        ],
        "kpis": {
            "developing": push_count,
            "watching": watch_count,
            "risk": risk_count,
            "breakout": breakout_count,
        },
        "panel": {
            "title": "Tổng quan AI Partner",
            "answer": f"AI Partner đã đọc dữ liệu dự đoán và các bảng tổng hợp vận hành. {quality_note} Các đề xuất đang bám theo dữ liệu mới nhất hiện có.",
            "reasons": [
                "Quyết định nên đẩy, theo dõi hay dừng vẫn lấy từ logic dự đoán của hệ thống.",
                "Top store, top sản phẩm và top video được tính từ bảng tổng hợp ORCAS.",
                "Sản phẩm nhiều lượt xem nhưng chưa bán được sẽ được xem là rủi ro chuyển đổi.",
            ],
            "top_items": context["top_push"][:3] or context["watch"][:3],
            "next_actions": [
                "Ưu tiên kiểm tra nhóm nên quay thêm video trước khi phân bổ lịch quay.",
                "Rà soát sản phẩm nhiều lượt xem nhưng chưa bán được để sửa mở đầu video, lời kêu gọi mua hoặc ưu đãi.",
                "Cập nhật dữ liệu mới nếu cần quyết định cho hôm nay.",
            ],
        },
        "quick_questions": [
            "Store nào đang mạnh nhất?",
            "Các store được tính như thế nào?",
            "Sản phẩm nào có nhiều đơn từ video nhất ở store nào?",
        ],
    }

def _shop_insight_row(s, tone, sentence):
    """1 dòng = 1 câu (sentence). Số liệu giữ trong `item`, ẩn — ấn Analyze mới hiện."""
    name = s.get("shop_name") or "—"
    return {
        "id": f"shop-{name}",
        "tone": tone,
        "sentence": sentence,
        "item": {"type": "shop", "shop_name": name, "sold": int(s.get("sold") or 0),
                 "orders": int(s.get("orders") or 0), "products": int(s.get("products") or 0),
                 "video_orders": int(s.get("orders") or 0),
                 "order_metric": "video_attributed",
                 "videos": int(s.get("videos") or 0),
                 "uploaded_videos": int(s.get("videos") or 0),
                 "observed_videos": int(s.get("observed_videos") or 0),
                 "video_metric": "uploaded"},
    }

def _seller_insight_row(s, tone, sentence):
    name = s.get("user_name") or "—"
    return {
        "id": f"seller-{name}",
        "tone": tone,
        "sentence": sentence,
        "item": {"type": "seller", "user_name": name, "orders": int(s.get("orders") or 0),
                 "video_orders": int(s.get("orders") or 0),
                 "order_metric": "video_attributed",
                 "videos": int(s.get("videos") or 0), "uploaded_videos": int(s.get("videos") or 0),
                 "observed_videos": int(s.get("observed_videos") or 0),
                 "video_metric": "uploaded", "creators": int(s.get("creators") or 0)},
    }

def _notable_fallback_insights(stores, sellers, period="weekly", seller_scope=None):
    """Build verified headlines from video-attributed order metrics."""
    window = "ngày dữ liệu gần nhất" if period == "daily" else "7 ngày dữ liệu gần nhất"
    comparison_scope = f"trong phạm vi {seller_scope}" if seller_scope else "trên toàn hệ thống"
    out = []
    if stores:
        best = max(stores, key=lambda s: (s.get("orders") or 0, s.get("sold") or 0))
        out.append(_shop_insight_row(
            best,
            "positive",
            f"Shop {best.get('shop_name')} đang dẫn đầu về đơn từ video {comparison_scope}, xét {window}.",
        ))
        rest = [s for s in stores if s is not best and (s.get("videos") or 0) > 0]
        if rest:
            risk = min(rest, key=lambda s: (s.get("orders") or 0, -(s.get("vv") or 0)))
            out.append(_shop_insight_row(
                risk,
                "warning",
                f"Shop {risk.get('shop_name')} có video mới đăng nhưng đơn từ video còn thấp, nên xem lại.",
            ))
    if sellers:
        best = max(sellers, key=lambda s: s.get("orders") or 0)
        if seller_scope:
            seller_sentence = (
                f"{best.get('user_name')} đang được tổng hợp theo đơn từ video trong {window}; "
                "không so sánh với seller ngoài phạm vi được phân quyền."
            )
        else:
            seller_sentence = f"{best.get('user_name')} đang dẫn đầu về đơn từ video trên toàn hệ thống, xét {window}."
        out.append(_seller_insight_row(best, "blue", seller_sentence))
        rest = [s for s in sellers if s is not best and (s.get("videos") or 0) > 0]
        if rest:
            weak = min(rest, key=lambda s: s.get("orders") or 0)
            out.append(_seller_insight_row(
                weak,
                "warning",
                f"{weak.get('user_name')} đăng video mới nhưng đơn từ video còn thấp, cần hỗ trợ.",
            ))
    return out[:5]

def _insight_focus_items(context, insight_id):
    """Chọn 1-2 mục NỔI BẬT theo nhóm insight — không đẩy cả ngàn sản phẩm vào prompt."""
    iid = (insight_id or "").lower()
    if iid == "growth":
        items = context.get("top_push") or []
    elif iid == "risk":
        items = context.get("stop_or_warning") or context.get("high_view_no_sold_14d") or []
    elif iid == "breakout":
        items = (context.get("decision_groups") or {}).get("TEST_BY_MAX_VIEW") or []
    elif iid == "seller":
        items = context.get("seller_stats_7d") or []
    else:
        items = context.get("top_push") or []
    return items[:2]

def _short_item_name(item):
    if not item:
        return "N/A"
    if item.get("name"):
        return str(item.get("name"))
    if item.get("video_id"):
        product = item.get("product") or "Unknown product"
        shop = item.get("shop_name") or "Unknown shop"
        return f"{item.get('video_id')} | {product} | {shop}"
    if item.get("product") and item.get("shop_name"):
        return f"{item.get('product')} | {item.get('shop_name')}"
    if item.get("shop_name") and item.get("user_name"):
        return f"{item.get('shop_name')} | {item.get('user_name')}"
    return (
        item.get("product")
        or item.get("creator_name")
        or item.get("shop_name")
        or item.get("user_name")
        or "N/A"
    )

def _item_metric(item):
    if not item:
        return ""
    if item.get("value"):
        return str(item.get("value"))
    if item.get("final_decision"):
        parts = []
        if item.get("total_items_sold") is not None:
            parts.append(f"{int(item.get('total_items_sold') or 0):,} sản phẩm bán ra")
        if item.get("total_videos") is not None:
            parts.append(f"{int(item.get('total_videos') or 0):,} video")
        if item.get("pass_videos") is not None:
            parts.append(f"{int(item.get('pass_videos') or 0):,} video có tín hiệu")
        if item.get("avg_vv") is not None:
            parts.append(f"{int(item.get('avg_vv') or 0):,} view TB")
        if item.get("avg_prob_push") is not None:
            parts.append(f"điểm đẩy {float(item.get('avg_prob_push') or 0) * 100:.1f}%")
        if item.get("decision_reason_text"):
            parts.append(f"Lý do: {item.get('decision_reason_text')}")
        return " / ".join(parts)
    if item.get("orders") is not None:
        parts = [f"{int(item.get('orders') or 0):,} đơn từ video"]
        if item.get("sold") is not None:
            parts.append(f"{int(item.get('sold') or 0):,} sản phẩm bán ra")
        elif item.get("total_items_sold") is not None:
            parts.append(f"{int(item.get('total_items_sold') or 0):,} sản phẩm bán ra")
        if item.get("videos") is not None:
            parts.append(f"{int(item.get('videos') or 0):,} video")
        elif item.get("video_id") is not None and item.get("vv") is not None:
            parts.append(f"{int(item.get('vv') or 0):,} lượt xem")
        return " / ".join(parts)
    if item.get("total_items_sold") is not None:
        parts = [f"{int(item.get('total_items_sold') or 0):,} sản phẩm bán ra"]
        if item.get("avg_vv") is not None:
            parts.append(f"{int(item.get('avg_vv') or 0):,} lượt xem trung bình")
        return " / ".join(parts)
    if item.get("avg_vv") is not None:
        return f"{int(item.get('avg_vv') or 0):,} lượt xem trung bình"
    if item.get("vv") is not None:
        return f"{int(item.get('vv') or 0):,} lượt xem"
    return ""

def _top_items(items, limit=5):
    return [
        {"name": _short_item_name(item), "value": _item_metric(item)}
        for item in (items or [])[:limit]
    ]

def _num(item, field):
    try:
        return float(item.get(field) or 0)
    except (TypeError, ValueError):
        return 0.0

def _compact_label(value, limit=34):
    text = str(value or "N/A").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."

def _chart_name(item, fields):
    for field in fields:
        value = item.get(field)
        if value:
            return _compact_label(value)
    return "N/A"

def _ranking_chart(title, items, name_fields, series, limit=6, subtitle=None):
    rows = []
    for item in (items or [])[:limit]:
        if not isinstance(item, dict):
            continue
        row = {"name": _chart_name(item, name_fields)}
        has_value = False
        for s in series:
            value = _num(item, s["key"])
            row[s["key"]] = int(value) if float(value).is_integer() else round(value, 2)
            has_value = has_value or value > 0
        if has_value:
            rows.append(row)
    if not rows:
        return None
    return {
        "type": "bar",
        "title": title,
        "subtitle": subtitle or "",
        "xKey": "name",
        "series": series,
        "data": rows,
    }

def _daily_chart(context):
    rows = []
    for row in (context.get("daily_totals_14d") or [])[-14:]:
        rows.append({
            "name": str(row.get("report_date") or "")[-5:],
            "videos": int(_num(row, "videos")),
            "orders": int(_num(row, "orders")),
        })
    if not rows:
        return None
    return {
        "type": "line",
        "title": "Xu hướng video và đơn theo ngày",
        "subtitle": "Dựa trên dữ liệu ORCAS mới nhất trong 14 ngày gần nhất.",
        "xKey": "name",
        "series": [
            {"key": "videos", "label": "Video", "color": "#60a5fa"},
            {"key": "orders", "label": "Đơn", "color": "#22c55e"},
        ],
        "data": rows,
    }

def _store_daily_chart(store_context):
    shop_name = store_context.get("shop_name") or "store"
    rows = []
    for row in (store_context.get("daily") or [])[-14:]:
        rows.append({
            "name": str(row.get("report_date") or "")[-5:],
            "videos": int(_num(row, "videos")),
            "orders": int(_num(row, "orders")),
            "sold": int(_num(row, "sold")),
        })
    if not rows:
        return None
    return {
        "type": "line",
        "title": f"Xu hướng store {shop_name}",
        "subtitle": "Video, đơn và sản phẩm bán ra theo dữ liệu mới nhất.",
        "xKey": "name",
        "series": [
            {"key": "videos", "label": "Video", "color": "#60a5fa"},
            {"key": "orders", "label": "Đơn", "color": "#22c55e"},
            {"key": "sold", "label": "Bán ra", "color": "#a78bfa"},
        ],
        "data": rows,
    }

def _decision_chart(context):
    labels = {
        "CONTINUE_UP_VIDEO": "Nên đẩy",
        "ITERATE_MORE_VIDEO": "Thử tiếp",
        "PENDING": "Theo dõi",
        "STOP_UP_VIDEO": "Dừng",
        "WARNING_UNDER_UPLOADED": "Cảnh báo",
        "TEST_BY_MAX_VIEW": "Test view",
    }
    rows = [
        {"name": labels.get(key, key), "count": int(value or 0)}
        for key, value in (context.get("decision_counts") or {}).items()
        if value
    ]
    if not rows:
        return None
    rows.sort(key=lambda r: r["count"], reverse=True)
    return {
        "type": "bar",
        "title": "Phân bổ nhóm dự đoán",
        "subtitle": "Số sản phẩm trong từng nhóm hành động.",
        "xKey": "name",
        "series": [{"key": "count", "label": "Sản phẩm", "color": "#8b5cf6"}],
        "data": rows,
    }

def _chart_for_mode(mode, items, context):
    if mode in {"locked_store_ranking", "locked_store_overview", "locked_store_methodology"}:
        return _ranking_chart(
            "Top store theo đơn",
            items or context.get("store_stats_7d"),
            ["shop_name", "user_name"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
            ],
        )
    if mode in {"locked_product_ranking", "locked_product_overview", "locked_product_methodology"}:
        return _ranking_chart(
            "Top sản phẩm theo đơn",
            items or context.get("product_order_stats_14d"),
            ["product", "shop_name"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
            ],
        )
    if mode in {"locked_video_ranking", "locked_video_overview", "locked_video_methodology"}:
        return _ranking_chart(
            "Top video theo đơn",
            items or context.get("video_order_stats_14d"),
            ["video_id", "product"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "vv", "label": "Lượt xem", "color": "#60a5fa"},
            ],
        )
    if mode in {"locked_seller_ranking", "locked_seller_overview"}:
        return _ranking_chart(
            "Top seller/team theo đơn",
            items or context.get("seller_stats_7d"),
            ["user_name"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "videos", "label": "Video", "color": "#60a5fa"},
            ],
        )
    if mode in {"locked_push_recommendation", "locked_action_plan"}:
        return _ranking_chart(
            "Ứng viên nên ưu tiên",
            items or context.get("top_push") or context.get("watch"),
            ["product", "shop_name"],
            [
                {"key": "total_items_sold", "label": "Bán ra", "color": "#22c55e"},
                {"key": "avg_vv", "label": "Lượt xem TB", "color": "#60a5fa"},
            ],
        )
    if mode in {"locked_risk_review", "locked_avoid_push"}:
        return _ranking_chart(
            "Nhóm cần xử lý",
            items or context.get("stop_or_warning") or context.get("high_view_no_sold_14d"),
            ["product", "shop_name"],
            [
                {"key": "avg_vv", "label": "Lượt xem TB", "color": "#fb923c"},
                {"key": "total_items_sold", "label": "Bán ra", "color": "#ef4444"},
            ],
        )
    if mode == "locked_daily_chart":
        return _daily_chart(context)
    if mode == "locked_decision_chart":
        return _decision_chart(context)
    return None

def _normalize_chart(chart, fact_index=None):
    if not isinstance(chart, dict):
        return None
    data = chart.get("data")
    series = chart.get("series")
    if not isinstance(data, list) or not data or not isinstance(series, list) or not series:
        return None
    safe_series = []
    for item in series[:4]:
        if not isinstance(item, dict) or not item.get("key"):
            continue
        safe_series.append({
            "key": str(item.get("key")),
            "label": str(item.get("label") or item.get("key")),
            "color": str(item.get("color") or "#60a5fa"),
        })
    if not safe_series:
        return None
    x_key = str(chart.get("xKey") or "name")
    safe_data = []
    for row in data[:12]:
        if not isinstance(row, dict):
            continue
        clean = {str(k): v for k, v in row.items() if isinstance(k, str)}
        if fact_index is not None:
            # Hybrid guard: keep the model's chosen shape but re-ground every metric
            # on real context numbers. Drop entities/metrics we cannot verify so the
            # chart can never display a fabricated value.
            facts = _facts_for_name(fact_index, clean.get(x_key))
            if not facts:
                continue
            verified = False
            for s in safe_series:
                metric = s["key"]
                if metric not in clean:
                    continue
                if metric in facts:
                    clean[metric] = facts[metric]
                    verified = True
                else:
                    clean.pop(metric, None)
            if not verified:
                continue
        safe_data.append(clean)
    if not safe_data:
        return None
    return {
        "type": str(chart.get("type") or "bar"),
        "title": str(chart.get("title") or "Biểu đồ"),
        "subtitle": str(chart.get("subtitle") or ""),
        "xKey": x_key,
        "series": safe_series,
        "data": safe_data,
    }

_FACT_NAME_FIELDS = ("name", "product", "shop_name", "video_id", "creator_name", "user_name", "report_date")

_FACT_METRIC_FIELDS = (
    "orders", "sold", "vv", "videos", "likes", "avg_vv", "count",
    "total_items_sold", "total_videos",
)

def _fact_number(value):
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else round(number, 2)

def _build_fact_index(context):
    """Index every real metric the model can see (keyed by entity name) so a
    model-proposed chart can be re-grounded on true numbers (hybrid charting)."""
    if not isinstance(context, dict):
        return {}
    index = {}
    for list_key in (
        "store_stats_7d", "product_order_stats_14d", "video_order_stats_14d",
        "seller_stats_7d", "high_view_no_sold_14d", "daily_totals_14d",
        "top_push", "watch", "stop_or_warning",
    ):
        for row in context.get(list_key) or []:
            if not isinstance(row, dict):
                continue
            metrics = {}
            for metric in _FACT_METRIC_FIELDS:
                if row.get(metric) is None:
                    continue
                number = _fact_number(row.get(metric))
                if number is not None:
                    metrics[metric] = number
            # Map decision-table aliases onto the chart series keys.
            if "sold" not in metrics and "total_items_sold" in metrics:
                metrics["sold"] = metrics["total_items_sold"]
            if "videos" not in metrics and "total_videos" in metrics:
                metrics["videos"] = metrics["total_videos"]
            if not metrics:
                continue
            for field in _FACT_NAME_FIELDS:
                raw = row.get(field)
                if raw in (None, ""):
                    continue
                key = _message_key(str(raw)).strip()
                if len(key) < 2:
                    continue
                bucket = index.setdefault(key, {})
                for metric, number in metrics.items():
                    bucket.setdefault(metric, number)
    return index

def _facts_for_name(fact_index, name):
    if not fact_index or name in (None, ""):
        return None
    key = _message_key(str(name)).strip().rstrip(".")
    if not key:
        return None
    if key in fact_index:
        return fact_index[key]
    # Tolerate compact/truncated labels the model may shorten.
    for indexed_key, metrics in fact_index.items():
        if len(key) >= 4 and (indexed_key.startswith(key) or key.startswith(indexed_key)):
            return metrics
    return None

def _quality_reasons(context, reasons):
    result = list(reasons)
    quality = context.get("data_quality_notes", {})
    if quality.get("is_data_stale"):
        result.append(_quality_summary(context))
    return result[:4]

def _locked_panel(title, answer, reasons, top_items, next_actions, context, mode, include_quality=True, chart=None):
    payload = {
        "title": title,
        "answer": answer,
        "reasons": _quality_reasons(context, reasons) if include_quality else list(reasons)[:4],
        "top_items": _top_items(top_items),
        "next_actions": next_actions,
        "locked": True,
        "analysis_mode": mode,
    }
    # Chart đã tắt: chỉ phân tích + alert, không gắn biểu đồ.
    return payload

def _wants_chart(message):
    raw = str(message or "").casefold()
    key = _message_key(message)
    if any(token in key for token in (
        "bieu do", "do thi", "chart", "graph", "ve bieu", "ve do",
        "visual", "so sanh bang bieu", "xu huong"
    )):
        return True

    draw_request = (
        "vẽ" in raw
        or "vẽ" in raw
        or _has_phrase(key, "draw")
        or _has_phrase(key, "ve cho")
        or _has_phrase(key, "ve giup")
    )
    chart_targets = [
        "store", "shop", "cua hang", "san pham", "product", "video",
        "seller", "team", "don", "ra don", "ban ra", "view", "luot xem",
    ]
    return draw_request and _has_any(key, chart_targets)

def _store_drilldown_chart_panel(message, context, intent, wants_daily):
    store_context = context.get("referenced_store")
    if not store_context:
        return None

    shop_name = store_context.get("shop_name") or "store này"
    summary = store_context.get("summary") or {}
    products = store_context.get("products") or []
    videos = store_context.get("videos") or []
    key = _plain_text(message)
    features = intent.get("features", {}) if intent else {}
    asks_video_detail = features.get("asks_video") or "video" in key or "clip" in key

    if not summary and not products and not videos:
        return _locked_panel(
            f"Chưa có dữ liệu cho store {shop_name}",
            f"Mình đã nhận ra bạn đang hỏi store {shop_name}, nhưng dữ liệu hiện tại chưa có đủ dòng để vẽ biểu đồ riêng cho store này.",
            [
                "Có thể store chưa có dữ liệu trong lần tải gần nhất.",
                "Cũng có thể tên store trong hệ thống khác một chút so với cách bạn nhập.",
            ],
            [],
            ["Kiểm tra lại tên store trong tab Database/Videos.", "Nếu store mới vừa thêm, hãy cập nhật lại dữ liệu trước khi hỏi AI."],
            context,
            "locked_store_drilldown",
        )

    if wants_daily:
        chart = _store_daily_chart(store_context)
        return _locked_panel(
            f"Biểu đồ store {shop_name}",
            f"Mình đã vẽ xu hướng riêng của store {shop_name} theo video, đơn và sản phẩm bán ra trong dữ liệu gần nhất.",
            [
                "Biểu đồ này chỉ lấy dữ liệu của store bạn nhắc tới, không trộn với top store chung.",
                "Đường đơn giúp nhìn nhanh ngày nào store bán tốt hoặc bị rớt.",
                "Đường video giúp kiểm tra store có đang được lên nội dung đều hay không.",
            ],
            products[:5] or videos[:5],
            ["Nếu đơn rớt nhưng video vẫn đều, hãy kiểm tra sản phẩm, ưu đãi và lời kêu gọi mua.", "Nếu video cũng rớt, cần kiểm tra lịch upload của store này."],
            context,
            "locked_store_drilldown",
            chart=chart,
        )

    if asks_video_detail:
        chart = _ranking_chart(
            f"Top video trong store {shop_name}",
            videos,
            ["video_id", "product"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
            ],
            subtitle="Xếp theo video có đơn và sản phẩm bán ra tốt nhất trong store này.",
        )
        return _locked_panel(
            f"Biểu đồ video store {shop_name}",
            f"Mình đã vẽ riêng các video mạnh nhất trong store {shop_name}, ưu tiên video có đơn và sản phẩm bán ra thật.",
            [
                "Biểu đồ này chỉ dùng video thuộc store bạn nhắc tới.",
                "Video có đơn được ưu tiên hơn video chỉ nhiều lượt xem.",
                "Nếu video view cao nhưng ít đơn, nên sửa nội dung hoặc ưu đãi trước khi quay thêm.",
            ],
            videos[:6],
            ["Lấy top video làm mẫu cho hook, góc quay và lời kêu gọi mua.", "Kiểm tra các video nhiều view nhưng ít đơn để sửa khả năng chốt đơn."],
            context,
            "locked_store_drilldown",
            chart=chart,
        )

    chart = _ranking_chart(
        f"Top sản phẩm trong store {shop_name}",
        products,
        ["product", "creator_name"],
        [
            {"key": "orders", "label": "Đơn", "color": "#22c55e"},
            {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
        ],
        subtitle="Xếp theo sản phẩm có đơn và sản phẩm bán ra tốt nhất trong store này.",
    )
    total_orders = int(_num(summary, "orders"))
    total_sold = int(_num(summary, "sold"))
    total_videos = int(_num(summary, "videos"))
    return _locked_panel(
        f"Biểu đồ store {shop_name}",
        f"Mình đã vẽ riêng store {shop_name}: hiện có {total_orders:,} đơn, {total_sold:,} sản phẩm bán ra từ {total_videos:,} video trong dữ liệu gần nhất.",
        [
            "Biểu đồ này chỉ lấy sản phẩm thuộc store bạn nhắc tới, không phải bảng top store chung.",
            "Sản phẩm được xếp theo đơn trước, sau đó xem thêm số sản phẩm bán ra.",
            "Cách này giúp biết sản phẩm nào đang kéo kết quả cho riêng store đó.",
        ],
        products[:6],
        ["Ưu tiên quay thêm cho sản phẩm đang có đơn trong store này.", "Với sản phẩm nhiều view nhưng ít đơn, hãy sửa nội dung, ưu đãi hoặc lời kêu gọi mua trước."],
        context,
        "locked_store_drilldown",
        chart=chart,
    )

def _store_drilldown_overview_panel(context):
    store_context = context.get("referenced_store")
    if not store_context:
        return None

    shop_name = store_context.get("shop_name") or "store này"
    summary = store_context.get("summary") or {}
    products = store_context.get("products") or []
    videos = store_context.get("videos") or []

    if not summary and not products and not videos:
        return _locked_panel(
            f"Tổng quan store {shop_name}",
            f"Mình đã nhận ra bạn đang hỏi store {shop_name}, nhưng dữ liệu hiện tại chưa có đủ dòng để phân tích riêng store này.",
            [
                "Có thể store chưa có dữ liệu trong lần tải gần nhất.",
                "Cũng có thể tên store trong hệ thống khác một chút so với cách bạn nhập.",
            ],
            [],
            ["Kiểm tra lại tên store trong tab Database/Videos.", "Nếu store mới vừa thêm, hãy cập nhật lại dữ liệu trước khi hỏi AI."],
            context,
            "locked_store_drilldown",
        )

    chart = _ranking_chart(
        f"Top sản phẩm trong store {shop_name}",
        products,
        ["product", "creator_name"],
        [
            {"key": "orders", "label": "Đơn", "color": "#22c55e"},
            {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
        ],
        subtitle="Xếp theo sản phẩm có đơn và sản phẩm bán ra tốt nhất trong store này.",
    )
    total_orders = int(_num(summary, "orders"))
    total_sold = int(_num(summary, "sold"))
    total_videos = int(_num(summary, "videos"))
    return _locked_panel(
        f"Tổng quan store {shop_name}",
        f"Store {shop_name} hiện có {total_orders:,} đơn, {total_sold:,} sản phẩm bán ra từ {total_videos:,} video trong dữ liệu gần nhất.",
        [
            "Mình chỉ lấy dữ liệu của store bạn nhắc tới, không lấy top store chung.",
            "Store được nhìn theo đơn trước, sau đó xem thêm số sản phẩm bán ra và số video.",
            "Sản phẩm trong biểu đồ là nhóm đang kéo kết quả cho riêng store này.",
        ],
        products[:6] or videos[:6],
        ["Hỏi tiếp video nào đang kéo đơn trong store này.", "Ưu tiên quay thêm cho sản phẩm đang có đơn trong store này."],
        context,
        "locked_store_drilldown",
        chart=chart,
    )

def _store_metric_panel(message, context):
    lifetime_context = context.get("referenced_store_lifetime")
    if not lifetime_context:
        return None

    shop_name = lifetime_context.get("shop_name") or "store này"
    summary = lifetime_context.get("summary") or {}
    top_products = lifetime_context.get("top_products_by_view") or []

    if not summary:
        return _locked_panel(
            f"Chưa có số liệu cho store {shop_name}",
            f"Mình đã nhận ra bạn đang hỏi store {shop_name}, nhưng hiện chưa có video nào của store này trong dữ liệu ORCAS.",
            [
                "Có thể store chưa được đồng bộ video vào hệ thống.",
                "Cũng có thể tên store trong hệ thống khác một chút so với cách bạn nhập.",
            ],
            [],
            [
                "Kiểm tra lại tên store trong tab Database/Videos.",
                "Cập nhật dữ liệu mới rồi hỏi lại AI Partner.",
            ],
            context,
            "locked_store_metric",
        )

    target = _store_metric_target(message)
    total_views = int(_num(summary, "vv"))
    total_orders = int(_num(summary, "orders"))
    total_sold = int(_num(summary, "sold"))
    total_videos = int(_num(summary, "videos"))
    total_products = int(_num(summary, "products"))
    total_creators = int(_num(summary, "creators"))
    first_date = str(summary.get("first_post_date") or "")
    latest_date = str(summary.get("latest_report_date") or "")
    date_text = ""
    if first_date and latest_date:
        date_text = f" từ {first_date} đến {latest_date}"
    elif latest_date:
        date_text = f" tới dữ liệu mới nhất ngày {latest_date}"

    if target == "orders":
        title = f"Tổng đơn của store {shop_name}"
        answer = (
            f"Store {shop_name} hiện có tổng {total_orders:,} đơn trong dữ liệu ORCAS{date_text}. "
            f"Cùng nhóm video này ghi nhận {total_sold:,} sản phẩm bán ra và {total_views:,} lượt xem."
        )
    elif target == "sold":
        title = f"Tổng sản phẩm bán ra của store {shop_name}"
        answer = (
            f"Store {shop_name} hiện có tổng {total_sold:,} sản phẩm bán ra trong dữ liệu ORCAS{date_text}. "
            f"Cùng nhóm video này ghi nhận {total_orders:,} đơn và {total_views:,} lượt xem."
        )
    elif target == "videos":
        title = f"Tổng video của store {shop_name}"
        answer = (
            f"Store {shop_name} hiện có {total_videos:,} video trong dữ liệu ORCAS{date_text}. "
            f"Các video này đang có tổng {total_views:,} lượt xem, {total_orders:,} đơn và {total_sold:,} sản phẩm bán ra."
        )
    elif target == "views":
        title = f"Tổng lượt xem store {shop_name}"
        answer = (
            f"Store {shop_name} hiện có tổng {total_views:,} lượt xem từ các video đang có trong hệ thống{date_text}. "
            f"Cùng nhóm video này ghi nhận {total_orders:,} đơn và {total_sold:,} sản phẩm bán ra."
        )
    else:
        title = f"Tổng quan store {shop_name}"
        answer = (
            f"Store {shop_name} hiện có {total_views:,} lượt xem, {total_orders:,} đơn, "
            f"{total_sold:,} sản phẩm bán ra và {total_videos:,} video trong dữ liệu ORCAS{date_text}."
        )

    reasons = [
        f"Tính trên {total_videos:,} video, {total_products:,} sản phẩm và {total_creators:,} account của store này.",
        "Mỗi video chỉ lấy dòng dữ liệu mới nhất, nên không cộng lặp cùng một video qua nhiều ngày.",
    ]
    if latest_date:
        reasons.append(f"Dữ liệu mới nhất của store này là ngày {latest_date}.")
    reasons.append("Con số này là phần ORCAS đang lưu được, nên nếu có video cũ chưa nhập vào hệ thống thì cần đồng bộ thêm.")

    chart = _ranking_chart(
        f"Top sản phẩm theo lượt xem - {shop_name}",
        top_products,
        ["product", "creator_name"],
        [
            {"key": "vv", "label": "Lượt xem", "color": "#60a5fa"},
            {"key": "orders", "label": "Đơn", "color": "#22c55e"},
        ],
        subtitle="Xếp theo tổng lượt xem của từng sản phẩm trong store này.",
    )
    return _locked_panel(
        title,
        answer,
        reasons,
        top_products[:5],
        [
            f"Hỏi tiếp: Sản phẩm nào trong {shop_name} kéo view nhiều nhất?",
            f"Hỏi tiếp: Store {shop_name} có sản phẩm nào ra đơn tốt?",
            f"Hỏi tiếp: Vẽ biểu đồ top sản phẩm của store {shop_name}.",
        ],
        context,
        "locked_store_metric",
        chart=chart,
    )

def _store_scoped_ranking_panel(context, intent_name):
    store_context = context.get("referenced_store")
    if not store_context:
        return None

    shop_name = store_context.get("shop_name") or "store này"
    if intent_name == "video_ranking":
        videos = store_context.get("videos") or []
        if not videos:
            return _locked_panel(
                f"Top video trong store {shop_name}",
                f"Mình đã nhận ra bạn đang hỏi store {shop_name}, nhưng hiện chưa có video đủ dữ liệu để xếp hạng riêng store này.",
                [
                    "Có thể store chưa có video trong lần đồng bộ gần nhất.",
                    "Cũng có thể tên store trong hệ thống khác một chút so với cách bạn nhập.",
                ],
                [],
                [
                    "Kiểm tra lại tên store trong tab Videos.",
                    "Cập nhật dữ liệu mới rồi hỏi lại AI Partner.",
                ],
                context,
                "locked_store_video_ranking",
            )
        best = videos[0]
        chart = _ranking_chart(
            f"Top video trong store {shop_name}",
            videos,
            ["video_id", "product"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
            ],
            subtitle="Chỉ lấy video thuộc store được hỏi.",
        )
        return _locked_panel(
            f"Video mạnh nhất trong store {shop_name}",
            f"Trong store {shop_name}, video mạnh nhất hiện là {best.get('video_id')} của sản phẩm {best.get('product')}, đạt {int(best.get('orders') or 0):,} đơn, {int(best.get('sold') or 0):,} sản phẩm bán ra và {int(best.get('vv') or 0):,} lượt xem.",
            [
                "Danh sách này chỉ lấy video thuộc đúng store bạn nhắc tới.",
                "Video được xếp theo đơn trước, sau đó mới xét sản phẩm bán ra và lượt xem.",
                "Video nhiều lượt xem nhưng ít đơn không tự động được xem là mạnh nhất.",
            ],
            videos[:5],
            [
                "Dùng video top làm mẫu cho hook, góc quay và lời kêu gọi mua.",
                "Kiểm tra video nhiều view nhưng ít đơn để sửa khả năng chốt đơn.",
                f"Hỏi tiếp: Sản phẩm nào trong {shop_name} ra đơn tốt nhất?",
            ],
            context,
            "locked_store_video_ranking",
            chart=chart,
        )

    if intent_name == "product_ranking":
        products = store_context.get("products") or []
        if not products:
            return _locked_panel(
                f"Top sản phẩm trong store {shop_name}",
                f"Mình đã nhận ra bạn đang hỏi store {shop_name}, nhưng hiện chưa có sản phẩm đủ dữ liệu để xếp hạng riêng store này.",
                [
                    "Có thể store chưa có video trong lần đồng bộ gần nhất.",
                    "Cũng có thể tên store trong hệ thống khác một chút so với cách bạn nhập.",
                ],
                [],
                [
                    "Kiểm tra lại tên store trong tab Videos.",
                    "Cập nhật dữ liệu mới rồi hỏi lại AI Partner.",
                ],
                context,
                "locked_store_product_ranking",
            )
        best = products[0]
        chart = _ranking_chart(
            f"Top sản phẩm trong store {shop_name}",
            products,
            ["product", "creator_name"],
            [
                {"key": "orders", "label": "Đơn", "color": "#22c55e"},
                {"key": "sold", "label": "Bán ra", "color": "#60a5fa"},
            ],
            subtitle="Chỉ lấy sản phẩm thuộc store được hỏi.",
        )
        return _locked_panel(
            f"Sản phẩm mạnh nhất trong store {shop_name}",
            f"Trong store {shop_name}, sản phẩm mạnh nhất hiện là {best.get('product')}, đạt {int(best.get('orders') or 0):,} đơn, {int(best.get('sold') or 0):,} sản phẩm bán ra từ {int(best.get('videos') or 0):,} video.",
            [
                "Danh sách này chỉ lấy sản phẩm thuộc đúng store bạn nhắc tới.",
                "Sản phẩm được xếp theo đơn trước, sau đó mới xét sản phẩm bán ra, số video và lượt xem.",
                "Nếu sản phẩm nhiều lượt xem nhưng ít đơn, cần sửa nội dung hoặc ưu đãi trước khi quay thêm.",
            ],
            products[:5],
            [
                "Ưu tiên quay thêm cho sản phẩm có đơn thật và còn tín hiệu tốt.",
                "Kiểm tra sản phẩm nhiều view nhưng ít đơn để sửa nội dung hoặc lời kêu gọi mua.",
                f"Hỏi tiếp: Video nào trong {shop_name} đang kéo đơn tốt nhất?",
            ],
            context,
            "locked_store_product_ranking",
            chart=chart,
        )

    return None

def _store_owner_panel(store_context, context):
    """Answer "who owns store X" with the seller (user_name), not a sales dump."""
    summary = store_context.get("summary") or {}
    shop_name = store_context.get("shop_name") or summary.get("shop_name") or "store này"
    owner = summary.get("user_name")

    # Fallback: look up in the complete shops master table if drilldown has no user_name
    if not owner and shop_name and shop_name != "store này":
        owner = (context.get("shop_seller_map") or {}).get(shop_name)

    creators = []
    for item in (store_context.get("products") or []) + (store_context.get("videos") or []):
        name = item.get("creator_name")
        if name and name not in creators:
            creators.append(name)

    if not owner:
        return _locked_panel(
            f"Chủ sở hữu store {shop_name}",
            f"Mình chưa xác định được seller phụ trách store {shop_name}. Store này có thể chưa được đăng ký trong hệ thống hoặc chưa có dữ liệu.",
            ["Kiểm tra tên store trong tab Database.", "Nếu store mới, thêm vào tab Database trước."],
            [],
            ["Kiểm tra lại tên store trong tab Database/Videos.", "Cập nhật dữ liệu mới rồi hỏi lại."],
            context,
            "locked_store_owner",
        )

    creator_text = f" Các account đang đăng cho store: {', '.join(creators[:5])}." if creators else ""
    return _locked_panel(
        f"Chủ sở hữu store {shop_name}",
        f"Store {shop_name} thuộc seller {owner}.{creator_text}",
        [
            "Mình tra theo seller (user_name) gắn với store này trong dữ liệu gần nhất.",
            "Mỗi store do một seller phụ trách; creator là account đăng video cho store đó.",
        ],
        [{"name": owner, "value": "seller phụ trách"}]
        + [{"name": c, "value": "creator"} for c in creators[:4]],
        [
            f"Hỏi tiếp: Store {shop_name} có sản phẩm nào ra đơn tốt?",
            f"Hỏi tiếp: Vì sao store {shop_name} ít đơn?",
        ],
        context,
        "locked_store_owner",
    )

def _alerts_chart(by_type, selected_types=None):
    """Bar chart of alert counts per type, straight from the authoritative
    summary so the visual never disagrees with the text."""
    selected = [t for t in (selected_types or []) if t in (by_type or {})]
    entries = (
        [(t, by_type.get(t)) for t in selected]
        if selected
        else list((by_type or {}).items())
    )
    rows = [
        {"name": ALERT_TYPE_LABELS.get(t, t), "count": int(n or 0)}
        for t, n in entries if n
    ]
    if not rows:
        return None
    rows.sort(key=lambda r: r["count"], reverse=True)
    return {
        "type": "bar",
        "title": "Cảnh báo theo loại",
        "subtitle": "Số cảnh báo đang mở theo từng loại.",
        "xKey": "name",
        "series": [{"key": "count", "label": "Cảnh báo", "color": "#ef4444"}],
        "data": rows,
    }

def _alert_error_panel(block, context):
    error_text = block.get("error") or "Không rõ nguyên nhân."
    return _locked_panel(
        "Chưa đọc được cảnh báo",
        "Mình chưa đọc được dữ liệu cảnh báo lúc này, nên không thể kết luận là hệ thống đang ổn. Cần kiểm tra lại backend cảnh báo hoặc thử tải lại dữ liệu.",
        [
            "Engine phát hiện bất thường trả lỗi thay vì danh sách cảnh báo.",
            f"Lỗi kỹ thuật: {error_text}",
            "Khi chưa đọc được cảnh báo, AI Partner sẽ không nói 'không có cảnh báo' để tránh kết luận sai.",
        ],
        [],
        [
            "Mở tab Cảnh báo để kiểm tra endpoint Alerts.",
            "Restart backend nếu endpoint Alerts đang lỗi.",
            "Sau khi cảnh báo đọc được, hỏi lại loại cần xem như account đứng view hoặc video tụt view.",
        ],
        context,
        "locked_alerts_error",
        include_quality=False,
    )

def _alerts_panel(message, context):
    """Answer alert/anomaly questions ("account nào đang đứng view", "video nào tụt
    mạnh", "có cảnh báo gì không") straight from the live Alerts system.

    Counts ALWAYS come from the authoritative summary (summary.by_type / total),
    never from the trimmed example list — otherwise the AI would claim a category
    is empty just because its examples were sampled out of the context window."""
    block = context.get("alerts") or {}
    if block.get("status") == "error":
        return _alert_error_panel(block, context)

    alerts = block.get("alerts") or []
    summary = block.get("summary") or {}
    by_type = summary.get("by_type") or {}
    total = int(summary.get("total") or 0)
    msg = _message_key(message)

    wanted = _alert_types_in_message(msg)
    focused = [a for a in alerts if a.get("type") in wanted] if wanted else alerts
    count = sum(int(by_type.get(t) or 0) for t in wanted) if wanted else total

    chart = _alerts_chart(by_type, wanted)
    if wanted and chart:
        chart["title"] = "C\u1ea3nh b\u00e1o \u0111ang h\u1ecfi"
        chart["subtitle"] = "S\u1ed1 c\u1ea3nh b\u00e1o c\u1ee7a lo\u1ea1i b\u1ea1n \u0111ang h\u1ecfi."

    # count == 0 is the ONLY thing that justifies a "none found" answer, and it is
    # read from the summary — not from whether examples survived trimming.
    if count == 0:
        if wanted:
            labels = ", ".join(ALERT_TYPE_LABELS.get(t, t) for t in wanted)
            answer = f"Hiện không phát hiện trường hợp {labels} nào trong dữ liệu mới nhất."
        elif total == 0:
            answer = "Hiện hệ thống không phát hiện cảnh báo bất thường nào trong dữ liệu mới nhất. Tình hình đang ổn."
        else:
            answer = "Mình chưa khớp được loại cảnh báo bạn hỏi. Bạn có thể hỏi rõ: account đứng view, video tụt view, sản phẩm rớt đơn, view cao không đơn, hay account ngừng cập nhật."
        return _locked_panel(
            "Cảnh báo bất thường",
            answer,
            [
                f"Tổng số cảnh báo đang mở: {total}.",
                "Cảnh báo được tính từ biến động theo ngày (view/đơn/sản phẩm bán ra) trên dữ liệu mới nhất.",
            ],
            [],
            [
                "Hỏi: Account nào đang đứng view?",
                "Hỏi: Video nào đang tụt view mạnh?",
                "Hỏi: Có video nào bùng nổ view để đẩy thêm không?",
            ],
            context,
            "locked_alerts_review",
            chart=chart,
        )

    if wanted and len(wanted) == 1:
        type_label = ALERT_TYPE_LABELS.get(wanted[0], "cảnh báo")
        heading = f"Cảnh báo: {type_label}"
        lead = f"Hiện có {count} trường hợp {type_label}"
    else:
        heading = "Cảnh báo bất thường"
        lead = f"Hiện có {count} cảnh báo đang mở"

    names = [_alert_label(a.get("entity")) for a in focused[:5]]
    # When the asked-for type has more cases than the examples we carried, say so
    # honestly instead of implying the listed ones are all of them.
    if names:
        more = f" (xem {len(names)} ví dụ tiêu biểu bên dưới)" if count > len(names) else ""
        answer = f"{lead}{more}. Đáng chú ý nhất: {names[0]}."
    else:
        answer = f"{lead}. Chi tiết xem trong tab Cảnh báo."

    top_items = [
        {"name": _alert_label(a.get("entity")), "value": a.get("title") or a.get("type")}
        for a in focused[:5]
    ]
    reasons = [a.get("detail") for a in focused[:3] if a.get("detail")]
    if by_type:
        breakdown = ", ".join(
            f"{ALERT_TYPE_LABELS.get(t, t)}: {n}" for t, n in by_type.items()
        )
        reasons.append(f"Phân loại cảnh báo hiện tại — {breakdown}.")

    return _locked_panel(
        heading,
        answer,
        reasons,
        top_items,
        [
            "Xem chi tiết đầy đủ trong tab Cảnh báo.",
            "Ưu tiên xử lý các cảnh báo mức Cao trước.",
            "Với video bùng nổ view, cân nhắc quay/đẩy thêm ngay khi còn nóng.",
        ],
        context,
        "locked_alerts_review",
        chart=chart,
    )

def _decision_group_panel(context, decision_keys):
    decision_groups = context.get("decision_groups") or {}
    decision_counts = context.get("decision_counts") or {}
    selected_keys = [key for key in decision_keys if key in DECISION_LABELS]
    if not selected_keys:
        selected_keys = ["CONTINUE_UP_VIDEO", "ITERATE_MORE_VIDEO", "PENDING", "STOP_UP_VIDEO"]

    items = []
    count_parts = []
    for key in selected_keys:
        group_items = decision_groups.get(key) or []
        count_parts.append(f"{DECISION_LABELS.get(key, key)}: {int(decision_counts.get(key, len(group_items)) or 0)}")
        items.extend(group_items[:5])

    labels = ", ".join(DECISION_LABELS.get(key, key) for key in selected_keys)
    answer = (
        f"Mình đọc được nhóm {labels} từ kết quả dự đoán hiện tại. "
        f"Số lượng hiện tại: {', '.join(count_parts)}. Mỗi sản phẩm bên dưới có kèm dữ liệu và lý do gán nhãn."
    )
    if not items:
        answer = f"Hiện chưa có sản phẩm nào thuộc nhóm {labels} trong dữ liệu dự đoán đang có."

    return _locked_panel(
        "Lý do theo nhãn dự đoán",
        answer,
        [
            "Nhãn do logic dự đoán của backend gán trước; AI chỉ đọc lại và giải thích bằng dữ liệu.",
            "Các số liệu chính gồm số sản phẩm bán ra, số video, video có tín hiệu, lượt xem trung bình và điểm đẩy.",
            "Nếu sản phẩm bị PENDING hoặc WARNING, thường là vì chưa đủ video hoặc tín hiệu chưa đủ chắc.",
        ],
        items[:8],
        [
            "Ưu tiên PUSH VIDEO trước nếu sản phẩm còn phù hợp vận hành.",
            "Với ITERATE/PENDING, thử thêm hook, góc quay, ưu đãi hoặc chờ thêm dữ liệu.",
            "Với STOP/WARNING, kiểm tra lại số video test, nội dung và khả năng ra đơn trước khi quay tiếp.",
        ],
        context,
        "locked_decision_group_review",
    )

def _chart_request_panel(message, context, intent):
    if not _wants_chart(message):
        return None

    key = _plain_text(message)
    features = intent.get("features", {}) if intent else {}
    wants_daily = any(token in key for token in ("theo ngay", "hang ngay", "xu huong", "trend", "7 ngay", "14 ngay"))
    store_panel = _store_drilldown_chart_panel(message, context, intent, wants_daily)
    if store_panel:
        return store_panel

    if wants_daily:
        return _locked_panel(
            "Biểu đồ xu hướng theo ngày",
            "Mình đã vẽ xu hướng video và đơn theo ngày từ dữ liệu ORCAS mới nhất.",
            [
                "Biểu đồ dùng dữ liệu theo ngày đã có trong hệ thống.",
                "Đường video cho biết lượng nội dung được đưa lên từng ngày.",
                "Đường đơn giúp nhìn nhanh ngày nào có sức bán tốt hoặc bị rớt.",
            ],
            [],
            [
                "Nếu đơn rớt trong khi video vẫn nhiều, hãy kiểm tra lại sản phẩm, ưu đãi và lời kêu gọi mua.",
                "Nếu video giảm nhiều ngày liền, cần kiểm tra lịch upload của team/store.",
                "Hỏi tiếp store hoặc sản phẩm cụ thể nếu cần bóc nguyên nhân.",
            ],
            context,
            "locked_daily_chart",
            chart=_daily_chart(context),
        )

    if features.get("asks_store") or "store" in key or "shop" in key:
        items = context.get("store_stats_7d", [])
        return _locked_panel(
            "Biểu đồ top store",
            "Mình đã vẽ top store theo đơn và số sản phẩm bán ra trong 7 ngày dữ liệu gần nhất.",
            ["Store được xếp theo đơn trước, sau đó xem thêm số sản phẩm bán ra."],
            items[:6],
            ["Mở store top để xem sản phẩm nào đang kéo đơn.", "So sánh store có nhiều video nhưng ít đơn để tìm điểm nghẽn."],
            context,
            "locked_store_ranking",
        )

    if features.get("asks_video") or "video" in key:
        items = context.get("video_order_stats_14d", [])
        return _locked_panel(
            "Biểu đồ top video",
            "Mình đã vẽ top video theo đơn và lượt xem để bạn nhìn nhanh video nào đang kéo kết quả.",
            ["Video có đơn được ưu tiên hơn video chỉ nhiều lượt xem."],
            items[:6],
            ["Dùng top video làm mẫu cho hook, góc quay và lời kêu gọi mua.", "Kiểm tra các video nhiều view nhưng ít đơn để sửa chuyển đổi."],
            context,
            "locked_video_ranking",
        )

    if features.get("asks_seller") or "seller" in key or "team" in key:
        items = context.get("seller_stats_7d", [])
        return _locked_panel(
            "Biểu đồ top seller/team",
            "Mình đã vẽ seller/team theo đơn và số sản phẩm bán ra trong 7 ngày dữ liệu gần nhất.",
            ["Seller/team được so theo kết quả bán thật trước."],
            items[:6],
            ["Xem tiếp store của seller top để biết điểm mạnh nằm ở đâu.", "Kiểm tra seller tụt đơn theo lịch upload và sản phẩm đang chạy."],
            context,
            "locked_seller_ranking",
        )

    items = context.get("product_order_stats_14d", [])
    return _locked_panel(
        "Biểu đồ top sản phẩm",
        "Mình đã vẽ top sản phẩm theo đơn và số sản phẩm bán ra trong dữ liệu gần nhất.",
        ["Sản phẩm có đơn thật được ưu tiên hơn sản phẩm chỉ có lượt xem."],
        items[:6],
        ["Ưu tiên quay thêm cho sản phẩm có đơn và còn tín hiệu tốt.", "Với sản phẩm view cao nhưng ít đơn, sửa nội dung hoặc ưu đãi trước khi tăng lịch quay."],
        context,
        "locked_product_ranking",
    )

def _local_chat_payload(message, context, intent=None):
    intent = intent or _classify_chat_intent(message)
    counts = context.get("decision_counts", {})
    top_push = context.get("top_push", [])
    watch = context.get("watch", [])
    risks = context.get("stop_or_warning", [])
    no_sold = context.get("high_view_no_sold_14d", [])
    sellers = context.get("seller_stats_7d", [])
    stores = context.get("store_stats_7d", [])
    product_orders = context.get("product_order_stats_14d", [])
    video_orders = context.get("video_order_stats_14d", [])

    chart_panel = _chart_request_panel(message, context, intent)
    if chart_panel:
        return chart_panel

    # Ownership questions about a specific store ("Store X là của ai?") must answer
    # the seller, not fall through to the generic sales overview.
    store_context = context.get("referenced_store")
    if store_context and _has_any(_message_key(message), [
        "cua ai", "thuoc ai", "cua nguoi nao", "thuoc ve ai", "ai so huu",
        "ai quan ly", "ai phu trach", "ai dang lam", "chu store", "chu shop",
        "seller nao", "user nao", "cua seller nao", "thuoc seller", "thuoc user",
    ]):
        owner_panel = _store_owner_panel(store_context, context)
        if owner_panel:
            return owner_panel

    store_metric_panel = _store_metric_panel(message, context)
    if store_metric_panel:
        return store_metric_panel

    if intent["name"] == "alerts_review":
        return _alerts_panel(message, context)

    if intent["name"] == "decision_group_review":
        return _decision_group_panel(context, intent.get("features", {}).get("decision_targets") or [])

    if intent["name"] == "greeting":
        return _locked_panel(
            "Xin chào",
            "Xin chào, mình là AI Partner của ORCAS. Bạn có thể hỏi mình bằng ngôn ngữ tự nhiên về store, sản phẩm, video, seller hoặc việc hôm nay nên đẩy nhóm nào.",
            [],
            [],
            [
                "Hỏi: Store nào đang mạnh nhất?",
                "Hỏi: Các store được tính như thế nào?",
                "Hỏi: Sản phẩm nào ra đơn mạnh nhất ở store nào?",
            ],
            context,
            "locked_greeting",
            include_quality=False,
        )

    if intent["name"] == "help":
        return _locked_panel(
            "Mình có thể giúp gì?",
            "Bạn có thể chat bình thường với mình, nhưng mình trả lời tốt nhất khi câu hỏi liên quan đến dữ liệu ORCAS. Cứ hỏi tự nhiên, mình sẽ tự hiểu câu đó thuộc store, sản phẩm, video, seller, rủi ro hay cách tính.",
            [
                "Mình có thể tìm store, sản phẩm hoặc video đang bán tốt.",
                "Mình có thể giải thích cách hệ thống tính và xếp hạng.",
                "Mình có thể gợi ý nhóm nên quay thêm, nhóm cần theo dõi và nhóm nên tạm dừng.",
            ],
            [],
            [
                "Hỏi: Hôm nay nên đẩy sản phẩm nào?",
                "Hỏi: Vì sao store này ít đơn?",
                "Hỏi: Video nào đang ra đơn tốt nhất?",
            ],
            context,
            "locked_help",
            include_quality=False,
        )

    if intent["name"] == "thanks":
        return _locked_panel(
            "Rất vui được hỗ trợ",
            "Không có gì. Khi cần xem store, sản phẩm, video hoặc đề xuất hành động hôm nay, bạn cứ hỏi trực tiếp bằng cách nói bình thường.",
            [],
            [],
            [
                "Hỏi tiếp về store đang mạnh.",
                "Hỏi tiếp về sản phẩm nên đẩy.",
                "Hỏi tiếp về nhóm rủi ro cần xử lý.",
            ],
            context,
            "locked_thanks",
            include_quality=False,
        )

    if intent["name"] == "analytics_open_question":
        features = intent.get("features", {})

        if features.get("asks_store"):
            referenced_panel = _store_drilldown_overview_panel(context)
            if referenced_panel:
                return referenced_panel

            selected = _find_referenced_item(stores, message, ["shop_name", "user_name"]) or (stores[0] if stores else None)
            answer = (
                f"Store {selected.get('shop_name')} của {selected.get('user_name')} hiện có "
                f"{int(selected.get('orders') or 0):,} đơn, {int(selected.get('sold') or 0):,} sản phẩm bán ra "
                f"từ {int(selected.get('videos') or 0):,} video trong 7 ngày dữ liệu gần nhất."
                if selected else
                "Mình chưa tìm thấy store phù hợp trong dữ liệu hiện có."
            )
            return _locked_panel(
                "Tổng quan store",
                answer,
                [
                    "Mình ưu tiên nhìn đơn hàng và số sản phẩm bán ra trước.",
                    "Số video và lượt xem được dùng để hiểu thêm sức kéo nội dung.",
                    "Nếu store nhiều video nhưng ít đơn, nên kiểm tra lại sản phẩm, ưu đãi hoặc lời kêu gọi mua.",
                ],
                [selected] if selected else stores[:5],
                [
                    "Hỏi tiếp: Store này có sản phẩm nào ra đơn tốt?",
                    "Hỏi tiếp: Các store được tính như thế nào?",
                    "Hỏi tiếp: Hôm nay nên đẩy sản phẩm nào?",
                ],
                context,
                "locked_store_overview",
            )

        if features.get("asks_product"):
            selected = _find_referenced_item(product_orders, message, ["product", "shop_name", "creator_name"]) or (product_orders[0] if product_orders else None)
            answer = (
                f"Sản phẩm {selected.get('product')} ở store {selected.get('shop_name')} hiện có "
                f"{int(selected.get('orders') or 0):,} đơn, {int(selected.get('sold') or 0):,} sản phẩm bán ra "
                f"từ {int(selected.get('videos') or 0):,} video trong dữ liệu gần nhất."
                if selected else
                "Mình chưa tìm thấy sản phẩm phù hợp trong dữ liệu hiện có."
            )
            return _locked_panel(
                "Tổng quan sản phẩm",
                answer,
                [
                    "Sản phẩm được nhìn theo đơn, số sản phẩm bán ra, số video và lượt xem.",
                    "Nếu lượt xem cao nhưng đơn thấp, nên sửa mở đầu video, ưu đãi hoặc lời kêu gọi mua.",
                    "Nếu sản phẩm đã có đơn tốt, có thể cân nhắc quay thêm video.",
                ],
                [selected] if selected else product_orders[:5],
                [
                    "Hỏi tiếp: Sản phẩm này có video nào tốt nhất?",
                    "Hỏi tiếp: Sản phẩm nào không nên đẩy hôm nay?",
                    "Hỏi tiếp: Sản phẩm được tính như thế nào?",
                ],
                context,
                "locked_product_overview",
            )

        if features.get("asks_video"):
            selected = _find_referenced_item(video_orders, message, ["video_id", "product", "shop_name"]) or (video_orders[0] if video_orders else None)
            answer = (
                f"Video {selected.get('video_id')} của sản phẩm {selected.get('product')} ở store {selected.get('shop_name')} "
                f"hiện có {int(selected.get('orders') or 0):,} đơn, {int(selected.get('sold') or 0):,} sản phẩm bán ra "
                f"và {int(selected.get('vv') or 0):,} lượt xem."
                if selected else
                "Mình chưa tìm thấy video phù hợp trong dữ liệu hiện có."
            )
            return _locked_panel(
                "Tổng quan video",
                answer,
                [
                    "Video được nhìn theo đơn trước, sau đó mới xét sản phẩm bán ra và lượt xem.",
                    "Video có đơn tốt nên được dùng làm mẫu cho các video mới.",
                    "Video nhiều lượt xem nhưng ít đơn cần kiểm tra lại nội dung và lời kêu gọi mua.",
                ],
                [selected] if selected else video_orders[:5],
                [
                    "Hỏi tiếp: Video nào ra đơn mạnh nhất?",
                    "Hỏi tiếp: Video được tính như thế nào?",
                    "Hỏi tiếp: Sản phẩm nào nên quay thêm video?",
                ],
                context,
                "locked_video_overview",
            )

        if features.get("asks_seller"):
            selected = _find_referenced_item(sellers, message, ["user_name"]) or (sellers[0] if sellers else None)
            answer = (
                f"Seller {selected.get('user_name')} hiện có {int(selected.get('orders') or 0):,} đơn, "
                f"{int(selected.get('sold') or 0):,} sản phẩm bán ra từ {int(selected.get('videos') or 0):,} video "
                f"trong 7 ngày dữ liệu gần nhất."
                if selected else
                "Mình chưa tìm thấy seller phù hợp trong dữ liệu hiện có."
            )
            return _locked_panel(
                "Tổng quan seller",
                answer,
                [
                    "Seller được nhìn theo đơn, sản phẩm bán ra và số video.",
                    "Seller có nhiều video nhưng ít đơn cần kiểm tra lại store hoặc sản phẩm đang phụ trách.",
                    "Nên so sánh seller với store/sản phẩm cụ thể trước khi phân bổ lịch quay.",
                ],
                [selected] if selected else sellers[:5],
                [
                    "Hỏi tiếp: Seller nào đang mạnh nhất?",
                    "Hỏi tiếp: Store nào của seller này đang tốt?",
                    "Hỏi tiếp: Hôm nay nên ưu tiên nhóm nào?",
                ],
                context,
                "locked_seller_overview",
            )

    if intent["name"] == "store_methodology":
        return _locked_panel(
            "Cách tính store",
            "Mình tính store theo kết quả bán trong 7 ngày dữ liệu gần nhất. Store có nhiều đơn hơn sẽ đứng trên; nếu số đơn gần nhau, mình xem thêm số sản phẩm bán ra, số video đang chạy và lượt xem để tham khảo.",
            [
                "Mỗi video chỉ được tính theo bản ghi mới nhất, nên một video không bị cộng lặp nhiều lần.",
                "Đơn hàng là tiêu chí chính vì nó phản ánh kết quả bán thật.",
                "Lượt xem chỉ là tín hiệu hỗ trợ; nhiều lượt xem nhưng ít đơn thì chưa được xem là store mạnh.",
            ],
            stores[:5],
            [
                "Khi xem store top, hãy kiểm tra tiếp sản phẩm nào đang tạo đơn trong store đó.",
                "Nếu store nhiều video nhưng ít đơn, ưu tiên sửa sản phẩm, ưu đãi hoặc lời kêu gọi mua trước khi quay thêm.",
                "Nếu cần quyết định cho hôm nay, hãy cập nhật dữ liệu mới nhất trước.",
            ],
            context,
            "locked_store_methodology",
        )

    if intent["name"] == "product_methodology":
        return _locked_panel(
            "Cách tính sản phẩm",
            "Mình tính sản phẩm theo 14 ngày dữ liệu gần nhất. Sản phẩm có nhiều đơn hơn sẽ đứng trên; sau đó mới xét số sản phẩm bán ra, số video và lượt xem.",
            [
                "Mỗi video của sản phẩm chỉ lấy bản ghi mới nhất để tránh cộng lặp.",
                "Sản phẩm nhiều lượt xem nhưng không bán được sẽ được xem là cần sửa nội dung, giá bán hoặc ưu đãi.",
                "Nhãn nên đẩy, theo dõi hay dừng vẫn lấy từ logic dự đoán của hệ thống.",
            ],
            product_orders[:5],
            [
                "Ưu tiên sản phẩm có đơn và còn nằm trong nhóm nên đẩy.",
                "Với sản phẩm nhiều lượt xem nhưng ít đơn, sửa mở đầu video, lời kêu gọi mua hoặc ưu đãi trước.",
                "So sánh cùng store để biết sản phẩm nào đang kéo doanh số thật.",
            ],
            context,
            "locked_product_methodology",
        )

    if intent["name"] == "video_methodology":
        return _locked_panel(
            "Cách tính video",
            "Mình so video theo bản ghi mới nhất của từng video trong dữ liệu hiện có. Video có nhiều đơn hơn sẽ đứng trên; nếu ngang nhau thì xét số sản phẩm bán ra rồi đến lượt xem.",
            [
                "Đơn hàng được ưu tiên trước lượt xem vì mục tiêu là bán được hàng.",
                "Video nhiều lượt xem nhưng ít đơn là tín hiệu cần sửa nội dung hoặc lời kêu gọi mua.",
                "Video tốt nên được dùng làm mẫu để nhân bản mở đầu, góc nội dung và cách chốt đơn.",
            ],
            video_orders[:5],
            [
                "Lấy top video làm mẫu cho các video mới cùng sản phẩm hoặc cùng store.",
                "Đối chiếu video nhiều lượt xem nhưng ít đơn để tìm điểm nghẽn.",
                "Không tăng lịch quay chỉ vì lượt xem cao nếu chưa có đơn.",
            ],
            context,
            "locked_video_methodology",
        )

    if intent["name"] in {"seller_methodology", "methodology"}:
        return _locked_panel(
            "Cách AI Partner tính kết quả",
            "Mình ưu tiên kết quả bán thật trước: đơn hàng, rồi số sản phẩm bán ra. Lượt xem, số video và trạng thái dự đoán chỉ dùng để giải thích thêm nên đẩy, theo dõi hay dừng.",
            [
                "Store và seller được nhìn trong 7 ngày dữ liệu gần nhất.",
                "Sản phẩm được nhìn trong 14 ngày dữ liệu gần nhất để đủ mẫu hơn.",
                "Một video chỉ lấy bản ghi mới nhất để tránh cộng lặp.",
            ],
            (stores or product_orders or video_orders)[:5],
            [
                "Hỏi rõ store, sản phẩm hoặc video nếu muốn xem cách tính chi tiết hơn.",
                "Ưu tiên quyết định dựa trên đơn hàng, không dựa vào lượt xem đơn lẻ.",
                "Cập nhật dữ liệu mới nếu cần quyết định cho hôm nay.",
            ],
            context,
            "locked_methodology",
        )

    if intent["name"] == "needs_entity_clarification":
        return _locked_panel(
            "Cần thêm định danh để phân tích đúng",
            "Mình hiểu đây là câu hỏi nguyên nhân hoặc giảm đơn, không phải câu hỏi xếp hạng top. Hãy gửi rõ tên sản phẩm, store/shop hoặc video_id để AI Partner đối chiếu đúng dữ liệu thay vì bắt nhầm sang nhóm mạnh nhất.",
            [
                "AI nhận ra câu hỏi có tín hiệu phủ định hoặc hỏi nguyên nhân như không ra đơn, dừng ra đơn hoặc vì sao.",
                "Các từ như đơn, dừng, nên, đẩy không còn tự động kích hoạt câu trả lời nên đẩy hoặc xếp top nếu ngữ cảnh đang phủ định.",
                "Khi có định danh cụ thể, hệ thống sẽ dùng dữ liệu ORCAS làm nguồn sự thật rồi để AI giải thích nguyên nhân.",
            ],
            (risks or no_sold or watch)[:5],
            [
                "Gửi thêm tên sản phẩm, store/shop hoặc video_id cần kiểm tra.",
                "Nếu muốn xem danh sách cần tránh đẩy, hỏi: sản phẩm nào không nên đẩy hôm nay?",
                "Nếu muốn xem top bán tốt, hỏi rõ: sản phẩm nào ra đơn mạnh nhất?",
            ],
            context,
            "locked_clarification",
        )

    if intent["name"] == "avoid_push":
        items = risks or no_sold or watch
        risk_count = counts.get("STOP_UP_VIDEO", 0) + counts.get("WARNING_UNDER_UPLOADED", 0)
        return _locked_panel(
            "Sản phẩm không nên đẩy",
            f"Hiện có {risk_count} sản phẩm đang ở nhóm nên tạm dừng hoặc cần cảnh báo. Đây là nhóm không nên đẩy thêm cho tới khi có dữ liệu mới, nội dung mới hoặc lý do vận hành rõ ràng.",
            [
                "Câu hỏi có tín hiệu phủ định như không nên push/đẩy, nên AI chuyển sang nhóm cần tránh đẩy thay vì nhóm nên đẩy.",
                "Nhóm tạm dừng và nhóm cảnh báo là các nhóm rủi ro do logic dự đoán kiểm soát.",
                "Sản phẩm nhiều lượt xem nhưng chưa bán được được xem là rủi ro chuyển đổi, không phải ứng viên để đẩy thêm.",
            ],
            items[:5],
            [
                "Tạm dừng nhóm có tín hiệu xấu rõ ràng trước.",
                "Với nhóm cảnh báo, chỉ quay tiếp nếu cần đủ mẫu thử hoặc đã sửa mở đầu video, lời kêu gọi mua hoặc ưu đãi.",
                "So sánh với nhóm đang nên đẩy trước khi phân bổ lịch quay hôm nay.",
            ],
            context,
            "locked_avoid_push",
        )

    if intent["name"] in {"product_ranking", "video_ranking"}:
        store_scoped_panel = _store_scoped_ranking_panel(context, intent["name"])
        if store_scoped_panel:
            return store_scoped_panel

    if intent["name"] == "product_ranking":
        top = product_orders[:5]
        best = top[0] if top else None
        answer = (
            f"Sản phẩm mạnh nhất hiện tại là {best.get('product')} ở store {best.get('shop_name')}, "
            f"đạt {int(best.get('orders') or 0):,} đơn, {int(best.get('sold') or 0):,} sản phẩm bán ra "
            f"trên {int(best.get('videos') or 0):,} video."
            if best else
            "Chưa có sản phẩm nào đủ dữ liệu bán hàng trong 14 ngày dữ liệu gần nhất."
        )
        return _locked_panel(
            "Sản phẩm ra đơn mạnh nhất",
            answer,
            [
                "Mỗi video chỉ lấy bản ghi mới nhất để tránh cộng lặp nhiều lần.",
                "Thứ tự ưu tiên là đơn, số sản phẩm bán ra, số video, rồi lượt xem.",
                "Nếu sản phẩm có nhóm dự đoán, nhóm đó vẫn là nguồn tham chiếu khi quyết định hành động.",
            ],
            top,
            [
                "Kiểm tra top 3 sản phẩm có đơn cao nhất theo từng store.",
                "Nếu sản phẩm nằm trong nhóm nên đẩy, lên thêm video ngay.",
                "Nếu lượt xem cao nhưng đơn thấp, sửa mở đầu video, lời kêu gọi mua hoặc ưu đãi trước khi tăng lịch quay.",
            ],
            context,
            "locked_product_ranking",
        )

    if intent["name"] == "video_ranking":
        top = video_orders[:5]
        best = top[0] if top else None
        answer = (
            f"Video mạnh nhất hiện tại là {best.get('video_id')} của sản phẩm {best.get('product')} "
            f"ở store {best.get('shop_name')}, đạt {int(best.get('orders') or 0):,} đơn, "
            f"{int(best.get('sold') or 0):,} sản phẩm bán ra và {int(best.get('vv') or 0):,} lượt xem."
            if best else
            "Chưa có video nào có dữ liệu bán hàng rõ ràng trong 14 ngày dữ liệu gần nhất."
        )
        return _locked_panel(
            "Video ra đơn mạnh nhất",
            answer,
            [
                "Video được xếp theo đơn, số sản phẩm bán ra, rồi lượt xem của bản ghi mới nhất.",
                "Video mạnh nên được dùng làm mẫu cho mở đầu, góc nội dung, lời kêu gọi mua và cách trình bày.",
                "Lượt xem cao nhưng đơn thấp là tín hiệu cần tối ưu chuyển đổi, không phải tự động đẩy thêm.",
            ],
            top,
            [
                "Tách mở đầu và góc nội dung của video tốt để nhân bản cho cùng sản phẩm hoặc cùng store.",
                "Đẩy thêm video cho sản phẩm có đơn tốt và còn nằm trong nhóm nên đẩy hoặc nên thử tiếp.",
                "So sánh video tốt với nhóm nhiều lượt xem nhưng không bán được để tìm điểm nghẽn ở lời kêu gọi mua.",
            ],
            context,
            "locked_video_ranking",
        )

    if intent["name"] == "store_ranking":
        top = stores[:5]
        best = top[0] if top else None
        answer = (
            f"Store mạnh nhất hiện tại là {best.get('shop_name')} của {best.get('user_name')}, "
            f"dẫn theo {int(best.get('orders') or 0):,} đơn, {int(best.get('sold') or 0):,} sản phẩm bán ra "
            f"từ {int(best.get('videos') or 0):,} video mới đăng trong 7 ngày dữ liệu gần nhất."
            if best else
            "Chưa có store nào đủ dữ liệu để xếp hạng trong 7 ngày dữ liệu gần nhất."
        )
        return _locked_panel(
            "Store mạnh nhất",
            answer,
            [
                "Store được xếp theo đơn, số sản phẩm bán ra, số video mới đăng rồi lượt xem.",
                "Số video là video có ngày đăng nằm trong 7 ngày, không phải tổng dòng snapshot hay video cũ được theo dõi.",
                "Store có đơn tốt đáng ưu tiên hơn store chỉ có nhiều lượt xem.",
            ],
            top,
            [
                "Ưu tiên bổ sung video cho các store top nếu sản phẩm còn nằm trong nhóm nên đẩy hoặc nên thử tiếp.",
                "Kiểm tra store nhiều video nhưng ít đơn để tìm lỗi sản phẩm, ưu đãi hoặc lời kêu gọi mua.",
                "So sánh store top với seller/team để phân bổ lịch quay.",
            ],
            context,
            "locked_store_ranking",
        )

    if intent["name"] == "push_recommendation":
        items = top_push or watch
        push_count = counts.get("CONTINUE_UP_VIDEO", 0)
        return _locked_panel(
            "Sản phẩm nên đẩy",
            f"Hiện có {push_count} sản phẩm đang ở nhóm nên đẩy thêm video. Ưu tiên sản phẩm đã có bán ra, có tín hiệu xem tốt và được logic dự đoán xếp vào nhóm nên đẩy.",
            [
                "Danh sách ưu tiên được lấy trực tiếp từ kết quả dự đoán hiện tại.",
                "Sản phẩm đã có đơn hoặc bán ra sẽ đáng ưu tiên hơn sản phẩm chỉ có lượt xem.",
                "Nếu chưa có đủ sản phẩm nên đẩy rõ ràng, mới chuyển sang nhóm cần thử tiếp hoặc theo dõi.",
            ],
            items[:5],
            [
                "Chọn 3-5 sản phẩm top để lên lịch quay thêm.",
                "Kiểm tra sản phẩm nhiều lượt xem nhưng bán thấp trước khi tăng lịch quay.",
                "Theo dõi thêm dữ liệu mới để xác nhận xu hướng.",
            ],
            context,
            "locked_push_recommendation",
        )

    if intent["name"] == "risk_review":
        risk_count = counts.get("STOP_UP_VIDEO", 0) + counts.get("WARNING_UNDER_UPLOADED", 0)
        return _locked_panel(
            "Nhóm rủi ro cần xử lý",
            f"Hiện có {risk_count} sản phẩm đang ở nhóm nên tạm dừng hoặc cần cảnh báo. Đây là nhóm cần tạm dừng, bổ sung dữ liệu test hoặc sửa nội dung trước khi tiếp tục đẩy.",
            [
                "Nhóm nên tạm dừng thường là sản phẩm đã test đủ nhưng tín hiệu tốt còn thấp.",
                "Nhóm cảnh báo thường là sản phẩm chưa đủ video hoặc đã quá thời gian quan sát.",
                "Sản phẩm nhiều lượt xem nhưng chưa bán được là rủi ro ở mở đầu video, ưu đãi hoặc lời kêu gọi mua.",
            ],
            (risks or no_sold)[:5],
            [
                "Tạm dừng sản phẩm có tín hiệu xấu rõ ràng nếu không có lý do vận hành đặc biệt.",
                "Với nhóm cảnh báo, bổ sung video test hoặc đóng quyết định sau khi đủ dữ liệu.",
                "Rà soát sản phẩm nhiều lượt xem nhưng không bán được để sửa mở đầu video, ưu đãi và lời kêu gọi mua.",
            ],
            context,
            "locked_risk_review",
        )

    if intent["name"] == "seller_ranking":
        return _locked_panel(
            "Hiệu suất seller/team",
            "Đây là nhóm seller/team nổi bật trong 7 ngày dữ liệu gần nhất, xếp theo đơn hàng trước rồi mới xét số video.",
            [
                "Seller được tổng hợp từ cùng nguồn dữ liệu đang hiển thị ở dashboard.",
                "Đơn hàng được ưu tiên hơn số video khi đánh giá hiệu suất bán.",
                "Số video giúp biết seller có đang lên nội dung đều hay không.",
            ],
            sellers[:5],
            [
                "So sánh seller đang mạnh với seller còn thiếu dữ liệu.",
                "Ưu tiên hỗ trợ shop có nhiều video nhưng ít đơn.",
                "Kiểm tra lịch upload của seller có đơn giảm.",
            ],
            context,
            "locked_seller_ranking",
        )

    if intent["name"] == "action_plan":
        items = top_push or watch or risks
        return _locked_panel(
            "Đề xuất hành động hôm nay",
            "Ưu tiên xử lý theo thứ tự: đẩy thêm video cho nhóm đang tốt, thử tiếp nhóm còn tín hiệu, rồi tạm dừng hoặc kiểm tra lại nhóm rủi ro.",
            [
                f"Nên đẩy thêm: {counts.get('CONTINUE_UP_VIDEO', 0)} sản phẩm.",
                f"Cần theo dõi: {counts.get('ITERATE_MORE_VIDEO', 0) + counts.get('PENDING', 0) + counts.get('TEST_BY_MAX_VIEW', 0)} sản phẩm.",
                f"Rủi ro: {counts.get('STOP_UP_VIDEO', 0) + counts.get('WARNING_UNDER_UPLOADED', 0)} sản phẩm.",
            ],
            items[:5],
            [
                "Lên lịch quay thêm cho nhóm đang có tín hiệu tốt trước.",
                "Với nhóm cần thử tiếp hoặc chờ thêm, thử mở đầu video, góc nội dung, lời kêu gọi mua hoặc ưu đãi mới.",
                "Với nhóm rủi ro, chỉ quay tiếp khi có lý do vận hành rõ ràng hoặc dữ liệu mới.",
            ],
            context,
            "locked_action_plan",
        )

    if intent["name"] == "diagnostic_question":
        return {
            "title": "Phân tích nguyên nhân theo ngữ cảnh",
            "answer": f"Mình hiểu đây là câu hỏi về nguyên nhân, giảm đơn hoặc không ra đơn, không phải câu hỏi top mạnh nhất. {_quality_summary(context)} AI Partner sẽ dùng dữ liệu ORCAS làm nền và để model giải thích theo đúng câu hỏi.",
            "reasons": _quality_reasons(context, [
                "Câu hỏi có tín hiệu nguyên nhân/phủ định nên không bị chuyển nhầm sang câu trả lời top mạnh nhất.",
                "Hệ thống vẫn giữ nhóm dự đoán và bảng xếp hạng làm nguồn sự thật khi model giải thích.",
                "Nếu câu hỏi nhắc một sản phẩm/store cụ thể, nên gửi thêm định danh để hệ thống lấy đúng dữ liệu chi tiết.",
            ]),
            "top_items": _top_items(risks or no_sold or watch),
            "next_actions": [
                "Nêu rõ sản phẩm, store/shop hoặc video_id nếu muốn phân tích một đối tượng cụ thể.",
                "Kiểm tra nhóm nhiều lượt xem nhưng không bán được để tìm lỗi ở mở đầu video, ưu đãi hoặc lời kêu gọi mua.",
                "Không tăng lịch quay cho nhóm rủi ro cho tới khi có tín hiệu mới.",
            ],
            "analysis_mode": "intent_diagnostic_model",
            "intent": intent,
        }

    return {
        "title": "Mình chưa rõ ý bạn muốn phân tích",
        "answer": "Mình có thể chat tự nhiên, nhưng để trả lời chính xác mình cần biết bạn muốn xem store, sản phẩm, video, seller, rủi ro hay cách tính. Hãy hỏi lại bằng một câu cụ thể hơn, ví dụ: store nào mạnh nhất, sản phẩm nào ra đơn tốt, hoặc hôm nay nên đẩy nhóm nào.",
        "reasons": _quality_reasons(context, [
            "Câu hỏi hiện tại chưa đủ rõ để ghép với một nhóm dữ liệu cụ thể.",
            "Nếu câu hỏi liên quan đến ORCAS, hãy nhắc rõ store, sản phẩm, video hoặc seller.",
            "Nếu chỉ muốn chào hỏi hoặc hỏi mình làm được gì, mình vẫn có thể trả lời ngắn gọn.",
        ]),
        "top_items": [],
        "next_actions": [
            "Thử hỏi: Store nào đang mạnh nhất?",
            "Thử hỏi: Các store được tính như thế nào?",
            "Thử hỏi: Sản phẩm nào không nên đẩy hôm nay?",
        ],
        "analysis_mode": "open_question_help",
        "intent": intent,
    }

def _general_chat_fallback(message, intent):
    msg = _message_key(message)

    if _has_any(msg, ["ke chuyen cuoi", "truyen cuoi", "dua", "joke"]):
        return {
            "title": "Một câu vui nhẹ",
            "answer": "Có sản phẩm hỏi video: sao dạo này ít đơn vậy? Video đáp: vì lời kêu gọi mua của bạn đang thì thầm, còn khách thì đang lướt rất nhanh.",
            "reasons": [],
            "top_items": [],
            "next_actions": [
                "Bạn có thể bảo mình viết vui hơn.",
                "Bạn có thể hỏi mình viết caption bán hàng.",
                "Bạn có thể hỏi mình phân tích sản phẩm thật trong ORCAS.",
            ],
            "analysis_mode": "general_chat",
            "intent": intent,
        }

    if _has_any(msg, ["ke chuyen", "cau chuyen", "truyen ngan"]):
        return {
            "title": "Một câu chuyện ngắn",
            "answer": (
                "Có một người quản lý mỗi sáng đều mở dashboard trước ly cà phê. Một ngày, thay vì chỉ nhìn những con số, "
                "người đó hỏi: sản phẩm nào đang thật sự cần mình giúp? Từ hôm đó, mỗi quyết định không còn là đoán mò nữa, "
                "mà là chọn đúng nơi cần thêm một video, sửa một lời kêu gọi mua, hoặc dừng lại đúng lúc."
            ),
            "reasons": [],
            "top_items": [],
            "next_actions": [
                "Bạn có thể bảo mình kể chuyện vui hơn.",
                "Bạn có thể bảo mình viết theo giọng bán hàng.",
                "Bạn cũng có thể hỏi lại dữ liệu ORCAS bất kỳ lúc nào.",
            ],
            "analysis_mode": "general_chat",
            "intent": intent,
        }

    if _has_any(msg, ["thoi tiet", "mua", "nang", "nhiet do", "du bao"]):
        return {
            "title": "Mình không có thời tiết trực tiếp",
            "answer": (
                "Mình không có dữ liệu thời tiết trực tiếp trong app này. Nếu bạn hỏi về dữ liệu ORCAS như store, sản phẩm, video "
                "hoặc hôm nay nên ưu tiên nhóm nào, mình có thể phân tích ngay từ dữ liệu đang có."
            ),
            "reasons": [],
            "top_items": [],
            "next_actions": [
                "Hỏi: Store nào đang mạnh nhất?",
                "Hỏi: Hôm nay nên đẩy sản phẩm nào?",
                "Hỏi: Video nào ra đơn tốt nhất?",
            ],
            "analysis_mode": "general_chat",
            "intent": intent,
        }

    return {
        "title": "Trò chuyện với AI Partner",
        "answer": (
            "Mình đang nghe. Bạn có thể trò chuyện bình thường với mình, hoặc hỏi về dữ liệu ORCAS như store, "
            "sản phẩm, video, seller, nhóm rủi ro và việc hôm nay nên làm gì."
        ),
        "reasons": [],
        "top_items": [],
        "next_actions": [
            "Hỏi tự nhiên nếu bạn muốn trò chuyện.",
            "Nhắc rõ store, sản phẩm hoặc video nếu muốn phân tích dữ liệu.",
            "Hỏi về cách tính nếu muốn hiểu vì sao hệ thống xếp hạng như vậy.",
        ],
        "analysis_mode": "general_chat",
        "intent": intent,
    }
