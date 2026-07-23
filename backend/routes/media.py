"""Authenticated media resolver and admin crawler ingestion contracts."""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from database import get_db
from routes.auth import (
    require_shop_access,
    scoped_user_filter,
    verify_admin,
    verify_token,
)
from services.media_service import (
    MEDIA_BATCH_MAX_ITEMS,
    MEDIA_RESOLVE_MAX_ITEMS,
    batch_upsert_media_assets,
    normalize_entity_type,
    resolve_media_assets,
)
from services.rbac_service import record_audit


router = APIRouter(prefix="/media", tags=["media"])


class MediaResolveItem(BaseModel):
    entity_type: str
    entity_id: str
    user_name: Optional[str] = None
    shop_name: Optional[str] = None


class MediaResolveRequest(BaseModel):
    items: list[MediaResolveItem]


class MediaAssetUpsertItem(BaseModel):
    user_name: str
    shop_name: str
    entity_type: str
    entity_id: str
    status: str = "ready"
    image_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    main_images: Optional[list[str]] = None
    canonical_url: Optional[str] = None
    video_url: Optional[str] = None
    source: str = "crawler"
    source_video_id: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    display_name: Optional[str] = None


class MediaBatchUpsertRequest(BaseModel):
    items: list[MediaAssetUpsertItem]


def _model_dict(model: BaseModel) -> dict[str, Any]:
    dump = getattr(model, "model_dump", None)
    return dump() if callable(dump) else model.dict()


def _lookup_trimmed_shop_owner(
    db: Any,
    table_name: str,
    shop_name: str,
    requested_user: Optional[str] = None,
) -> Optional[str]:
    """Find a canonical owner while tolerating legacy padded fact values."""

    if table_name not in {"shops", "tiktok_videos"}:
        raise ValueError("Unsupported shop owner source")

    params = {"shop_name": shop_name}
    preferred_user = str(requested_user or "").strip()
    if preferred_user:
        params["requested_user"] = preferred_user
        result = db.execute(text(f"""
            SELECT TRIM(user_name) AS user_name
            FROM {table_name}
            WHERE TRIM(shop_name) = :shop_name
              AND LOWER(TRIM(user_name)) = LOWER(:requested_user)
              AND NULLIF(TRIM(user_name), '') IS NOT NULL
            LIMIT 1
        """), params)
        row = result.mappings().first()
        if row and str(row.get("user_name") or "").strip():
            return str(row["user_name"]).strip()

    result = db.execute(text(f"""
        SELECT TRIM(user_name) AS user_name
        FROM {table_name}
        WHERE TRIM(shop_name) = :shop_name
          AND NULLIF(TRIM(user_name), '') IS NOT NULL
        ORDER BY TRIM(user_name)
        LIMIT 1
    """), {"shop_name": shop_name})
    row = result.mappings().first()
    if not row:
        return None
    return str(row.get("user_name") or "").strip() or None


def _require_media_shop_access(
    db: Any,
    payload: dict[str, Any],
    shop_name: str,
    requested_user: Optional[str] = None,
) -> str:
    """Resolve shop ownership from the dimension, then the source facts."""

    try:
        owner = require_shop_access(db, payload, shop_name)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        # Legacy imports may contain a padded shop name and may not yet have a
        # corresponding shops dimension row. Prefer shops when a trimmed match
        # exists, then accept an owner/shop pair present in the source facts.
        owner = _lookup_trimmed_shop_owner(db, "shops", shop_name, requested_user)
        if owner is None:
            owner = _lookup_trimmed_shop_owner(db, "tiktok_videos", shop_name, requested_user)
        if owner is None:
            raise HTTPException(status_code=404, detail="Shop not found") from exc

        if (payload or {}).get("role") != "admin":
            seller_name = scoped_user_filter(payload)
            if not seller_name or owner.casefold() != seller_name.casefold():
                raise HTTPException(status_code=403, detail="You can only access your own shops")

    return str(owner or "").strip()


