import io
import logging
import os
import re
import pandas as pd

from datetime import datetime
from fastapi import HTTPException
from sqlalchemy import text
from services.creator_service import _ensure_upload_status_schema
from utils import clean_number, clean_percent, extract_date_range_from_file


def _bust_cache():
    """Xoá cache AI/predict để dashboard refresh ngay sau khi upload/xoá video."""
    try:
        from services.prediction_store import invalidate_prediction_data
        invalidate_prediction_data(reason="video_data_changed")
    except Exception:
        logging.exception("Failed to invalidate prediction data")
    if os.getenv("MEDIA_WARM_AFTER_IMPORT", "0").strip().lower() in {
        "1", "true", "yes", "on",
    }:
        try:
            from services.media_warmup import initialize_media_warmup
            initialize_media_warmup(reason="video_data_changed")
        except Exception:
            logging.exception("Failed to schedule incremental media warm-up")


COLUMN_RENAMES = {
    "Creator name": "creator_name",
    "Creator ID": "creator_id",
    "Video Info": "video_info",
    "Video ID": "video_id",
    "Time": "time",
    "Products": "product",
    "VV": "vv",
    "Likes": "likes",
    "Comments": "comments",
    "Shares": "shares",
    "New followers": "new_followers",
    "V-to-L clicks": "v_to_l_clicks",
    "Product Impressions": "product_impressions",
    "Product impressions": "product_impressions",
    "Product Clicks": "product_clicks",
    "Product clicks": "product_clicks",
    "Unique customers": "unique_customers",
    "Orders": "orders",
    # Keep direct-video sold separate until aliases are coalesced below. This
    # lets the attributed column win when both metrics are present in export.
    "Video items sold": "video_direct_items_sold",
    # Keep the attributed metric separate from the direct-video metric so
    # reports compare like-for-like with ``Attributed SKU orders``.
    "Video-attributed items sold": "video_attributed_items_sold",
    "Video SKU orders": "video_sku_orders",
    "Video-attributed GMV ($)": "shoppable_video_attributed_gmv",
    "Video-attributed/indirect GMV ($)": "shoppable_video_attributed_gmv",
    "Shoppable video-attributed/indirect GMV ($)": "shoppable_video_attributed_gmv",
    "Video GMV ($)": "gmv_video",
    "GPM ($)": "gpm",
    "Click-through rate (Video)": "click_through_rate",
    "V-to-L rate": "v_to_l_rate",
    "Video Finish Rate": "video_finish_rate",
    "Click-to-order rate (Video)": "click_to_order_rate",
    "CTOR (SKU order)": "ctor_sku_rate",
    "Diagnosis": "diagnosis",
}

# Sau khi rename: nếu cột "orders" không có, lấy tạm từ các cột SKU orders.
IMPORT_ALIASES = {
    "orders": ["Attributed SKU orders", "video_sku_orders"],
    "video_items_sold": [
        "video_attributed_items_sold",
        "video_direct_items_sold",
        "video_items_sold",
    ],
}

REQUIRED_IMPORT_COLUMNS = ["creator_name", "creator_id", "video_id", "time", "product"]

# Cột số nguyên/thực — làm sạch bằng clean_number
NUMERIC_COLUMNS = [
    "vv", "likes", "orders", "video_items_sold", "comments", "shares",
    "new_followers", "v_to_l_clicks", "product_impressions", "product_clicks",
    "unique_customers", "video_sku_orders", "gmv_video", "gpm",
    "shoppable_video_attributed_gmv",
]
# Cột phần trăm — làm sạch bằng clean_percent
PERCENT_COLUMNS = [
    "click_through_rate", "v_to_l_rate", "video_finish_rate",
    "click_to_order_rate", "ctor_sku_rate",
]

