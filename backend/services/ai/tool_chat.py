"""services.ai.tool_chat — Gemini Function Calling cho AI Partner chat.

Hierarchy dữ liệu:
  Seller (user_name)
    └─ Shop (shop_name)
         └─ Creator / Kênh (creator_name)
              └─ Product (product / product_id)
                   └─ Video (video_id) → Daily snapshot (report_date)

9 tools bao phủ toàn bộ nghiệp vụ:
  1. get_system_overview    — Tổng quan hệ thống (số kênh, shop, seller, đơn, view)
  2. get_leaderboard        — Bảng xếp hạng shop / seller / creator theo metric
  3. get_entity_detail      — Chi tiết một shop / seller / creator (bao gồm kênh count)
  4. get_top_products       — Top sản phẩm theo metric (orders/sold/views/gmv)
  5. get_top_videos         — Top video theo metric (orders/views/ctr/ctor/vfr)
  6. get_top_creators       — Top kênh/account theo metric
  7. get_alert_signals      — Tín hiệu bất thường (tụt view, bùng view, account chết, v.v.)
  8. get_push_decisions     — Quyết định đẩy sản phẩm (PUSH/ITERATE/TEST/REVIEW)
  9. get_period_comparison  — So sánh KPI kỳ này vs kỳ trước (delta %)
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request

from sqlalchemy import text

from services.ai.providers import (
    _gemini_api_keys,
    _extract_json,
    GEMINI_ENDPOINT,
    DEFAULT_MODEL,
    PROVIDER_TIMEOUT_SECONDS,
)
from services.ai.context import _records, _light_data_quality
from services.ai.intent import _has_any, _message_key

__all__ = ["chat_with_ai_tools"]

# ─── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "AI Partner phân tích TikTok commerce nội bộ (ORCAS). "
    "Hierarchy: Seller→Shop→Creator/Kênh→Sản phẩm→Video. "
    "Kênh/account=creator_name; seller/người bán=user_name; shop/cửa hàng=shop_name.\n"
    "Quy tắc: (1) Luôn gọi tool trước, không bịa số. "
    "(2) Không hỏi lại tên — fuzzy match tự khớp ('vy'→VyHTT). Chỉ báo không tìm thấy khi tool trả rỗng. "
    "(3) Dùng order='asc' cho 'thấp nhất/kém nhất'. "
    "(4) Trả lời tiếng Việt ngắn gọn 2-4 câu, kèm số liệu thật. "
    "(5) Cuối thêm 'Gợi ý:' 2-3 câu hỏi liên quan. "
    "(6) Số video (videos/total_videos) = số video MỚI đăng trong kỳ (khớp trang Video), "
    "không phải tổng video cũ vẫn đang chạy. "
    "(7) Với câu hỏi nguyên nhân, chỉ nêu tín hiệu/khả năng từ dữ liệu; không khẳng định quan hệ nhân quả. "
    "Không chia total_views cho số video mới đăng vì views có thể gồm video cũ được theo dõi."
)

# ─── Router / Synthesize constants ────────────────────────────────────────────

_ROUTER_MODEL = os.getenv("GEMINI_ROUTER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
_SQL_TIMEOUT_MS = max(500, int(os.getenv("AI_SQL_TIMEOUT_MS", "5000")))
_FULL_LOOP_MAX_TURNS = max(1, min(int(os.getenv("AI_FULL_LOOP_MAX_TURNS", "3")), 4))

_ROUTER_SYSTEM = (
    "Router cho AI Partner ORCAS. Trả JSON chọn tool phù hợp.\n"
    "12 tools:\n"
    "get_system_overview — tổng quan seller/shop/kênh/đơn/view\n"
    "get_leaderboard(entity_type[shop|seller|creator],metric[orders|sold|views|videos|gmv],order[asc|desc],days,limit)\n"
    "get_entity_detail(entity_type[shop|seller|creator],name,days) — chi tiết 1 entity\n"
    "get_top_products(shop_name,seller_name,creator_name,metric[orders|sold|views|gmv],days,limit)\n"
    "get_top_videos(shop_name,seller_name,creator_name,metric[orders|views|ctr|ctor|vfr],days,limit)\n"
    "get_top_creators(shop_name,seller_name,days,limit,metric[orders|sold|views|videos])\n"
    "get_alert_signals(signal_type[video_crash|view_breakout|high_view_no_order|account_stagnant|account_overdue|all],shop_name,seller_name,limit)\n"
    "get_push_decisions(decision_type[PUSH|ITERATE|STOP|TEST|REVIEW|all],shop_name,seller_name,creator_name,limit)\n"
    "get_period_comparison(days,entity_type[system|shop|seller],name)\n"
    "get_daily_highlights(date[YYYY-MM-DD],shop_name,seller_name,limit)\n"
    "get_upload_cadence(creator_name,shop_name,days)\n"
    "get_reporting_status(days,shop_name,seller_name,limit)\n"
    "Fuzzy OK: tên rút gọn khớp tự động. order=asc cho thấp nhất/kém nhất.\n"
    "Context có thể chứa current_shop/current_seller/current_creator/current_product. "
    "Khi câu hỏi dùng 'shop đó', 'người đó', 'kênh đó', 'sản phẩm đó' thì dùng đúng thực thể trong Context.\n"
    "Câu hỏi nhiều chỉ số của một shop/seller/creator (đơn, video, view, account...) "
    "dùng get_entity_detail và needs_synthesis=false.\n"
    "Câu hỏi 'tại sao shop đăng nhiều video nhưng ít đơn/chuyển đổi thấp' dùng get_entity_detail "
    "cho shop đó, needs_synthesis=true, multi_tools=false; không dùng get_upload_cadence.\n"
    "needs_synthesis=false: liệt kê/xếp hạng/đếm. true: phân tích/tại sao/so sánh/trend.\n"
    "multi_tools=true chỉ khi cần kết hợp nhiều nguồn khác nhau (hiếm)."
)

_SYNTHESIZE_SYSTEM = (
    "Tóm tắt dữ liệu TikTok ORCAS thành câu trả lời tiếng Việt 2-4 câu với số thật. "
    "Trường videos/total_videos = số video mới đăng trong kỳ (không phải tổng video cũ còn chạy). "
    "Trường orders/total_orders = số đơn attributed từ video, không phải tổng đơn của shop; "
    "luôn gọi là 'đơn từ video'. "
    "Khi giải thích nguyên nhân, dùng cách nói 'dữ liệu cho thấy/tín hiệu có thể là', không khẳng định nguyên nhân chắc chắn. "
    "Không chia total_views cho số video mới đăng; không gọi orders/views là tỷ lệ chuyển đổi chính thức. "
    "Cuối thêm 'Gợi ý:' 2-3 câu hỏi liên quan."
)

_ROUTER_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "tool":            {"type": "STRING"},
        "args": {
            "type": "OBJECT",
            "properties": {
                "entity_type": {"type": "STRING", "enum": ["system", "shop", "seller", "creator"]},
                "name": {"type": "STRING"},
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "creator_name": {"type": "STRING"},
                "metric": {"type": "STRING", "enum": ["orders", "sold", "views", "videos", "gmv", "ctr", "ctor", "vfr"]},
                "order": {"type": "STRING", "enum": ["asc", "desc"]},
                "days": {"type": "INTEGER"},
                "limit": {"type": "INTEGER"},
                "signal_type": {"type": "STRING", "enum": ["video_crash", "view_breakout", "high_view_no_order", "account_stagnant", "account_overdue", "all"]},
                "decision_type": {"type": "STRING", "enum": ["PUSH", "ITERATE", "STOP", "TEST", "REVIEW", "all"]},
                "date": {"type": "STRING"},
            },
        },
        "needs_synthesis": {"type": "BOOLEAN"},
        "multi_tools":     {"type": "BOOLEAN"},
    },
    "required": ["tool", "args", "needs_synthesis", "multi_tools"],
}

# ─── Session context (per-user, in-memory, TTL 30 phút) ───────────────────────

import time as _time_module
from collections import OrderedDict

_session_contexts: OrderedDict = OrderedDict()  # session_id → {entries, last_used}
_SESSION_TTL     = 1800   # 30 phút
_MAX_SESSIONS    = 500    # giới hạn RAM

# ─── Tool declarations (schema cho Gemini) ────────────────────────────────────

_TOOL_DECLARATIONS = [
    {
        "name": "get_system_overview",
        "description": "Tổng quan hệ thống: tổng shop/seller/kênh/đơn/view 7 ngày. Dùng khi hỏi bao nhiêu seller, bao nhiêu shop, overview hệ thống.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "get_leaderboard",
        "description": "Xếp hạng shop/seller/creator theo metric. order='asc' cho câu hỏi thấp nhất/kém nhất/đứng cuối.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "entity_type": {"type": "STRING", "enum": ["shop", "seller", "creator"]},
                "metric": {"type": "STRING", "enum": ["orders", "sold", "views", "videos", "gmv"], "description": "Mặc định: orders. videos=số video MỚI đăng trong kỳ."},
                "order": {"type": "STRING", "enum": ["desc", "asc"], "description": "desc=cao nhất (mặc định), asc=thấp nhất."},
                "days": {"type": "INTEGER", "description": "Mặc định: 7."},
                "limit": {"type": "INTEGER", "description": "Mặc định: 5."},
            },
            "required": ["entity_type"],
        },
    },
    {
        "name": "get_entity_detail",
        "description": "Chi tiết một shop/seller/creator cụ thể: seller→số shop+kênh+KPI; shop→creator list+KPI; creator→KPI. Dùng khi hỏi '{tên} có bao nhiêu shop/kênh', 'thông tin của X'.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "entity_type": {"type": "STRING", "enum": ["shop", "seller", "creator"]},
                "name": {"type": "STRING", "description": "Tên rút gọn cũng được (fuzzy match)."},
                "days": {"type": "INTEGER", "description": "Mặc định: 7."},
            },
            "required": ["entity_type", "name"],
        },
    },
    {
        "name": "get_top_products",
        "description": "Top sản phẩm theo orders/sold/views/gmv, lọc theo shop/seller/creator.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "creator_name": {"type": "STRING"},
                "days": {"type": "INTEGER", "description": "Mặc định: 14."},
                "limit": {"type": "INTEGER", "description": "Mặc định: 5."},
                "metric": {"type": "STRING", "enum": ["orders", "sold", "views", "gmv"], "description": "Mặc định: orders."},
            },
        },
    },
    {
        "name": "get_top_videos",
        "description": "Top video theo orders/views/ctr/ctor/vfr, lọc theo shop/seller/creator.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "creator_name": {"type": "STRING"},
                "days": {"type": "INTEGER", "description": "Mặc định: 14."},
                "limit": {"type": "INTEGER", "description": "Mặc định: 5."},
                "metric": {"type": "STRING", "enum": ["orders", "views", "ctr", "ctor", "vfr"], "description": "Mặc định: orders."},
            },
        },
    },
    {
        "name": "get_top_creators",
        "description": "Top kênh/creator/account theo metric, lọc theo shop/seller.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "days": {"type": "INTEGER", "description": "Mặc định: 7."},
                "limit": {"type": "INTEGER", "description": "Mặc định: 5."},
                "metric": {"type": "STRING", "enum": ["orders", "sold", "views", "videos"], "description": "Mặc định: orders. videos=số video MỚI đăng trong kỳ."},
            },
        },
    },
    {
        "name": "get_alert_signals",
        "description": "Tín hiệu bất thường: video tụt view, video bùng view, sản phẩm view nhiều 0 đơn, kênh chết view, kênh quá hạn upload.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "signal_type": {
                    "type": "STRING",
                    "enum": ["video_crash", "view_breakout", "high_view_no_order", "account_stagnant", "account_overdue", "all"],
                },
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "limit": {"type": "INTEGER", "description": "Mặc định: 3."},
            },
            "required": ["signal_type"],
        },
    },
    {
        "name": "get_push_decisions",
        "description": "Quyết định đẩy sản phẩm kèm lý do: PUSH=đang ra đơn, ITERATE=trước có đơn nay dừng, STOP=đẩy nhiều mà 0 đơn, TEST=mới chưa đủ tín hiệu, REVIEW=yếu. Dùng khi hỏi sản phẩm nào nên dừng/đẩy/scale.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "decision_type": {"type": "STRING", "enum": ["PUSH", "ITERATE", "STOP", "TEST", "REVIEW", "all"], "description": "Mặc định: all."},
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "creator_name": {"type": "STRING"},
                "limit": {"type": "INTEGER", "description": "Mặc định: 5."},
            },
        },
    },
    {
        "name": "get_period_comparison",
        "description": "So sánh KPI kỳ này vs kỳ trước (delta %). Dùng khi hỏi 'N ngày này vs tuần trước', 'xu hướng tốt lên không', '3 ngày gần nhất thì sao'.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "days": {"type": "INTEGER", "description": "Độ dài mỗi kỳ. Mặc định: 7."},
                "entity_type": {"type": "STRING", "enum": ["system", "shop", "seller"], "description": "Mặc định: system."},
                "name": {"type": "STRING", "description": "Tên shop/seller nếu không phải system."},
            },
        },
    },
    {
        "name": "get_daily_highlights",
        "description": "Top sản phẩm/video nổi bật trong một ngày cụ thể. Dùng khi câu hỏi có nhắc ngày cụ thể như 'ngày 25/06', 'hôm 26/6'.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date": {"type": "STRING", "description": "YYYY-MM-DD. VD: 'ngày 25/06' → '2026-06-25'."},
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "limit": {"type": "INTEGER", "description": "Mặc định: 3."},
            },
            "required": ["date"],
        },
    },
    {
        "name": "get_upload_cadence",
        "description": "Tần suất đăng video của kênh/creator: số ngày có đăng, gap gần nhất, đánh giá đều đặn hay không.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "creator_name": {"type": "STRING"},
                "shop_name": {"type": "STRING"},
                "days": {"type": "INTEGER", "description": "Mặc định: 14."},
            },
        },
    },
    {
        "name": "get_reporting_status",
        "description": "Kênh/seller nào chưa báo cáo số liệu đầy đủ trong N ngày (thiếu ngày, nộp trễ).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "days": {"type": "INTEGER", "description": "Mặc định: 7."},
                "shop_name": {"type": "STRING"},
                "seller_name": {"type": "STRING"},
                "limit": {"type": "INTEGER", "description": "Mặc định: 10."},
            },
        },
    },
]

# ─── Session context helpers ──────────────────────────────────────────────────

def _cleanup_sessions() -> None:
    now = _time_module.time()
    expired = [k for k, v in list(_session_contexts.items()) if now - v["last_used"] > _SESSION_TTL]
    for k in expired:
        del _session_contexts[k]


def _get_session_ctx_str(session_id: str | None) -> str:
    if not session_id:
        return "none"
    _cleanup_sessions()
    entry = _session_contexts.get(session_id)
    if not entry or not entry["entries"]:
        return "none"
    entry["last_used"] = _time_module.time()
    state = entry.get("state") or {}
    state_text = ", ".join(f"{key}={value}" for key, value in state.items() if value)
    history_text = "; ".join(
        f"{e['tool']}({e.get('args_str', '')}): {e.get('snippet', '')}"
        for e in entry["entries"]
    )
    return "; ".join(
        part for part in (f"state: {state_text}" if state_text else "", history_text) if part
    )


def _context_state_from_tool(tool: str, args: dict, tool_data: dict | None) -> dict:
    data = tool_data or {}
    state = {}
    if tool == "get_entity_detail":
        candidate = data.get("stats") or {}
        entity_type = data.get("entity_type") or args.get("entity_type")
        queried = data.get("queried") or args.get("name")
        if entity_type == "shop":
            state["current_shop"] = candidate.get("shop_name") or queried
        elif entity_type == "seller":
            state["current_seller"] = candidate.get("user_name") or queried
        elif entity_type == "creator":
            state["current_creator"] = candidate.get("creator_name") or queried
    else:
        rows = (
            data.get("results") or data.get("products") or data.get("videos")
            or data.get("creators") or []
        )
        candidate = rows[0] if rows else {}

    state["current_shop"] = (
        candidate.get("shop_name") or candidate.get("shop")
        or args.get("shop_name") or state.get("current_shop")
    )
    state["current_seller"] = (
        candidate.get("user_name") or candidate.get("seller")
        or args.get("seller_name") or state.get("current_seller")
    )
    state["current_creator"] = (
        candidate.get("creator_name") or args.get("creator_name") or state.get("current_creator")
    )
    state["current_product"] = candidate.get("product") or state.get("current_product")
    return {key: value for key, value in state.items() if value}


def _save_session_ctx(
    session_id: str | None,
    tool: str,
    args: dict,
    answer: str,
    tool_data: dict | None = None,
) -> None:
    if not session_id:
        return
    _cleanup_sessions()
    if session_id not in _session_contexts:
        if len(_session_contexts) >= _MAX_SESSIONS:
            _session_contexts.popitem(last=False)  # xóa session cũ nhất
        _session_contexts[session_id] = {"entries": [], "state": {}, "last_used": 0.0}
    entry = _session_contexts[session_id]
    entry["last_used"] = _time_module.time()
    entry.setdefault("state", {}).update(_context_state_from_tool(tool, args, tool_data))
    args_str = ", ".join(f"{k}={v}" for k, v in (args or {}).items() if v)
    snippet  = answer[:80].replace("\n", " ")
    entry["entries"].append({"tool": tool, "args_str": args_str[:60], "snippet": snippet})
    if len(entry["entries"]) > 3:
        entry["entries"].pop(0)


def _apply_session_references(session_id: str | None, message: str, tool: str, args: dict) -> dict:
    if not session_id:
        return args
    if not _has_any(_message_key(message), [
        "shop do", "store do", "shop nay", "store nay", "nguoi do", "seller do",
        "kenh do", "account do", "san pham do", "video do", "vua roi", "vua noi",
    ]):
        return args

    state = (_session_contexts.get(session_id) or {}).get("state") or {}
    resolved = dict(args or {})
    shop_tools = {
        "get_top_products", "get_top_videos", "get_top_creators", "get_alert_signals",
        "get_push_decisions", "get_upload_cadence", "get_reporting_status",
    }
    seller_tools = {
        "get_top_products", "get_top_videos", "get_top_creators", "get_alert_signals",
        "get_push_decisions", "get_reporting_status",
    }
    creator_tools = {"get_top_products", "get_top_videos", "get_push_decisions", "get_upload_cadence"}
    if tool in shop_tools and state.get("current_shop") and not resolved.get("shop_name"):
        resolved["shop_name"] = state["current_shop"]
    if (
        tool in seller_tools and state.get("current_seller")
        and not resolved.get("seller_name") and not resolved.get("shop_name")
    ):
        resolved["seller_name"] = state["current_seller"]
    if (
        tool in creator_tools and state.get("current_creator")
        and not resolved.get("creator_name") and not resolved.get("shop_name")
    ):
        resolved["creator_name"] = state["current_creator"]
    return resolved


_SHOP_CODE_PATTERN = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,8}\d{2,6})(?![A-Za-z0-9])")


def _enrich_route_args(db, session_id: str | None, message: str, tool: str, args: dict) -> dict:
    """Validate Gemini's route and fill obvious entities/metrics it omitted."""
    resolved = _apply_session_references(session_id, message, tool, args)
    msg_key = _message_key(message)
    shop_match = _SHOP_CODE_PATTERN.search(str(message or ""))
    shop_code = shop_match.group(1).upper() if shop_match else None

    day_match = re.search(r"(?<!\d)(1|3|7|14|30)\s*ngay(?![a-z0-9])", msg_key)
    if day_match and not resolved.get("days"):
        resolved["days"] = int(day_match.group(1))

    metric = None
    for hints, value in (
        (["luot xem", "view", "views"], "views"),
        (["ban ra", "sold"], "sold"),
        (["video", "clip", "bai dang"], "videos"),
        (["gmv", "doanh thu"], "gmv"),
        (["ctor", "chuyen doi"], "ctor"),
        (["ctr", "click"], "ctr"),
        (["vfr", "xem het"], "vfr"),
        (["don", "order"], "orders"),
    ):
        if _has_any(msg_key, hints):
            metric = value
            break

    scoped_tools = {
        "get_top_products", "get_top_videos", "get_top_creators", "get_alert_signals",
        "get_push_decisions", "get_upload_cadence", "get_reporting_status", "get_daily_highlights",
    }
    canonical_shop = _resolve_entity_value(db, "shop_name", shop_code) if shop_code else None
    if canonical_shop and tool in scoped_tools:
        resolved["shop_name"] = canonical_shop
        if _message_key(resolved.get("creator_name")) == _message_key(shop_code):
            resolved.pop("creator_name", None)
        if _message_key(resolved.get("seller_name")) == _message_key(shop_code):
            resolved.pop("seller_name", None)

    if tool == "get_entity_detail":
        if canonical_shop:
            resolved.update({"entity_type": "shop", "name": canonical_shop})
        resolved.setdefault("entity_type", "shop")
    elif tool == "get_leaderboard":
        if not resolved.get("entity_type"):
            if _has_any(msg_key, ["seller", "nguoi ban", "user"]):
                resolved["entity_type"] = "seller"
            elif _has_any(msg_key, ["account", "kenh", "creator"]):
                resolved["entity_type"] = "creator"
            else:
                resolved["entity_type"] = "shop"
        if metric:
            resolved.setdefault("metric", metric)
        resolved.setdefault("order", "asc" if _has_any(msg_key, ["thap nhat", "kem nhat", "it nhat"]) else "desc")
    elif tool in {"get_top_products", "get_top_videos", "get_top_creators"} and metric:
        resolved.setdefault("metric", metric)
    elif tool == "get_period_comparison" and canonical_shop:
        resolved.update({"entity_type": "shop", "name": canonical_shop})

    if tool == "get_alert_signals" and not resolved.get("signal_type"):
        signal_hints = (
            (["tut view", "rot view", "giam view"], "video_crash"),
            (["bung view", "viral", "tang dot bien"], "view_breakout"),
            (["nhieu view khong don", "view ma khong don"], "high_view_no_order"),
            (["dung view", "chet view", "kenh im"], "account_stagnant"),
            (["qua han", "chua upload", "lau khong dang"], "account_overdue"),
        )
        resolved["signal_type"] = next(
            (value for hints, value in signal_hints if _has_any(msg_key, hints)), "all"
        )
    return resolved


