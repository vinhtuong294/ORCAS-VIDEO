import math
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import text


MAX_ANALYTICS_RANGE_DAYS = 1095

ADDITIVE_METRICS = (
    "videos_posted",
    "total_views",
    "total_likes",
    "total_comments",
    "total_shares",
    "total_new_followers",
    "total_v_to_l_clicks",
    "total_product_impressions",
    "total_product_clicks",
    "total_unique_customers",
    "total_orders",
    "total_items_sold",
    "total_sku_orders",
    "gmv_video",
    "attributed_gmv",
)

DELTA_METRICS = (
    "videos_posted",
    "total_views",
    "total_likes",
    "total_comments",
    "total_shares",
    "total_new_followers",
    "total_v_to_l_clicks",
    "total_product_impressions",
    "total_product_clicks",
    "total_unique_customers",
    "total_orders",
    "total_items_sold",
    "total_sku_orders",
    "gmv_video",
    "attributed_gmv",
    "avg_gpm",
    "engagement_rate",
    "conversion_rate",
    "product_click_rate",
    "click_conversion_rate",
    "orders_per_1k_views",
    "avg_ctr",
    "avg_vtl",
    "avg_vfr",
    "avg_ctor",
    "avg_sku_ctor",
)

INTEGER_METRICS = {
    "report_days",
    "video_count",
    "videos_posted",
    "total_views",
    "total_likes",
    "total_comments",
    "total_shares",
    "total_new_followers",
    "total_v_to_l_clicks",
    "total_product_impressions",
    "total_product_clicks",
    "total_unique_customers",
    "total_orders",
    "total_items_sold",
    "total_sku_orders",
    "total_engagements",
}


def _clean_value(value):
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def _as_float(value):
    cleaned = _clean_value(value)
    return float(cleaned or 0)


def _as_int(value):
    return int(round(_as_float(value)))


def _safe_rate(numerator, denominator):
    numerator = _as_float(numerator)
    denominator = _as_float(denominator)
    return numerator / denominator if denominator else 0.0


def _parse_iso_date(value, field_name):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must use YYYY-MM-DD format",
        ) from exc


def _split_filter(value):
    if not value or value == "ALL":
        return []
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _append_dimension_filter(clauses, params, field, raw_value):
    values = _split_filter(raw_value)
    if not values:
        return
    placeholders = []
    for index, value in enumerate(values):
        key = f"{field}_{index}"
        placeholders.append(f":{key}")
        params[key] = value
    clauses.append(
        f"TRIM(COALESCE(CAST(t.{field} AS TEXT), '')) "
        f"IN ({', '.join(placeholders)})"
    )


def _build_entity_scope(
    entity_type,
    entity_id=None,
    entity_name=None,
    user_name=None,
    shop_name=None,
    creator_name=None,
):
    entity_type = str(entity_type or "").strip().lower()
    entity_id = str(entity_id or "").strip()
    entity_name = str(entity_name or "").strip()
    if entity_type not in {"product", "video"}:
        raise HTTPException(status_code=400, detail="entity_type must be product or video")

    clauses = []
    params = {}
    if entity_type == "video":
        if not entity_id:
            raise HTTPException(status_code=400, detail="entity_id is required for video analytics")
        clauses.append("TRIM(CAST(t.video_id AS TEXT)) = :entity_id")
        params["entity_id"] = entity_id
    elif entity_id:
        params["entity_id"] = entity_id
        product_clause = "TRIM(COALESCE(CAST(t.product_id AS TEXT), '')) = :entity_id"
        if entity_name:
            params["entity_name"] = entity_name
            product_clause = f"""(
                {product_clause}
                OR (
                    TRIM(COALESCE(CAST(t.product_id AS TEXT), '')) = ''
                    AND TRIM(COALESCE(t.product, '')) = :entity_name
                )
            )"""
        clauses.append(product_clause)
    elif entity_name:
        clauses.append("TRIM(COALESCE(t.product, '')) = :entity_name")
        params["entity_name"] = entity_name
    else:
        raise HTTPException(
            status_code=400,
            detail="entity_id or entity_name is required for product analytics",
        )

    _append_dimension_filter(clauses, params, "user_name", user_name)
    _append_dimension_filter(clauses, params, "shop_name", shop_name)
    # Products are shop-level entities and aggregate every promoting account.
    if entity_type == "video":
        _append_dimension_filter(clauses, params, "creator_name", creator_name)
    return " AND ".join(clauses), params


