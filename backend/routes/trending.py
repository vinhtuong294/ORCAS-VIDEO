"""Authenticated Trending View endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from database import get_db
from routes.auth import verify_admin, verify_token
from services.rbac_service import record_audit
from services.trending_service import (
    ChannelAlreadyExistsError,
    add_trending_channel,
    bulk_upsert_trending_channels,
    deactivate_trending_channel,
    get_trending_feed,
    get_trending_video_history,
    initialize_trending_scan,
    list_trending_channels,
    trending_bot_status,
    update_trending_channel,
)


router = APIRouter(prefix="/trending", tags=["trending"])


class TrendingChannelInput(BaseModel):
    group_name: str
    channel_handle: str
    display_name: Optional[str] = None
    is_large: bool = False
    active: bool = True


class TrendingChannelBulkInput(BaseModel):
    items: list[TrendingChannelInput] = Field(min_length=1, max_length=300)


class TrendingScanInput(BaseModel):
    channel_ids: list[int] = Field(default_factory=list, max_length=300)
    scan_all: bool = False


def _model_dict(model: BaseModel) -> dict:
    dump = getattr(model, "model_dump", None)
    return dump() if callable(dump) else model.dict()


@router.get("/feed")
def trending_feed(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    group_name: str = Query("ALL"),
    channel: Optional[str] = Query(None),
    selling_only: bool = Query(True),
    large_only: bool = Query(False),
    search: Optional[str] = Query(None, max_length=200),
    limit: int = Query(100, ge=1, le=250),
    page: Optional[int] = Query(None, ge=1),
    page_size: Optional[int] = Query(None, ge=10, le=100),
    sort_by: str = Query("view_count", max_length=40),
    sort_direction: str = Query("desc", max_length=4),
    window_hours: Optional[int] = Query(None, ge=1, le=168),
    _payload=Depends(verify_token),
    db=Depends(get_db),
):
    try:
        return get_trending_feed(
            db,
            start_date=start_date,
            end_date=end_date,
            group_name=group_name,
            channel=channel,
            selling_only=selling_only,
            large_only=large_only,
            search=search,
            limit=limit,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_direction=sort_direction,
            window_hours=window_hours,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/videos/{video_id}/history")
def trending_video_history(
    video_id: str,
    channel_id: Optional[int] = Query(None, ge=1),
    hours: int = Query(168, ge=0, le=2160),
    _payload=Depends(verify_token),
    db=Depends(get_db),
):
    try:
        return get_trending_video_history(
            db,
            video_id=video_id,
            channel_id=channel_id,
            hours=hours,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/channels")
def trending_channels(
    include_inactive: bool = Query(True),
    _payload=Depends(verify_token),
    db=Depends(get_db),
):
    return {"channels": list_trending_channels(db, include_inactive=include_inactive)}


@router.post("/channels")
def create_trending_channel(
    body: TrendingChannelInput,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        channel = add_trending_channel(
            db,
            **_model_dict(body),
            created_by=payload.get("sub"),
        )
        record_audit(
            db,
            payload,
            "create",
            "trending_channel",
            str(channel["id"]),
            {"channel_handle": channel["channel_handle"], "group_name": channel["group_name"]},
        )
        return channel
    except ChannelAlreadyExistsError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/channels/bulk")
def bulk_create_trending_channels(
    body: TrendingChannelBulkInput,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        channels = bulk_upsert_trending_channels(
            db,
            [_model_dict(item) for item in body.items],
            created_by=payload.get("sub"),
        )
        record_audit(
            db,
            payload,
            "bulk_upsert",
            "trending_channel",
            "bulk",
            {"count": len(channels)},
        )
        return {"status": "success", "channels": channels, "count": len(channels)}
    except ChannelAlreadyExistsError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/channels/{channel_id}")
def edit_trending_channel(
    channel_id: int,
    body: TrendingChannelInput,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        channel = update_trending_channel(db, channel_id, **_model_dict(body))
        record_audit(
            db,
            payload,
            "update",
            "trending_channel",
            str(channel_id),
            {"channel_handle": channel["channel_handle"], "group_name": channel["group_name"]},
        )
        return channel
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/channels/{channel_id}")
def remove_trending_channel(
    channel_id: int,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    try:
        result = deactivate_trending_channel(db, channel_id)
        record_audit(
            db,
            payload,
            "deactivate",
            "trending_channel",
            str(channel_id),
            {},
        )
        return result
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/status")
def trending_status(
    _payload=Depends(verify_token),
    db=Depends(get_db),
):
    return trending_bot_status(db)


@router.post("/scan")
def run_trending_scan(
    body: TrendingScanInput,
    payload=Depends(verify_admin),
    db=Depends(get_db),
):
    max_channels = None if body.scan_all else max(1, len(body.channel_ids) or 24)
    started = initialize_trending_scan(
        reason="manual",
        channel_ids=body.channel_ids,
        max_channels=max_channels,
    )
    record_audit(
        db,
        payload,
        "scan",
        "trending_channel",
        "all" if body.scan_all else "selection",
        {"started": started, "channel_ids": body.channel_ids[:300]},
    )
    return {
        "status": "started" if started else "already_running",
        "started": started,
        "bot": trending_bot_status(db),
    }