# Toàn bộ cột đích trong tiktok_videos (giữ video_info của develop, thêm cột model).
# Giữ unique key (user_name, video_id, report_date) — không bỏ user_name.
ALL_DB_COLUMNS = [
    "user_name", "shop_name", "creator_name", "creator_id", "video_id", "video_info",
    "time", "product", "product_id", "vv", "likes", "comments", "shares",
    "new_followers", "v_to_l_clicks", "product_impressions", "product_clicks",
    "unique_customers", "orders", "video_items_sold", "video_sku_orders",
    "gmv_video", "gpm", "shoppable_video_attributed_gmv", "click_through_rate",
    "v_to_l_rate", "video_finish_rate", "click_to_order_rate", "ctor_sku_rate",
    "diagnosis", "report_date",
]
_PRODUCT_ID_RE = re.compile(r"\((\d+)\)[^()]*$")


def _extract_product_id(product_str):
    """Tách product_id = số trong cặp ngoặc cuối tên Products."""
    if not product_str:
        return None
    m = _PRODUCT_ID_RE.search(str(product_str))
    return m.group(1) if m else None


def _ensure_video_columns(db):
    """Thêm các cột model còn thiếu (idempotent). 8 cột signal đã có sẵn trên DB."""
    stmts = [
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS product_id TEXT",
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS diagnosis TEXT",
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS video_sku_orders INTEGER",
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS ctor_sku_rate NUMERIC",
    ]
    try:
        for s in stmts:
            db.execute(text(s))
        db.commit()
    except Exception:
        db.rollback()


def _coalesce_alias_column(df, target, aliases):
    if target in df.columns:
        return
    for alias in aliases:
        if alias in df.columns:
            df[target] = df[alias]
            return


def _normalize_import_columns(df):
    df = df.rename(columns=COLUMN_RENAMES).copy()

    for target, aliases in IMPORT_ALIASES.items():
        _coalesce_alias_column(df, target, aliases)

    missing_required = [c for c in REQUIRED_IMPORT_COLUMNS if c not in df.columns]
    if missing_required:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required columns: {', '.join(missing_required)}",
        )

    return df


def _ensure_shop_name_column(db):
    try:
        db.execute(text("ALTER TABLE creator_upload_status ADD COLUMN IF NOT EXISTS shop_name TEXT"))
        db.commit()
    except Exception:
        db.rollback()


def check_data_exists(db, shop_name: str, report_date: str):
    """Check if data already exists for this shop + date."""
    report_date_obj = datetime.strptime(report_date, "%Y-%m-%d").date()
    row = db.execute(
        text("""
            SELECT COUNT(*) FROM tiktok_videos
            WHERE shop_name = :shop_name AND CAST(report_date AS DATE) = :report_date
        """),
        {"shop_name": shop_name, "report_date": report_date_obj},
    ).fetchone()
    count = row[0] if row else 0
    return {"exists": count > 0, "count": count}


