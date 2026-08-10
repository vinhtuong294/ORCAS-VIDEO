import io
import math
from datetime import date, datetime, timedelta
from decimal import Decimal

import pandas as pd
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import text


NUMERIC_COLUMNS = [
    "videos_posted",
    "active_creators",
    "active_shops",
    "video_count",
    "total_views",
    "total_likes",
    "total_orders",
    "total_items_sold",
    "gmv_video",
    "attributed_gmv",
    "avg_ctr",
    "avg_vfr",
    "avg_ctor",
]

DELTA_KEYS = [
    "videos_posted",
    "total_views",
    "total_orders",
    "total_items_sold",
    "attributed_gmv",
    "conversion_rate",
]


def _split_filter(value):
    if not value or value == "ALL":
        return []
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _build_where(start_date=None, end_date=None, user_name=None, shop_name=None, creator_name=None):
    clauses = []
    params = {}

    if start_date:
        clauses.append("t.report_date >= :start_date")
        params["start_date"] = start_date
    if end_date:
        clauses.append("t.report_date <= :end_date")
        params["end_date"] = end_date

    for field, raw_value in (
        ("user_name", user_name),
        ("shop_name", shop_name),
        ("creator_name", creator_name),
    ):
        values = _split_filter(raw_value)
        if not values:
            continue
        placeholders = []
        for index, value in enumerate(values):
            key = f"{field}_{index}"
            placeholders.append(f":{key}")
            params[key] = value
        clauses.append(f"t.{field} IN ({', '.join(placeholders)})")

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where_sql, params


def _read_frame(db, sql, params):
    return pd.read_sql(text(sql), db.connection(), params=params)


def _daily_sql(where_sql):
    return f"""
        SELECT
            t.report_date AS report_date,
            COUNT(DISTINCT t.video_id) FILTER (
                WHERE CAST(t.time AS DATE) = t.report_date
            ) AS videos_posted,
            COUNT(DISTINCT t.creator_name) AS active_creators,
            COUNT(DISTINCT t.shop_name) AS active_shops,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.likes), 0) AS total_likes,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
            COALESCE(SUM(t.gmv_video), 0) AS gmv_video,
            COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv,
            AVG(t.click_through_rate) AS avg_ctr,
            AVG(t.video_finish_rate) AS avg_vfr,
            AVG(t.click_to_order_rate) AS avg_ctor
        FROM tiktok_videos t
        {where_sql}
        GROUP BY t.report_date
        ORDER BY t.report_date DESC
    """


def _clean_value(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _records(df):
    if df.empty:
        return []
    data = []
    for raw in df.to_dict(orient="records"):
        data.append({key: _clean_value(value) for key, value in raw.items()})
    return data


def _sum(records, key):
    return sum(float(row.get(key) or 0) for row in records)


def _rate(numerator, denominator):
    numerator = float(numerator or 0)
    denominator = float(denominator or 0)
    return numerator / denominator if denominator else 0


def _with_rates(records):
    enriched = []
    for row in records:
        item = dict(row)
        total_views = item.get("total_views") or 0
        total_orders = item.get("total_orders") or 0
        item["conversion_rate"] = _rate(total_orders, total_views)
        item["orders_per_1k_views"] = _rate(total_orders, total_views) * 1000 if total_views else 0
        enriched.append(item)
    return enriched


def _round_records(records):
    rounded = []
    for row in records:
        item = dict(row)
        for key in ("avg_ctr", "avg_vfr", "avg_ctor", "conversion_rate"):
            if item.get(key) is not None:
                item[key] = round(float(item[key]), 4)
        if item.get("orders_per_1k_views") is not None:
            item["orders_per_1k_views"] = round(float(item["orders_per_1k_views"]), 2)
        for key in ("gmv_video", "attributed_gmv"):
            if item.get(key) is not None:
                item[key] = round(float(item[key]), 2)
        rounded.append(item)
    return rounded


def _previous_period(start_date, end_date):
    if not start_date or not end_date:
        return None
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        return None
    if end < start:
        return None
    days = (end - start).days + 1
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)
    return previous_start.isoformat(), previous_end.isoformat()


