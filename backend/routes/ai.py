import json
from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database import get_db
from routes.auth import require_shop_access, request_scope_cache_key, scoped_user_filter, verify_admin, verify_token, verify_writable
from services.cache import cached_json, clear_cache
from services.ai_service import analyze_insight, chat_with_ai, get_daily_insights, analyze_product_trend
from services.ai.trend_feedback import save_trend_feedback
from services.ai.trend_knowledge import enrich_trend_knowledge_batch


router = APIRouter(prefix="/ai", tags=["ai"], dependencies=[Depends(verify_token)])

# Ổn định theo NGÀY: key kèm ngày + TTL 24h. Trong ngày bấm bao nhiêu lần cũng
# ra CÙNG kết quả (và chỉ chạy nặng 1 lần đầu); qua ngày mới sinh lại.
_DAY_TTL = 24 * 60 * 60
_DAILY_INSIGHTS_CACHE_VERSION = "verified-video-orders-v3"
_TREND_KEYWORD_CACHE_VERSION = "trend-keyword-v4"
_CHAT_CACHE_VERSION = "chat-readonly-tools-v5"


class AnalyzeRequest(BaseModel):
    insight_id: Optional[str] = None
    insight: Optional[Dict[str, Any]] = None


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    prev_context: Optional[str] = None


class TrendRequest(BaseModel):
    product: Optional[str] = None
    product_id: Optional[str] = None
    shop_name: Optional[str] = None
    user_name: Optional[str] = None


class TrendFeedbackRequest(BaseModel):
    feedback: str
    product: Optional[str] = None
    product_id: Optional[str] = None
    shop_name: Optional[str] = None
    user_name: Optional[str] = None
    matched_keywords: Optional[list] = None
    note: Optional[str] = None


class TrendKnowledgeEnrichRequest(BaseModel):
    limit: int = 50
    scan_rows: int = 1000
    offset: int = 0
    force: bool = False
    use_ai: bool = False


@router.get("/insights/daily")
def daily_insights(period: str = "weekly", payload=Depends(verify_token), db=Depends(get_db)):
    period = "daily" if str(period).lower() == "daily" else "weekly"
    scoped_user_name = scoped_user_filter(payload)
    try:
        key = (
            "ai_daily_insights",
            _DAILY_INSIGHTS_CACHE_VERSION,
            request_scope_cache_key(payload),
            scoped_user_name or "all",
            period,
            date.today().isoformat(),
        )
        return cached_json(
            key,
            _DAY_TTL,
            lambda: get_daily_insights(db, period=period, user_name=scoped_user_name),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/analyze")
def analyze(req: AnalyzeRequest, payload=Depends(verify_token), db=Depends(get_db)):
    try:
        insight = req.insight or {"id": req.insight_id}
        item = insight.get("item") if isinstance(insight, dict) else None
        if isinstance(item, dict):
            if item.get("shop_name"):
                require_shop_access(db, payload, item["shop_name"])
            scoped_user_filter(payload, item.get("user_name"), db)
        # Cùng 1 mục trong cùng 1 ngày -> trả lại đúng câu đã sinh (không đổi mỗi lần ấn).
        key = (
            "ai_analyze",
            request_scope_cache_key(payload),
            scoped_user_filter(payload) or "all",
            date.today().isoformat(),
            json.dumps(insight, sort_keys=True, ensure_ascii=False, default=str),
        )
        return cached_json(key, _DAY_TTL, lambda: analyze_insight(db, insight))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/analyze-product-trend")
def analyze_product_trend_route(req: TrendRequest, payload=Depends(verify_token), db=Depends(get_db)):
    """Phân tích TÊN sản phẩm để giải thích vì sao đang trend. Không truyền product
    -> tự lấy sản phẩm hot nhất (cho chip AI Partner). Ổn định theo ngày (cache 24h)."""
    try:
        scoped_user_name = scoped_user_filter(payload, req.user_name, db)
        if req.shop_name:
            require_shop_access(db, payload, req.shop_name)
        key = (
            "ai_product_trend",
            _TREND_KEYWORD_CACHE_VERSION,
            date.today().isoformat(),
            req.product_id or req.product or "__top__",
            req.shop_name or "",
            request_scope_cache_key(payload),
            scoped_user_name or "",
        )
        return cached_json(
            key, _DAY_TTL,
            lambda: analyze_product_trend(
                db, product=req.product, product_id=req.product_id,
                shop_name=req.shop_name, user_name=scoped_user_name,
            ),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/trend-feedback")
def trend_feedback(req: TrendFeedbackRequest, payload=Depends(verify_writable), db=Depends(get_db)):
    try:
        scoped_user_name = scoped_user_filter(payload, req.user_name, db)
        if req.shop_name:
            require_shop_access(db, payload, req.shop_name)
        data = req.model_dump()
        data["user_name"] = scoped_user_name
        return save_trend_feedback(db, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/trend-knowledge/enrich")
def trend_knowledge_enrich(req: TrendKnowledgeEnrichRequest, _admin=Depends(verify_admin), db=Depends(get_db)):
    """Batch-enrich product trend knowledge so live analysis can reuse it."""
    try:
        result = enrich_trend_knowledge_batch(
            db,
            limit=req.limit,
            scan_rows=req.scan_rows,
            offset=req.offset,
            force=req.force,
            use_ai=req.use_ai,
        )
        clear_cache()
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/chat")
def chat(req: ChatRequest, payload=Depends(verify_token), db=Depends(get_db)):
    message      = req.message.strip()
    session_id   = (req.session_id or "").strip() or None
    prev_context = (req.prev_context or "").strip() or None
    if not message:
        raise HTTPException(status_code=400, detail="Message is required")
    try:
        return chat_with_ai(
            db,
            message,
            session_id=session_id,
            prev_context=prev_context,
            user_name=scoped_user_filter(payload),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
