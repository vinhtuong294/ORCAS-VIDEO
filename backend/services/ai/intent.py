"""services.ai.intent — tách từ ai_service.py (giữ nguyên logic)."""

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


__all__ = ['_find_referenced_item', '_message_key', '_phrase_pattern', '_has_phrase', '_has_any', 'STORE_METRIC_HINTS', 'STORE_AMOUNT_HINTS', 'STORE_LIFETIME_HINTS', '_asks_store_metric', '_asks_lifetime_window', '_is_store_metric_question', '_store_metric_target', 'ALERT_TYPE_HINTS', 'ALERT_GENERIC_HINTS', 'ALERT_TYPE_LABELS', 'DECISION_LABELS', 'DECISION_GROUP_HINTS', '_decision_targets_in_message', '_alert_types_in_message', '_alert_label', '_classify_chat_intent', '_plain_text']

def _find_referenced_item(items, message, fields):
    msg = _message_key(message)
    for item in items or []:
        for field in fields:
            value = item.get(field) if isinstance(item, dict) else None
            if value is None:
                continue
            key = _message_key(str(value)).strip()
            if key and (len(key) >= 3) and (_has_phrase(msg, key) or key in msg):
                return item
    return None

def _message_key(value):
    text = (value or "").casefold()
    # Windows console tests can replace Vietnamese characters with "?"; repair the common
    # operator questions so they still route to deterministic ORCAS answers.
    console_repairs = {
        "c?a h?ng": "cua hang",
        "c?a": "cua",
        "thu?c": "thuoc",
        "qu?n l?": "quan ly",
        "s?n ph?m": "san pham",
        "t?ng s?": "tong so",
        "t?ng": "tong",
        "s?": "so",
        "l??t xem": "luot xem",
        "ra ??n": "ra don",
        "m?nh": "manh",
        "nh?t": "nhat",
        "n?o": "nao",
        "t? l?c l?p": "tu luc lap",
        "t? l?c": "tu luc",
        "l?p": "lap",
        "k?nh": "kenh",
        "??ng view": "dung view",
        "??ng": "dung",
        "??n gi?": "den gio",
        "??n": "den",
        "bao nhi?u": "bao nhieu",
        "?ang": "dang",
        "h?y": "hay",
        "kh?ng": "khong",
        "n?n": "nen",
        "??y": "day",
        "t?i sao": "tai sao",
        "v? sao": "vi sao",
        "n?y": "nay",
        "d?ng": "dung",
        "nh?m": "nhom",
        "nguy c?": "nguy co",
        "gi?m": "giam",
        "l?m g?": "lam gi",
        "?? xu?t": "de xuat",
        "h?nh ??ng": "hanh dong",
        "h?m nay": "hom nay",
        "ch?o": "chao",
        "b?n": "ban",
        "l?m": "lam",
        "g?": "gi",
        "c?m ?n": "cam on",
        "th?i ti?t": "thoi tiet",
        "k?": "ke",
        "chuy?n": "chuyen",
        "ng?n": "ngan",
        "c??i": "cuoi",
        "c?c": "cac",
        "???c": "duoc",
        "t?nh": "tinh",
        "nh? th? n?o": "nhu the nao",
    }
    for broken, fixed in console_repairs.items():
        text = text.replace(broken, fixed)
    normalized = unicodedata.normalize("NFD", text)
    no_marks = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return no_marks.replace("đ", "d").replace("Đ", "d")

def _phrase_pattern(phrase):
    words = re.findall(r"[a-z0-9]+", _message_key(phrase))
    if not words:
        return None
    body = r"\s+".join(re.escape(word) for word in words)
    return rf"(?<![a-z0-9]){body}(?![a-z0-9])"

def _has_phrase(text_value, phrase):
    pattern = _phrase_pattern(phrase)
    return bool(pattern and re.search(pattern, text_value or ""))

def _has_any(text_value, keywords):
    return any(_has_phrase(text_value, keyword) for keyword in keywords)

STORE_METRIC_HINTS = [
    "view", "views", "vv", "luot xem", "tong view", "tong so view", "tong luot xem",
    "don", "don hang", "ra don", "orders", "order", "sold", "ban ra",
    "san pham ban ra", "video", "so video", "kenh", "account",
    "keo don", "an don", "chot don", "ra tien", "ban chay", "chay don",
    "traffic", "reach", "tuong tac", "hieu qua", "tinh hinh", "dang sao", "on khong",
]

