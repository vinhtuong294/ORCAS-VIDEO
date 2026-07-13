from datetime import datetime
from fastapi import HTTPException
from sqlalchemy import text


def _bust_cache(recompute_predict=False):
    """Xoá cache AI/predict để dashboard phản ánh ngay khi data thay đổi."""
    try:
        if recompute_predict:
            from services.prediction_store import invalidate_prediction_data
            invalidate_prediction_data(reason="shop_video_data_changed")
        else:
            from services.cache import clear_cache
            clear_cache()
    except Exception:
        pass


def ensure_shops_table(db):
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS shops (
            shop_name TEXT PRIMARY KEY,
            user_name TEXT NOT NULL
        )
    """))
    db.execute(text("""
        ALTER TABLE shops ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active'
    """))
    db.execute(text("""
        ALTER TABLE shops ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    """))
    db.commit()


def list_shops(db, user_name: str = None):
    ensure_shops_table(db)
    if user_name:
        result = db.execute(
            text("""
                SELECT shop_name, user_name, status, updated_at
                FROM shops
                WHERE user_name = :user_name
                ORDER BY shop_name
            """),
            {"user_name": user_name},
        ).fetchall()
    else:
        result = db.execute(text("SELECT shop_name, user_name, status, updated_at FROM shops ORDER BY shop_name")).fetchall()
    return {"shops": [{
        "shop_name": r[0],
        "user_name": r[1],
        "status": r[2] or "active",
        "updated_at": r[3].isoformat() if r[3] else None,
    } for r in result]}


def user_can_access_shop(db, shop_name: str, user_name: str) -> bool:
    ensure_shops_table(db)
    row = db.execute(
        text("SELECT 1 FROM shops WHERE shop_name = :shop_name AND user_name = :user_name LIMIT 1"),
        {"shop_name": shop_name, "user_name": user_name},
    ).fetchone()
    return bool(row)


def add_shop(db, shop_name: str, user_name: str, status: str = "active"):
    ensure_shops_table(db)
    db.execute(
        text("""
            INSERT INTO shops (shop_name, user_name, status)
            VALUES (:shop_name, :user_name, :status)
            ON CONFLICT (shop_name) DO UPDATE SET
                user_name = EXCLUDED.user_name,
                status = EXCLUDED.status,
                updated_at = NOW()
        """),
        {"shop_name": shop_name, "user_name": user_name, "status": status},
    )
    db.commit()
    _bust_cache()
    return {"status": "success", "message": f"Shop {shop_name} assigned"}


def update_shop_status(db, shop_name: str, status: str):
    result = db.execute(
        text("UPDATE shops SET status = :status, updated_at = NOW() WHERE shop_name = :shop_name"),
        {"shop_name": shop_name, "status": status},
    )
    db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Shop not found")
    _bust_cache()
    return {"status": "success"}


def update_shop_details(db, current_shop_name: str, shop_name: str, user_name: str, status: str):
    ensure_shops_table(db)
    current_shop_name = str(current_shop_name or "").strip()
    shop_name = str(shop_name or "").strip()
    user_name = str(user_name or "").strip()
    if not current_shop_name or not shop_name or not user_name:
        raise ValueError("Shop name and seller are required")
    if status not in {"active", "pending", "die"}:
        raise ValueError("Invalid status")

    existing = db.execute(
        text("SELECT 1 FROM shops WHERE shop_name = :shop_name"),
        {"shop_name": current_shop_name},
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Shop not found")
    conflict = db.execute(
        text("SELECT 1 FROM shops WHERE shop_name = :shop_name AND shop_name <> :current_shop_name"),
        {"shop_name": shop_name, "current_shop_name": current_shop_name},
    ).fetchone()
    if conflict:
        raise ValueError("Shop name already exists")

    db.execute(text("""
        UPDATE shops
        SET shop_name = :shop_name,
            user_name = :user_name,
            status = :status,
            updated_at = NOW()
        WHERE shop_name = :current_shop_name
    """), {
        "shop_name": shop_name,
        "user_name": user_name,
        "status": status,
        "current_shop_name": current_shop_name,
    })
    for table_name in ("tiktok_videos", "creator_upload_status", "prediction_results"):
        db.execute(text(f"""
            UPDATE {table_name}
            SET shop_name = :shop_name, user_name = :user_name
            WHERE shop_name = :current_shop_name
        """), {
            "shop_name": shop_name,
            "user_name": user_name,
            "current_shop_name": current_shop_name,
        })
    db.execute(text("""
        UPDATE creator_statuses
        SET user_name = :user_name, updated_at = NOW()
        WHERE shop_name = :shop_name
    """), {"user_name": user_name, "shop_name": shop_name})
    db.commit()
    _bust_cache(recompute_predict=True)
    return {
        "status": "success",
        "shop_name": shop_name,
        "user_name": user_name,
        "shop_status": status,
    }


def delete_shop(db, shop_name: str):
    # Xoá toàn bộ DATA của shop (mọi ngày) rồi mới xoá shop -> predict/orders/videos biến mất theo.
    vids = db.execute(
        text("DELETE FROM tiktok_videos WHERE shop_name = :shop_name"),
        {"shop_name": shop_name},
    )
    db.execute(
        text("DELETE FROM creator_upload_status WHERE shop_name = :shop_name"),
        {"shop_name": shop_name},
    )
    result = db.execute(
        text("DELETE FROM shops WHERE shop_name = :shop_name"),
        {"shop_name": shop_name},
    )
    db.commit()
    # 404 chỉ khi không có gì để xoá (cả shop lẫn data đều không có).
    if result.rowcount == 0 and vids.rowcount == 0:
        raise HTTPException(status_code=404, detail="Shop not found")
    _bust_cache(recompute_predict=True)
    return {
        "status": "success",
        "message": f"Đã xoá shop {shop_name} và {vids.rowcount} dòng video.",
    }


def delete_shop_day(db, shop_name: str, report_date: str):
    report_date_obj = datetime.strptime(report_date, "%Y-%m-%d").date()

    # N/A means NULL or empty in DB
    if shop_name == "N/A":
        shop_condition = "(shop_name IS NULL OR shop_name = '')"
        params = {"report_date": report_date_obj}
    else:
        shop_condition = "shop_name = :shop_name"
        params = {"shop_name": shop_name, "report_date": report_date_obj}

    db.execute(
        text(f"""
            DELETE FROM tiktok_videos
            WHERE {shop_condition} AND CAST(report_date AS DATE) = :report_date
        """),
        params,
    )
    db.execute(
        text(f"""
            DELETE FROM creator_upload_status
            WHERE {shop_condition} AND CAST(report_date AS DATE) = :report_date
        """),
        params,
    )
    db.commit()
    _bust_cache(recompute_predict=True)
    return {"status": "success"}