def _fetch_mapping(db, sql, params):
    row = db.execute(text(sql), params).mappings().first()
    return dict(row) if row else {}


def _fetch_mappings(db, sql, params):
    rows = db.execute(text(sql), params).mappings().all()
    return [dict(row) for row in rows]


def _resolve_entity_owner_scope(
    db,
    where_sql,
    params,
    shop_name,
    entity_label,
):
    """Resolve one item to exactly one seller/shop owner scope."""
    provided_shops = _split_filter(shop_name)
    if len(provided_shops) > 1:
        raise HTTPException(
            status_code=400,
            detail=f"shop_name must select exactly one shop for {entity_label.lower()} analytics",
        )

    rows = _fetch_mappings(
        db,
        f"""
        SELECT DISTINCT
            TRIM(COALESCE(t.user_name, '')) AS user_name,
            TRIM(COALESCE(t.shop_name, '')) AS shop_name
        FROM tiktok_videos t
        WHERE {where_sql}
        ORDER BY user_name, shop_name
        """,
        params,
    )
    scopes = [
        (
            str(row.get("user_name") or ""),
            str(row.get("shop_name") or ""),
        )
        for row in rows
    ]
    if len(scopes) > 1:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{entity_label} matches multiple seller/shop scopes; "
                "shop_name is required and user_name may also be required "
                f"to select one {entity_label.lower()} analytics scope"
            ),
        )
    if not scopes:
        return where_sql, params

    resolved_user_name, resolved_shop_name = scopes[0]
    resolved_params = {
        **params,
        "resolved_user_name": resolved_user_name,
        "resolved_shop_name": resolved_shop_name,
    }
    return (
        (
            f"{where_sql} "
            "AND TRIM(COALESCE(t.user_name, '')) = :resolved_user_name "
            "AND TRIM(COALESCE(t.shop_name, '')) = :resolved_shop_name"
        ),
        resolved_params,
    )


def _resolve_product_shop_scope(db, where_sql, params, shop_name):
    return _resolve_entity_owner_scope(
        db, where_sql, params, shop_name, "Product"
    )


def _resolve_video_shop_scope(db, where_sql, params, shop_name):
    return _resolve_entity_owner_scope(
        db, where_sql, params, shop_name, "Video"
    )


def _normalize_range_mode(range_mode, start_date=None, end_date=None):
    normalized = str(range_mode or "").strip().lower()
    if normalized not in {"", "lifetime"}:
        raise HTTPException(
            status_code=400,
            detail="range_mode must be lifetime when provided",
        )
    if normalized == "lifetime" and (start_date or end_date):
        raise HTTPException(
            status_code=400,
            detail="start_date and end_date must be omitted when range_mode=lifetime",
        )
    return normalized or None


def _resolve_date_range(
    start_date,
    end_date,
    available_start,
    available_end,
    range_mode=None,
):
    normalized_range_mode = _normalize_range_mode(
        range_mode,
        start_date=start_date,
        end_date=end_date,
    )
    available_start = _parse_iso_date(available_start, "available_start_date")
    available_end = _parse_iso_date(available_end, "available_end_date")
    if not available_start or not available_end:
        raise HTTPException(status_code=404, detail="No analytics data found for this item")

    if normalized_range_mode == "lifetime":
        start = available_start
        end = available_end
    else:
        start = _parse_iso_date(start_date, "start_date")
        end = _parse_iso_date(end_date, "end_date")
        if not end:
            end = available_end
        if not start:
            start = max(available_start, end - timedelta(days=29))
    if end < start:
        raise HTTPException(status_code=400, detail="end_date must be on or after start_date")
    calendar_days = (end - start).days + 1
    if calendar_days > MAX_ANALYTICS_RANGE_DAYS:
        raise HTTPException(
            status_code=400,
            detail=f"Analytics date range cannot exceed {MAX_ANALYTICS_RANGE_DAYS} days",
        )
    if start.toordinal() <= calendar_days:
        raise HTTPException(
            status_code=400,
            detail="start_date is too early to calculate the previous period",
        )
    return start, end


def _previous_period(start_date, end_date):
    days = (end_date - start_date).days + 1
    previous_end = start_date - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)
    return previous_start, previous_end


def _date_params(scope_params, start_date, end_date):
    return {
        **scope_params,
        "start_date": start_date,
        "end_date": end_date,
    }


