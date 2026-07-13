"""Facade — public API giữ nguyên đường import cũ. Logic đã tách vào services/ai/."""
from services.ai.api import (  # noqa: F401
    get_daily_insights,
    analyze_insight,
    chat_with_ai,
    analyze_product_trend,
)
