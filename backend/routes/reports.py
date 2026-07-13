from typing import Optional

from fastapi import APIRouter, Depends, Query

from database import get_db
from routes.auth import verify_admin
from services.cache import cached_json
from services.report_service import export_report_excel, get_report_summary


router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(verify_admin)])


@router.get("/summary")
def report_summary(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    creator_name: Optional[str] = Query(None),
    db=Depends(get_db),
):
    return cached_json(
        ("report_summary", start_date, end_date, user_name, shop_name, creator_name),
        180,
        lambda: get_report_summary(
            db,
            start_date=start_date,
            end_date=end_date,
            user_name=user_name,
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
