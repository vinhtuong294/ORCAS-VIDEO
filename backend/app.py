import os
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from database import SessionLocal, engine
from routes.videos import router as videos_router
from routes.creators import router as creators_router
from routes.predictions import router as predictions_router
from services.cache import cache_stats
from services.media_service import crawler_safety_status
from services.media_warmup import initialize_media_warmup, media_warmup_status, stop_media_warmup
from services.prediction_store import ensure_prediction_schema, initialize_prediction_refresh, prediction_status
from services.rbac_service import ADMIN_SCOPE, ensure_rbac_schema, set_database_scope
from services.trending_service import (
    ensure_trending_schema,
    initialize_trending_bot,
    stop_trending_bot,
    trending_bot_status,
)
from routes.shops import router as shops_router
from routes.auth import router as auth_router
from routes.tiktok import router as tiktok_router
from routes.ai import router as ai_router
from routes.alerts import router as alerts_router
from routes.reports import router as reports_router
from routes.media import router as media_router
from routes.trending import router as trending_router


@asynccontextmanager
async def lifespan(_app):
    with SessionLocal() as db:
        set_database_scope(db, ADMIN_SCOPE)
        ensure_prediction_schema(db)
        ensure_rbac_schema(db)
        ensure_trending_schema(db)
    warm_on_start = os.getenv("PREDICT_WARM_CACHE_ON_START", "1").strip().lower()
    if warm_on_start not in {"0", "false", "no", "off"}:
        initialize_prediction_refresh()
    media_warm_on_start = os.getenv("MEDIA_WARM_CACHE_ON_START", "1").strip().lower()
    if media_warm_on_start not in {"0", "false", "no", "off"}:
        initialize_media_warmup()
    initialize_trending_bot()
    try:
        yield
    finally:
        stop_trending_bot()
        stop_media_warmup()


app = FastAPI(title="TikTok Video Push Decision API", lifespan=lifespan)


@app.middleware("http")
async def add_process_time_header(request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.1f}"
    slow_ms = float(os.getenv("SLOW_REQUEST_MS", "5000"))
    if elapsed_ms >= slow_ms:
        logging.warning("Slow request: %s %s %.1fms", request.method, request.url.path, elapsed_ms)
    return response


@app.get("/healthz")
def healthz():
    with engine.connect() as conn:
        database = conn.execute(text("SELECT current_database()" )).scalar()
    with SessionLocal() as db:
        set_database_scope(db, ADMIN_SCOPE)
        predict = prediction_status(db)
        trending = trending_bot_status(db)
    predict.pop("error", None)
    return {
        "status": "ok",
        "database": database,
        "predict": predict,
        "cache": cache_stats(),
        "media_warmup": media_warmup_status(),
        "crawler_safety": crawler_safety_status(),
        "trending": trending,
    }


cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173").split(",")
    if origin.strip()
]
cors_origin_regex = os.getenv("CORS_ORIGIN_REGEX", "").strip() or None

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(videos_router)
app.include_router(creators_router)
app.include_router(predictions_router)
app.include_router(shops_router)
app.include_router(auth_router)
app.include_router(tiktok_router)
app.include_router(ai_router)
app.include_router(alerts_router)
app.include_router(reports_router)
app.include_router(media_router)
app.include_router(trending_router)
