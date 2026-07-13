"""
Anomaly / early-warning detection for ORCAS video performance.

The TikTok export stores ONE ROW PER (video, report_date), and each row's
``vv`` / ``orders`` / ``video_items_sold`` are the metrics for that report_date's
own (~1 day) window — they are NOT cumulative-since-launch totals. (Empirically a
single video's ``orders`` moves both up *and down* across report_dates, which a
cumulative counter never could.) Every detector therefore uses each row's value
directly as that day's activity; we do NOT diff consecutive snapshots.

An earlier version assumed a cumulative snapshot and applied
``diff().clip(lower=0)`` to get a "daily delta". On this per-window data that was
doubly wrong: it reported the day-over-day *change* instead of the day's level,
and clip(lower=0) discarded every down-step, inflating per-product sums.

Each detector returns plain dicts; the route serialises them as-is. Thresholds
live in one CONFIG block and can be overridden via environment variables so the
operator can tune sensitivity without touching code.
"""

import os
import logging
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import bindparam, text


# --- Tunable thresholds (env-overridable) ----------------------------------
def _env_int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


CONFIG = {
    # (1) account view stagnation
    "STAGNANT_WINDOW_DAYS": _env_int("ALERT_STAGNANT_WINDOW_DAYS", 10),
    "STAGNANT_VV_FLOOR": _env_int("ALERT_STAGNANT_VV_FLOOR", 200),   # daily new views <= this = "no progress"
    "STAGNANT_RATIO": _env_float("ALERT_STAGNANT_RATIO", 0.15),      # ...or <= 15% of the account's own baseline
    # (2) rising video that crashed
    "CRASH_LOOKBACK_DAYS": _env_int("ALERT_CRASH_LOOKBACK_DAYS", 14),
    "CRASH_MIN_PEAK_VV": _env_int("ALERT_CRASH_MIN_PEAK_VV", 500),   # the video must have actually been "up"
    "CRASH_RATIO": _env_float("ALERT_CRASH_RATIO", 0.35),           # latest <= 35% of the recent peak = crash
    # (3) product order collapse
    "COLLAPSE_LOOKBACK_DAYS": _env_int("ALERT_COLLAPSE_LOOKBACK_DAYS", 7),
    "COLLAPSE_MIN_ORDERS": _env_int("ALERT_COLLAPSE_MIN_ORDERS", 5),
    "COLLAPSE_RATIO": _env_float("ALERT_COLLAPSE_RATIO", 0.35),
    # (4) product order breakout (opportunity)
    "ORDER_BREAKOUT_LOOKBACK_DAYS": _env_int("ALERT_ORDER_BREAKOUT_LOOKBACK_DAYS", 7),
    "ORDER_BREAKOUT_MIN_ORDERS": _env_int("ALERT_ORDER_BREAKOUT_MIN_ORDERS", 3),
    "ORDER_BREAKOUT_RATIO": _env_float("ALERT_ORDER_BREAKOUT_RATIO", 2.0),
    # (5) view breakout (opportunity)
    "BREAKOUT_LOOKBACK_DAYS": _env_int("ALERT_BREAKOUT_LOOKBACK_DAYS", 14),
    "BREAKOUT_MIN_VV": _env_int("ALERT_BREAKOUT_MIN_VV", 1000),      # latest-day new views floor
    "BREAKOUT_RATIO": _env_float("ALERT_BREAKOUT_RATIO", 3.0),       # latest >= 3x recent average
    # (6) high view, no sale
    "NOSOLD_WINDOW_DAYS": _env_int("ALERT_NOSOLD_WINDOW_DAYS", 14),
    "NOSOLD_MIN_VV": _env_int("ALERT_NOSOLD_MIN_VV", 5000),
    # (7) account stopped uploading
    "OVERDUE_DAYS": _env_int("ALERT_OVERDUE_DAYS", 3),
    # global
    "MAX_PER_TYPE": _env_int("ALERT_MAX_PER_TYPE", 50),
    # Cân bằng theo loại: mỗi loại chỉ giữ N alert nổi bật nhất (cả cơ hội lẫn vấn đề),
    # tổng tối đa MAX_TOTAL -> dễ kiểm soát, vẫn thấy đủ cả "cao" lẫn "thấp".
    "MAX_PER_TYPE_SHOW": _env_int("ALERT_MAX_PER_TYPE_SHOW", 5),
    "MAX_TOTAL": _env_int("ALERT_MAX_TOTAL", 30),
}

