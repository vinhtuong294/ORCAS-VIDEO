import logging
import traceback

from typing import Optional
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Form, Query
from database import get_db
from models.product import DeleteRequest
from routes.auth import require_shop_access, scoped_user_filter, verify_admin, verify_token, verify_writable
from services.rbac_service import record_audit
from services.video_service import (
    check_data_exists,
    import_video_file,
    delete_videos,
    get_original_summary,
    get_original_detail,
)

router = APIRouter(tags=["videos"])


@router.get("/videos/check-exists")
def check_exists(shop_name: str, report_date: str, payload=Depends(verify_token), db=Depends(get_db)):
    require_shop_access(db, payload, shop_name)
    return check_data_exists(db, shop_name, report_date)


@router.post("/videos/import")
def import_videos(
    file: UploadFile = File(...),
    report_date: str = Form(...),
    shop_name: str = Form(...),
    payload=Depends(verify_writable),
    db=Depends(get_db),
):
    logging.info(f"--- IMPORTING DATA FOR DATE: {report_date} ---")
    try:
        require_shop_access(db, payload, shop_name)
        result = import_video_file(db, file, report_date, shop_name)
        record_audit(
            db, payload, "import", "shop_data", f"{shop_name}:{report_date}",
            {"rows": result.get("rows", 0)},
        )
        return result
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"--- DATABASE ERROR: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/videos/delete")
def delete_video_data(req: DeleteRequest, payload=Depends(verify_admin), db=Depends(get_db)):
    try:
        result = delete_videos(db, req.creator_name, req.report_date)
        record_audit(
            db, payload, "delete", "creator_data", f"{req.creator_name}:{req.report_date}",
        )
        return result
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/videos/original-summary")
def original_summary(
    creator_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    try:
        return get_original_summary(db, creator_name, shop_name, scoped_user_filter(payload, user_name, db), start_date, end_date)
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"Error in original-summary: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.get("/videos/original-detail")
def original_detail(
    creator_name: Optional[str] = Query(None),
    shop_name: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    try:
        return get_original_detail(db, creator_name, shop_name, scoped_user_filter(payload, user_name, db), start_date, end_date, search)
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"Error in original-detail: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal Server Error")
