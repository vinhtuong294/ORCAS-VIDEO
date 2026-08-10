import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from database import SessionLocal, get_db
from routes.auth import is_lead, request_scope_cache_key, scoped_user_filter, verify_token, verify_writable
from services.cache import cached_json
from services.anomaly_service import detect_anomalies, CONFIG, _DETECTORS
from services.rbac_service import (
    ADMIN_SCOPE,
    list_alert_events,
    persist_alert_events,
    record_audit,
    set_alert_event_status,
    set_database_scope,
)


router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertStateRequest(BaseModel):
    alert_key: str
    seller_name: Optional[str] = None
    note: Optional[str] = None


class AlertStatusRequest(AlertStateRequest):
    status: str


def _detect_alerts_in_new_session(**filters):
    with SessionLocal() as db:
        set_database_scope(db, ADMIN_SCOPE)
        return detect_anomalies(db, **filters)


@router.get("")
def get_alerts(
    user_name: Optional[str] = Query(None, description="Comma-separated seller list"),
    shop_name: Optional[str] = Query(None),
    creator_name: Optional[str] = Query(None),
    types: Optional[str] = Query(None, description="Comma-separated detector names"),
    min_severity: Optional[str] = Query(None, description="low | medium | high"),
    payload=Depends(verify_token),
    db=Depends(get_db),
):
    type_list = [t.strip() for t in types.split(",")] if types else None
    scoped_user_name = scoped_user_filter(payload, user_name, db)
    try:
        filters = {
            "user_name": scoped_user_name,
            "shop_name": shop_name,
            "creator_name": creator_name,
            "types": type_list,
            "min_severity": min_severity,
        }
        result = cached_json(
            ("alerts", request_scope_cache_key(payload), scoped_user_name, shop_name, creator_name, tuple(type_list or []), min_severity),
            300,
            lambda: detect_anomalies(db, **filters),
            stale_while_revalidate=not is_lead(payload),
            background_factory=None if is_lead(payload) else lambda: _detect_alerts_in_new_session(**filters),
        )
        if not is_lead(payload):
            persist_alert_events(db, result.get("alerts") or [], fallback_seller=payload.get("seller_name"))
        seller_names = [value.strip() for value in (scoped_user_name or "").split(",") if value.strip()]
        alerts = list_alert_events(
            db,
            seller_names=seller_names,
            shop_name=shop_name,
            creator_name=creator_name,
            types=type_list,
        )
        if min_severity:
            severity_rank = {"low": 1, "medium": 2, "high": 3}
            floor = severity_rank.get(min_severity, 0)
            alerts = [alert for alert in alerts if severity_rank.get(alert.get("severity"), 0) >= floor]

        by_severity = {}
        by_type = {}
        by_status = {}
        for alert in alerts:
            severity = alert.get("severity") or "low"
            alert_type = alert.get("type") or "unknown"
            status = alert.get("status") or "active"
            by_severity[severity] = by_severity.get(severity, 0) + 1
            by_type[alert_type] = by_type.get(alert_type, 0) + 1
            by_status[status] = by_status.get(status, 0) + 1
        return {
            **result,
            "alerts": alerts,
            "summary": {
                "total": len(alerts),
                "by_severity": by_severity,
                "by_type": by_type,
                "by_status": by_status,
            },
            "dismissed_keys": [
                alert["alert_key"] for alert in alerts if alert.get("status") == "dismissed"
            ],
        }
    except Exception:
        logging.exception("alerts endpoint failed")
        raise HTTPException(status_code=500, detail="Không tải được cảnh báo. Vui lòng thử lại.")


@router.get("/types")
def list_alert_types(_payload=Depends(verify_token)):
    """Expose the available detectors and the active threshold config."""
    return {"types": list(_DETECTORS.keys()), "config": CONFIG}


@router.post("/state")
def update_alert_state(body: AlertStatusRequest, payload=Depends(verify_writable), db=Depends(get_db)):
    alert_key = body.alert_key.strip()
    if not alert_key or len(alert_key) > 1000:
        raise HTTPException(status_code=400, detail="Invalid alert key")
    try:
        result = set_alert_event_status(
            db,
            payload,
            alert_key,
            body.status.strip().lower(),
            seller_name=(body.seller_name or "").strip() or None,
            note=body.note,
        )
        record_audit(
            db,
            payload,
            f"alert_{result['status']}",
            "alert",
            alert_key,
            {
                "seller_name": result["seller_name"],
                "note": result.get("handling_note"),
                "handled_at": result.get("handled_at"),
            },
        )
        return result
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        detail = str(exc)
        raise HTTPException(status_code=404 if detail == "Alert not found" else 400, detail=detail)


@router.post("/dismiss")
def dismiss_alert_route(body: AlertStateRequest, payload=Depends(verify_writable), db=Depends(get_db)):
    alert_key = body.alert_key.strip()
    if not alert_key or len(alert_key) > 1000:
        raise HTTPException(status_code=400, detail="Invalid alert key")
    try:
        result = set_alert_event_status(
            db,
            payload,
            alert_key,
            "dismissed",
            seller_name=(body.seller_name or "").strip() or None,
            note=body.note,
        )
        record_audit(
            db,
            payload,
            "alert_dismissed",
            "alert",
            alert_key,
            {
                "seller_name": result["seller_name"],
                "note": result.get("handling_note"),
                "handled_at": result.get("handled_at"),
            },
        )
        return result
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        detail = str(exc)
        raise HTTPException(status_code=404 if detail == "Alert not found" else 400, detail=detail)


@router.delete("/dismiss")
def restore_alert_route(body: AlertStateRequest, payload=Depends(verify_writable), db=Depends(get_db)):
    alert_key = body.alert_key.strip()
    if not alert_key or len(alert_key) > 1000:
        raise HTTPException(status_code=400, detail="Invalid alert key")
    try:
        result = set_alert_event_status(
            db,
            payload,
            alert_key,
            "active",
            seller_name=(body.seller_name or "").strip() or None,
        )
        record_audit(
            db,
            payload,
            "alert_restored",
            "alert",
            alert_key,
            {"seller_name": result["seller_name"], "deadline_at": result.get("deadline_at")},
        )
        return result
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        detail = str(exc)
        raise HTTPException(status_code=404 if detail == "Alert not found" else 400, detail=detail)
