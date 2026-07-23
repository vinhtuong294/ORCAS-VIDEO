from typing import Optional

from fastapi import APIRouter, Depends, Query

from database import get_db
from routes.auth import scoped_user_filter, verify_admin, verify_token
from services.cache import cached_json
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
    scoped_user_name = scoped_user_filter(payload, user_name)
    return cached_json(
        ("report_summary", start_date, end_date, scoped_user_name, shop_name, creator_name),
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