def _metric_select_sql():
    return """
        COUNT(DISTINCT CAST(t.report_date AS DATE)) AS report_days,
        COUNT(DISTINCT t.video_id) AS video_count,
        COUNT(DISTINCT t.video_id) FILTER (
            WHERE CAST(t.time AS DATE) = CAST(t.report_date AS DATE)
        ) AS videos_posted,
        COALESCE(SUM(t.vv), 0) AS total_views,
        COALESCE(SUM(t.likes), 0) AS total_likes,
        COALESCE(SUM(t.comments), 0) AS total_comments,
        COALESCE(SUM(t.shares), 0) AS total_shares,
        COALESCE(SUM(t.new_followers), 0) AS total_new_followers,
        COALESCE(SUM(t.v_to_l_clicks), 0) AS total_v_to_l_clicks,
        COALESCE(SUM(t.product_impressions), 0) AS total_product_impressions,
        COALESCE(SUM(t.product_clicks), 0) AS total_product_clicks,
        COALESCE(SUM(t.unique_customers), 0) AS total_unique_customers,
        COALESCE(SUM(t.orders), 0) AS total_orders,
        COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
        COALESCE(SUM(t.video_sku_orders), 0) AS total_sku_orders,
        COALESCE(SUM(t.gmv_video), 0) AS gmv_video,
        COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv,
        (
            SUM(t.video_finish_rate * COALESCE(t.vv, 0))
            / NULLIF(
                SUM(COALESCE(t.vv, 0)) FILTER (
                    WHERE t.video_finish_rate IS NOT NULL
                ),
                0
            )
        ) AS weighted_vfr,
        AVG(t.ctor_sku_rate) AS stored_avg_sku_ctor
    """


def _normalize_metrics(row):
    normalized = {}
    for key in ("report_days", "video_count", *ADDITIVE_METRICS):
        normalized[key] = (
            _as_int(row.get(key))
            if key in INTEGER_METRICS
            else round(_as_float(row.get(key)), 2)
        )

    normalized["total_engagements"] = (
        normalized["total_likes"]
        + normalized["total_comments"]
        + normalized["total_shares"]
    )
    views = normalized["total_views"]
    clicks = normalized["total_product_clicks"]
    impressions = normalized["total_product_impressions"]
    orders = normalized["total_orders"]
    sku_orders = normalized["total_sku_orders"]
    v_to_l_clicks = normalized["total_v_to_l_clicks"]

    normalized["avg_gpm"] = (
        round(_safe_rate(normalized["gmv_video"], views) * 1000, 2)
        if views
        else None
    )
    normalized["avg_ctr"] = (
        round(_safe_rate(clicks, impressions), 4)
        if impressions
        else None
    )
    normalized["avg_vtl"] = (
        round(_safe_rate(v_to_l_clicks, views), 4)
        if views
        else None
    )
    weighted_vfr = row.get("weighted_vfr")
    normalized["avg_vfr"] = (
        round(_as_float(weighted_vfr), 4)
        if weighted_vfr is not None
        else None
    )
    stored_sku_ctor = row.get("stored_avg_sku_ctor")
    sku_ctor = (
        _safe_rate(sku_orders, clicks)
        if clicks
        else (_as_float(stored_sku_ctor) if stored_sku_ctor is not None else None)
    )
    normalized["avg_ctor"] = round(sku_ctor, 4) if sku_ctor is not None else None
    normalized["avg_sku_ctor"] = normalized["avg_ctor"]

    normalized["engagement_rate"] = round(
        _safe_rate(normalized["total_engagements"], views),
        4,
    )
    normalized["conversion_rate"] = round(_safe_rate(orders, views), 4)
    normalized["product_click_rate"] = round(_safe_rate(clicks, impressions), 4)
    normalized["click_conversion_rate"] = round(_safe_rate(orders, clicks), 4)
    normalized["orders_per_1k_views"] = round(
        _safe_rate(orders, views) * 1000,
        2,
    )
    normalized["avg_views_per_day"] = round(
        _safe_rate(views, normalized["report_days"]),
        2,
    )
    return normalized


def _normalize_daily_row(row):
    item = _normalize_metrics({**row, "report_days": 1})
    item["report_date"] = _clean_value(row.get("report_date"))
    return item