_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}

_PRODUCT_KEYS = ["user_name", "shop_name", "creator_name", "product"]
_CHANNEL_KEYS = ["user_name", "shop_name", "creator_name"]

_die_filter_ready = False  # set True once creators schema is confirmed to exist


# --- Data loading & preparation --------------------------------------------
def _load_history(db, filters):
    global _die_filter_ready
    if not _die_filter_ready:
        try:
            from services.creator_service import _create_creators_schema
            _create_creators_schema(db)
            _die_filter_ready = True
        except Exception:
            pass

    base = """
        SELECT user_name, shop_name, creator_name, product, video_id, time,
               vv, orders, video_items_sold, report_date
        FROM tiktok_videos
    """
    where, params = [], {}
    if filters.get("user_name"):
        users = [u.strip() for u in str(filters["user_name"]).split(",") if u.strip()]
        if users:
            where.append("user_name IN :user_list")
            params["user_list"] = tuple(users)
    if filters.get("shop_name"):
        where.append("shop_name = :shop_name")
        params["shop_name"] = filters["shop_name"]
    if filters.get("creator_name") and filters["creator_name"] != "ALL":
        where.append("creator_name = :creator_name")
        params["creator_name"] = filters["creator_name"]
    # Loại account die khỏi mọi alert/detector
    if _die_filter_ready:
        where.append(
            "(creator_name IS NULL OR NOT EXISTS ("
            "SELECT 1 FROM creator_statuses status "
            "WHERE status.user_name = tiktok_videos.user_name "
            "AND status.shop_name = tiktok_videos.shop_name "
            "AND status.creator_name = tiktok_videos.creator_name "
            "AND status.status = 'die'))"
        )
    if where:
        base += " WHERE " + " AND ".join(where)
    query = text(base)
    if "user_list" in params:
        query = query.bindparams(bindparam("user_list", expanding=True))
    return pd.read_sql(query, db.connection(), params=params)