def validate_report_date_range(date_range_text: str, report_date: str):
    try:
        datetime.strptime(report_date, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Report date must use YYYY-MM-DD")

    if not date_range_text:
        return {"match": True, "file_range": None, "report_date": report_date}

    import re
    match = re.search(r"(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})", date_range_text)
    if not match:
        return {"match": True, "file_range": date_range_text, "report_date": report_date}

    start_date, end_date = match.group(1), match.group(2)
    return {
        "match": start_date <= report_date <= end_date,
        "file_range": f"{start_date} ~ {end_date}",
        "report_date": report_date,
    }


def validate_file_date(file, report_date: str):
    """Check if the file's date range includes the report_date."""
    is_csv = file.filename.endswith(".csv")
    file_content = file.file.read()
    file_wrapper = io.BytesIO(file_content)
    date_range_text = extract_date_range_from_file(file_wrapper, is_csv)

    return validate_report_date_range(date_range_text, report_date)


def import_video_file(db, file, report_date: str, shop_name: str):
    _ensure_upload_status_schema(db)
    _ensure_video_columns(db)
    shop_row = db.execute(
        text("SELECT user_name FROM shops WHERE shop_name = :shop_name"),
        {"shop_name": shop_name},
    ).fetchone()

    if not shop_row:
        raise HTTPException(status_code=400, detail=f"Shop '{shop_name}' not found in database.")

    user_name = shop_row[0]
    is_csv = file.filename.endswith(".csv")

    file_content = file.file.read()
    file_wrapper = io.BytesIO(file_content)
    date_range_text = extract_date_range_from_file(file_wrapper, is_csv)
    file_wrapper.seek(0)

    date_validation = validate_report_date_range(date_range_text, report_date)
    if not date_validation["match"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Report date {report_date} is outside the file range "
                f"{date_validation['file_range']}. No data was imported."
            ),
        )

    if is_csv:
        df = pd.read_csv(file_wrapper, header=2)
    else:
        df = pd.read_excel(file_wrapper, header=2)

    df = _normalize_import_columns(df)

    report_date_obj = datetime.strptime(report_date, "%Y-%m-%d").date()
    df["user_name"] = user_name
    df["shop_name"] = shop_name

    # Tách product_id từ tên Products -> khoá gom cụm cho model.
    if "product" in df.columns:
        df["product_id"] = df["product"].apply(_extract_product_id)

    # Chỉ làm sạch cột thực sự có trong file; cột thiếu sẽ để NULL bên dưới.
    for c in NUMERIC_COLUMNS:
        if c in df.columns:
            df[c] = df[c].apply(clean_number)
    for c in PERCENT_COLUMNS:
        if c in df.columns:
            df[c] = df[c].apply(clean_percent)

    # Cột nào export không có -> để NULL (không bịa số 0).
    for c in ALL_DB_COLUMNS:
        if c not in df.columns:
            df[c] = None

    cols_sql = ", ".join(ALL_DB_COLUMNS)
    vals_sql = ", ".join(f":{c}" for c in ALL_DB_COLUMNS)
    # Giữ unique key (user_name, video_id, report_date) — cập nhật các cột còn lại.
    update_cols = [c for c in ALL_DB_COLUMNS
                   if c not in ("user_name", "video_id", "report_date")]
    update_sql = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)

    df_current = df[ALL_DB_COLUMNS].copy()
    df_current["report_date"] = report_date_obj
    df_current["time"] = pd.to_datetime(df_current["time"], errors="coerce")
    records_current = df_current.where(pd.notnull(df_current), None).to_dict(orient="records")

    sql_upsert = text(
        f"INSERT INTO tiktok_videos ({cols_sql}) VALUES ({vals_sql}) "
        f"ON CONFLICT (user_name, video_id, report_date) DO UPDATE SET {update_sql};"
    )
    db.execute(sql_upsert, records_current)

    # Always create creator_upload_status — even if date_range_text is None
    range_to_store = date_range_text or ""
    unique_creators = df["creator_name"].dropna().unique()
    for c_name in unique_creators:
        c_name_str = str(c_name).strip()
        if not c_name_str or c_name_str == "None":
            continue
        db.execute(
            text("""
                INSERT INTO creator_upload_status (
                    user_name, shop_name, creator_name, report_date, date_range_text
                ) VALUES (
                    :user_name, :shop_name, :creator_name, :report_date, :range
                ) ON CONFLICT (user_name, shop_name, creator_name, report_date)
                DO UPDATE SET date_range_text = EXCLUDED.date_range_text
            """),
            {
                "user_name": user_name,
                "shop_name": shop_name,
                "creator_name": c_name_str,
                "report_date": report_date_obj,
                "range": range_to_store,
            },
        )

    db.commit()
    _bust_cache()
    return {"status": "imported", "rows": len(df), "assigned_user": user_name}


def delete_videos(db, creator_name: str, report_date: str):
    report_date_obj = datetime.strptime(report_date, "%Y-%m-%d").date()

    db.execute(
        text("""
            DELETE FROM tiktok_videos
            WHERE (TRIM(creator_name) = TRIM(:creator_name) OR creator_name LIKE :creator_like)
            AND CAST(report_date AS DATE) = :report_date
        """),
        {"creator_name": creator_name, "creator_like": f"%{creator_name}%", "report_date": report_date_obj},
    )
    db.execute(
        text("""
            DELETE FROM creator_upload_status
            WHERE (TRIM(creator_name) = TRIM(:creator_name) OR creator_name LIKE :creator_like)
            AND CAST(report_date AS DATE) = :report_date
        """),
        {"creator_name": creator_name, "creator_like": f"%{creator_name}%", "report_date": report_date_obj},
    )
    db.commit()
    _bust_cache()
    return {"status": "success", "message": f"Deleted data for {creator_name} on {report_date}"}