def _calculate_deltas(current, previous):
    deltas = {}
    for key in DELTA_METRICS:
        current_value = _as_float(current.get(key))
        previous_value = _as_float(previous.get(key))
        change = current_value - previous_value
        deltas[key] = {
            "current": round(current_value, 4),
            "previous": round(previous_value, 4),
            "change": round(change, 4),
            "change_pct": round(change / previous_value, 4) if previous_value else None,
        }
    return deltas


def _entity_metadata(db, where_sql, params):
    return _fetch_mapping(
        db,
        f"""
        SELECT
            MIN(CAST(t.report_date AS DATE)) AS available_start_date,
            MAX(CAST(t.report_date AS DATE)) AS available_end_date,
            MIN(CAST(t.time AS DATE)) AS post_date,
            COUNT(DISTINCT t.video_id) AS available_video_count,
            COUNT(DISTINCT t.creator_name) AS creator_count,
            MAX(t.user_name) AS seller,
            MAX(t.shop_name) AS shop_name,
            CASE
                WHEN COUNT(DISTINCT t.creator_name) = 1 THEN MAX(t.creator_name)
                ELSE NULL
            END AS creator_name,
            MAX(t.product) AS product,
            MAX(CAST(t.product_id AS TEXT)) AS product_id,
            MAX(CAST(t.video_id AS TEXT)) AS video_id,
            MAX(t.video_info) AS video_info
        FROM tiktok_videos t
        WHERE {where_sql}
        """,
        params,
    )


def _summary_for_period(db, where_sql, params, start_date, end_date):
    row = _fetch_mapping(
        db,
        f"""
        SELECT
            {_metric_select_sql()}
        FROM tiktok_videos t
        WHERE {where_sql}
          AND CAST(t.report_date AS DATE) BETWEEN :start_date AND :end_date
        """,
        _date_params(params, start_date, end_date),
    )
    return _normalize_metrics(row)


def _daily_for_period(db, where_sql, params, start_date, end_date):
    rows = _fetch_mappings(
        db,
        f"""
        SELECT
            CAST(t.report_date AS DATE) AS report_date,
            {_metric_select_sql()}
        FROM tiktok_videos t
        WHERE {where_sql}
          AND CAST(t.report_date AS DATE) BETWEEN :start_date AND :end_date
        GROUP BY CAST(t.report_date AS DATE)
        ORDER BY CAST(t.report_date AS DATE)
        """,
        _date_params(params, start_date, end_date),
    )
    return [_normalize_daily_row(row) for row in rows]


def _data_quality(daily, start_date, end_date, summary):
    calendar_days = (end_date - start_date).days + 1
    observed_dates = {
        date.fromisoformat(str(row["report_date"])[:10])
        for row in daily
        if row.get("report_date")
    }
    missing_dates = []
    cursor = start_date
    while cursor <= end_date:
        if cursor not in observed_dates:
            missing_dates.append(cursor.isoformat())
        cursor += timedelta(days=1)

    unavailable_metrics = []
    if summary.get("avg_ctr") is None:
        unavailable_metrics.append("avg_ctr")
    if not _as_float(summary.get("total_v_to_l_clicks")):
        unavailable_metrics.append("avg_vtl")
    if summary.get("avg_vfr") is None:
        unavailable_metrics.append("avg_vfr")
    if summary.get("avg_ctor") is None:
        unavailable_metrics.append("avg_ctor")
    if summary.get("avg_gpm") is None:
        unavailable_metrics.append("avg_gpm")

    observed_days = len(observed_dates)
    return {
        "observed_days": observed_days,
        "calendar_days": calendar_days,
        "coverage_ratio": round(observed_days / calendar_days, 4) if calendar_days else 0,
        "missing_dates": missing_dates,
        "is_complete": not missing_dates,
        "observed_start_date": min(observed_dates).isoformat() if observed_dates else None,
        "observed_end_date": max(observed_dates).isoformat() if observed_dates else None,
        "unavailable_metrics": unavailable_metrics,
    }