def _summary_from_daily(daily, start_date=None, end_date=None):
    sorted_dates = sorted([row["report_date"] for row in daily if row.get("report_date")])
    report_days = len(sorted_dates)
    total_orders = _sum(daily, "total_orders")
    total_items_sold = _sum(daily, "total_items_sold")
    total_views = _sum(daily, "total_views")
    videos_posted = _sum(daily, "videos_posted")

    return {
        "start_date": start_date or (sorted_dates[0] if sorted_dates else None),
        "end_date": end_date or (sorted_dates[-1] if sorted_dates else None),
        "report_days": report_days,
        "videos_posted": int(videos_posted),
        "total_views": int(total_views),
        "total_likes": int(_sum(daily, "total_likes")),
        "total_orders": int(total_orders),
        "total_items_sold": int(total_items_sold),
        "gmv_video": round(_sum(daily, "gmv_video"), 2),
        "attributed_gmv": round(_sum(daily, "attributed_gmv"), 2),
        "avg_orders_per_day": round(total_orders / report_days, 2) if report_days else 0,
        "order_rate_per_1k_views": round((total_orders / total_views) * 1000, 2) if total_views else 0,
        "conversion_rate": round(_rate(total_orders, total_views), 4),
    }


def _calculate_deltas(current_summary, previous_summary):
    if not previous_summary:
        return {}
    deltas = {}
    for key in DELTA_KEYS:
        current = float(current_summary.get(key) or 0)
        previous = float(previous_summary.get(key) or 0)
        change = current - previous
        deltas[key] = {
            "current": round(current, 4),
            "previous": round(previous, 4),
            "change": round(change, 4),
            "change_pct": round(change / previous, 4) if previous else None,
        }
    return deltas


def get_report_summary(
    db,
    start_date=None,
    end_date=None,
    user_name=None,
    shop_name=None,
    creator_name=None,
    product_limit=20,
    video_limit=20,
):
    where_sql, params = _build_where(start_date, end_date, user_name, shop_name, creator_name)

    daily_df = _read_frame(
        db,
        _daily_sql(where_sql),
        params,
    )

    sellers_df = _read_frame(
        db,
        f"""
        SELECT
            t.user_name AS seller,
            COUNT(DISTINCT t.shop_name) AS active_shops,
            COUNT(DISTINCT t.creator_name) AS active_creators,
            COUNT(DISTINCT t.video_id) FILTER (
                WHERE CAST(t.time AS DATE) = t.report_date
            ) AS videos_posted,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
            COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv
        FROM tiktok_videos t
        {where_sql}
        GROUP BY t.user_name
        ORDER BY total_orders DESC, videos_posted DESC, seller
        """,
        params,
    )

    shops_df = _read_frame(
        db,
        f"""
        SELECT
            t.user_name AS seller,
            t.shop_name,
            COUNT(DISTINCT t.creator_name) AS active_creators,
            COUNT(DISTINCT t.video_id) FILTER (
                WHERE CAST(t.time AS DATE) = t.report_date
            ) AS videos_posted,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
            COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv
        FROM tiktok_videos t
        {where_sql}
        GROUP BY t.user_name, t.shop_name
        ORDER BY total_orders DESC, videos_posted DESC, shop_name
        """,
        params,
    )

    creators_df = _read_frame(
        db,
        f"""
        SELECT
            t.user_name AS seller,
            t.shop_name,
            t.creator_name,
            COUNT(DISTINCT t.video_id) FILTER (
                WHERE CAST(t.time AS DATE) = t.report_date
            ) AS videos_posted,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
            COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv
        FROM tiktok_videos t
        {where_sql}
        GROUP BY t.user_name, t.shop_name, t.creator_name
        ORDER BY total_orders DESC, videos_posted DESC, creator_name
        """,
        params,
    )

    limit_sql = ""
    limit_params = dict(params)
    if product_limit:
        limit_sql = " LIMIT :product_limit"
        limit_params["product_limit"] = int(product_limit)

    products_df = _read_frame(
        db,
        f"""
        SELECT
            t.user_name AS seller,
            t.shop_name,
            t.creator_name,
            t.product,
            t.product_id,
            COUNT(DISTINCT t.video_id) AS video_count,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
            COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv,
            AVG(t.click_through_rate) AS avg_ctr,
            AVG(t.video_finish_rate) AS avg_vfr,
            AVG(t.click_to_order_rate) AS avg_ctor
        FROM tiktok_videos t
        {where_sql}
        GROUP BY t.user_name, t.shop_name, t.creator_name, t.product, t.product_id
        ORDER BY total_orders DESC, total_views DESC, product
        {limit_sql}
        """,
        limit_params,
    )

    video_limit_sql = ""
    video_limit_params = dict(params)
    if video_limit:
        video_limit_sql = " LIMIT :video_limit"
        video_limit_params["video_limit"] = int(video_limit)

    videos_df = _read_frame(
        db,
        f"""
        SELECT
            t.user_name AS seller,
            t.shop_name,
            t.creator_name,
            t.product,
            MAX(NULLIF(TRIM(CAST(t.product_id AS TEXT)), '')) AS product_id,
            t.video_id,
            MAX(t.video_info) AS video_info,
            MIN(CAST(t.time AS DATE)) AS post_date,
            MAX(t.report_date) AS latest_report_date,
            COALESCE(SUM(t.vv), 0) AS total_views,
            COALESCE(SUM(t.likes), 0) AS total_likes,
            COALESCE(SUM(t.orders), 0) AS total_orders,
            COALESCE(SUM(t.video_items_sold), 0) AS total_items_sold,
            COALESCE(SUM(t.shoppable_video_attributed_gmv), 0) AS attributed_gmv,
            AVG(t.click_through_rate) AS avg_ctr,
            AVG(t.video_finish_rate) AS avg_vfr,
            AVG(t.click_to_order_rate) AS avg_ctor
        FROM tiktok_videos t
        {where_sql}
        GROUP BY t.user_name, t.shop_name, t.creator_name, t.product, t.video_id
        ORDER BY total_orders DESC, total_views DESC, latest_report_date DESC, video_id
        {video_limit_sql}
        """,
        video_limit_params,
    )

    daily = _round_records(_with_rates(_records(daily_df)))
    sellers = _round_records(_with_rates(_records(sellers_df)))
    shops = _round_records(_with_rates(_records(shops_df)))
    creators = _round_records(_with_rates(_records(creators_df)))
    products = _round_records(_with_rates(_records(products_df)))
    videos = _round_records(_with_rates(_records(videos_df)))
    summary = _summary_from_daily(daily, start_date, end_date)

    previous_summary = None
    previous_dates = _previous_period(start_date, end_date)
    if previous_dates:
        previous_start, previous_end = previous_dates
        previous_where_sql, previous_params = _build_where(
            previous_start,
            previous_end,
            user_name,
            shop_name,
            creator_name,
        )
        previous_daily_df = _read_frame(db, _daily_sql(previous_where_sql), previous_params)
        previous_daily = _round_records(_with_rates(_records(previous_daily_df)))
        previous_summary = _summary_from_daily(previous_daily, previous_start, previous_end)

    return {
        "filters": {
            "start_date": start_date,
            "end_date": end_date,
            "user_name": _split_filter(user_name),
            "shop_name": _split_filter(shop_name),
            "creator_name": _split_filter(creator_name),
        },
        "summary": summary,
        "previous_summary": previous_summary,
        "deltas": _calculate_deltas(summary, previous_summary),
        "daily": daily,
        "sellers": sellers,
        "shops": shops,
        "creators": creators,
        "top_products": products,
        "top_videos": videos,
    }


