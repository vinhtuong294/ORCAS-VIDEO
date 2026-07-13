import io
import pandas as pd

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from services.rbac_service import ensure_rbac_schema


def _bust_cache():
    try:
        from services.cache import clear_cache
        clear_cache()
    except Exception:
        pass


def _create_creators_schema(db):
    """Tối giản: 1 dòng / kênh, chỉ giữ status. Tạo idempotent."""
    ensure_rbac_schema(db)


def list_creators_status(db, user_name: str = None):
    # Liệt kê mọi kênh (suy từ tiktok_videos) + status hiện tại. Kênh chưa có trong
    # bảng creators -> mặc định 'active' (không cần seed). 1 dòng / kênh.
    # Account is scoped to shop here: one shop can have many accounts.
    _create_creators_schema(db)
    seller_expr = "COALESCE(s.user_name, t.user_name)"
    where_clause = f"AND {seller_expr} = :user_name" if user_name else ""
    rows = db.execute(text(f"""
        SELECT t.creator_name,
               COALESCE(t.shop_name, '') AS shop_name,
               {seller_expr} AS user_name,
               COALESCE(MAX(c.status), 'active') AS status,
               COALESCE(MAX(c.updated_at), MAX(CAST(t.report_date AS TIMESTAMPTZ))) AS updated_at
        FROM tiktok_videos t
        LEFT JOIN shops s ON s.shop_name = t.shop_name
        LEFT JOIN creator_statuses c
          ON c.user_name = {seller_expr}
         AND c.shop_name = t.shop_name
         AND c.creator_name = t.creator_name
        WHERE t.creator_name IS NOT NULL AND t.creator_name <> ''
          {where_clause}
          AND t.shop_name IS NOT NULL AND t.shop_name <> ''
        GROUP BY t.creator_name, COALESCE(t.shop_name, ''), {seller_expr}
        ORDER BY user_name, shop_name, t.creator_name
    """), {"user_name": user_name} if user_name else {}).fetchall()
    return [
        {
            "creator_name": r[0],
            "shop_name": r[1],
            "user_name": r[2],
            "status": r[3] or "active",
            "updated_at": r[4].isoformat() if len(r) > 4 and r[4] else None,
        }
        for r in rows
    ]


def set_creator_status(db, creator_name: str, status: str, user_name: str, shop_name: str):
    _create_creators_schema(db)
    if status not in ("active", "die"):
        raise ValueError("status must be 'active' or 'die'")
    db.execute(
        text("""
            INSERT INTO creator_statuses (
                user_name, shop_name, creator_name, status, died_on, updated_at
            )
            VALUES (
                :user_name, :shop_name, :creator_name, :status,
                CASE WHEN :status = 'die' THEN CURRENT_DATE ELSE NULL END,
                NOW()
            )
            ON CONFLICT (user_name, shop_name, creator_name) DO UPDATE SET
                status = EXCLUDED.status,
                died_on = EXCLUDED.died_on,
                updated_at = NOW()
        """),
        {
            "user_name": user_name,
            "shop_name": shop_name,
            "creator_name": creator_name,
            "status": status,
        },
    )
    db.commit()
    _bust_cache()
    return {"status": "success"}