def _prepare(df):
    """Attach the per-day signal columns (vv_day, orders_day, sold_day) + a date key.

    Each (video, report_date) row already holds that report_date's own (~1 day)
    window, so the raw values ARE the per-day activity — we use them directly
    rather than diffing consecutive snapshots (see the module docstring for why
    the old cumulative-diff approach was wrong on this data).
    """
    df = df.copy()
    df["rdate"] = pd.to_datetime(df["report_date"], errors="coerce")
    df = df.dropna(subset=["rdate"])
    df["dkey"] = df["rdate"].dt.date

    for col in ("vv", "orders", "video_items_sold"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    df["product"] = df["product"].fillna("Unknown Product")
    # Keep channels whose identifying fields are missing visible — groupby would
    # otherwise silently drop NaN keys and hide their alerts entirely.
    for col in _CHANNEL_KEYS:
        df[col] = df[col].fillna("(không rõ)")

    df = df.sort_values(["video_id", "rdate"])
    df["vv_day"] = df["vv"]
    df["orders_day"] = df["orders"]
    df["sold_day"] = df["video_items_sold"]
    return df


def _entity(row, keys):
    return {k: (None if pd.isna(row.get(k)) else row.get(k)) for k in keys}


def _label(row):
    parts = [str(row.get(k)) for k in ("creator_name", "shop_name") if row.get(k)]
    return " / ".join(parts) if parts else str(row.get("user_name") or "N/A")


def _latest_video_window(df, data_latest, lookback_days, min_rows):
    ordered = df.sort_values(["video_id", "rdate"])
    # "Ngày mới nhất" = ngày GẦN NHẤT CÓ DỮ LIỆU THẬT (vv_day > 0). Bỏ các snapshot
    # đuôi có vv_day == 0 — đó thường là ngày CHƯA kịp upload (không có view); nếu
    # lấy làm mốc sẽ tạo cảnh báo "tụt 100% về 0" giả, không có giá trị tham khảo.
    with_data = ordered[ordered["vv_day"] > 0]
    latest = with_data.groupby("video_id", sort=False).tail(1).copy()
    latest = latest[latest["dkey"].apply(lambda day: (data_latest - day).days <= 1)]
    if latest.empty:
        return latest, latest, latest

    recent = ordered.merge(
        latest[["video_id", "rdate"]].rename(columns={"rdate": "latest_rdate"}),
        on="video_id",
        how="inner",
    )
    # Chỉ giữ cửa sổ TỚI ngày mới nhất-có-dữ-liệu (bỏ mọi snapshot rỗng sau đó).
    recent = recent[
        (recent["rdate"] >= recent["latest_rdate"] - pd.Timedelta(days=lookback_days))
        & (recent["rdate"] <= recent["latest_rdate"])
    ]
    counts = recent.groupby("video_id").size()
    valid_video_ids = counts[counts >= min_rows].index
    if valid_video_ids.empty:
        return latest.iloc[0:0], recent.iloc[0:0], recent.iloc[0:0]

    latest = latest[latest["video_id"].isin(valid_video_ids)]
    recent = recent[recent["video_id"].isin(valid_video_ids)]
    prior = recent[recent["rdate"] < recent["latest_rdate"]]
    return latest, recent, prior


# --- Detectors --------------------------------------------------------------
def _detect_account_stagnant(df, data_latest):
    """(1) An account whose daily new views stayed near zero for N consecutive
    snapshots while it previously had real momentum."""
    window = CONFIG["STAGNANT_WINDOW_DAYS"]
    floor = CONFIG["STAGNANT_VV_FLOOR"]
    ratio = CONFIG["STAGNANT_RATIO"]

    daily = (
        df.groupby(_CHANNEL_KEYS + ["dkey"], as_index=False)["vv_day"].sum()
        .sort_values(_CHANNEL_KEYS + ["dkey"])
    )
    alerts = []
    for keys, grp in daily.groupby(_CHANNEL_KEYS):
        grp = grp.sort_values("dkey")
        if len(grp) < window:
            continue
        recent = grp.tail(window)
        # only consider accounts still being tracked recently
        if (data_latest - recent["dkey"].iloc[-1]).days > CONFIG["OVERDUE_DAYS"]:
            continue
        prior = grp.iloc[:-window]
        baseline = float(prior["vv_day"].median()) if len(prior) else float(grp["vv_day"].median())
        threshold = max(floor, ratio * baseline)
        if (recent["vv_day"] <= threshold).all():
            recent_sum = int(recent["vv_day"].sum())
            row = dict(zip(_CHANNEL_KEYS, keys if isinstance(keys, tuple) else (keys,)))
            span_from, span_to = recent["dkey"].iloc[0], recent["dkey"].iloc[-1]
            span_days = (span_to - span_from).days + 1
            # Severity: an account that USED to grow but stalled is the painful case.
            severity = "high" if baseline >= floor * 3 else "medium" if baseline >= floor else "low"
            alerts.append({
                "type": "account_stagnant",
                "kind": "warning",
                "scope": "account",
                "severity": severity,
                "title": f"Account gần như đứng view ~{span_days} ngày gần đây",
                "detail": (
                    f"{_label(row)} chỉ thêm ~{recent_sum:,} view trong ~{span_days} ngày "
                    f"({span_from} → {span_to}), qua {window} lần cập nhật. "
                    f"Trước đó trung bình ~{int(baseline):,} view/ngày."
                ),
                "entity": _entity(row, _CHANNEL_KEYS),
                "metrics": {
                    "span_days": span_days,
                    "snapshots": window,
                    "recent_new_vv": recent_sum,
                    "baseline_daily_vv": int(baseline),
                    "span": f"{span_from} → {span_to}",
                },
                "report_date": str(span_to),
                "_rank": baseline,
            })
    return alerts


def _detect_video_crash(df, data_latest):
    """(2) A video that was clearly rising then dropped hard on the latest day."""
    lookback = CONFIG["CRASH_LOOKBACK_DAYS"]
    min_peak = CONFIG["CRASH_MIN_PEAK_VV"]
    crash_ratio = CONFIG["CRASH_RATIO"]

    latest, _, prior = _latest_video_window(df, data_latest, lookback, min_rows=3)
    if latest.empty or prior.empty:
        return []

    peak_rows = prior.loc[prior.groupby("video_id")["vv_day"].idxmax()]
    peak_rows = peak_rows[["video_id", "vv_day", "dkey"]].rename(
        columns={"vv_day": "peak_vv", "dkey": "peak_day"}
    )
    candidates = latest.merge(peak_rows, on="video_id", how="inner")
    candidates = candidates[
        (candidates["peak_vv"] >= min_peak)
        & (candidates["peak_vv"] > 0)
        & (candidates["vv_day"] <= candidates["peak_vv"] * crash_ratio)
    ]

    alerts = []
    for _, row in candidates.iterrows():
        latest_vv = float(row["vv_day"])
        peak = float(row["peak_vv"])
        drop = 1 - (latest_vv / peak if peak else 0)
        peak_day = row["peak_day"]
        severity = "high" if drop >= 0.7 else "medium" if drop >= 0.5 else "low"
        alerts.append({
            "type": "video_crash",
            "kind": "warning",
            "scope": "video",
            "severity": severity,
            "title": "Video đang lên bị tụt view mạnh",
            "detail": (
                f"Video {row['video_id']} ({row.get('product')}) tụt {drop*100:.0f}% view/ngày: "
                f"đỉnh ~{int(peak):,} view ngày {peak_day} -> còn ~{int(latest_vv):,} view "
                f"ngày {row['dkey']}."
            ),
            "entity": {**_entity(row, _PRODUCT_KEYS), "video_id": str(row["video_id"])},
            "metrics": {
                "peak_daily_vv": int(peak),
                "latest_daily_vv": int(latest_vv),
                "drop_pct": round(drop * 100, 1),
                "peak_date": str(peak_day),
            },
            "report_date": str(row["dkey"]),
            "_rank": peak * drop,
        })
    return alerts


def _detect_order_collapse(df, data_latest):
    """(3) A product whose daily ITEMS SOLD was strong recently then collapsed on
    the latest day.

    Uses `video_items_sold` (the same "Sold" metric the Predict tab shows), NOT
    the `orders` column, so the two screens report the same number.
    """
    lookback = CONFIG["COLLAPSE_LOOKBACK_DAYS"]
    min_sold = CONFIG["COLLAPSE_MIN_ORDERS"]   # ngưỡng tối thiểu — nay tính theo SẢN PHẨM BÁN
    ratio = CONFIG["COLLAPSE_RATIO"]

    # Group on the calendar day only. `rdate` is derived from a DATE column so it
    # is always midnight and carries no time-of-day — including it would be a
    # redundant key (one row per day either way); we drop it for clarity and key
    # the recency window off `dkey` directly.
    daily = (
        df.groupby(_PRODUCT_KEYS + ["dkey"], as_index=False)
        .agg(sold_day=("sold_day", "sum"))
        .sort_values(_PRODUCT_KEYS + ["dkey"])
    )
    if daily.empty:
        return []

    latest = daily.groupby(_PRODUCT_KEYS, sort=False).tail(1).rename(
        columns={"dkey": "latest_day", "sold_day": "latest_sold"}
    )
    latest = latest[
        pd.to_datetime(latest["latest_day"])
        >= pd.Timestamp(data_latest) - pd.Timedelta(days=1)
    ]
    if latest.empty:
        return []

    recent = daily.merge(latest[_PRODUCT_KEYS + ["latest_day"]], on=_PRODUCT_KEYS, how="inner")
    recent_dates = pd.to_datetime(recent["dkey"])
    latest_dates = pd.to_datetime(recent["latest_day"])
    recent = recent[
        (recent_dates >= latest_dates - pd.Timedelta(days=lookback))
        & (recent_dates <= latest_dates)
    ]
    counts = recent.groupby(_PRODUCT_KEYS, sort=False).size().rename("snapshot_count")
    prior = recent[recent["dkey"] < recent["latest_day"]]
    if prior.empty:
        return []
    peaks = prior.groupby(_PRODUCT_KEYS, sort=False)["sold_day"].max().rename("peak_sold")
    candidates = latest.merge(counts, on=_PRODUCT_KEYS, how="inner").merge(
        peaks, on=_PRODUCT_KEYS, how="inner"
    )
    candidates = candidates[
        (candidates["snapshot_count"] >= 2)
        & (candidates["peak_sold"] >= min_sold)
        & (candidates["latest_sold"] <= candidates["peak_sold"] * ratio)
    ]
    if candidates.empty:
        return []

    # Build alert details only for qualifying products instead of iterating over
    # every product history in Python.
    daily = daily.merge(candidates[_PRODUCT_KEYS], on=_PRODUCT_KEYS, how="inner")
    alerts = []
    for keys, grp in daily.groupby(_PRODUCT_KEYS):
        grp = grp.sort_values("dkey")
        last = grp.iloc[-1]
        if (data_latest - last["dkey"]).days > 1:
            continue
        recent = grp[grp["dkey"] >= last["dkey"] - timedelta(days=lookback)]
        if len(recent) < 2:
            continue
        latest_sold = float(recent["sold_day"].iloc[-1])
        prior = recent.iloc[:-1]
        peak_sold = float(prior["sold_day"].max())
        if peak_sold < min_sold:
            continue
        if latest_sold <= peak_sold * ratio:
            drop = 1 - (latest_sold / peak_sold if peak_sold else 0)
            peak_day = prior.loc[prior["sold_day"].idxmax(), "dkey"]
            row = dict(zip(_PRODUCT_KEYS, keys if isinstance(keys, tuple) else (keys,)))
            severity = "high" if drop >= 0.7 else "medium" if drop >= 0.5 else "low"
            alerts.append({
                "type": "order_collapse",
                "kind": "warning",
                "scope": "product",
                "severity": severity,
                "title": "Sản phẩm đang bán tốt rồi rớt hẳn",
                "detail": (
                    f"{row.get('product')} ({row.get('shop_name')}) tụt {drop*100:.0f}% lượng bán/ngày: "
                    f"đỉnh ~{int(peak_sold):,} sản phẩm ngày {peak_day} → còn {int(latest_sold):,} sản phẩm "
                    f"ngày {last['dkey']}."
                ),
                "entity": _entity(row, _PRODUCT_KEYS),
                "metrics": {
                    "peak_daily_sold": int(peak_sold),
                    "latest_daily_sold": int(latest_sold),
                    "drop_pct": round(drop * 100, 1),
                    "peak_date": str(peak_day),
                },
                "report_date": str(last["dkey"]),
                "_rank": peak_sold * drop,
            })
    return alerts


def _detect_view_breakout(df, data_latest):
    """(4) Opportunity: a video whose latest-day views spiked far above its
    recent average — a candidate to push more."""
    lookback = CONFIG["BREAKOUT_LOOKBACK_DAYS"]
    min_vv = CONFIG["BREAKOUT_MIN_VV"]
    ratio = CONFIG["BREAKOUT_RATIO"]

    latest, _, prior = _latest_video_window(df, data_latest, lookback, min_rows=4)
    if latest.empty or prior.empty:
        return []

    avg_prior = prior.groupby("video_id")["vv_day"].mean().rename("avg_prior_vv")
    candidates = latest.merge(avg_prior, on="video_id", how="inner")
    candidates = candidates[
        (candidates["vv_day"] >= min_vv)
        & (candidates["avg_prior_vv"] > 0)
        & (candidates["vv_day"] >= ratio * candidates["avg_prior_vv"])
    ]

    alerts = []
    for _, row in candidates.iterrows():
        latest_vv = float(row["vv_day"])
        avg_vv = float(row["avg_prior_vv"])
        mult = latest_vv / avg_vv
        alerts.append({
            "type": "view_breakout",
            "kind": "opportunity",
            "scope": "video",
            "severity": "low",
            "title": "Video tăng view đột biến - nên đẩy thêm",
            "detail": (
                f"Video {row['video_id']} ({row.get('product')}) đạt ~{int(latest_vv):,} view "
                f"ngày {row['dkey']}, gấp {mult:.1f}x mức trung bình gần đây "
                f"(~{int(avg_vv):,} view/ngày)."
            ),
            "entity": {**_entity(row, _PRODUCT_KEYS), "video_id": str(row["video_id"])},
            "metrics": {
                "latest_daily_vv": int(latest_vv),
                "avg_recent_vv": int(avg_vv),
                "multiplier": round(mult, 1),
            },
            "report_date": str(row["dkey"]),
            "_rank": latest_vv,
        })
    return alerts


def _detect_order_breakout(df, data_latest):
    """Opportunity: product orders on the latest day beat its recent baseline."""
    lookback = CONFIG["ORDER_BREAKOUT_LOOKBACK_DAYS"]
    min_orders = CONFIG["ORDER_BREAKOUT_MIN_ORDERS"]
    ratio = CONFIG["ORDER_BREAKOUT_RATIO"]

    daily = (
        df.groupby(_PRODUCT_KEYS + ["dkey"], as_index=False)
        .agg(orders_day=("orders_day", "sum"))
        .sort_values(_PRODUCT_KEYS + ["dkey"])
    )
    alerts = []
    for keys, group in daily.groupby(_PRODUCT_KEYS):
        group = group.sort_values("dkey")
        latest = group.iloc[-1]
        if (data_latest - latest["dkey"]).days > 1:
            continue
        recent = group[group["dkey"] >= latest["dkey"] - timedelta(days=lookback)]
        if len(recent) < 3:
            continue
        latest_orders = float(recent["orders_day"].iloc[-1])
        prior = recent.iloc[:-1]
        average_orders = float(prior["orders_day"].mean())
        if latest_orders < min_orders or average_orders <= 0 or latest_orders < average_orders * ratio:
            continue

        multiplier = latest_orders / average_orders
        row = dict(zip(_PRODUCT_KEYS, keys if isinstance(keys, tuple) else (keys,)))
        alerts.append({
            "type": "order_breakout",
            "kind": "opportunity",
            "scope": "product",
            "severity": "low",
            "title": "Đơn hàng của sản phẩm đang tăng nhanh",
            "detail": (
                f"Shop {row.get('shop_name')} có {int(latest_orders):,} đơn ngày {latest['dkey']}, "
                f"gấp {multiplier:.1f} lần mức trung bình gần đây "
                f"({average_orders:.1f} đơn/ngày)."
            ),
            "entity": _entity(row, _PRODUCT_KEYS),
            "metrics": {
                "latest_daily_orders": int(latest_orders),
                "avg_recent_orders": round(average_orders, 1),
                "multiplier": round(multiplier, 1),
            },
            "report_date": str(latest["dkey"]),
            "_rank": latest_orders * multiplier,
        })
    return alerts


def _detect_high_view_no_sold(df, data_latest):
    """(5) A product accumulating real views over the window but ZERO items sold.

    Keys off `video_items_sold` (Predict's "Sold" metric), not the orders column.
    """
    window = CONFIG["NOSOLD_WINDOW_DAYS"]
    min_vv = CONFIG["NOSOLD_MIN_VV"]

    cutoff = pd.Timestamp(data_latest) - pd.Timedelta(days=window - 1)
    recent = df[df["rdate"] >= cutoff]
    if recent.empty:
        return []
    agg = (
        recent.groupby(_PRODUCT_KEYS, as_index=False)
        .agg(vv=("vv_day", "sum"), sold=("sold_day", "sum"))
    )
    alerts = []
    for _, row in agg.iterrows():
        vv = int(row["vv"])
        if vv >= min_vv and int(row["sold"]) == 0:
            severity = "high" if vv >= min_vv * 4 else "medium"
            alerts.append({
                "type": "high_view_no_sold",
                "kind": "warning",
                "scope": "product",
                "severity": severity,
                "title": "View cao nhưng không bán được sản phẩm",
                "detail": (
                    f"{row.get('product')} ({row.get('shop_name')}) đạt ~{vv:,} view trong "
                    f"{window} ngày nhưng bán 0 sản phẩm. Nghi vấn lỗi hook/CTA/offer hoặc giá."
                ),
                "entity": _entity(row, _PRODUCT_KEYS),
                "metrics": {"window_days": window, "window_vv": vv, "sold": 0},
                "report_date": str(data_latest),
                "_rank": vv,
            })
    return alerts


def _detect_account_overdue(df, data_latest):
    """(6) An account that simply stopped sending data while others kept uploading."""
    overdue = CONFIG["OVERDUE_DAYS"]
    latest_per_channel = (
        df.groupby(_CHANNEL_KEYS, as_index=False)["dkey"].max()
    )
    alerts = []
    for _, row in latest_per_channel.iterrows():
        gap = (data_latest - row["dkey"]).days
        if gap >= overdue:
            severity = "high" if gap >= overdue * 3 else "medium"
            alerts.append({
                "type": "account_overdue",
                "kind": "warning",
                "scope": "account",
                "severity": severity,
                "title": "Account ngừng cập nhật dữ liệu",
                "detail": (
                    f"{_label(row)} chưa có dữ liệu mới {gap} ngày "
                    f"(mới nhất {row['dkey']}, hệ thống đang ở {data_latest}). "
                    f"Có thể quên upload hoặc account đã dừng."
                ),
                "entity": _entity(row, _CHANNEL_KEYS),
                "metrics": {"days_overdue": gap, "last_seen": str(row["dkey"])},
                "report_date": str(row["dkey"]),
                "_rank": gap,
            })
    return alerts


_DETECTORS = {
    "account_stagnant": _detect_account_stagnant,
    "video_crash": _detect_video_crash,
    "order_collapse": _detect_order_collapse,
    "order_breakout": _detect_order_breakout,
    "view_breakout": _detect_view_breakout,
    "high_view_no_sold": _detect_high_view_no_sold,
    "account_overdue": _detect_account_overdue,
}


def detect_anomalies(db, user_name=None, shop_name=None, creator_name=None,
                     types=None, min_severity=None):
    """Run the requested detectors and return a structured alert payload."""
    filters = {"user_name": user_name, "shop_name": shop_name, "creator_name": creator_name}
    raw = _load_history(db, filters)
    empty = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_latest_date": None,
        "days_behind_today": None,
        "config": CONFIG,
        "summary": {"total": 0, "by_severity": {}, "by_type": {}},
        "alerts": [],
    }
    if raw.empty:
        return empty

    df = _prepare(raw)
    if df.empty:
        return empty
    data_latest = df["dkey"].max()

    wanted = types or list(_DETECTORS.keys())
    alerts = []
    for name in wanted:
        detector = _DETECTORS.get(name)
        if not detector:
            continue
        try:
            found = detector(df, data_latest)
        except Exception as exc:  # one noisy detector must not kill the rest
            logging.exception("anomaly detector %s failed: %s", name, exc)
            found = []
        found.sort(key=lambda a: a.get("_rank", 0), reverse=True)
        alerts.extend(found[: CONFIG["MAX_PER_TYPE"]])

    if min_severity:
        floor = _SEVERITY_RANK.get(min_severity, 0)
        alerts = [a for a in alerts if _SEVERITY_RANK.get(a["severity"], 0) >= floor]

    # Normalize each alert's rank within its own type so the cross-type ordering
    # compares like-for-like (raw _rank uses different units per detector: view
    # counts, days overdue, peak×drop, …).
    type_max = {}
    for a in alerts:
        r = abs(float(a.get("_rank", 0)) or 0)
        if r > type_max.get(a["type"], 0):
            type_max[a["type"]] = r
    for a in alerts:
        m = type_max.get(a["type"], 0)
        a["_score"] = (abs(float(a.get("_rank", 0)) or 0) / m) if m else 0.0

    alerts.sort(
        key=lambda a: (_SEVERITY_RANK.get(a["severity"], 0), a.get("_score", 0)),
        reverse=True,
    )
    # Mỗi LOẠI chỉ giữ top N nổi bật nhất (list đã sort severity+score) -> đủ cả
    # cơ hội (breakout) lẫn vấn đề; tổng giới hạn MAX_TOTAL cho dễ kiểm soát.
    _seen_type = {}
    _capped = []
    for a in alerts:
        t = a["type"]
        if _seen_type.get(t, 0) >= CONFIG["MAX_PER_TYPE_SHOW"]:
            continue
        _seen_type[t] = _seen_type.get(t, 0) + 1
        _capped.append(a)
    alerts = _capped[: CONFIG["MAX_TOTAL"]]
    for a in alerts:
        a.pop("_rank", None)
        a.pop("_score", None)

    by_sev, by_type = {}, {}
    for a in alerts:
        by_sev[a["severity"]] = by_sev.get(a["severity"], 0) + 1
        by_type[a["type"]] = by_type.get(a["type"], 0) + 1

    try:
        days_behind = (date.today() - data_latest).days
    except Exception:
        days_behind = None

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_latest_date": str(data_latest),
        "days_behind_today": days_behind,
        "config": CONFIG,
        "summary": {"total": len(alerts), "by_severity": by_sev, "by_type": by_type},
        "alerts": alerts,
    }
