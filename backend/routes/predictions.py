import pandas as pd
import os

from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import bindparam, text
from database import get_db
from models.product import ProductDecision, PredictionResponse
from routes.auth import request_scope_cache_key, scoped_user_filter, verify_admin, verify_token
from services.cache import cached_json
from services.prediction_store import (
    get_stored_predictions,
    invalidate_prediction_data,
    prediction_status,
)
from services.prediction_service import run_prediction
from services.video_service import _ensure_video_columns

router = APIRouter(tags=["predictions"])
PREDICT_CACHE_TTL_SECONDS = int(os.getenv("PREDICT_CACHE_TTL_SECONDS", "3600"))

# Đảm bảo 4 cột model tồn tại — chạy 1 lần / process (idempotent).
_columns_ready = False


@router.get("/predict/by-creator", response_model=PredictionResponse)
def predict_by_creator(
    creator_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    request_date: str = None,
    start_date: Optional[str] = Query(None, description="Observation window start (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="Observation window end = decision date T (YYYY-MM-DD)"),
    include_dormant: bool = Query(False, description="True = hiện cả video cũ đã nguội (dormant)"),
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    global _columns_ready
    if not _columns_ready:
        _ensure_video_columns(db)
        _columns_ready = True
    scoped_user_name = scoped_user_filter(payload, user_name, db)
    if not any((request_date, start_date, end_date)):
        return get_stored_predictions(
            db,
            creator_name=creator_name,
            shop_name=shop_name,
            user_name=scoped_user_name,
            include_dormant=include_dormant,
        )
    return cached_json(
        ("predict_by_creator", request_scope_cache_key(payload), creator_name, shop_name, scoped_user_name, request_date, start_date, end_date, include_dormant),
        PREDICT_CACHE_TTL_SECONDS,
        lambda: _predict_by_creator(
            creator_name,
            shop_name,
            scoped_user_name,
            request_date,
            start_date,
            end_date,
            include_dormant,
            db,
        ),
    )


@router.get("/predict/status")
def get_predict_status(_payload=Depends(verify_token), db=Depends(get_db)):
    return prediction_status(db)


@router.post("/predict/refresh")
def refresh_predict_snapshot(_admin=Depends(verify_admin), db=Depends(get_db)):
    invalidate_prediction_data(reason="manual_refresh", clear_shared_cache=False)
    return prediction_status(db)


def _predict_by_creator(creator_name, shop_name, user_name, request_date, start_date, end_date, include_dormant, db):
    base_query = """
        SELECT user_name, shop_name, creator_name, creator_id, product, product_id, video_id, time,
               vv, likes, comments, shares, new_followers, v_to_l_clicks,
               product_impressions, product_clicks, unique_customers,
               orders, video_items_sold, video_sku_orders,
               click_through_rate, v_to_l_rate, video_finish_rate,
               click_to_order_rate, ctor_sku_rate, diagnosis, report_date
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
    # Khoảng quan sát Từ–Đến: chỉ lấy snapshot trong [start_date, end_date].
    # Thu hẹp cửa sổ -> mọi số liệu/feature phản ánh đúng khoảng đã chọn, thay vì
    # cộng dồn từ đầu dữ liệu. Quyết định tính tới end_date (mốc T).
    if start_date:
        where_clauses.append("CAST(report_date AS DATE) >= :start_date")
        params["start_date"] = start_date
    if end_date:
        where_clauses.append("CAST(report_date AS DATE) <= :end_date")
        params["end_date"] = end_date

    if where_clauses:
        base_query += " WHERE " + " AND ".join(where_clauses)

    query = text(base_query)
    if "user_list" in params:
        query = query.bindparams(bindparam("user_list", expanding=True))

    df = pd.read_sql(query, db.connection(), params=params)

    if df.empty:
        return {"results": []}

    df["product"] = df["product"].fillna("Unknown Product")
    # Mốc quyết định T = cuối khoảng (end_date); fallback request_date (chế độ cũ).
    as_of = end_date or request_date
    result_df = run_prediction(df, target_date=as_of)

    if result_df.empty:
        return {"results": []}

    # Cổng lọc độ tươi: mặc định ẩn video cũ đã nguội (dormant).
    if not include_dormant and "activity_state" in result_df.columns:
        result_df = result_df[result_df["activity_state"] != "dormant"]
        if result_df.empty:
            return {"results": []}

    # "Đã dừng đẩy" luôn xếp cuối danh sách (giữ thứ tự gốc cho phần còn lại).
    if "final_decision" in result_df.columns:
        result_df = result_df.assign(
            _ord=(result_df["final_decision"] == "STOPPED_PUSHING").astype(int)
        ).sort_values("_ord", kind="stable").drop(columns="_ord")

    return {
        "results": [
            ProductDecision(
                user_name=row.get("user_name") or "Unknown",
                shop_name=row.get("shop_name") or "Unknown",
                creator_name=row.get("creator_name") or "Unknown",
                product=str(row["product"]),
                avg_prob_push=float(row.get("avg_prob_push") or 0),
                last_report_date=str(row["last_report_date"]),
                days_observed=int(row.get("days_observed") or 0),
                total_videos=int(row.get("total_videos") or 0),
                total_items_sold=int(row.get("total_items_sold") or 0),
                avg_vv=float(row.get("avg_vv") or 0),
                final_decision=row.get("final_decision", "PENDING"),
                product_id=str(row.get("product_id") or ""),
                score=float(row.get("score") or 0),
                confidence=row.get("confidence") or "low",
                ctr=float(row.get("ctr") or 0),
                ctor=float(row.get("ctor") or 0),
                best_video_vv=int(row.get("best_video_vv") or 0),
                bottleneck_stage=row.get("bottleneck_stage") or "",
                reason=row.get("reason") or "",
                activity_state=row.get("activity_state") or "active",
                is_revived=bool(row.get("is_revived") or False),
                recent_vv=float(row.get("recent_vv") or 0),
                recent_sold=float(row.get("recent_sold") or 0),
                spike_adjusted=bool(row.get("spike_adjusted") or False),
            ).model_dump()
            for _, row in result_df.iterrows()
        ]
    }