def update_creator_details(
    db,
    current_creator_name: str,
    current_shop_name: str,
    creator_name: str,
    shop_name: str,
    status: str,
):
    _create_creators_schema(db)
    current_creator_name = str(current_creator_name or "").strip()
    current_shop_name = str(current_shop_name or "").strip()
    creator_name = str(creator_name or "").strip()
    shop_name = str(shop_name or "").strip()
    if not all((current_creator_name, current_shop_name, creator_name, shop_name)):
        raise ValueError("Channel and shop are required")
    if status not in {"active", "die"}:
        raise ValueError("Invalid status")

    shop_row = db.execute(
        text("SELECT user_name FROM shops WHERE shop_name = :shop_name"),
        {"shop_name": shop_name},
    ).fetchone()
    if not shop_row:
        raise HTTPException(status_code=404, detail="Target shop not found")
    user_name = shop_row[0]
    existing = db.execute(text("""
        SELECT 1 FROM tiktok_videos
        WHERE shop_name = :shop_name AND creator_name = :creator_name
        LIMIT 1
    """), {
        "shop_name": current_shop_name,
        "creator_name": current_creator_name,
    }).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Channel not found")
    target_is_different = (
        current_shop_name != shop_name or current_creator_name != creator_name
    )
    if target_is_different and db.execute(text("""
        SELECT 1 FROM tiktok_videos
        WHERE shop_name = :shop_name AND creator_name = :creator_name
        LIMIT 1
    """), {"shop_name": shop_name, "creator_name": creator_name}).fetchone():
        raise ValueError("Channel already exists in the target shop")

    db.execute(text("""
        DELETE FROM creator_statuses
        WHERE shop_name = :shop_name AND creator_name = :creator_name
    """), {
        "shop_name": current_shop_name,
        "creator_name": current_creator_name,
    })
    for table_name in ("tiktok_videos", "creator_upload_status", "prediction_results"):
        db.execute(text(f"""
            UPDATE {table_name}
            SET user_name = :user_name,
                shop_name = :shop_name,
                creator_name = :creator_name
            WHERE shop_name = :current_shop_name
              AND creator_name = :current_creator_name
        """), {
            "user_name": user_name,
            "shop_name": shop_name,
            "creator_name": creator_name,
            "current_shop_name": current_shop_name,
            "current_creator_name": current_creator_name,
        })
    db.execute(text("""
        INSERT INTO creator_statuses (
            user_name, shop_name, creator_name, status, died_on, updated_at
        ) VALUES (
            :user_name, :shop_name, :creator_name, :status,
            CASE WHEN :status = 'die' THEN CURRENT_DATE ELSE NULL END,
            NOW()
        )
        ON CONFLICT (user_name, shop_name, creator_name) DO UPDATE SET
            status = EXCLUDED.status,
            died_on = EXCLUDED.died_on,
            updated_at = NOW()
    """), {
        "user_name": user_name,
        "shop_name": shop_name,
        "creator_name": creator_name,
        "status": status,
    })
    db.commit()
    _bust_cache()
    return {
        "status": "success",
        "creator_name": creator_name,
        "shop_name": shop_name,
        "user_name": user_name,
        "creator_status": status,
    }


def get_creators_list(db, user_name: str = None):
    if user_name:
        rows = db.execute(
            text("""
                SELECT DISTINCT creator_name
                FROM tiktok_videos
                WHERE user_name = :user_name
                ORDER BY creator_name
            """),
            {"user_name": user_name},
        ).fetchall()
    else:
        rows = db.execute(
            text("SELECT DISTINCT creator_name FROM tiktok_videos ORDER BY creator_name")
        ).fetchall()
    return {"creators": [r[0] for r in rows]}


def rebuild_upload_status(db):
    """Rebuild creator_upload_status from tiktok_videos data."""
    _ensure_upload_status_schema(db)
    db.execute(text("""
        INSERT INTO creator_upload_status (user_name, shop_name, creator_name, report_date, date_range_text)
        SELECT
            user_name,
            shop_name,
            creator_name,
            report_date,
            TO_CHAR(MIN(CAST(time AS DATE)), 'YYYY-MM-DD') || ' ~ ' || TO_CHAR(MAX(CAST(time AS DATE)), 'YYYY-MM-DD') AS date_range_text
        FROM tiktok_videos
        WHERE creator_name IS NOT NULL AND creator_name != '' AND time IS NOT NULL
        GROUP BY user_name, shop_name, creator_name, report_date
        ON CONFLICT (user_name, shop_name, creator_name, report_date)
        DO UPDATE SET
            date_range_text = EXCLUDED.date_range_text
    """))
    db.commit()
    count = db.execute(text("SELECT COUNT(*) FROM creator_upload_status")).fetchone()[0]
    return {"status": "rebuilt", "total_records": count}


def _ensure_shop_name_column(db):
    try:
        db.execute(text("ALTER TABLE creator_upload_status ADD COLUMN IF NOT EXISTS shop_name TEXT"))
        db.commit()
    except Exception:
        db.rollback()


