import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from database import get_db
from models.product import ShopCreate
from routes.auth import (
    is_admin,
    request_scope_cache_key,
    require_seller_scope,
    require_shop_access,
    scoped_user_filter,
    verify_admin,
    verify_token,
    verify_writable,
)
from services.cache import cached_json
from services.rbac_service import ensure_seller_record, record_audit
from services.shop_service import (
    add_shop,
    delete_shop,
    delete_shop_day,
    list_shops,
    update_shop_details,
    update_shop_status,
)


class ShopStatusUpdate(BaseModel):
    status: str


class ShopDetailsUpdate(BaseModel):
    shop_name: str
    user_name: str
    status: str

router = APIRouter(tags=["shops"])


@router.get("/shops")
def get_shops(payload=Depends(verify_token), db=Depends(get_db)):
    try:
        scoped_user_name = scoped_user_filter(payload)
        return cached_json(
            ("shops", request_scope_cache_key(payload), scoped_user_name or "all"),
            300,
            lambda: list_shops(db, user_name=scoped_user_name),
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"SQL Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/shops")
def create_shop(shop_data: ShopCreate, payload=Depends(verify_writable), db=Depends(get_db)):
    try:
        existing = db.execute(
            text("SELECT user_name FROM shops WHERE shop_name = :shop_name"),
            {"shop_name": shop_data.shop_name},
        ).fetchone()
        if existing and not is_admin(payload):
            require_shop_access(db, payload, shop_data.shop_name)
        owner = shop_data.user_name if is_admin(payload) else require_seller_scope(payload)
        ensure_seller_record(db, owner)
        result = add_shop(db, shop_data.shop_name, owner, shop_data.status)
        record_audit(
            db, payload, "upsert", "shop", shop_data.shop_name,
            {"owner": owner, "status": shop_data.status},
        )
        return result
    except HTTPException:
        raise
    except DBAPIError as exc:
        db.rollback()
        sqlstate = getattr(exc.orig, "pgcode", None) or getattr(exc.orig, "sqlstate", None)
        if sqlstate == "42501":
            raise HTTPException(status_code=403, detail="You can only modify your own shops")
        logging.exception("Unable to save shop")
        raise HTTPException(status_code=500, detail="Unable to save shop")
    except Exception as e:
        db.rollback()
        logging.exception("Unable to save shop")
        raise HTTPException(status_code=500, detail="Unable to save shop")


@router.delete("/shops")
def remove_shop(shop_name: str, payload=Depends(verify_writable), db=Depends(get_db)):
    try:
        owner = require_shop_access(db, payload, shop_name)
        result = delete_shop(db, shop_name)
        record_audit(db, payload, "delete", "shop", shop_name, {"owner": owner})
        return result
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/shops/delete-day")
def remove_shop_day(shop_name: str, report_date: str, payload=Depends(verify_admin), db=Depends(get_db)):
    result = delete_shop_day(db, shop_name, report_date)
    record_audit(db, payload, "delete", "shop_day", f"{shop_name}:{report_date}")
    return result


@router.patch("/shops/details")
def patch_shop_details(
    current_shop_name: str,
    body: ShopDetailsUpdate,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        ensure_seller_record(db, body.user_name)
        result = update_shop_details(
            db,
            current_shop_name=current_shop_name,
            shop_name=body.shop_name,
            user_name=body.user_name,
            status=body.status,
        )
        record_audit(
            db,
            payload,
            "update",
            "shop",
            current_shop_name,
            result,
        )
        return result
    except HTTPException:
        raise
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        logging.exception("Unable to update shop details")
        raise HTTPException(status_code=500, detail="Unable to update shop details")


@router.patch("/shops/status")
def patch_shop_status(shop_name: str, body: ShopStatusUpdate, payload=Depends(verify_writable), db=Depends(get_db)):
    if body.status not in ("active", "pending", "die"):
        raise HTTPException(status_code=400, detail="Invalid status")
    require_shop_access(db, payload, shop_name)
    result = update_shop_status(db, shop_name, body.status)
    record_audit(db, payload, "status_update", "shop", shop_name, {"status": body.status})
    return result