def _normalize_semantic_route(message: str, route: dict) -> dict:
    normalized = dict(route or {})
    msg_key = _message_key(message)
    tool = normalized.get("tool")
    if (
        tool == "get_upload_cadence"
        and _has_any(msg_key, ["don", "order", "ban ra", "chuyen doi", "conversion"])
    ):
        normalized.update({
            "tool": "get_entity_detail",
            "args": {"entity_type": "shop"},
            "needs_synthesis": True,
            "multi_tools": False,
        })
    return normalized


# ─── Router + Synthesize calls ─────────────────────────────────────────────────

def _router_call(message: str, api_key: str, ctx_str: str = "none") -> dict | None:
    """Flash-Lite → {tool, args, needs_synthesis, multi_tools}. Returns None on failure."""
    body = {
        "systemInstruction": {"parts": [{"text": _ROUTER_SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": f"Context: {ctx_str}\nCâu hỏi: {message}"}]}],
        "generationConfig": {
            "temperature": 0.0,
            "maxOutputTokens": 500,
            "responseMimeType": "application/json",
            "responseSchema": _ROUTER_SCHEMA,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    req_body = json.dumps(body, default=str).encode("utf-8")
    models = [_ROUTER_MODEL]
    if DEFAULT_MODEL not in models:
        models.append(DEFAULT_MODEL)
    for model in models:
        req = urllib.request.Request(
            GEMINI_ENDPOINT.format(model=model),
            data=req_body,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=PROVIDER_TIMEOUT_SECONDS) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            parts = (raw.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
            text_out = "\n".join(
                p.get("text", "") for p in parts if "text" in p and not p.get("thought")
            )
            parsed = _extract_json(text_out)
            return parsed if isinstance(parsed, dict) else None
        except urllib.error.HTTPError as exc:
            logging.warning("router_call model=%s HTTP %s", model, exc.code)
            if exc.code == 404:
                continue
            return None
        except Exception as exc:
            logging.warning("router_call model=%s failed: %s", model, exc)
            return None
    return None


def _synthesize_call(question: str, tool_name: str, tool_data: dict, api_key: str) -> str | None:
    """Flash → câu trả lời tiếng Việt từ dữ liệu tool. Returns None on 429 hoặc lỗi."""
    data_str = json.dumps(_trim_for_llm(tool_data), ensure_ascii=False, default=str)
    if len(data_str) > 3000:
        data_str = data_str[:3000] + "…"
    body = {
        "systemInstruction": {"parts": [{"text": _SYNTHESIZE_SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": f"Tool: {tool_name}\nData: {data_str}\nCâu hỏi: {question}"}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 600,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    req_body = json.dumps(body, default=str).encode("utf-8")
    req = urllib.request.Request(
        GEMINI_ENDPOINT.format(model=DEFAULT_MODEL),
        data=req_body,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=PROVIDER_TIMEOUT_SECONDS * 2) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        parts_list = (raw.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
        text_parts = [p.get("text", "") for p in parts_list if "text" in p and not p.get("thought")]
        return "\n".join(t for t in text_parts if t).strip() or None
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return None
        logging.warning("synthesize_call HTTP %s", exc.code)
        return None
    except Exception as exc:
        logging.warning("synthesize_call failed: %s", exc)
        return None


# ─── Tool executors ────────────────────────────────────────────────────────────

_PRODUCT_ID_RE = re.compile(r"\(\d{15,}\)$")

def _trim_for_llm(obj, _depth=0):
    """Cắt bớt dữ liệu trước khi gửi cho Gemini: tên sản phẩm dài, list thừa."""
    if _depth > 4:
        return obj
    if isinstance(obj, dict):
        return {k: _trim_for_llm(v, _depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_trim_for_llm(i, _depth + 1) for i in obj]
    if isinstance(obj, str) and len(obj) > 120:
        # Xoá SKU ID dạng (1732411513763304071) ở cuối tên sản phẩm
        s = _PRODUCT_ID_RE.sub("", obj).strip()
        return s[:100] + "…" if len(s) > 100 else s
    return obj


def _clamp(val, lo, hi, default):
    try:
        return max(lo, min(int(val or default), hi))
    except (TypeError, ValueError):
        return default


_ENTITY_COLUMNS = {
    "shop_name": "shop_name",
    "seller_name": "user_name",
    "creator_name": "creator_name",
}


def _resolve_entity_value(db, arg_name: str, raw_value: str) -> str:
    column = _ENTITY_COLUMNS.get(arg_name)
    value = str(raw_value or "").strip()
    if not column or not value:
        return value
    row = db.execute(text(f"""
        SELECT {column}
        FROM tiktok_videos
        WHERE {column} IS NOT NULL
          AND TRIM({column}) <> ''
          AND (
              LOWER({column}) = LOWER(:exact)
              OR LOWER({column}) LIKE LOWER(:contains)
          )
        GROUP BY {column}
        ORDER BY
            CASE WHEN LOWER({column}) = LOWER(:exact) THEN 0 ELSE 1 END,
            LENGTH({column}), {column}
        LIMIT 1
    """), {"exact": value, "contains": f"%{value}%"}).fetchone()
    return str(row[0]) if row else value


def _canonicalize_args(db, args: dict) -> dict:
    resolved = dict(args or {})
    for arg_name in _ENTITY_COLUMNS:
        if resolved.get(arg_name):
            resolved[arg_name] = _resolve_entity_value(db, arg_name, resolved[arg_name])
    return resolved


def _scope_cond(db, args: dict, table_alias: str = "t") -> tuple[str, dict, dict]:
    """Build an indexed exact-match scope after resolving fuzzy entity names."""
    args = _canonicalize_args(db, args)
    parts, params = [], {}
    a = table_alias
    if (shop := (args.get("shop_name") or "").strip()):
        parts.append(f"{a}.shop_name = :shop_p")
        params["shop_p"] = shop
    if (seller := (args.get("seller_name") or "").strip()):
        parts.append(f"{a}.user_name = :seller_p")
        params["seller_p"] = seller
    if (creator := (args.get("creator_name") or "").strip()):
        parts.append(f"{a}.creator_name = :creator_p")
        params["creator_p"] = creator
    cond = (" AND " + " AND ".join(parts)) if parts else ""
    return cond, params, args


# ── Tool 1: System Overview ────────────────────────────────────────────────────
def _exec_get_system_overview(db, _args: dict) -> dict:
    row = db.execute(text("""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
        kpi AS (
            SELECT
                COUNT(DISTINCT t.shop_name)    AS total_shops,
                COUNT(DISTINCT t.user_name)    AS total_sellers,
                COUNT(DISTINCT t.creator_name) AS total_creators,
                COUNT(DISTINCT t.product)      AS total_products,
                SUM(COALESCE(t.orders, 0))            AS orders_7d,
                SUM(COALESCE(t.video_items_sold, 0))  AS sold_7d,
                SUM(COALESCE(t.vv, 0))                AS views_7d,
                COUNT(DISTINCT t.video_id) FILTER (
                    WHERE CAST(t.time AS DATE) BETWEEN max_day.d - INTERVAL '6 days' AND max_day.d
                ) AS videos_7d
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '6 days'
        )
        SELECT k.*, max_day.d AS latest_report_date FROM kpi k, max_day
    """)).fetchone()
    # Active shops from shops table
    active_shops_row = db.execute(text(
        "SELECT COUNT(*) AS cnt FROM shops WHERE status = 'active'"
    )).fetchone()
    data = dict(row._mapping) if row else {}
    if active_shops_row:
        data["active_shops"] = active_shops_row._mapping.get("cnt")
    return data


# ── Tool 2: Leaderboard ────────────────────────────────────────────────────────
def _exec_get_leaderboard(db, args: dict) -> dict:
    entity_type = args.get("entity_type") or "shop"
    metric      = args.get("metric") or "orders"
    order       = "ASC" if (args.get("order") or "desc").lower() == "asc" else "DESC"
    days        = _clamp(args.get("days"),  1, 30, 7)
    limit       = _clamp(args.get("limit"), 1, 10, 5)

    group_field = {"shop": "shop_name", "seller": "user_name", "creator": "creator_name"}.get(entity_type, "shop_name")
    extra       = ", MAX(user_name) AS owner" if entity_type == "shop" else ""
    if entity_type == "creator":
        extra = (
            ", STRING_AGG(DISTINCT COALESCE(shop_name, ''), ', ' ORDER BY COALESCE(shop_name, '')) AS shop"
            ", STRING_AGG(DISTINCT COALESCE(user_name, ''), ', ' ORDER BY COALESCE(user_name, '')) AS seller"
        )

    order_col = {
        "orders": "total_orders", "sold": "total_sold",
        "views": "total_views",   "videos": "total_videos",
        "gmv": "total_gmv",
    }.get(metric, "total_orders")

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT {group_field}{extra},
            SUM(COALESCE(orders, 0))                     AS total_orders,
            SUM(COALESCE(video_items_sold, 0))           AS total_sold,
            COUNT(DISTINCT video_id) FILTER (
                WHERE CAST(time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
            ) AS total_videos,
            SUM(COALESCE(vv, 0))                         AS total_views,
            COUNT(DISTINCT creator_name)                 AS total_creators,
            COALESCE(SUM(COALESCE(gmv_video, 0)), 0)     AS total_gmv
        FROM tiktok_videos, max_day
        WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
          AND {group_field} IS NOT NULL AND TRIM({group_field}) <> ''
        GROUP BY {group_field}
        ORDER BY {order_col} {order}
        LIMIT {limit}
    """)).fetchall())
    return {"results": rows, "entity_type": entity_type, "metric": metric, "days": days, "order": order}


# ── Tool 3: Entity Detail ──────────────────────────────────────────────────────
def _exec_get_entity_detail(db, args: dict) -> dict:
    entity_type = args.get("entity_type") or "shop"
    name        = (args.get("name") or "").strip()
    days        = _clamp(args.get("days"), 1, 30, 7)

    if not name:
        return {"error": "name là bắt buộc"}

    entity_arg = {"seller": "seller_name", "shop": "shop_name", "creator": "creator_name"}.get(
        entity_type, "shop_name"
    )
    name = _resolve_entity_value(db, entity_arg, name)

    if entity_type == "seller":
        # KPI của seller
        stats_row = db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
            SELECT user_name,
                SUM(COALESCE(orders, 0))           AS orders,
                SUM(COALESCE(video_items_sold, 0)) AS sold,
                COUNT(DISTINCT video_id) FILTER (
                    WHERE CAST(time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
                ) AS videos,
                COUNT(DISTINCT creator_name)       AS creators_in_period,
                COUNT(DISTINCT shop_name)          AS shops_count,
                SUM(COALESCE(vv, 0))               AS total_views,
                COALESCE(SUM(COALESCE(gmv_video, 0)), 0) AS total_gmv
            FROM tiktok_videos, max_day
            WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
              AND user_name = :p
              AND user_name IS NOT NULL
            GROUP BY user_name ORDER BY orders DESC LIMIT 1
        """), {"p": name}).fetchone()

        # Tổng kênh all-time (creator_name từng xuất hiện)
        all_creators_row = db.execute(text("""
            SELECT COUNT(DISTINCT creator_name) AS total_creators_ever
            FROM tiktok_videos
            WHERE user_name = :p
              AND creator_name IS NOT NULL AND TRIM(creator_name) <> ''
        """), {"p": name}).fetchone()

        # Danh sách shop
        shop_rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
            SELECT t.shop_name,
                COALESCE(s.status, 'unknown') AS shop_status,
                SUM(COALESCE(t.orders, 0)) AS orders,
                SUM(COALESCE(t.vv, 0))     AS total_views,
                COUNT(DISTINCT t.creator_name) AS creators
            FROM tiktok_videos t
            LEFT JOIN shops s ON t.shop_name = s.shop_name, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
              AND t.user_name = :p
              AND t.shop_name IS NOT NULL AND TRIM(t.shop_name) <> ''
            GROUP BY t.shop_name, s.status
            ORDER BY orders DESC
        """), {"p": name}).fetchall())

        stats = dict(stats_row._mapping) if stats_row else {}
        if all_creators_row:
            stats["total_creators_ever"] = all_creators_row._mapping.get("total_creators_ever")
        return {
            "entity_type": "seller",
            "stats": stats,
            "shops": shop_rows,
            "days": days,
            "queried": name,
        }

    elif entity_type == "shop":
        # KPI của shop
        stats_row = db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
            SELECT t.shop_name, MAX(t.user_name) AS owner,
                COALESCE(s.status, 'unknown') AS shop_status,
                SUM(COALESCE(t.orders, 0))           AS orders,
                SUM(COALESCE(t.video_items_sold, 0)) AS sold,
                COUNT(DISTINCT t.video_id) FILTER (
                    WHERE CAST(t.time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
                ) AS videos,
                COUNT(DISTINCT t.creator_name)       AS creators_in_period,
                COUNT(DISTINCT t.product)            AS products,
                SUM(COALESCE(t.vv, 0))               AS total_views,
                COALESCE(SUM(COALESCE(t.gmv_video, 0)), 0) AS total_gmv
            FROM tiktok_videos t
            LEFT JOIN shops s ON t.shop_name = s.shop_name, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
              AND t.shop_name = :p
              AND t.shop_name IS NOT NULL
            GROUP BY t.shop_name, s.status
            ORDER BY orders DESC LIMIT 1
        """), {"p": name}).fetchone()

        # Danh sách creator đang active trong kỳ
        creator_rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
            SELECT t.creator_name,
                COALESCE(c.status, 'unknown') AS creator_status,
                SUM(COALESCE(t.orders, 0))  AS orders,
                SUM(COALESCE(t.vv, 0))      AS total_views,
                COUNT(DISTINCT t.video_id) FILTER (
                    WHERE CAST(t.time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
                ) AS videos
            FROM tiktok_videos t
            LEFT JOIN creator_statuses c
              ON t.user_name = c.user_name
             AND t.shop_name = c.shop_name
             AND t.creator_name = c.creator_name, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
              AND t.shop_name = :p
              AND t.creator_name IS NOT NULL AND TRIM(t.creator_name) <> ''
            GROUP BY t.creator_name, c.status
            ORDER BY orders DESC
        """), {"p": name}).fetchall())

        stats = dict(stats_row._mapping) if stats_row else {}
        return {
            "entity_type": "shop",
            "stats": stats,
            "creators": creator_rows,
            "days": days,
            "queried": name,
        }

    else:  # creator
        stats_row = db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
            SELECT t.creator_name,
                STRING_AGG(DISTINCT COALESCE(t.shop_name, ''), ', ' ORDER BY COALESCE(t.shop_name, '')) AS shop,
                STRING_AGG(DISTINCT COALESCE(t.user_name, ''), ', ' ORDER BY COALESCE(t.user_name, '')) AS seller,
                COALESCE(c.status, 'unknown') AS creator_status,
                SUM(COALESCE(t.orders, 0))           AS orders,
                SUM(COALESCE(t.video_items_sold, 0)) AS sold,
                COUNT(DISTINCT t.video_id) FILTER (
                    WHERE CAST(t.time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
                ) AS videos,
                COUNT(DISTINCT t.product)            AS products,
                SUM(COALESCE(t.vv, 0))               AS total_views,
                MAX(CAST(t.report_date AS DATE))     AS last_report_date
            FROM tiktok_videos t
            LEFT JOIN creator_statuses c
              ON t.user_name = c.user_name
             AND t.shop_name = c.shop_name
             AND t.creator_name = c.creator_name, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
              AND t.creator_name = :p
              AND t.creator_name IS NOT NULL
            GROUP BY t.creator_name, c.status
            ORDER BY orders DESC LIMIT 1
        """), {"p": name}).fetchone()

        stats = dict(stats_row._mapping) if stats_row else {}
        return {"entity_type": "creator", "stats": stats, "days": days, "queried": name}


# ── Tool 4: Top Products ───────────────────────────────────────────────────────
def _exec_get_top_products(db, args: dict) -> dict:
    days   = _clamp(args.get("days"),  1, 30, 14)
    limit  = _clamp(args.get("limit"), 1, 10,  5)
    metric = args.get("metric") or "orders"

    order_col = {
        "orders": "total_orders", "sold": "total_sold",
        "views": "total_views",   "gmv": "total_gmv",
    }.get(metric, "total_orders")

    cond, params, args = _scope_cond(db, args)
    params["lim"] = limit

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT t.product, t.shop_name, t.user_name,
            SUM(COALESCE(t.orders, 0))                   AS total_orders,
            SUM(COALESCE(t.video_items_sold, 0))         AS total_sold,
            SUM(COALESCE(t.vv, 0))                       AS total_views,
            COUNT(DISTINCT t.video_id) FILTER (
                WHERE CAST(t.time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
            ) AS videos,
            COALESCE(SUM(COALESCE(t.gmv_video, 0)), 0)  AS total_gmv,
            AVG(t.click_through_rate)                    AS avg_ctr,
            AVG(t.click_to_order_rate)                   AS avg_ctor
        FROM tiktok_videos t, max_day
        WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
          AND t.product IS NOT NULL AND TRIM(t.product) <> ''{cond}
        GROUP BY t.product, t.shop_name, t.user_name
        ORDER BY {order_col} DESC
        LIMIT :lim
    """), params).fetchall())
    return {"products": rows, "days": days, "metric": metric}


# ── Tool 5: Top Videos ─────────────────────────────────────────────────────────
def _exec_get_top_videos(db, args: dict) -> dict:
    days   = _clamp(args.get("days"),  1, 30, 14)
    limit  = _clamp(args.get("limit"), 1, 10,  5)
    metric = args.get("metric") or "orders"

    order_col = {
        "orders": "total_orders", "views": "total_views",
        "ctr": "avg_ctr",         "ctor": "avg_ctor",   "vfr": "avg_vfr",
    }.get(metric, "total_orders")

    cond, params, args = _scope_cond(db, args)
    params["lim"] = limit

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT t.video_id, t.creator_name, t.shop_name, t.user_name, t.product,
            SUM(COALESCE(t.orders, 0))           AS total_orders,
            SUM(COALESCE(t.video_items_sold, 0)) AS total_sold,
            SUM(COALESCE(t.vv, 0))               AS total_views,
            AVG(t.click_through_rate)            AS avg_ctr,
            AVG(t.click_to_order_rate)           AS avg_ctor,
            AVG(t.video_finish_rate)             AS avg_vfr,
            MIN(CAST(t.time AS DATE))            AS post_date
        FROM tiktok_videos t, max_day
        WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
          AND t.video_id IS NOT NULL{cond}
        GROUP BY t.video_id, t.creator_name, t.shop_name, t.user_name, t.product
        ORDER BY {order_col} DESC NULLS LAST
        LIMIT :lim
    """), params).fetchall())
    return {"videos": rows, "days": days, "metric": metric}


# ── Tool 6: Top Creators ───────────────────────────────────────────────────────
def _exec_get_top_creators(db, args: dict) -> dict:
    days   = _clamp(args.get("days"),  1, 30, 7)
    limit  = _clamp(args.get("limit"), 1, 10, 5)
    metric = args.get("metric") or "orders"

    order_col = {
        "orders": "total_orders", "sold": "total_sold",
        "views": "total_views",   "videos": "total_videos",
    }.get(metric, "total_orders")

    cond, params, args = _scope_cond(db, args)
    params["lim"] = limit

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT t.creator_name, t.shop_name, t.user_name,
            COALESCE(c.status, 'unknown')        AS creator_status,
            SUM(COALESCE(t.orders, 0))           AS total_orders,
            SUM(COALESCE(t.video_items_sold, 0)) AS total_sold,
            COUNT(DISTINCT t.video_id) FILTER (
                WHERE CAST(t.time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
            ) AS total_videos,
            SUM(COALESCE(t.vv, 0))               AS total_views,
            MAX(CAST(t.report_date AS DATE))     AS last_report_date
        FROM tiktok_videos t
        LEFT JOIN creator_statuses c
          ON t.user_name = c.user_name
         AND t.shop_name = c.shop_name
         AND t.creator_name = c.creator_name, max_day
        WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
          AND t.creator_name IS NOT NULL AND TRIM(t.creator_name) <> ''{cond}
        GROUP BY t.creator_name, t.shop_name, t.user_name, c.status
        ORDER BY {order_col} DESC
        LIMIT :lim
    """), params).fetchall())
    return {"creators": rows, "days": days, "metric": metric}


# ── Tool 7: Alert Signals ──────────────────────────────────────────────────────
def _exec_get_alert_signals(db, args: dict) -> dict:
    signal_type = args.get("signal_type") or "all"
    limit       = _clamp(args.get("limit"), 1, 10, 3)

    scope, scope_params, args = _scope_cond(db, args)

    result = {}

    if signal_type in ("video_crash", "all"):
        rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
            daily AS (
                SELECT t.video_id, t.shop_name, t.user_name, t.creator_name, t.product,
                    CAST(t.report_date AS DATE)       AS rdate,
                    SUM(COALESCE(t.vv, 0))            AS daily_views,
                    SUM(COALESCE(t.orders, 0))        AS daily_orders
                FROM tiktok_videos t, max_day
                WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '13 days'
                  AND t.video_id IS NOT NULL{scope}
                GROUP BY t.video_id, t.shop_name, t.user_name, t.creator_name, t.product,
                         CAST(t.report_date AS DATE)
            ),
            latest AS (
                SELECT DISTINCT ON (video_id) * FROM daily
                WHERE daily_views > 0 ORDER BY video_id, rdate DESC
            ),
            peak AS (
                SELECT d.video_id, MAX(d.daily_views) AS peak_views
                FROM daily d JOIN latest l ON d.video_id = l.video_id
                WHERE d.rdate < l.rdate GROUP BY d.video_id
            )
            SELECT l.video_id, l.shop_name, l.user_name, l.creator_name, l.product,
                l.rdate AS latest_date, l.daily_views AS latest_views,
                l.daily_orders, p.peak_views,
                ROUND((1 - (l.daily_views::numeric / NULLIF(p.peak_views, 0))) * 100, 1) AS drop_pct
            FROM latest l JOIN peak p ON l.video_id = p.video_id, max_day
            WHERE l.rdate >= max_day.d - INTERVAL '1 day'
              AND p.peak_views >= 500
              AND l.daily_views <= p.peak_views * 0.35
            ORDER BY (p.peak_views - l.daily_views) DESC LIMIT {limit}
        """), scope_params).fetchall())
        if rows:
            result["video_crash"] = rows

    if signal_type in ("view_breakout", "all"):
        rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
            daily AS (
                SELECT t.video_id, t.shop_name, t.user_name, t.creator_name, t.product,
                    CAST(t.report_date AS DATE)    AS rdate,
                    SUM(COALESCE(t.vv, 0))         AS daily_views,
                    SUM(COALESCE(t.orders, 0))     AS daily_orders
                FROM tiktok_videos t, max_day
                WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '13 days'
                  AND t.video_id IS NOT NULL{scope}
                GROUP BY t.video_id, t.shop_name, t.user_name, t.creator_name, t.product,
                         CAST(t.report_date AS DATE)
            ),
            latest AS (
                SELECT DISTINCT ON (video_id) * FROM daily
                WHERE daily_views > 0 ORDER BY video_id, rdate DESC
            ),
            prior_avg AS (
                SELECT d.video_id, AVG(d.daily_views) AS avg_views
                FROM daily d JOIN latest l ON d.video_id = l.video_id
                WHERE d.rdate < l.rdate GROUP BY d.video_id
            )
            SELECT l.video_id, l.shop_name, l.user_name, l.creator_name, l.product,
                l.rdate AS latest_date, l.daily_views AS latest_views, l.daily_orders,
                ROUND(p.avg_views::numeric, 1) AS avg_prior_views,
                ROUND((l.daily_views::numeric / NULLIF(p.avg_views, 0)), 1) AS multiplier
            FROM latest l JOIN prior_avg p ON l.video_id = p.video_id, max_day
            WHERE l.rdate >= max_day.d - INTERVAL '1 day'
              AND l.daily_views >= 1000 AND p.avg_views > 0
              AND l.daily_views >= p.avg_views * 3
            ORDER BY l.daily_views DESC LIMIT {limit}
        """), scope_params).fetchall())
        if rows:
            result["view_breakout"] = rows

    if signal_type in ("high_view_no_order", "all"):
        rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
            SELECT t.product, t.shop_name, t.user_name, t.creator_name,
                SUM(COALESCE(t.vv, 0))     AS total_views,
                SUM(COALESCE(t.orders, 0)) AS total_orders,
                COUNT(DISTINCT t.video_id) AS videos
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '13 days'
              AND t.product IS NOT NULL AND TRIM(t.product) <> ''{scope}
            GROUP BY t.product, t.shop_name, t.user_name, t.creator_name
            HAVING SUM(COALESCE(t.vv, 0)) >= 5000
               AND SUM(COALESCE(t.orders, 0)) = 0
            ORDER BY total_views DESC LIMIT {limit}
        """), scope_params).fetchall())
        if rows:
            result["high_view_no_order"] = rows

    if signal_type in ("account_stagnant", "all"):
        rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
            daily AS (
                SELECT t.creator_name, t.shop_name, t.user_name,
                    CAST(t.report_date AS DATE) AS rdate,
                    SUM(COALESCE(t.vv, 0))     AS daily_views
                FROM tiktok_videos t, max_day
                WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '29 days'
                  AND t.creator_name IS NOT NULL{scope}
                GROUP BY t.creator_name, t.shop_name, t.user_name,
                         CAST(t.report_date AS DATE)
            ),
            scored AS (
                SELECT creator_name, shop_name, user_name,
                    AVG(CASE WHEN rdate >= max_day.d - INTERVAL '6 days' THEN daily_views END) AS recent,
                    AVG(CASE WHEN rdate <  max_day.d - INTERVAL '6 days' THEN daily_views END) AS baseline
                FROM daily, max_day
                GROUP BY creator_name, shop_name, user_name
            )
            SELECT creator_name, shop_name, user_name,
                ROUND(recent::numeric,   1) AS recent_avg_views,
                ROUND(baseline::numeric, 1) AS baseline_avg_views,
                ROUND((1 - (recent::numeric / NULLIF(baseline, 0))) * 100, 1) AS drop_pct
            FROM scored
            WHERE baseline >= 200
              AND recent <= GREATEST(200, baseline * 0.15)
            ORDER BY (baseline - recent) DESC LIMIT {limit}
        """), scope_params).fetchall())
        if rows:
            result["account_stagnant"] = rows

    if signal_type in ("account_overdue", "all"):
        # scope cho bảng không alias
        scope_no_alias = scope.replace("t.", "")
        rows = _records(db.execute(text(f"""
            WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
            latest AS (
                SELECT creator_name, shop_name, user_name,
                    MAX(CAST(report_date AS DATE)) AS last_seen
                FROM tiktok_videos
                WHERE creator_name IS NOT NULL{scope_no_alias}
                GROUP BY creator_name, shop_name, user_name
            )
            SELECT l.creator_name, l.shop_name, l.user_name, l.last_seen,
                (max_day.d - l.last_seen) AS days_overdue
            FROM latest l, max_day
            WHERE (max_day.d - l.last_seen) >= 3
            ORDER BY days_overdue DESC LIMIT {limit}
        """), scope_params).fetchall())
        if rows:
            result["account_overdue"] = rows

    return result or {"message": "Không tìm thấy tín hiệu bất thường nào trong dữ liệu hiện tại."}


# ── Tool 8: Push Decisions ─────────────────────────────────────────────────────
def _exec_get_push_decisions(db, args: dict) -> dict:
    decision_type = (args.get("decision_type") or "all").upper()
    limit         = _clamp(args.get("limit"), 1, 15, 5)

    cond, params, args = _scope_cond(db, args)
    params["lim"] = limit

    # Tín hiệu phân loại dùng chung (giữ đồng nhất giữa list & summary).
    # STOP đặt TRƯỚC TEST/REVIEW: đẩy nhiều (>=5 video & >=3000 view) mà 0 đơn → nên dừng.
    classify_case = """
        CASE
            WHEN recent_orders >= 1 AND recent_views >= 1000              THEN 'PUSH'
            WHEN total_orders  >= 1 AND recent_orders = 0                 THEN 'ITERATE'
            WHEN total_orders  = 0 AND total_videos >= 5
                 AND total_views >= 3000                                 THEN 'STOP'
            WHEN total_views   >= 500 AND total_orders = 0
                 AND total_videos BETWEEN 2 AND 4                        THEN 'TEST'
            ELSE 'REVIEW'
        END
    """

    where_decision = ""
    if decision_type != "ALL":
        where_decision = f"WHERE push_signal = '{decision_type}'"

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
        product_window AS (
            SELECT t.user_name, t.shop_name, t.creator_name, t.product,
                COUNT(DISTINCT t.video_id)                                              AS total_videos,
                SUM(COALESCE(t.vv, 0))                                                 AS total_views,
                SUM(COALESCE(t.orders, 0))                                             AS total_orders,
                SUM(COALESCE(t.video_items_sold, 0))                                   AS total_sold,
                MIN(CAST(t.time AS DATE))                                               AS first_video_date,
                MAX(CAST(t.report_date AS DATE))                                        AS last_report_date,
                SUM(CASE WHEN CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '6 days'
                    THEN COALESCE(t.orders, 0) ELSE 0 END)                             AS recent_orders,
                SUM(CASE WHEN CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '6 days'
                    THEN COALESCE(t.vv, 0) ELSE 0 END)                                AS recent_views,
                SUM(CASE WHEN CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '6 days'
                    THEN COALESCE(t.video_items_sold, 0) ELSE 0 END)                  AS recent_sold
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '13 days'
              AND t.product IS NOT NULL AND TRIM(t.product) <> ''{cond}
            GROUP BY t.user_name, t.shop_name, t.creator_name, t.product
        ),
        classified AS (
            SELECT *, {classify_case} AS push_signal
            FROM product_window
        )
        SELECT * FROM classified
        {where_decision}
        ORDER BY
            CASE push_signal WHEN 'STOP' THEN 0 ELSE 1 END,  -- STOP lên đầu khi hỏi all
            recent_orders DESC, total_orders DESC, total_views DESC
        LIMIT :lim
    """), params).fetchall())

    # Gắn lý do (reason) cho từng sản phẩm
    for r in rows:
        r["reason"] = _push_reason(r)

    # Đếm tổng theo từng nhóm (dùng cùng classify_case)
    counts_rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
        product_window AS (
            SELECT t.shop_name, t.product,
                SUM(CASE WHEN CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '6 days'
                    THEN COALESCE(t.orders, 0) ELSE 0 END)  AS recent_orders,
                SUM(CASE WHEN CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '6 days'
                    THEN COALESCE(t.vv, 0) ELSE 0 END)      AS recent_views,
                SUM(COALESCE(t.orders, 0))                  AS total_orders,
                SUM(COALESCE(t.vv, 0))                      AS total_views,
                COUNT(DISTINCT t.video_id)                  AS total_videos
            FROM tiktok_videos t, max_day
            WHERE CAST(t.report_date AS DATE) >= max_day.d - INTERVAL '13 days'
              AND t.product IS NOT NULL AND TRIM(t.product) <> ''{cond}
            GROUP BY t.shop_name, t.product
        ),
        classified AS (
            SELECT {classify_case} AS push_signal FROM product_window
        )
        SELECT push_signal, COUNT(*) AS cnt FROM classified GROUP BY push_signal
    """), params).fetchall())

    summary = {r["push_signal"]: r["cnt"] for r in counts_rows if r.get("push_signal")}
    return {
        "products": rows,
        "decision_type": decision_type,
        "summary": summary,
        "note": (
            "PUSH=đang ra đơn tốt nên đẩy tiếp, ITERATE=trước có đơn nay dừng cần làm lại, "
            "STOP=đẩy nhiều nhưng 0 đơn nên dừng, TEST=mới chưa đủ tín hiệu, REVIEW=yếu cần xem lại"
        ),
    }


def _push_reason(r: dict) -> str:
    """Sinh lý do người-đọc-được cho quyết định đẩy của một sản phẩm."""
    sig    = r.get("push_signal", "")
    tv     = r.get("total_videos", 0) or 0
    views  = r.get("total_views", 0) or 0
    orders = r.get("total_orders", 0) or 0
    r_ord  = r.get("recent_orders", 0) or 0
    r_view = r.get("recent_views", 0) or 0
    if sig == "PUSH":
        return f"7 ngày gần nhất ra {r_ord} đơn với {r_view:,} view → đang chạy tốt, nên tiếp tục đẩy."
    if sig == "ITERATE":
        return f"Tổng đã có {orders} đơn từ video nhưng 7 ngày gần nhất không có đơn từ video → tín hiệu chững lại, nên làm lại nội dung."
    if sig == "STOP":
        return f"Đã đẩy {tv} video / {views:,} view nhưng 0 đơn → nội dung không chuyển đổi, nên dừng lại."
    if sig == "TEST":
        return f"Mới {tv} video, {views:,} view, chưa có đơn → đang trong giai đoạn test, theo dõi thêm."
    return f"Chỉ {views:,} view và {orders} đơn từ video → tín hiệu yếu, cần xem lại cách tiếp cận."


# ── Tool 9: Period Comparison ──────────────────────────────────────────────────
def _exec_get_period_comparison(db, args: dict) -> dict:
    days        = _clamp(args.get("days"), 1, 30, 7)
    entity_type = args.get("entity_type") or "system"
    name        = (args.get("name") or "").strip()

    scope_cond_str = ""
    scope_params   = {}
    if entity_type == "shop" and name:
        name = _resolve_entity_value(db, "shop_name", name)
        scope_cond_str = " AND shop_name = :scope_p"
        scope_params["scope_p"] = name
    elif entity_type == "seller" and name:
        name = _resolve_entity_value(db, "seller_name", name)
        scope_cond_str = " AND user_name = :scope_p"
        scope_params["scope_p"] = name

    row = db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
        curr AS (
            SELECT
                SUM(COALESCE(orders, 0))           AS orders,
                SUM(COALESCE(video_items_sold, 0)) AS sold,
                COUNT(DISTINCT video_id) FILTER (
                    WHERE CAST(time AS DATE) BETWEEN max_day.d - INTERVAL '{days - 1} days' AND max_day.d
                ) AS videos,
                SUM(COALESCE(vv, 0))               AS views,
                COUNT(DISTINCT creator_name)       AS creators
            FROM tiktok_videos, max_day
            WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'{scope_cond_str}
        ),
        prev AS (
            SELECT
                SUM(COALESCE(orders, 0))           AS orders,
                SUM(COALESCE(video_items_sold, 0)) AS sold,
                COUNT(DISTINCT video_id) FILTER (
                    WHERE CAST(time AS DATE) BETWEEN max_day.d - INTERVAL '{days * 2 - 1} days'
                                                     AND max_day.d - INTERVAL '{days} days'
                ) AS videos,
                SUM(COALESCE(vv, 0))               AS views,
                COUNT(DISTINCT creator_name)       AS creators
            FROM tiktok_videos, max_day
            WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{days * 2 - 1} days'
              AND CAST(report_date AS DATE) <  max_day.d - INTERVAL '{days - 1} days'{scope_cond_str}
        )
        SELECT
            curr.orders  AS curr_orders,  prev.orders  AS prev_orders,
            curr.sold    AS curr_sold,    prev.sold    AS prev_sold,
            curr.videos  AS curr_videos,  prev.videos  AS prev_videos,
            curr.views   AS curr_views,   prev.views   AS prev_views,
            curr.creators AS curr_creators, prev.creators AS prev_creators,
            CASE WHEN prev.orders  > 0 THEN ROUND((curr.orders  - prev.orders)  * 100.0 / prev.orders,  1) END AS orders_delta_pct,
            CASE WHEN prev.sold    > 0 THEN ROUND((curr.sold    - prev.sold)    * 100.0 / prev.sold,    1) END AS sold_delta_pct,
            CASE WHEN prev.videos  > 0 THEN ROUND((curr.videos  - prev.videos)  * 100.0 / prev.videos,  1) END AS videos_delta_pct,
            CASE WHEN prev.views   > 0 THEN ROUND((curr.views   - prev.views)   * 100.0 / prev.views,   1) END AS views_delta_pct,
            CASE WHEN prev.creators> 0 THEN ROUND((curr.creators- prev.creators)* 100.0 / prev.creators,1) END AS creators_delta_pct
        FROM curr, prev
    """), scope_params).fetchone()

    data = dict(row._mapping) if row else {}
    data.update({"days": days, "entity_type": entity_type, "scope": name or "all"})
    return data