def get_original_summary(db, creator_name, shop_name, user_name, start_date, end_date):
    base_query = """
        SELECT
            user_name, shop_name, creator_name, product,
            COUNT(DISTINCT video_id) as total_unique_videos,
            SUM(vv) as total_vv, SUM(likes) as total_likes,
            SUM(orders) as total_orders, SUM(video_items_sold) as total_items_sold,
            AVG(click_through_rate) as avg_ctr, AVG(v_to_l_rate) as avg_vtl,
            AVG(video_finish_rate) as avg_vfr, AVG(click_to_order_rate) as avg_ctor,
            MIN(report_date) as start_report_date, MAX(report_date) as end_report_date
        FROM tiktok_videos
    """
    where_clauses = []
    params = {}

    if creator_name and creator_name != "ALL":
        where_clauses.append("creator_name = :creator_name")
        params["creator_name"] = creator_name
    if user_name:
        user_list = [u.strip() for u in user_name.split(",") if u.strip()]
        where_clauses.append("user_name IN :user_list")
        params["user_list"] = tuple(user_list)
    if shop_name:
        where_clauses.append("shop_name = :shop_name")
        params["shop_name"] = shop_name
    if start_date and end_date:
        where_clauses.append("CAST(report_date AS DATE) BETWEEN :start_date AND :end_date")
        params["start_date"] = start_date
        params["end_date"] = end_date

    if where_clauses:
        base_query += " WHERE " + " AND ".join(where_clauses)

    base_query += """
        GROUP BY user_name, shop_name, creator_name, product
        ORDER BY total_items_sold DESC
    """

    df = pd.read_sql(text(base_query), db.connection(), params=params)
    if df.empty:
        return {"results": []}

    for col in ["avg_ctr", "avg_vtl", "avg_vfr", "avg_ctor"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").round(4)
    df = df.where(pd.notnull(df), 0)

    return {"period": {"start": start_date, "end": end_date}, "results": df.to_dict(orient="records")}


def get_original_detail(db, creator_name, shop_name, user_name, start_date, end_date, search):
    base_query = """
        SELECT
            user_name, shop_name, creator_name, product, video_id, time,
            vv, likes, orders, video_items_sold,
            click_through_rate, v_to_l_rate, video_finish_rate, click_to_order_rate,
            report_date
        FROM tiktok_videos
    """
    where_clauses = []
    params = {}

    if creator_name and creator_name != "ALL":
        where_clauses.append("creator_name = :creator_name")
        params["creator_name"] = creator_name
    if user_name:
        user_list = [u.strip() for u in user_name.split(",") if u.strip()]
        where_clauses.append("user_name IN :user_list")
        params["user_list"] = tuple(user_list)
    if shop_name:
        where_clauses.append("shop_name = :shop_name")
        params["shop_name"] = shop_name
    if start_date and end_date:
        where_clauses.append("CAST(report_date AS DATE) BETWEEN :start_date AND :end_date")
        params["start_date"] = start_date
        params["end_date"] = end_date
    if search:
        where_clauses.append("(product ILIKE :search OR CAST(video_id AS TEXT) ILIKE :search)")
        params["search"] = f"%{search}%"

    if where_clauses:
        base_query += " WHERE " + " AND ".join(where_clauses)

    base_query += " ORDER BY report_date DESC, product, video_id"

    df = pd.read_sql(text(base_query), db.connection(), params=params)
    if df.empty:
        return {"results": []}

    for col in ["click_through_rate", "v_to_l_rate", "video_finish_rate", "click_to_order_rate"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").round(4)
    for col in ["time", "report_date"]:
        df[col] = df[col].apply(lambda value: None if pd.isna(value) else str(value))
    df = df.astype(object).where(pd.notnull(df), None)

    return {"results": df.to_dict(orient="records")}