def _top_videos_for_product(db, where_sql, params, start_date, end_date, limit=10):
    rows = _fetch_mappings(
        db,
        f"""
        SELECT
            CAST(t.video_id AS TEXT) AS video_id,
            MAX(t.video_info) AS video_info,
            MAX(t.creator_name) AS creator_name,
            MIN(CAST(t.time AS DATE)) AS post_date,
            MAX(CAST(t.report_date AS DATE)) AS latest_report_date,
            {_metric_select_sql()}
        FROM tiktok_videos t
        WHERE {where_sql}
          AND CAST(t.report_date AS DATE) BETWEEN :start_date AND :end_date
        GROUP BY t.video_id
        ORDER BY total_views DESC, total_orders DESC, t.video_id
        LIMIT :top_video_limit
        """,
        {
            **_date_params(params, start_date, end_date),
            "top_video_limit": int(limit),
        },
    )
    return [
        {
            "video_id": str(row.get("video_id") or ""),
            "video_info": row.get("video_info") or "",
            "creator_name": row.get("creator_name") or "",
            "post_date": _clean_value(row.get("post_date")),
            "latest_report_date": _clean_value(row.get("latest_report_date")),
            **_normalize_metrics(row),
        }
        for row in rows
    ]


def get_entity_analytics(
    db,
    entity_type,
    entity_id=None,
    entity_name=None,
    start_date=None,
    end_date=None,
    range_mode=None,
    user_name=None,
    shop_name=None,
    creator_name=None,
):
    entity_type = str(entity_type or "").strip().lower()
    normalized_range_mode = _normalize_range_mode(
        range_mode,
        start_date=start_date,
        end_date=end_date,
    )
    where_sql, params = _build_entity_scope(
        entity_type,
        entity_id=entity_id,
        entity_name=entity_name,
        user_name=user_name,
        shop_name=shop_name,
        creator_name=creator_name,
    )
    if entity_type == "product":
        where_sql, params = _resolve_product_shop_scope(
            db,
            where_sql,
            params,
            shop_name,
        )
    else:
        where_sql, params = _resolve_video_shop_scope(
            db,
            where_sql,
            params,
            shop_name,
        )

    metadata = _entity_metadata(db, where_sql, params)
    resolved_start, resolved_end = _resolve_date_range(
        start_date,
        end_date,
        metadata.get("available_start_date"),
        metadata.get("available_end_date"),
        range_mode=normalized_range_mode,
    )
    previous_start, previous_end = _previous_period(resolved_start, resolved_end)

    summary = _summary_for_period(db, where_sql, params, resolved_start, resolved_end)
    previous_summary = _summary_for_period(
        db,
        where_sql,
        params,
        previous_start,
        previous_end,
    )
    daily = _daily_for_period(db, where_sql, params, resolved_start, resolved_end)
    top_videos = (
        _top_videos_for_product(
            db,
            where_sql,
            params,
            resolved_start,
            resolved_end,
        )
        if entity_type == "product"
        else []
    )

    product_id = (
        str(metadata.get("product_id") or entity_id or "")
        if entity_type == "product"
        else str(metadata.get("product_id") or "")
    )
    video_id = (
        str(metadata.get("video_id") or entity_id or "")
        if entity_type == "video"
        else ""
    )
    product_name = str(metadata.get("product") or entity_name or "")
    display_name = (
        product_name or product_id or "Product"
        if entity_type == "product"
        else str(metadata.get("video_info") or f"Video {video_id}")
    )

    return {
        "entity": {
            "type": entity_type,
            "id": product_id if entity_type == "product" else video_id,
            "display_name": display_name,
            "product": product_name,
            "product_id": product_id,
            "video_id": video_id,
            "video_info": metadata.get("video_info") or "",
            "seller": metadata.get("seller") or "",
            "shop_name": metadata.get("shop_name") or "",
            "creator_name": metadata.get("creator_name") or "",
            "creator_count": _as_int(metadata.get("creator_count")),
            "post_date": _clean_value(metadata.get("post_date")),
            "available_start_date": _clean_value(metadata.get("available_start_date")),
            "available_end_date": _clean_value(metadata.get("available_end_date")),
            "available_video_count": _as_int(metadata.get("available_video_count")),
        },
        "range": {
            "start_date": resolved_start.isoformat(),
            "mode": (
                "lifetime"
                if normalized_range_mode == "lifetime"
                else ("explicit" if start_date or end_date else "default")
            ),
            "end_date": resolved_end.isoformat(),
            "previous_start_date": previous_start.isoformat(),
            "previous_end_date": previous_end.isoformat(),
        },
        "summary": summary,
        "previous_summary": previous_summary,
        "deltas": _calculate_deltas(summary, previous_summary),
        "daily": daily,
        "top_videos": top_videos,
        "data_quality": _data_quality(
            daily,
            resolved_start,
            resolved_end,
            summary,
        ),
    }