# ── Tool 10: Daily Highlights ──────────────────────────────────────────────────
def _exec_get_daily_highlights(db, args: dict) -> dict:
    raw_date = (args.get("date") or "").strip()
    limit    = _clamp(args.get("limit"), 1, 10, 3)
    if not raw_date:
        return {"error": "date là bắt buộc (YYYY-MM-DD)"}

    cond, params, args = _scope_cond(db, args)
    params["d"]   = raw_date
    params["lim"] = limit

    top_products = _records(db.execute(text(f"""
        SELECT t.product, t.shop_name, t.user_name,
            SUM(COALESCE(t.orders, 0)) AS orders,
            SUM(COALESCE(t.vv, 0))     AS views,
            COUNT(DISTINCT t.video_id) FILTER (WHERE CAST(t.time AS DATE) = CAST(t.report_date AS DATE)) AS videos
        FROM tiktok_videos t
        WHERE CAST(t.report_date AS DATE) = CAST(:d AS DATE)
          AND t.product IS NOT NULL AND TRIM(t.product) <> ''{cond}
        GROUP BY t.product, t.shop_name, t.user_name
        ORDER BY orders DESC, views DESC
        LIMIT :lim
    """), params).fetchall())

    top_videos = _records(db.execute(text(f"""
        SELECT t.video_id, t.creator_name, t.shop_name, t.product,
            SUM(COALESCE(t.orders, 0)) AS orders,
            SUM(COALESCE(t.vv, 0))     AS views
        FROM tiktok_videos t
        WHERE CAST(t.report_date AS DATE) = CAST(:d AS DATE)
          AND t.video_id IS NOT NULL{cond}
        GROUP BY t.video_id, t.creator_name, t.shop_name, t.product
        ORDER BY orders DESC, views DESC
        LIMIT :lim
    """), params).fetchall())

    totals = db.execute(text(f"""
        SELECT SUM(COALESCE(t.orders, 0)) AS orders,
               SUM(COALESCE(t.vv, 0))     AS views,
               COUNT(DISTINCT t.video_id) FILTER (WHERE CAST(t.time AS DATE) = CAST(t.report_date AS DATE)) AS videos,
               COUNT(DISTINCT t.product)  AS products
        FROM tiktok_videos t
        WHERE CAST(t.report_date AS DATE) = CAST(:d AS DATE){cond}
    """), params).fetchone()

    totals_d = dict(totals._mapping) if totals else {}
    has_data = bool(top_products or top_videos) and (totals_d.get("views") or 0) > 0
    return {
        "date": raw_date,
        "has_data": has_data,
        "totals": totals_d,
        "top_products": top_products,
        "top_videos": top_videos,
    }