STORE_AMOUNT_HINTS = [
    "bao nhieu", "tong", "tong so", "tat ca", "so luong", "co may", "duoc bao nhieu",
    "hien co", "dang co", "co bao nhieu", "the nao", "nhu the nao", "dang sao", "tinh hinh",
]

STORE_LIFETIME_HINTS = [
    "tu luc lap", "tu luc tao", "tu khi lap", "tu khi tao", "den gio", "toi gio",
    "tu dau", "tu truoc toi nay", "toan bo", "tat ca thoi gian", "lifetime", "all time",
]

def _asks_store_metric(message):
    msg = _message_key(message)
    return _has_any(msg, STORE_METRIC_HINTS)

def _asks_lifetime_window(message):
    msg = _message_key(message)
    return _has_any(msg, STORE_LIFETIME_HINTS)

def _is_store_metric_question(message, referenced_shop=None):
    if not referenced_shop:
        return False
    msg = _message_key(message)
    return _asks_store_metric(message) and (
        _has_any(msg, STORE_AMOUNT_HINTS)
        or _asks_lifetime_window(message)
    )

def _store_metric_target(message):
    msg = _message_key(message)
    if _has_any(msg, ["view", "views", "vv", "luot xem"]):
        return "views"
    if _has_any(msg, ["don", "don hang", "ra don", "orders", "order"]):
        return "orders"
    if _has_any(msg, ["sold", "ban ra", "san pham ban ra", "so san pham"]):
        return "sold"
    if _has_any(msg, ["video", "so video"]):
        return "videos"
    return "summary"

ALERT_TYPE_HINTS = (
    ("account_stagnant", [
        "dung view", "dung yen view", "dung yen", "khong tang view", "khong len view",
        "dam chan view", "dam chan", "chung view", "khong tang truong", "dung im view",
        "khong nhuc nhich", "kenh dung", "account dung", "stagnant",
        "chet view", "view chet", "kenh chet view", "account chet view", "bi bop view",
        "view yeu", "kenh yeu view", "account yeu view", "khong co view", "view khong len",
        "flop kenh", "kenh flop", "account flop", "reach yeu", "tuong tac yeu",
        "bi dung", "bi cham", "bi flop", "bi chet", "im re", "not moving",
    ]),
    ("video_crash", [
        "tut view", "tut manh", "rot view", "sut view", "tut hang", "roi view", "crash",
        "giam view", "view giam", "mat view", "view mat", "xuong view", "view xuong",
        "flop", "video flop", "fail view", "video fail", "reach tut", "reach rot",
        "tuong tac tut", "tuong tac giam", "toang view", "xit view", "roi reach",
        "reach giam", "tuong tac roi", "dang toang", "bi xit", "bi fail",
    ]),
    ("order_collapse", [
        "rot don", "sap don", "tut don", "rot het don", "sap san don", "rot doanh so",
        "giam don", "don giam", "mat don", "het don", "don yeu", "ra don yeu",
        "ban cham", "ban yeu", "ban kem", "sale drop", "sales drop", "doanh so giam",
        "doanh thu giam", "khong con don", "tu nhien mat don", "toang don", "xit don",
        "mat sale", "khong co sale", "het sale", "don tut", "chay cham", "ra tien yeu",
    ]),
    ("view_breakout", [
        "bung no", "dot bien", "tang dot bien", "vot len", "tang vot", "breakout",
        "co hoi day", "co hoi push", "co hoi quay",
        "bung view", "view bung", "dang bung view", "len view", "view len", "dang len",
        "view tang manh", "tang view manh", "hot len", "dang hot", "video hot",
        "viral", "no view", "dang no", "len nhanh", "keo view", "view dep",
        "co tin hieu", "tin hieu tot",
    ]),
    ("high_view_no_sold", [
        "view cao khong don", "view cao nhung khong", "nhieu view khong don",
        "view cao nhung it don", "view cao khong ra don", "khong ra don du view",
        "view cao ma khong", "view ao", "view rac", "nhieu view ma ban kem",
        "nhieu view nhung ban kem", "khong chot don", "khong chuyen doi",
        "view cao nhung khong chot", "xem nhieu khong mua", "view ma khong don",
        "traffic rac", "view khong chuyen doi", "nhieu traffic khong don",
    ]),
    ("account_overdue", [
        "ngung upload", "ngung dang", "ngung cap nhat", "chua upload", "qua han upload",
        "bo kenh", "ngung up", "khong upload", "ngung dang video", "lau khong upload",
        "bo account", "mat tich", "khong thay upload", "quen upload", "account im",
        "kenh im", "khong co report", "chua co report", "mat du lieu",
        "lau roi khong dang", "khong len bai", "khong len video", "bo dang",
    ]),
)

