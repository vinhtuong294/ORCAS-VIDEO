from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query

from database import get_db
from routes.auth import request_scope_cache_key, scoped_user_filter, verify_admin, verify_token
from services.cache import cached_json
from services.entity_analytics import get_entity_analytics
from services.report_service import export_report_excel, get_report_summary


router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary")
def report_summary(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    creator_name: Optional[str] = Query(None),
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    scoped_user_name = scoped_user_filter(payload, user_name, db)
    return cached_json(
        ("report_summary", request_scope_cache_key(payload), start_date, end_date, scoped_user_name, shop_name, creator_name),
        180,
        lambda: get_report_summary(
            db,
            start_date=start_date,
            end_date=end_date,
            user_name=scoped_user_name,
            shop_name=shop_name,
            creator_name=creator_name,
        ),
    )


@router.get("/entity-analytics")
def entity_analytics(
    entity_type: Literal["product", "video"] = Query(...),
    entity_id: Optional[str] = Query(None),
    entity_name: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    range_mode: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    creator_name: Optional[str] = Query(None),
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    scoped_user_name = scoped_user_filter(payload, user_name, db)
    normalized_entity_id = (entity_id or "").strip() or None
    normalized_entity_name = (entity_name or "").strip() or None
    normalized_range_mode = (range_mode or "").strip().lower() or None
    normalized_shop_name = (shop_name or "").strip() or None
    normalized_creator_name = (
        (creator_name or "").strip() or None
        if entity_type == "video"
        else None
    )
    return cached_json(
        (
            "entity_analytics_v4",
            request_scope_cache_key(payload),
            entity_type,
            normalized_entity_id,
            normalized_entity_name,
            start_date,
            end_date,
            normalized_range_mode,
            scoped_user_name,
            normalized_shop_name,
            normalized_creator_name,
        ),
        180,
        lambda: get_entity_analytics(
            db,
            entity_type=entity_type,
            entity_id=normalized_entity_id,
            entity_name=normalized_entity_name,
            start_date=start_date,
            end_date=end_date,
            range_mode=normalized_range_mode,
            user_name=scoped_user_name,
            shop_name=normalized_shop_name,
            creator_name=normalized_creator_name,
        ),
    )


@router.get("/export")
def report_export(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    creator_name: Optional[str] = Query(None),
    _payload=Depends(verify_admin),
    db=Depends(get_db),
):
    return export_report_excel(
        db,
        start_date=start_date,
        end_date=end_date,
        user_name=user_name,
        shop_name=shop_name,
        creator_name=creator_name,
    )