# ── Tool 11: Upload Cadence ────────────────────────────────────────────────────
def _exec_get_upload_cadence(db, args: dict) -> dict:
    args = _canonicalize_args(db, args)
    days    = _clamp(args.get("days"), 7, 30, 14)
    creator = (args.get("creator_name") or "").strip()
    shop    = (args.get("shop_name") or "").strip()

    if not creator and not shop:
        return {"error": "Cần creator_name hoặc shop_name"}

    parts, params = [], {}
    if creator:
        parts.append("t.creator_name = :cp")
        params["cp"] = creator
    if shop:
        parts.append("t.shop_name = :sp")
        params["sp"] = shop
    cond = " AND ".join(parts)

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos)
        SELECT t.creator_name, t.shop_name AS shop, t.user_name AS seller,
            COUNT(DISTINCT CAST(t.time AS DATE))                   AS active_post_days,
            COUNT(DISTINCT t.video_id)                            AS videos,
            MIN(CAST(t.time AS DATE))                             AS first_post,
            MAX(CAST(t.time AS DATE))                             AS last_post,
            (SELECT d FROM max_day) - MAX(CAST(t.time AS DATE))   AS days_since_last_post
        FROM tiktok_videos t, max_day
        WHERE {cond}
          AND t.time IS NOT NULL
          AND CAST(t.time AS DATE) >= max_day.d - INTERVAL '{days - 1} days'
        GROUP BY t.creator_name, t.shop_name, t.user_name
        ORDER BY active_post_days DESC, videos DESC
    """), params).fetchall())

    # Đánh giá đều đặn cho mỗi creator
    for r in rows:
        active = r.get("active_post_days") or 0
        gap    = r.get("days_since_last_post")
        gap_n  = gap.days if hasattr(gap, "days") else (gap or 0)
        ratio  = active / days if days else 0
        if ratio >= 0.6:
            verdict = "đều đặn"
        elif ratio >= 0.3:
            verdict = "khá thất thường"
        else:
            verdict = "ít đăng / không đều"
        if gap_n is not None and gap_n >= 3:
            verdict += f", {gap_n} ngày chưa đăng"
        r["cadence_verdict"] = verdict
        r["days_since_last_post"] = gap_n

    return {"creators": rows, "days": days, "scope": creator or shop}


# ── Tool 12: Reporting Status ──────────────────────────────────────────────────
def _exec_get_reporting_status(db, args: dict) -> dict:
    args = _canonicalize_args(db, args)
    days  = _clamp(args.get("days"), 3, 30, 7)
    limit = _clamp(args.get("limit"), 1, 30, 10)

    parts, params = [], {}
    if (shop := (args.get("shop_name") or "").strip()):
        parts.append("shop_name = :sp")
        params["sp"] = shop
    if (seller := (args.get("seller_name") or "").strip()):
        parts.append("user_name = :selp")
        params["selp"] = seller
    cond = (" AND " + " AND ".join(parts)) if parts else ""
    params["lim"] = limit

    rows = _records(db.execute(text(f"""
        WITH max_day AS (SELECT MAX(CAST(report_date AS DATE)) AS d FROM tiktok_videos),
        rep AS (
            SELECT creator_name, user_name, COALESCE(shop_name, '') AS shop_name,
                COUNT(DISTINCT CAST(report_date AS DATE))    AS reported_days,
                MAX(CAST(report_date AS DATE))               AS last_report
            FROM creator_upload_status, max_day
            WHERE CAST(report_date AS DATE) >= max_day.d - INTERVAL '{days - 1} days'{cond}
            GROUP BY creator_name, user_name, COALESCE(shop_name, '')
        )
        SELECT creator_name, user_name, shop_name, reported_days, last_report,
            {days} - reported_days AS missing_days,
            (SELECT d FROM max_day) - last_report AS days_since_last_report
        FROM rep
        WHERE reported_days < {days}
        ORDER BY missing_days DESC, days_since_last_report DESC
        LIMIT :lim
    """), params).fetchall())

    for r in rows:
        g = r.get("days_since_last_report")
        r["days_since_last_report"] = g.days if hasattr(g, "days") else g

    return {
        "incomplete_reporters": rows,
        "days_window": days,
        "note": f"Liệt kê kênh báo cáo thiếu trong {days} ngày gần nhất (đủ = {days} ngày).",
    }


# ─── Dispatcher ────────────────────────────────────────────────────────────────

_EXECUTORS = {
    "get_system_overview":   _exec_get_system_overview,
    "get_leaderboard":       _exec_get_leaderboard,
    "get_entity_detail":     _exec_get_entity_detail,
    "get_top_products":      _exec_get_top_products,
    "get_top_videos":        _exec_get_top_videos,
    "get_top_creators":      _exec_get_top_creators,
    "get_alert_signals":     _exec_get_alert_signals,
    "get_push_decisions":    _exec_get_push_decisions,
    "get_period_comparison": _exec_get_period_comparison,
    "get_daily_highlights":  _exec_get_daily_highlights,
    "get_upload_cadence":    _exec_get_upload_cadence,
    "get_reporting_status":  _exec_get_reporting_status,
}


def _run_tool(db, name: str, args: dict) -> dict:
    fn = _EXECUTORS.get(name)
    if not fn:
        return {"error": f"unknown tool: {name}"}
    try:
        if not hasattr(db, "begin_nested"):
            return fn(db, args)
        with db.begin_nested():
            db.execute(
                text("SELECT set_config('statement_timeout', :timeout, true)"),
                {"timeout": f"{_SQL_TIMEOUT_MS}ms"},
            )
            return fn(db, args)
    except Exception as exc:
        logging.warning("tool %s failed: %s", name, exc)
        return {"error": str(exc)}


def _scope_denied_response(dq: dict, seller_scope: str) -> dict:
    result = _build_response(
        f"Tài khoản này chỉ được xem dữ liệu thuộc seller {seller_scope}. "
        "Seller, shop hoặc account được hỏi không nằm trong phạm vi truy cập của bạn.",
        dq,
    )
    result["source"] = "orcas-scope-guard"
    result["analysis_mode"] = "seller_scope_denied"
    return result


def _message_targets_outside_scope(db, message: str, seller_scope: str | None) -> bool:
    seller_scope = str(seller_scope or "").strip()
    if not seller_scope:
        return False

    message_key = _message_key(message)
    scope_key = _message_key(seller_scope).strip()
    try:
        seller_names = [
            str(value or "").strip()
            for value in db.execute(
                text("SELECT seller_name FROM sellers WHERE status = 'active'")
            ).scalars().all()
            if str(value or "").strip()
        ]
    except Exception:
        seller_names = []

    aliases: dict[str, set[str]] = {}
    for seller_name in seller_names:
        seller_key = _message_key(seller_name).strip()
        if seller_key != scope_key and _has_any(message_key, [seller_name]):
            return True
        alias_match = re.fullmatch(r"([A-Z][a-z]+)[A-Z]{2,}", seller_name)
        if alias_match:
            alias_key = _message_key(alias_match.group(1)).strip()
            aliases.setdefault(alias_key, set()).add(seller_key)

    for alias_key, seller_keys in aliases.items():
        if len(alias_key) >= 4 and scope_key not in seller_keys and _has_any(message_key, [alias_key]):
            return True

    shop_codes = [match.group(1) for match in _SHOP_CODE_PATTERN.finditer(str(message or ""))]
    if shop_codes:
        try:
            scoped_shops = [
                str(value or "").strip()
                for value in db.execute(text("SELECT shop_name FROM shops")).scalars().all()
                if str(value or "").strip()
            ]
        except Exception:
            scoped_shops = []
        scoped_shop_keys = {_message_key(value).strip() for value in scoped_shops}
        scoped_prefixes = {
            prefix.group(1).casefold()
            for value in scoped_shops
            if (prefix := re.match(r"([A-Za-z]+)", value))
        }
        for shop_name in shop_codes:
            prefix = re.match(r"([A-Za-z]+)", shop_name)
            if (
                prefix
                and prefix.group(1).casefold() in scoped_prefixes
                and _message_key(shop_name).strip() not in scoped_shop_keys
            ):
                return True
    return False


def scoped_chat_guard_response(
    db,
    message: str,
    seller_scope: str | None,
) -> dict | None:
    if not _message_targets_outside_scope(db, message, seller_scope):
        return None
    return _scope_denied_response(_light_data_quality(db), str(seller_scope).strip())


def _tool_args_outside_scope(
    db,
    tool_name: str,
    args: dict,
    seller_scope: str | None,
) -> bool:
    seller_scope = str(seller_scope or "").strip()
    if not seller_scope:
        return False

    scope_key = _message_key(seller_scope).strip()
    entity_type = str(args.get("entity_type") or "").strip().lower()

    seller_names = [args.get("seller_name")]
    if entity_type == "seller":
        seller_names.append(args.get("name"))
    for seller_name in seller_names:
        if seller_name and _message_key(str(seller_name)).strip() != scope_key:
            return True

    shop_names = [args.get("shop_name")]
    if entity_type == "shop":
        shop_names.append(args.get("name"))
    for shop_name in shop_names:
        if not shop_name:
            continue
        accessible = db.execute(
            text("""
                SELECT 1 FROM shops
                WHERE LOWER(TRIM(shop_name)) = LOWER(TRIM(:shop_name))
                LIMIT 1
            """),
            {"shop_name": str(shop_name).strip()},
        ).fetchone()
        if not accessible:
            return True

    creator_names = [args.get("creator_name")]
    if entity_type == "creator":
        creator_names.append(args.get("name"))
    for creator_name in creator_names:
        if not creator_name:
            continue
        accessible = db.execute(
            text("""
                SELECT 1 FROM tiktok_videos
                WHERE LOWER(TRIM(creator_name)) = LOWER(TRIM(:creator_name))
                LIMIT 1
            """),
            {"creator_name": str(creator_name).strip()},
        ).fetchone()
        if not accessible:
            return True
    return False


# ─── Gemini Function Calling loop ─────────────────────────────────────────────

def _fallback_from_tool_results(tool_results: list[dict]) -> str:
    """Tạo câu trả lời tối thiểu từ kết quả tool khi Gemini không sinh text cuối."""
    parts = []
    for entry in tool_results:
        tool = entry.get("tool", "")
        data = entry.get("data", {})
        if not data or data.get("error"):
            continue
        if tool == "get_system_overview":
            sellers = data.get("total_sellers") or data.get("active_shops")
            shops   = data.get("active_shops") or data.get("total_shops")
            creators = data.get("total_creators")
            orders  = data.get("orders_7d")
            line = []
            if sellers is not None:
                line.append(f"{sellers} seller")
            if shops is not None:
                line.append(f"{shops} shop")
            if creators is not None:
                line.append(f"{creators} kênh/creator")
            if orders is not None:
                line.append(f"{orders} đơn từ video (7 ngày)")
            if line:
                parts.append("Hệ thống hiện có: " + ", ".join(line) + ".")
        elif tool == "get_entity_detail":
            stats  = data.get("stats", {}) or {}
            etype  = data.get("entity_type", "")
            queried = data.get("queried", "")
            if stats:
                label = {"seller": "Seller", "shop": "Shop", "creator": "Kênh"}.get(etype, etype)
                name = stats.get("user_name") or stats.get("shop_name") or stats.get("creator_name") or queried
                owner = f" của {stats.get('owner')}" if etype == "shop" and stats.get("owner") else ""
                details = [
                    f"{int(stats.get('orders') or 0)} đơn từ video",
                    f"{int(stats.get('sold') or 0)} bán ra",
                    f"{int(stats.get('videos') or 0)} video mới đăng",
                    f"{int(stats.get('creators_in_period') or stats.get('total_creators_ever') or 0)} account",
                    f"{int(stats.get('total_views') or 0):,} view",
                ]
                if stats.get("products") is not None:
                    details.insert(4, f"{int(stats.get('products') or 0)} sản phẩm")
                if stats.get("shops_count") is not None:
                    details.insert(0, f"{int(stats.get('shops_count') or 0)} shop")
                parts.append(
                    f"{label} {name}{owner} trong {data.get('days', 7)} ngày gần nhất: "
                    + ", ".join(details) + "."
                )
            else:
                parts.append(f"Không tìm thấy dữ liệu cho {etype} {queried}.")
        elif tool == "get_leaderboard":
            results = data.get("results") or data.get("products") or data.get("videos") or data.get("creators") or []
            if results:
                first = results[0]
                name  = (first.get("shop_name") or first.get("user_name") or
                         first.get("creator_name") or first.get("product") or "")
                metric = data.get("metric") or "orders"
                metric_key = {"orders": "total_orders", "sold": "total_sold", "views": "total_views", "videos": "total_videos", "gmv": "total_gmv"}.get(metric, "total_orders")
                metric_label = {"orders": "đơn từ video", "sold": "bán ra", "views": "view", "videos": "video mới đăng", "gmv": "GMV"}.get(metric, metric)
                parts.append(f"Dẫn đầu: {name} với {first.get(metric_key) or 0} {metric_label}.")
        elif tool in ("get_top_products", "get_top_videos", "get_top_creators"):
            results = data.get("products") or data.get("videos") or data.get("creators") or []
            metric = data.get("metric") or "orders"
            metric_key = {"orders": "total_orders", "sold": "total_sold", "views": "total_views", "videos": "total_videos", "gmv": "total_gmv", "ctr": "avg_ctr", "ctor": "avg_ctor", "vfr": "avg_vfr"}.get(metric, "total_orders")
            metric_label = {"orders": "đơn từ video", "sold": "bán ra", "views": "view", "videos": "video mới đăng", "gmv": "GMV", "ctr": "CTR", "ctor": "CTOR", "vfr": "VFR"}.get(metric, metric)
            for rank, row in enumerate(results[:5], start=1):
                if tool == "get_top_products":
                    name = row.get("product") or "N/A"
                elif tool == "get_top_videos":
                    name = f"Video {row.get('video_id') or 'N/A'} ({row.get('creator_name') or 'N/A'})"
                else:
                    name = row.get("creator_name") or "N/A"
                parts.append(f"{rank}. {str(name)[:80]}: {row.get(metric_key) or 0} {metric_label}.")
        elif tool == "get_alert_signals":
            labels = {
                "video_crash": "video tụt view", "view_breakout": "video bùng view",
                "high_view_no_order": "sản phẩm nhiều view chưa có đơn",
                "account_stagnant": "account đứng view", "account_overdue": "account quá hạn",
            }
            found = False
            for signal, label in labels.items():
                rows = data.get(signal) or []
                if rows:
                    found = True
                    row = rows[0]
                    name = row.get("video_id") or row.get("product") or row.get("creator_name") or "N/A"
                    parts.append(f"{label.capitalize()}: {str(name)[:80]}.")
            if not found:
                parts.append(data.get("message") or "Không tìm thấy tín hiệu bất thường.")
        elif tool == "get_period_comparison":
            curr_o = data.get("curr_orders") or 0
            prev_o = data.get("prev_orders") or 0
            delta  = data.get("orders_delta_pct")
            days   = data.get("days", 7)
            sign   = "+" if (delta or 0) >= 0 else ""
            if delta is not None:
                parts.append(f"{days} ngày gần nhất: {curr_o} đơn từ video ({sign}{delta}% so kỳ trước {prev_o} đơn từ video).")
        elif tool == "get_push_decisions":
            prods = data.get("products") or []
            summary = data.get("summary") or {}
            if summary:
                parts.append("Phân loại: " + ", ".join(f"{k} {v}" for k, v in summary.items()) + ".")
            for p in prods[:5]:
                name = (p.get("product") or "")[:50]
                parts.append(f"[{p.get('push_signal')}] {name}: {p.get('reason', '')}")
        elif tool == "get_daily_highlights":
            if not data.get("has_data"):
                parts.append(f"Ngày {data.get('date')} không có dữ liệu nổi bật.")
            else:
                t = data.get("totals") or {}
                parts.append(f"Ngày {data.get('date')}: {t.get('orders', 0)} đơn từ video, {t.get('views', 0):,} view.")
                for p in (data.get("top_products") or [])[:3]:
                    parts.append(f"- {(p.get('product') or '')[:45]}: {p.get('orders')} đơn từ video / {p.get('views'):,} view")
        elif tool == "get_upload_cadence":
            for c in (data.get("creators") or [])[:3]:
                parts.append(
                    f"Kênh {c.get('creator_name')}: đăng {c.get('active_post_days')}/{data.get('days')} ngày "
                    f"({c.get('videos')} video) → {c.get('cadence_verdict')}."
                )
        elif tool == "get_reporting_status":
            reporters = data.get("incomplete_reporters") or []
            if not reporters:
                parts.append("Tất cả kênh đều đã báo cáo đầy đủ.")
            else:
                parts.append(f"Có {len(reporters)} kênh báo cáo thiếu:")
                for r in reporters[:5]:
                    parts.append(
                        f"- {r.get('creator_name')} ({r.get('shop_name')}, {r.get('user_name')}): "
                        f"thiếu {r.get('missing_days')} ngày."
                    )
    if parts:
        return " ".join(parts)
    return "Đã lấy được dữ liệu nhưng không thể tổng hợp câu trả lời, bạn thử hỏi lại chi tiết hơn nhé."


def _gemini_call(messages: list, api_key: str) -> dict | None:
    body = {
        "systemInstruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
        "tools": [{"functionDeclarations": _TOOL_DECLARATIONS}],
        "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
        "contents": messages,
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 800,
            "thinkingConfig": {"thinkingBudget": 1024},
        },
    }
    req_body = json.dumps(body, default=str).encode("utf-8")

    req = urllib.request.Request(
        GEMINI_ENDPOINT.format(model=DEFAULT_MODEL),
        data=req_body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=PROVIDER_TIMEOUT_SECONDS * 2) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return {"_quota_exceeded": True}
        logging.warning("Gemini tools HTTP %s: %s", exc.code, exc)
    except Exception as exc:
        logging.warning("Gemini tools call failed: %s", exc)
    return None


def _candidate_parts(response: dict) -> list:
    return (response.get("candidates") or [{}])[0].get("content", {}).get("parts") or []


def _candidate_role(response: dict) -> str:
    return (response.get("candidates") or [{}])[0].get("content", {}).get("role") or "model"


def chat_with_ai_tools(
    db, message: str,
    session_id: str | None = None,
    prev_context: str | None = None,
    user_name: str | None = None,
) -> dict | None:
    """
    Fast path: Router (Flash-Lite) → execute tool → template hoặc synthesize (Flash).
    Falls back to full Gemini loop cho multi-tool questions.
    Returns panel dict nếu thành công, None nếu Gemini không khả dụng → caller fallback.
    """
    api_keys = _gemini_api_keys()
    if not api_keys:
        return None

    dq        = _light_data_quality(db)
    date_note = f"Dữ liệu mới nhất: {dq.get('latest_report_date') or 'chưa rõ'}. "
    if dq.get("is_data_stale"):
        date_note += "(Chưa cập nhật hôm nay.) "

    # ── 1. Router (Flash-Lite) ──────────────────────────────────────────────────
    # Ưu tiên: session context (server-side) > prev_context (FE gửi lên)
    if user_name:
        date_note += (
            f"Phạm vi dữ liệu được phép: chỉ seller {user_name}. "
            "Nếu câu hỏi nhắm đến seller, shop hoặc account ngoài phạm vi, không được trả số liệu. "
        )

    ctx_str = _get_session_ctx_str(session_id)
    if ctx_str == "none" and prev_context:
        ctx_str = f"prev_answer: {prev_context[:200]}"
    route = _normalize_semantic_route(
        message,
        _router_call(date_note + message, api_keys[0], ctx_str) or {},
    )

    # ── 2. Fallback nếu router thất bại hoặc cần nhiều tool ─────────────────────
    if not route or route.get("multi_tools") or route.get("tool") not in _EXECUTORS:
        return _chat_full_loop(
            db, message, date_note, api_keys, dq, session_id, prev_context, user_name
        )

    tool_name       = route["tool"]
    tool_args       = _enrich_route_args(
        db, session_id, message, tool_name, route.get("args") or {}
    )
    needs_synthesis = bool(route.get("needs_synthesis"))

    if _tool_args_outside_scope(db, tool_name, tool_args, user_name):
        return _scope_denied_response(dq, str(user_name).strip())

    # ── 3. Thực thi tool ────────────────────────────────────────────────────────
    tool_data = _trim_for_llm(_run_tool(db, tool_name, tool_args))
    if tool_data.get("error"):
        logging.warning("semantic route tool failed: %s", tool_name)
        return _build_response(
            "Truy vấn dữ liệu này đang mất quá nhiều thời gian. Bạn thử thu hẹp theo một shop, "
            "seller hoặc khoảng ngày ngắn hơn nhé.",
            dq,
        )

    # ── 4a. Template path (0 LLM call) ─────────────────────────────────────────
    if not needs_synthesis:
        answer = _fallback_from_tool_results([{"tool": tool_name, "data": tool_data}])
        result = _build_response(answer, dq)
        _save_session_ctx(session_id, tool_name, tool_args, answer, tool_data)
        return result

    # ── 4b. Synthesis path (1 Flash call) ───────────────────────────────────────
    for api_key in api_keys:
        answer = _synthesize_call(message, tool_name, tool_data, api_key)
        if answer:
            result = _build_response(answer, dq)
            _save_session_ctx(session_id, tool_name, tool_args, answer, tool_data)
            return result

    # Synthesis tất cả keys fail → template fallback
    answer = _fallback_from_tool_results([{"tool": tool_name, "data": tool_data}])
    result = _build_response(answer, dq)
    _save_session_ctx(session_id, tool_name, tool_args, answer, tool_data)
    return result


def _chat_full_loop(
    db, message: str, date_note: str, api_keys: list, dq: dict,
    session_id: str | None = None,
    prev_context: str | None = None,
    user_name: str | None = None,
) -> dict | None:
    """Full Gemini Flash multi-turn Function Calling loop — fallback cho multi-tool questions."""
    session_context = _get_session_ctx_str(session_id)
    ctx_prefix = ""
    if session_context != "none":
        ctx_prefix += f"Ngữ cảnh phiên: {session_context}\n"
    if prev_context:
        ctx_prefix += f"Câu trả lời trước: {prev_context[:200]}\n"
    initial_messages = [
        {"role": "user", "parts": [{"text": date_note + ctx_prefix + "Câu hỏi: " + message}]}
    ]
    all_keys_quota_exceeded = True

    for api_key in api_keys:
        conv             = list(initial_messages)
        answer_text      = None
        tool_results_cache: list[dict] = []

        for _turn in range(_FULL_LOOP_MAX_TURNS):
            resp = _gemini_call(conv, api_key)
            if not resp:
                all_keys_quota_exceeded = False
                break
            if resp.get("_quota_exceeded"):
                break
            all_keys_quota_exceeded = False

            parts  = _candidate_parts(resp)
            role   = _candidate_role(resp)
            finish = (resp.get("candidates") or [{}])[0].get("finishReason", "")

            fn_calls   = [p["functionCall"] for p in parts if "functionCall" in p]
            text_parts = [p.get("text", "") for p in parts if "text" in p and not p.get("thought")]

            if fn_calls:
                clean_parts = [p for p in parts if "functionCall" in p or ("text" in p and not p.get("thought"))]
                conv.append({"role": role, "parts": clean_parts})
                result_parts = []
                for call in fn_calls:
                    tool_name = call.get("name") or ""
                    tool_args = _enrich_route_args(
                        db, session_id, message, tool_name, call.get("args") or {}
                    )
                    if _tool_args_outside_scope(db, tool_name, tool_args, user_name):
                        return _scope_denied_response(dq, str(user_name).strip())
                    data = _trim_for_llm(_run_tool(db, tool_name, tool_args))
                    tool_results_cache.append({"tool": tool_name, "args": tool_args, "data": data})
                    result_parts.append({
                        "functionResponse": {
                            "name": call.get("name") or "",
                            "response": {"result": data},
                        }
                    })
                conv.append({"role": "user", "parts": result_parts})
            elif text_parts:
                answer_text = "\n".join(t for t in text_parts if t).strip()
                if answer_text:
                    break
            else:
                if finish in ("STOP", "MAX_TOKENS") and tool_results_cache:
                    answer_text = _fallback_from_tool_results(tool_results_cache)
                break

        if answer_text:
            # Lưu context từ tool đầu tiên được gọi (đại diện cho intent)
            if tool_results_cache:
                first = tool_results_cache[0]
                _save_session_ctx(
                    session_id, first["tool"], first.get("args") or {}, answer_text, first.get("data")
                )
            return _build_response(answer_text, dq)

    if all_keys_quota_exceeded:
        return _build_response(
            "AI đang tạm thời quá tải (rate limit). Bạn thử lại sau 1-2 phút nhé. "
            "Nếu lỗi lặp lại thường xuyên, cần nâng cấp API key Gemini lên paid tier.",
            dq,
        )
    return None


# ─── Format response ──────────────────────────────────────────────────────────

_SUGGESTION_SPLIT = re.compile(
    r"\n(?:Gợi ý|Câu hỏi tiếp|Bạn có thể hỏi tiếp)[\s:：]*\n?",
    flags=re.IGNORECASE,
)


def _build_response(text: str, dq: dict) -> dict:
    suggestions = []
    main_text   = text

    parts = _SUGGESTION_SPLIT.split(text, maxsplit=1)
    if len(parts) == 2:
        main_text = parts[0].strip()
        for line in parts[1].split("\n"):
            s = re.sub(r"^[0-9]+[.)]\s*|^[-•]\s*", "", line.strip()).strip()
            if s and len(s) > 5:
                suggestions.append(s)

    return {
        "title":         "",
        "answer":        main_text,
        "reasons":       [],
        "top_items":     [],
        "next_actions":  [],
        "suggestions":   suggestions[:3],
        "source":        "gemini-tools",
        "analysis_mode": "tool_calling",
        "data_quality":  dq,
    }