ALERT_GENERIC_HINTS = [
    "canh bao", "bat thuong", "alert", "bao dong", "co van de gi", "co gi bat thuong",
    "diem bat thuong", "dang gap van de", "co van de", "bat on", "dang co loi",
    "co gi can luu y", "co gi dang lo", "co gi la", "co gi la khong", "co gi sai sai",
    "la la", "check giup", "kiem tra giup", "xau nhat", "te nhat", "yeu nhat",
    "cai nao xau", "con nao xau", "cai nao can xu ly", "con nao can xu ly",
    "hom nay xem gi", "hom nay can xem gi", "uu tien xu ly gi", "dang co van de nao",
    "xem gi truoc", "uu tien cai nao", "co diem nao can chu y", "dang can xu ly gi",
    "con nao can canh bao", "cai nao can canh bao", "can soi gi", "soi gi truoc",
]

ALERT_TYPE_LABELS = {
    "account_stagnant": "account đứng view",
    "video_crash": "video tụt view mạnh",
    "order_collapse": "sản phẩm rớt đơn",
    "view_breakout": "video bùng nổ view (cơ hội đẩy)",
    "high_view_no_sold": "view cao nhưng không ra đơn",
    "account_overdue": "account ngừng cập nhật",
}

DECISION_LABELS = {
    "CONTINUE_UP_VIDEO": "PUSH VIDEO",
    "ITERATE_MORE_VIDEO": "ITERATE",
    "PENDING": "PENDING",
    "STOP_UP_VIDEO": "STOP VIDEO",
    "WARNING_UNDER_UPLOADED": "CẢNH BÁO CHƯA ĐỦ VIDEO",
    "TEST_BY_MAX_VIEW": "TEST THEO VIEW",
}

DECISION_GROUP_HINTS = (
    ("CONTINUE_UP_VIDEO", [
        "push video", "push", "day video", "day them video", "nen day", "nen push",
        "quay them", "continue up video",
    ]),
    ("ITERATE_MORE_VIDEO", [
        "iterate", "iterac", "iterating", "thu tiep", "test tiep", "sua tiep",
        "can thu tiep", "lap lai",
    ]),
    ("PENDING", [
        "pending", "cho them", "theo doi", "dang cho", "chua du tin hieu",
        "chua du du lieu", "can theo doi",
    ]),
    ("STOP_UP_VIDEO", [
        "stop video", "stop", "dung push", "dung day", "tam dung", "ngung day",
        "can dung", "can tam dung", "san pham can dung", "dung video",
        "khong nen day", "khong nen push",
    ]),
    ("WARNING_UNDER_UPLOADED", [
        "warning", "canh bao", "under uploaded", "chua du video", "thieu video",
        "chua test du",
    ]),
    ("TEST_BY_MAX_VIEW", [
        "test by max view", "test view", "view manh", "tin hieu view", "max view",
    ]),
)

def _decision_targets_in_message(msg):
    return [decision for decision, phrases in DECISION_GROUP_HINTS if _has_any(msg, phrases)]

def _alert_types_in_message(msg):
    """Return detector types a question explicitly targets (may be empty)."""
    return [atype for atype, phrases in ALERT_TYPE_HINTS if _has_any(msg, phrases)]

def _alert_label(entity):
    """Human label for an alert entity: 'creator / shop — product · video N'."""
    if not entity:
        return "N/A"
    parts = [str(entity.get(k)) for k in ("creator_name", "shop_name") if entity.get(k)]
    label = " / ".join(parts) if parts else str(entity.get("user_name") or "N/A")
    extra = []
    if entity.get("product"):
        extra.append(str(entity.get("product")))
    if entity.get("video_id"):
        extra.append(f"video {entity.get('video_id')}")
    return f"{label} — {' · '.join(extra)}" if extra else label