def _ensure_upload_status_schema(db):
    try:
        db.execute(text("ALTER TABLE creator_upload_status ADD COLUMN IF NOT EXISTS shop_name TEXT"))
        db.execute(text("UPDATE creator_upload_status SET shop_name = '' WHERE shop_name IS NULL"))
        db.execute(text("""
            DELETE FROM creator_upload_status a
            USING creator_upload_status b
            WHERE a.id < b.id
              AND COALESCE(a.user_name, '') = COALESCE(b.user_name, '')
              AND COALESCE(a.shop_name, '') = COALESCE(b.shop_name, '')
              AND COALESCE(a.creator_name, '') = COALESCE(b.creator_name, '')
              AND CAST(a.report_date AS DATE) = CAST(b.report_date AS DATE)
        """))
        db.execute(text("DROP INDEX IF EXISTS ux_creator_upload_user"))
        db.execute(text("ALTER TABLE creator_upload_status DROP CONSTRAINT IF EXISTS unique_creator_report_user"))
        db.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_creator_upload_user_shop
            ON creator_upload_status (user_name, shop_name, creator_name, report_date)
        """))
        db.commit()
    except Exception:
        db.rollback()
        raise


def _status_row_key(shop_name, creator_name):
    return "::".join([
        str(shop_name or "N/A").strip() or "N/A",
        str(creator_name or "N/A").strip() or "N/A",
    ])


def get_data_status(db, user_name: str = None):
    if hasattr(db, "commit"):
        from services.shop_service import ensure_shops_table

        ensure_shops_table(db)
        _create_creators_schema(db)

    daily_filter = "AND COALESCE(s.user_name, t.user_name) = :user_name" if user_name else ""
    params = {"user_name": user_name} if user_name else {}
    rows = db.execute(
        text(f"""
        WITH daily_stats AS (
            SELECT
                t.creator_name,
                CAST(t.report_date AS DATE) AS report_date,
                COUNT(DISTINCT t.video_id) FILTER (WHERE CAST(t.time AS DATE) = CAST(t.report_date AS DATE)) AS new_vids,
                COALESCE(SUM(t.orders), 0) AS new_orders,
                COALESCE(MAX(s.user_name), MAX(t.user_name), 'N/A') AS user_name,
                COALESCE(t.shop_name, '') AS shop_name,
                COALESCE(MAX(s.status), 'active') AS shop_status,
                COALESCE(MAX(c.status), 'active') AS creator_status
            FROM tiktok_videos t
            LEFT JOIN shops s ON s.shop_name = t.shop_name
            LEFT JOIN creator_statuses c
              ON c.user_name = COALESCE(s.user_name, t.user_name)
             AND c.shop_name = t.shop_name
             AND c.creator_name = t.creator_name
            WHERE t.creator_name IS NOT NULL
              AND t.creator_name <> ''
              AND t.report_date IS NOT NULL
              AND t.shop_name IS NOT NULL
              AND t.shop_name <> ''
              {daily_filter}
            GROUP BY COALESCE(t.shop_name, ''), t.creator_name, CAST(t.report_date AS DATE)
        )
        SELECT
            d.creator_name,
            d.report_date,
            MAX(NULLIF(status.date_range_text, '')) AS date_range_text,
            d.new_vids,
            d.new_orders,
            d.user_name,
            d.shop_name,
            d.shop_status,
            d.creator_status,
            true AS imported
        FROM daily_stats d
        LEFT JOIN creator_upload_status status
            ON d.creator_name = status.creator_name
           AND d.report_date = CAST(status.report_date AS DATE)
           AND COALESCE(d.user_name, '') = COALESCE(status.user_name, '')
           AND COALESCE(d.shop_name, '') = COALESCE(status.shop_name, '')
        GROUP BY d.creator_name, d.report_date, d.new_vids, d.new_orders, d.user_name, d.shop_name, d.shop_status, d.creator_status
        ORDER BY d.user_name, d.shop_name, d.creator_name, d.report_date;
    """)
    , params).fetchall()

    creators_info = {}
    creator_names = set()
    dates = sorted({r[1].isoformat() for r in rows})
    matrix = {}
    shop_info = {}
    shop_matrix = {}

    for creator_name, report_date, r_text, vids, orders, user_name, shop_name, shop_status, creator_status, imported in rows:
        row_key = _status_row_key(shop_name, creator_name)
        creator_names.add(creator_name)
        creators_info[row_key] = {
            "seller": user_name or "N/A",
            "shop": shop_name or "N/A",
            "creator_name": creator_name or "N/A",
            "shop_status": shop_status or "active",
            "creator_status": creator_status or "active",
        }
        matrix.setdefault(row_key, {})[report_date.isoformat()] = {
            "range": r_text or None,
            "vids": vids,
            "orders": int(orders),
            "imported": imported,
        }
        shop_key = shop_name or "N/A"
        shop_info[shop_key] = {
            "seller": user_name or "N/A",
            "shop": shop_key,
            "shop_status": shop_status or "active",
        }
        shop_cell = shop_matrix.setdefault(shop_key, {}).setdefault(report_date.isoformat(), {
            "range": r_text or None,
            "vids": 0,
            "orders": 0,
            "imported": False,
        })
        shop_cell["vids"] += int(vids or 0)
        shop_cell["orders"] += int(orders or 0)
        shop_cell["imported"] = bool(shop_cell["imported"] or imported)
        if not shop_cell.get("range") and r_text:
            shop_cell["range"] = r_text

    return {
        "dates": dates,
        "creators": sorted(c for c in creator_names if c),
        "status_rows": sorted(creators_info.keys(), key=lambda key: (
            creators_info[key]["seller"],
            creators_info[key]["shop"],
            creators_info[key]["creator_name"],
        )),
        "creators_info": creators_info,
        "matrix": {"ALL": matrix},
        "shop_status_rows": sorted(shop_info.keys(), key=lambda key: (
            shop_info[key]["seller"],
            shop_info[key]["shop"],
        )),
        "shop_status_info": shop_info,
        "shop_matrix": {"ALL": shop_matrix},
    }


def export_status(db):
    _ensure_upload_status_schema(db)
    rows = db.execute(
        text("""
        WITH daily_stats AS (
            SELECT
                user_name, COALESCE(shop_name, '') AS shop_name, creator_name, CAST(report_date AS DATE) AS report_date,
                COUNT(DISTINCT video_id) FILTER (WHERE CAST(time AS DATE) = CAST(report_date AS DATE)) as new_vids,
                COALESCE(SUM(orders), 0) as new_orders
            FROM tiktok_videos
            GROUP BY user_name, COALESCE(shop_name, ''), creator_name, CAST(report_date AS DATE)
        )
        SELECT
            d.user_name, d.shop_name, d.creator_name, d.report_date,
            COALESCE(s.date_range_text, ''), d.new_vids, d.new_orders
        FROM daily_stats d
        LEFT JOIN creator_upload_status s
            ON d.creator_name = s.creator_name
           AND d.report_date = CAST(s.report_date AS DATE)
           AND COALESCE(d.user_name, '') = COALESCE(s.user_name, '')
           AND COALESCE(d.shop_name, '') = COALESCE(s.shop_name, '')
    """)
    ).fetchall()

    if not rows:
        raise HTTPException(status_code=404, detail="No data to export")

    data_map = {}
    all_dates = set()
    all_creators = set()

    for u_name, shop_name, c_name, d_date, r_text, vids, orders in rows:
        display_name = f"{c_name} ({shop_name or 'N/A'} / {u_name})"
        d_str = d_date.strftime("%d/%m")
        all_dates.add(d_str)
        all_creators.add(display_name)
        data_map.setdefault(display_name, {})[d_str] = {
            "range": r_text,
            "vids": vids,
            "orders": orders,
        }

    sorted_dates = sorted(list(all_dates))
    sorted_creators = sorted(list(all_creators))

    sheet_time, sheet_vids, sheet_orders = [], [], []
    for c in sorted_creators:
        row_time = {"Creator": c}
        row_vids = {"Creator": c}
        row_orders = {"Creator": c}
        for d in sorted_dates:
            val = data_map.get(c, {}).get(d, {})
            row_time[d] = val.get("range", "")
            row_vids[d] = val.get("vids", 0)
            row_orders[d] = val.get("orders", 0)
        sheet_time.append(row_time)
        sheet_vids.append(row_vids)
        sheet_orders.append(row_orders)

    df_time = pd.DataFrame(sheet_time)
    df_vids = pd.DataFrame(sheet_vids)
    df_orders = pd.DataFrame(sheet_orders)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_time.to_excel(writer, sheet_name="Upload Time", index=False)
        df_vids.to_excel(writer, sheet_name="Videos Posted", index=False)
        df_orders.to_excel(writer, sheet_name="Orders", index=False)
    output.seek(0)

    headers = {"Content-Disposition": 'attachment; filename="database_status.xlsx"'}
    return StreamingResponse(
        output,
        headers=headers,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
