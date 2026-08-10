from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from database import get_db
from routes.auth import require_shop_access, request_scope_cache_key, scoped_user_filter, verify_admin, verify_token, verify_writable
from services.cache import cached_json, clear_cache
from services.rbac_service import record_audit
from services.creator_service import (
    get_creators_list, get_data_status, export_status, rebuild_upload_status,
    list_creators_status, set_creator_status, update_creator_details,
)

router = APIRouter(tags=["creators"])


class CreatorStatusUpdate(BaseModel):
    status: str


class CreatorDetailsUpdate(BaseModel):
    creator_name: str
    shop_name: str
    status: str


@router.get("/creators")
def list_creators(payload=Depends(verify_token), db=Depends(get_db)):
    return get_creators_list(db, user_name=scoped_user_filter(payload))


@router.get("/creators/data-status")
def creators_data_status(payload=Depends(verify_token), db=Depends(get_db)):
    scoped_user_name = scoped_user_filter(payload)
    return cached_json(
        ("creators_data_status", request_scope_cache_key(payload), scoped_user_name or "all"),
        300,
        lambda: get_data_status(db, user_name=scoped_user_name),
    )


@router.get("/creators/export")
def creators_export(_admin=Depends(verify_admin), db=Depends(get_db)):
    return export_status(db)


@router.post("/creators/rebuild-status")
def creators_rebuild_status(_admin=Depends(verify_admin), db=Depends(get_db)):
    result = rebuild_upload_status(db)
    clear_cache()
    return result


@router.get("/creators/status")
def get_creators_status(payload=Depends(verify_token), db=Depends(get_db)):
    scoped_user_name = scoped_user_filter(payload)
    return cached_json(
        ("creators_status", request_scope_cache_key(payload), scoped_user_name or "all"),
        300,
        lambda: list_creators_status(db, user_name=scoped_user_name),
    )


@router.patch("/creators/status")
def patch_creator_status(
    creator_name: str,
    shop_name: str,
    body: CreatorStatusUpdate,
    payload=Depends(verify_writable),
    db=Depends(get_db),
):
    if body.status not in ("active", "die"):
        raise HTTPException(status_code=400, detail="Invalid status")
    try:
        owner = require_shop_access(db, payload, shop_name)
        result = set_creator_status(db, creator_name, body.status, owner, shop_name)
        record_audit(
            db, payload, "status_update", "creator",
            f"{owner}:{shop_name}:{creator_name}", {"status": body.status},
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/creators/details")
def patch_creator_details(
    current_creator_name: str,
    current_shop_name: str,
    body: CreatorDetailsUpdate,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        result = update_creator_details(
            db,
            current_creator_name=current_creator_name,
            current_shop_name=current_shop_name,
            creator_name=body.creator_name,
            shop_name=body.shop_name,
            status=body.status,
        )
        record_audit(
            db,
            payload,
            "update",
            "creator",
            f"{current_shop_name}:{current_creator_name}",
            result,
        )
        return result
    except HTTPException:
        raise
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))