def _classify_chat_intent(message):
    msg = _message_key(message)

    def has(keywords):
        return _has_any(msg, keywords)

    asks_product = has([
        "san pham", "product", "sku", "sp", "mat hang", "hang hoa",
        "mau nao", "mau", "ma nao", "item", "listing", "con nao", "hang nao",
        "ao nao", "tee nao", "cai nao",
    ])
    asks_video = has(["video", "clip", "content", "post", "bai dang", "bai nao"])
    asks_store = has(["cua hang", "store", "shop"])
    asks_seller = has(["seller", "nguoi ban", "team", "hieu suat", "nhan su", "ai", "user", "phu trach", "quan ly"])
    asks_order = has([
        "ra don", "co don", "don hang", "so don", "orders", "order", "sold", "ban duoc", "ban hang",
        "keo don", "an don", "chot don", "ra tien", "ban chay", "chay don", "co sale", "ra sale",
    ])
    asks_view = has([
        "view", "views", "vv", "luot xem", "tong view", "tong so view", "tong luot xem",
        "reach", "traffic", "tuong tac",
    ])
    asks_rank = has([
        "manh nhat", "tot nhat", "cao nhat", "nhieu nhat", "top", "best", "xep hang", "ranking", "so manh",
        "xau nhat", "te nhat", "yeu nhat", "ngon nhat", "on nhat", "dang ngon", "dang on",
        "chay nhat", "keo tot", "ra tien nhat", "ban chay nhat",
    ])
    asks_today = has(["hom nay", "today"])
    asks_action = has(["de xuat", "hanh dong", "lam gi", "ke hoach", "tap trung", "xem gi truoc", "uu tien cai nao", "nen xem gi"]) or (
        asks_today and has(["nen", "can", "uu tien", "day", "quay", "xu ly"])
    )
    asks_risk_group = has([
        "nguy co", "risk", "giam", "stop", "warning", "can dung", "tam dung", "xau", "te", "yeu",
        "flop", "fail", "chet", "bat on", "toang", "xit", "rac", "cham", "kem",
    ])
    alert_types = _alert_types_in_message(msg)
    asks_alerts = bool(alert_types) or has(ALERT_GENERIC_HINTS)
    decision_targets = _decision_targets_in_message(msg)
    asks_causal = has(["tai sao", "vi sao", "ly do", "nguyen nhan", "sao lai", "tai vi sao"])
    asks_greeting = has(["xin chao", "chao", "hello", "hi", "hey", "alo", "ban oi", "ai oi", "co day khong"])
    asks_help = has([
        "ban lam duoc gi",
        "lam duoc gi",
        "hoi duoc gi",
        "co the lam gi",
        "huong dan",
        "tro giup",
        "help",
        "hoi gi",
        "hoi binh thuong",
        "cac cau hoi khac",
    ])
    asks_thanks = has(["cam on", "thank", "thanks", "ok cam on"])
    asks_method = has([
        "tinh nhu the nao",
        "duoc tinh nhu the nao",
        "cach tinh",
        "tinh toan",
        "cong thuc",
        "dua vao dau",
        "dua tren gi",
        "lay tieu chi gi",
        "tieu chi nao",
        "xep theo gi",
        "xep hang nhu the nao",
        "logic tinh",
        "logic xep",
        "co so nao",
        "duoc tinh",
    ])
    asks_decision_group = bool(decision_targets) and (
        asks_product
        or asks_video
        or asks_causal
        or asks_method
        or asks_rank
        or has(["nhan", "label", "nhom", "danh sach", "ly do", "tai sao", "vi sao"])
    )
    no_order_signal = has([
        "khong ra don", "chua ra don", "khong co don", "dung ra don", "ngung ra don", "mat don",
        "giam don", "it don", "don yeu", "ban kem", "ban cham", "khong chot don",
        "khong co sale", "het sale", "ra tien yeu", "view ma khong don",
    ])
    negative_push = has([
        "khong nen push",
        "khong nen day",
        "khong push",
        "khong day",
        "dung push",
        "dung day",
        "ngung push",
        "tam dung push",
        "can dung push",
        "stop push",
        "khong nen quay",
        "dung quay",
    ])
    asks_push = has(["push", "day", "nen push", "nen day", "uu tien", "quay them", "them video", "scale", "nhan rong", "tap trung"]) and not negative_push
    asks_orcas_context = has([
        "orcas",
        "tiktok",
        "du lieu",
        "doanh so",
        "hieu suat",
        "ban hang",
        "nhom",
        "bao cao",
        "predict",
        "du doan",
    ])
    has_deictic_entity = has(["nay", "do", "kia", "san pham nay", "store nay", "shop nay", "video nay"])
    has_explicit_video_id = bool(re.search(r"(?<!\d)\d{10,}(?!\d)", msg))
    analytics_context_requested = any([
        asks_product,
        asks_video,
        asks_store,
        asks_seller,
        asks_order,
        asks_view,
        asks_risk_group,
        asks_alerts,
        asks_decision_group,
        asks_method,
        asks_push,
        no_order_signal,
        asks_orcas_context,
        has_explicit_video_id,
    ])

    features = {
        "asks_product": asks_product,
        "asks_video": asks_video,
        "asks_store": asks_store,
        "asks_seller": asks_seller,
        "asks_order": asks_order,
        "asks_view": asks_view,
        "asks_rank": asks_rank,
        "asks_action": asks_action,
        "asks_today": asks_today,
        "asks_risk_group": asks_risk_group,
        "asks_alerts": asks_alerts,
        "alert_types": alert_types,
        "decision_targets": decision_targets,
        "asks_decision_group": asks_decision_group,
        "asks_causal": asks_causal,
        "asks_greeting": asks_greeting,
        "asks_help": asks_help,
        "asks_thanks": asks_thanks,
        "asks_method": asks_method,
        "asks_orcas_context": asks_orcas_context,
        "analytics_context_requested": analytics_context_requested,
        "no_order_signal": no_order_signal,
        "negative_push": negative_push,
    }

    if asks_greeting:
        return {
            "name": "greeting",
            "confidence": 0.95,
            "locked": True,
            "features": features,
        }

    if asks_help:
        return {
            "name": "help",
            "confidence": 0.9,
            "locked": True,
            "features": features,
        }

    if asks_thanks:
        return {
            "name": "thanks",
            "confidence": 0.9,
            "locked": True,
            "features": features,
        }

    if asks_method:
        if asks_store:
            return {
                "name": "store_methodology",
                "confidence": 0.94,
                "locked": True,
                "features": features,
            }
        if asks_product:
            return {
                "name": "product_methodology",
                "confidence": 0.9,
                "locked": True,
                "features": features,
            }
        if asks_video:
            return {
                "name": "video_methodology",
                "confidence": 0.9,
                "locked": True,
                "features": features,
            }
        if asks_seller:
            return {
                "name": "seller_methodology",
                "confidence": 0.86,
                "locked": True,
                "features": features,
            }
        return {
            "name": "methodology",
            "confidence": 0.78,
            "locked": True,
            "features": features,
        }

    if (asks_causal or no_order_signal) and analytics_context_requested and has_deictic_entity and not has_explicit_video_id:
        return {
            "name": "needs_entity_clarification",
            "confidence": 0.92,
            "locked": True,
            "features": features,
        }

    if negative_push or (has(["khong nen"]) and (asks_product or asks_video or asks_store or asks_action)):
        return {
            "name": "avoid_push",
            "confidence": 0.9,
            "locked": True,
            "features": features,
        }

    if asks_decision_group:
        return {
            "name": "decision_group_review",
            "confidence": 0.9,
            "locked": True,
            "features": features,
        }

    if asks_alerts:
        return {
            "name": "alerts_review",
            "confidence": 0.9 if alert_types else 0.8,
            "locked": True,
            "features": features,
        }

    if (asks_causal and analytics_context_requested) or no_order_signal:
        if asks_risk_group and not (asks_store or asks_product or asks_video):
            return {
                "name": "risk_review",
                "confidence": 0.84,
                "locked": True,
                "features": features,
            }
        return {
            "name": "diagnostic_question",
            "confidence": 0.72,
            "locked": False,
            "features": features,
        }

    if asks_product and (asks_rank or asks_order or asks_store or asks_video):
        return {
            "name": "product_ranking",
            "confidence": 0.9 if asks_rank else 0.78,
            "locked": True,
            "features": features,
        }

    if asks_video and (asks_rank or asks_order):
        return {
            "name": "video_ranking",
            "confidence": 0.9 if asks_rank else 0.78,
            "locked": True,
            "features": features,
        }

    if asks_store and (asks_rank or asks_order or has(["hieu suat", "performance"])):
        return {
            "name": "store_ranking",
            "confidence": 0.9 if asks_rank else 0.78,
            "locked": True,
            "features": features,
        }

    if asks_push:
        return {
            "name": "push_recommendation",
            "confidence": 0.86,
            "locked": True,
            "features": features,
        }

    if asks_risk_group:
        return {
            "name": "risk_review",
            "confidence": 0.82,
            "locked": True,
            "features": features,
        }

    if asks_seller or (asks_store and has(["team", "seller"])):
        return {
            "name": "seller_ranking",
            "confidence": 0.82,
            "locked": True,
            "features": features,
        }

    if asks_action and (analytics_context_requested or asks_today):
        return {
            "name": "action_plan",
            "confidence": 0.82,
            "locked": True,
            "features": features,
        }

    if analytics_context_requested:
        return {
            "name": "analytics_open_question",
            "confidence": 0.45,
            "locked": False,
            "features": features,
        }

    return {
        "name": "general_chat",
        "confidence": 0.65,
        "locked": False,
        "features": features,
    }

def _plain_text(value):
    text = unicodedata.normalize("NFD", str(value or "").lower())
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