def _frame(records, columns):
    df = pd.DataFrame(records)
    if df.empty:
        return pd.DataFrame(columns=[label for _, label in columns])
    selected = pd.DataFrame()
    for key, label in columns:
        selected[label] = df[key] if key in df.columns else None
    return selected


def _style_workbook(writer):
    header_fill = PatternFill(fill_type="solid", fgColor="1D4ED8")
    header_font = Font(color="FFFFFF", bold=True)
    percent_headers = {"CR", "Conversion Rate", "Avg CTR", "Avg VFR", "Avg CTOR"}
    for worksheet in writer.book.worksheets:
        worksheet.freeze_panes = "A2"
        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")
        percent_columns = {
            cell.column
            for cell in worksheet[1]
            if str(cell.value or "").strip() in percent_headers
        }
        for column in percent_columns:
            for row in range(2, worksheet.max_row + 1):
                worksheet.cell(row=row, column=column).number_format = "0.00%"
        for column_cells in worksheet.columns:
            max_length = 0
            column = column_cells[0].column
            for cell in column_cells:
                max_length = max(max_length, len(str(cell.value or "")))
            worksheet.column_dimensions[get_column_letter(column)].width = min(max(max_length + 2, 12), 42)


def export_report_excel(
    db,
    start_date=None,
    end_date=None,
    user_name=None,
    shop_name=None,
    creator_name=None,
):
    report = get_report_summary(
        db,
        start_date=start_date,
        end_date=end_date,
        user_name=user_name,
        shop_name=shop_name,
        creator_name=creator_name,
        product_limit=None,
        video_limit=None,
    )

    if not report["daily"] and not report["top_products"] and not report["top_videos"]:
        raise HTTPException(status_code=404, detail="No report data to export")

    summary_rows = [{"Metric": key, "Value": value} for key, value in report["summary"].items()]
    filters = report["filters"]
    filter_rows = [
        {"Filter": "start_date", "Value": filters.get("start_date") or ""},
        {"Filter": "end_date", "Value": filters.get("end_date") or ""},
        {"Filter": "seller", "Value": ", ".join(filters.get("user_name") or [])},
        {"Filter": "shop", "Value": ", ".join(filters.get("shop_name") or [])},
        {"Filter": "creator", "Value": ", ".join(filters.get("creator_name") or [])},
    ]

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame(summary_rows).to_excel(writer, sheet_name="Summary", index=False, startrow=0)
        pd.DataFrame(filter_rows).to_excel(writer, sheet_name="Filters", index=False)
        _frame(
            report["daily"],
            [
                ("report_date", "Report Date"),
                ("videos_posted", "Videos Posted"),
                ("active_creators", "Active Creators"),
                ("active_shops", "Active Shops"),
                ("total_views", "Total Views"),
                ("total_likes", "Total Likes"),
                ("total_orders", "Total Orders"),
                ("total_items_sold", "Items Sold"),
                ("conversion_rate", "CR"),
                ("gmv_video", "Video GMV"),
                ("attributed_gmv", "Attributed GMV"),
                ("avg_ctr", "Avg CTR"),
                ("avg_vfr", "Avg VFR"),
                ("avg_ctor", "Avg CTOR"),
            ],
        ).to_excel(writer, sheet_name="Daily", index=False)
        _frame(
            report["sellers"],
            [
                ("seller", "Seller"),
                ("active_shops", "Active Shops"),
                ("active_creators", "Active Creators"),
                ("videos_posted", "Videos Posted"),
                ("total_views", "Total Views"),
                ("total_orders", "Total Orders"),
                ("total_items_sold", "Items Sold"),
                ("conversion_rate", "CR"),
                ("attributed_gmv", "Attributed GMV"),
            ],
        ).to_excel(writer, sheet_name="Sellers", index=False)
        _frame(
            report["shops"],
            [
                ("seller", "Seller"),
                ("shop_name", "Shop"),
                ("active_creators", "Active Creators"),
                ("videos_posted", "Videos Posted"),
                ("total_views", "Total Views"),
                ("total_orders", "Total Orders"),
                ("total_items_sold", "Items Sold"),
                ("conversion_rate", "CR"),
                ("attributed_gmv", "Attributed GMV"),
            ],
        ).to_excel(writer, sheet_name="Shops", index=False)
        _frame(
            report["creators"],
            [
                ("seller", "Seller"),
                ("shop_name", "Shop"),
                ("creator_name", "Account"),
                ("videos_posted", "Videos Posted"),
                ("total_views", "Total Views"),
                ("total_orders", "Total Orders"),
                ("total_items_sold", "Items Sold"),
                ("conversion_rate", "CR"),
                ("attributed_gmv", "Attributed GMV"),
            ],
        ).to_excel(writer, sheet_name="Creators", index=False)
        _frame(
            report["top_products"],
            [
                ("seller", "Seller"),
                ("shop_name", "Shop"),
                ("creator_name", "Account"),
                ("product", "Product"),
                ("video_count", "Video Count"),
                ("total_views", "Total Views"),
                ("total_orders", "Total Orders"),
                ("total_items_sold", "Items Sold"),
                ("conversion_rate", "CR"),
                ("attributed_gmv", "Attributed GMV"),
                ("avg_ctr", "Avg CTR"),
                ("avg_vfr", "Avg VFR"),
                ("avg_ctor", "Avg CTOR"),
            ],
        ).to_excel(writer, sheet_name="Products", index=False)
        _frame(
            report["top_videos"],
            [
                ("seller", "Seller"),
                ("shop_name", "Shop"),
                ("creator_name", "Account"),
                ("product", "Product"),
                ("video_id", "Video ID"),
                ("video_info", "Video Info"),
                ("post_date", "Post Date"),
                ("latest_report_date", "Latest Report Date"),
                ("total_views", "Total Views"),
                ("total_likes", "Total Likes"),
                ("total_orders", "Total Orders"),
                ("total_items_sold", "Items Sold"),
                ("conversion_rate", "CR"),
                ("attributed_gmv", "Attributed GMV"),
                ("avg_ctr", "Avg CTR"),
                ("avg_vfr", "Avg VFR"),
                ("avg_ctor", "Avg CTOR"),
            ],
        ).to_excel(writer, sheet_name="Top Videos", index=False)
        _style_workbook(writer)

    output.seek(0)
    filename_parts = ["orcas_report"]
    if report["summary"].get("start_date") and report["summary"].get("end_date"):
        filename_parts.append(f"{report['summary']['start_date']}_to_{report['summary']['end_date']}")
    filename = "_".join(filename_parts) + ".xlsx"
    return StreamingResponse(
        output,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
