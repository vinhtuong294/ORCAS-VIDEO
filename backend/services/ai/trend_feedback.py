"""Persistence for trend keyword feedback from operators."""

from __future__ import annotations

import json

from sqlalchemy import text


__all__ = ["save_trend_feedback"]


def _ensure_feedback_table(db):
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS ai_trend_feedback (
            id SERIAL PRIMARY KEY,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            feedback TEXT NOT NULL,
            product TEXT,
            product_id TEXT,
            shop_name TEXT,
            user_name TEXT,
            matched_keywords TEXT,
            note TEXT
        )
    """))


def save_trend_feedback(db, payload):
    feedback = str(payload.get("feedback") or "").strip().lower()
    if feedback not in {"correct", "wrong", "useful", "not_useful"}:
        raise ValueError("feedback must be one of: correct, wrong, useful, not_useful")

    _ensure_feedback_table(db)
    db.execute(
        text("""
            INSERT INTO ai_trend_feedback
                (feedback, product, product_id, shop_name, user_name, matched_keywords, note)
            VALUES
                (:feedback, :product, :product_id, :shop_name, :user_name, :matched_keywords, :note)
        """),
        {
            "feedback": feedback,
            "product": str(payload.get("product") or ""),
            "product_id": str(payload.get("product_id") or ""),
            "shop_name": str(payload.get("shop_name") or ""),
            "user_name": str(payload.get("user_name") or ""),
            "matched_keywords": json.dumps(payload.get("matched_keywords") or [], ensure_ascii=False),
            "note": str(payload.get("note") or ""),
        },
    )
    db.commit()
    return {"ok": True}