def _media_entity_belongs_to_scope(
    db: Any,
    *,
    entity_type: str,
    entity_id: str,
    user_name: str,
    shop_name: str = "",
) -> bool:
    """Authorize crawler use without deriving product artwork from video rows."""

    normalized_type = normalize_entity_type(entity_type)
    params = {
        "entity_id": str(entity_id or "").strip(),
        "user_name": str(user_name or "").strip(),
    }
    where = ["TRIM(user_name) = :user_name"]
    normalized_shop = str(shop_name or "").strip()
    if normalized_shop:
        where.append("TRIM(shop_name) = :shop_name")
        params["shop_name"] = normalized_shop
    if normalized_type == "product":
        where.append(
            "(CAST(product_id AS TEXT) = :entity_id OR TRIM(product) = :entity_id)"
        )
    else:
        where.append("CAST(video_id AS TEXT) = :entity_id")
    row = db.execute(text(f"""
        SELECT 1 AS found
        FROM tiktok_videos
        WHERE {' AND '.join(where)}
        LIMIT 1
    """), params).mappings().first()
    return row is not None


def _scope_resolver_item(db: Any, payload: dict[str, Any], item: MediaResolveItem) -> dict[str, Any]:
    normalized = _model_dict(item)
    requested_user = (normalized.get("user_name") or "").strip() or None
    shop_name = (normalized.get("shop_name") or "").strip() or None
    scoped_user = scoped_user_filter(payload, requested_user)

    if shop_name:
        owner = _require_media_shop_access(db, payload, shop_name, scoped_user)
        if scoped_user and owner.casefold() != scoped_user.casefold():
            status_code = 403 if (payload or {}).get("role") != "admin" else 400
            raise HTTPException(status_code=status_code, detail="user_name does not own shop_name")
        scoped_user = owner

    normalized["user_name"] = scoped_user or ""
    normalized["shop_name"] = shop_name or ""
    if (payload or {}).get("role") != "admin":
        if not normalized["user_name"] or not _media_entity_belongs_to_scope(
            db,
            entity_type=normalized.get("entity_type") or "",
            entity_id=normalized.get("entity_id") or "",
            user_name=normalized["user_name"],
            shop_name=normalized["shop_name"],
        ):
            # Do not reveal whether an arbitrary TikTok entity exists outside
            # the authenticated seller's own fact scope.
            raise HTTPException(status_code=404, detail="Media entity not found")
    return normalized


@router.post("/resolve")
def resolve_media(
    body: MediaResolveRequest,
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    try:
        if len(body.items) > MEDIA_RESOLVE_MAX_ITEMS:
            raise ValueError(f"items must contain at most {MEDIA_RESOLVE_MAX_ITEMS} resolver items")
        scoped_items = [_scope_resolver_item(db, payload, item) for item in body.items]
        return {"assets": resolve_media_assets(db, scoped_items)}
    except HTTPException:
        raise
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        logging.exception("Unable to resolve media assets")
        raise HTTPException(status_code=500, detail="Unable to resolve media assets")


@router.post("/assets/batch-upsert")
def batch_upsert_media(
    body: MediaBatchUpsertRequest,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        if len(body.items) > MEDIA_BATCH_MAX_ITEMS:
            raise ValueError(f"items must contain at most {MEDIA_BATCH_MAX_ITEMS} media assets")
        items = [_model_dict(item) for item in body.items]
        owners: dict[tuple[str, str], str] = {}
        for item in items:
            shop_name = str(item.get("shop_name") or "").strip()
            user_name = str(item.get("user_name") or "").strip()
            owner_key = (shop_name.casefold(), user_name.casefold())
            if owner_key not in owners:
                owners[owner_key] = _require_media_shop_access(db, payload, shop_name, user_name)
            if owners[owner_key].casefold() != user_name.casefold():
                raise HTTPException(status_code=400, detail="user_name does not own shop_name")
            # Persist the canonical owner value returned by the shop dimension
            # so case-only input differences cannot create a parallel scope.
            item["user_name"] = owners[owner_key]
            item["shop_name"] = shop_name
        # Keep asset writes and their audit record in one transaction;
        # record_audit commits only after both have succeeded.
        assets = batch_upsert_media_assets(db, items, commit=False)
        record_audit(
            db,
            payload,
            "batch_upsert",
            "media_assets",
            "crawler_batch",
            {
                "count": len(assets),
                "entity_types": sorted({asset["entity_type"] for asset in assets}),
            },
        )
        return {"count": len(assets), "assets": assets}
    except HTTPException:
        raise
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        logging.exception("Unable to batch upsert media assets")
        raise HTTPException(status_code=500, detail="Unable to batch upsert media assets")
