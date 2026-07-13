"""Product trend knowledge store and catalog enrichment.

This layer turns one-off product-name trend analysis into reusable knowledge:
batch jobs can enrich products, and live analysis can reuse stored labels.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime
from typing import Any

from sqlalchemy import text

from services.ai.providers import _call_ai_json
from services.ai.trend_taxonomy import analyze_us_trend_keywords, trend_keyword_fallback_panel


__all__ = [
    "TREND_KNOWLEDGE_VERSION",
    "build_product_trend_knowledge",
    "enrich_trend_knowledge_batch",
    "lookup_trend_knowledge",
    "merge_trend_keyword_analysis",
    "upsert_trend_knowledge",
]


TREND_KNOWLEDGE_VERSION = "trend-knowledge-v1"


def _json_dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, default=str)


def _json_loads(value: Any, fallback: Any = None) -> Any:
    if value is None:
        return fallback
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return fallback


def _normalize_text(value: str) -> str:
    text_value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    text_value = re.sub(r"\s+", " ", text_value.lower()).strip()
    return text_value


def _product_key(product_name: str) -> str:
    normalized = _normalize_text(product_name)
    normalized = re.sub(r"\s*\(\d+\)\s*$", "", normalized)
    return normalized[:500]


def _clean_product_name(product_name: str) -> str:
    return re.sub(r"\s*\(\d+\)\s*$", "", str(product_name or "")).strip()


def _ensure_trend_knowledge_table(db):
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS ai_product_trend_knowledge (
            id SERIAL PRIMARY KEY,
            product_key TEXT NOT NULL,
            product TEXT NOT NULL,
            product_id TEXT,
            shop_name TEXT,
            user_name TEXT,
            knowledge_version TEXT NOT NULL,
            source TEXT NOT NULL,
            confidence NUMERIC DEFAULT 0,
            final_labels TEXT,
            top_hashtags TEXT,
            stats_json TEXT,
            keyword_analysis TEXT,
            ai_analysis TEXT,
            answer TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """))
    db.execute(text("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_ai_product_trend_knowledge_product_key
        ON ai_product_trend_knowledge (product_key)
    """))
    db.execute(text("""
        CREATE INDEX IF NOT EXISTS ix_ai_product_trend_knowledge_product_id
        ON ai_product_trend_knowledge (product_id)
    """))


def _confidence_label(score: float) -> str:
    if score >= 0.78:
        return "high"
    if score >= 0.55:
        return "medium"
    return "low"


def _keyword_labels(keyword_analysis: dict) -> list[dict]:
    labels = []
    for item in (keyword_analysis or {}).get("matches") or []:
        labels.append({
            "keyword": item.get("keyword"),
            "group": item.get("group"),
            "matched_text": item.get("matched_text"),
            "match_type": item.get("match_type"),
            "source": item.get("source"),
            "overall_score": item.get("overall_score"),
            "confidence_label": item.get("confidence_label"),
        })
    return labels[:12]


def _ranked_matches(matches: list[dict], limit: int = 12) -> list[dict]:
    by_key: dict[str, dict] = {}
    for item in matches:
        if not isinstance(item, dict):
            continue
        key = "|".join([
            _normalize_text(item.get("keyword") or ""),
            _normalize_text(item.get("matched_text") or item.get("matched_keyword") or ""),
        ])
        if not key.strip("|"):
            continue
        old = by_key.get(key)
        old_score = float((old or {}).get("overall_score") or 0)
        new_score = float(item.get("overall_score") or 0)
        if old is None or new_score > old_score:
            by_key[key] = item

    return sorted(
        by_key.values(),
        key=lambda item: (
            float(item.get("overall_score") or 0),
            float(item.get("confidence") or 0),
            int(item.get("priority") or 0),
        ),
        reverse=True,
    )[:limit]


def merge_trend_keyword_analysis(runtime_analysis: dict | None, stored_analysis: dict | None) -> dict:
    """Merge live taxonomy matches with stored catalog knowledge."""
    runtime = runtime_analysis if isinstance(runtime_analysis, dict) else {}
    stored = stored_analysis if isinstance(stored_analysis, dict) else {}
    merged = dict(runtime or stored or {})
    combined = []
    combined.extend(runtime.get("matches") or [])
    combined.extend(stored.get("matches") or [])
    matches = _ranked_matches(combined)
    groups = sorted({str(item.get("group")) for item in matches if item.get("group")})
    best_score = max([float(item.get("overall_score") or 0) for item in matches] or [0.0])

    merged["matches"] = matches
    merged["groups"] = groups
    merged["match_count"] = len(matches)
    merged["best_overall_score"] = round(best_score, 2)
    merged["has_catalog_knowledge"] = bool(stored.get("matches"))
    merged["has_typo_matches"] = any(item.get("match_type") in {"typo", "typo_fuzzy"} for item in matches)
    merged["has_semantic_matches"] = any(item.get("match_type") == "semantic" for item in matches)
    merged["has_supplemental_matches"] = any(item.get("source") == "video_hashtag" for item in matches)
    return merged


def _ai_catalog_prompt(product_name: str, supplemental_terms: list[str], keyword_analysis: dict) -> str:
    schema = (
        '{"labels":[{"keyword":"trend label ngắn",'
        '"group":"US trend group",'
        '"matched_text":"từ/cụm từ trong product name hoặc hashtag",'
        '"confidence":0.0,'
        '"season":"mùa/sự kiện nếu có",'
        '"reason":"vì sao keyword này liên quan trend Mỹ",'
        '"customer_intent":"người mua Mỹ có thể mua vì dịp/sở thích/nhóm nào"}],'
        '"answer":"2 câu tiếng Việt dễ hiểu cho seller",'
        '"new_taxonomy_candidates":["keyword mới nên cân nhắc thêm vào taxonomy nếu có"]}'
    )
    known_groups = [
        "US holiday/seasonal events",
        "family gift moments",
        "religion/Christian faith",
        "outdoor hunting/fishing/camping/national parks",
        "country music/concert/western/rodeo",
        "sports seasons",
        "book lover/BookTok/fandom",
        "cute/coquette/aesthetic",
        "women empowerment/pride/cause awareness",
        "occupation/appreciation niches",
    ]
    context = {
        "product_name": product_name,
        "supplemental_hashtags_only": supplemental_terms[:8],
        "current_taxonomy_result": keyword_analysis,
        "known_group_examples": known_groups,
    }
    return (
        "Bạn là US Trend Catalog Enricher cho sản phẩm POD/apparel/gift. "
        "Chỉ dùng product_name và hashtag tokens đã trích, không dùng caption/hook. "
        "Nếu không thấy tín hiệu trend đủ rõ thì trả labels rỗng. "
        "Nếu có tín hiệu rõ, gán nhãn trend Mỹ theo keyword/cụm từ thực sự xuất hiện hoặc gần nghĩa rõ ràng. "
        "Không bịa brand, người nổi tiếng, sự kiện cụ thể nếu dữ liệu không nêu. "
        "Trả tiếng Việt trong answer, chỉ JSON theo schema:\n"
        + schema
        + "\n\nDỮ LIỆU:\n"
        + json.dumps(context, ensure_ascii=False, default=str)
    )


def _ai_matches(ai_analysis: dict | None) -> list[dict]:
    if not isinstance(ai_analysis, dict):
        return []
    matches = []
    for item in (ai_analysis.get("labels") or [])[:6]:
        if not isinstance(item, dict):
            continue
        keyword = str(item.get("keyword") or "").strip()
        matched_text = str(item.get("matched_text") or keyword).strip()
        group = str(item.get("group") or "US Trend / Catalog AI").strip()
        if not keyword or not matched_text:
            continue
        try:
            confidence = max(0.0, min(1.0, float(item.get("confidence") or 0)))
        except Exception:
            confidence = 0.0
        if confidence < 0.5:
            continue
        matches.append({
            "key": f"catalog_ai_{_normalize_text(keyword).replace(' ', '_')[:60]}",
            "keyword": keyword,
            "matched_text": matched_text,
            "matched_keyword": matched_text,
            "match_type": "ai_inferred",
            "confidence": round(confidence, 2),
            "confidence_label": _confidence_label(confidence),
            "group": group,
            "season": str(item.get("season") or "trend-dependent").strip(),
            "trend_connection": str(item.get("reason") or "").strip(),
            "customer_intent": str(item.get("customer_intent") or "").strip(),
            "priority": int(confidence * 70),
            "source": "catalog_ai",
            "source_weight": 0.72,
            "overall_score": round(confidence * 0.72, 2),
            "freshness_score": 0.65,
            "freshness_label": "AI catalog gợi ý",
            "spelling_note": "",
        })
    return matches


def build_product_trend_knowledge(
    product_name: str,
    *,
    supplemental_terms: list[str] | None = None,
    stats: dict | None = None,
    use_ai: bool = False,
) -> dict:
    """Build a reusable trend knowledge record for one product."""
    clean_name = _clean_product_name(product_name)
    supplemental_terms = [str(term or "").strip() for term in (supplemental_terms or []) if str(term or "").strip()]
    keyword_analysis = analyze_us_trend_keywords(clean_name, supplemental_terms=supplemental_terms)
    ai_analysis = None
    ai_source = "local"

    needs_ai = not keyword_analysis.get("matches") or float(keyword_analysis.get("best_overall_score") or 0) < 0.55
    if use_ai and clean_name and needs_ai:
        prompt = _ai_catalog_prompt(clean_name, supplemental_terms, keyword_analysis)
        payload, source = _call_ai_json(prompt, None, temperature=0.1, max_tokens=650)
        if isinstance(payload, dict):
            ai_analysis = payload
            ai_source = source or "ai"
            ai_keyword_analysis = dict(keyword_analysis)
            ai_keyword_analysis["matches"] = _ai_matches(ai_analysis)
            keyword_analysis = merge_trend_keyword_analysis(keyword_analysis, ai_keyword_analysis)

    fallback_panel = trend_keyword_fallback_panel(clean_name, keyword_analysis)
    confidence = float(keyword_analysis.get("best_overall_score") or 0)
    source = "taxonomy"
    if ai_analysis and keyword_analysis.get("matches"):
        source = f"taxonomy+{ai_source}"
    elif not keyword_analysis.get("matches"):
        source = "no_match"

    return {
        "product_key": _product_key(clean_name),
        "product": clean_name,
        "knowledge_version": TREND_KNOWLEDGE_VERSION,
        "source": source,
        "confidence": round(confidence, 2),
        "final_labels": _keyword_labels(keyword_analysis),
        "top_hashtags": supplemental_terms[:8],
        "stats_json": stats or {},
        "keyword_analysis": keyword_analysis,
        "ai_analysis": ai_analysis or {},
        "answer": fallback_panel.get("answer") or "",
    }


def upsert_trend_knowledge(
    db,
    record: dict,
    *,
    product_id: str = "",
    shop_name: str = "",
    user_name: str = "",
    commit: bool = True,
) -> dict:
    _ensure_trend_knowledge_table(db)
    db.execute(
        text("""
            INSERT INTO ai_product_trend_knowledge
                (product_key, product, product_id, shop_name, user_name, knowledge_version,
                 source, confidence, final_labels, top_hashtags, stats_json,
                 keyword_analysis, ai_analysis, answer, updated_at)
            VALUES
                (:product_key, :product, :product_id, :shop_name, :user_name, :knowledge_version,
                 :source, :confidence, :final_labels, :top_hashtags, :stats_json,
                 :keyword_analysis, :ai_analysis, :answer, CURRENT_TIMESTAMP)
            ON CONFLICT (product_key) DO UPDATE SET
                product = EXCLUDED.product,
                product_id = COALESCE(NULLIF(EXCLUDED.product_id, ''), ai_product_trend_knowledge.product_id),
                shop_name = COALESCE(NULLIF(EXCLUDED.shop_name, ''), ai_product_trend_knowledge.shop_name),
                user_name = COALESCE(NULLIF(EXCLUDED.user_name, ''), ai_product_trend_knowledge.user_name),
                knowledge_version = EXCLUDED.knowledge_version,
                source = EXCLUDED.source,
                confidence = EXCLUDED.confidence,
                final_labels = EXCLUDED.final_labels,
                top_hashtags = EXCLUDED.top_hashtags,
                stats_json = EXCLUDED.stats_json,
                keyword_analysis = EXCLUDED.keyword_analysis,
                ai_analysis = EXCLUDED.ai_analysis,
                answer = EXCLUDED.answer,
                updated_at = CURRENT_TIMESTAMP
        """),
        {
            "product_key": record.get("product_key") or _product_key(record.get("product") or ""),
            "product": str(record.get("product") or ""),
            "product_id": str(product_id or ""),
            "shop_name": str(shop_name or ""),
            "user_name": str(user_name or ""),
            "knowledge_version": str(record.get("knowledge_version") or TREND_KNOWLEDGE_VERSION),
            "source": str(record.get("source") or "taxonomy"),
            "confidence": float(record.get("confidence") or 0),
            "final_labels": _json_dumps(record.get("final_labels") or []),
            "top_hashtags": _json_dumps(record.get("top_hashtags") or []),
            "stats_json": _json_dumps(record.get("stats_json") or {}),
            "keyword_analysis": _json_dumps(record.get("keyword_analysis") or {}),
            "ai_analysis": _json_dumps(record.get("ai_analysis") or {}),
            "answer": str(record.get("answer") or ""),
        },
    )
    if commit:
        db.commit()
    return {"ok": True, "product_key": record.get("product_key")}


def _row_to_knowledge(row) -> dict | None:
    if not row:
        return None
    data = dict(row._mapping)
    data["final_labels"] = _json_loads(data.get("final_labels"), [])
    data["top_hashtags"] = _json_loads(data.get("top_hashtags"), [])
    data["stats_json"] = _json_loads(data.get("stats_json"), {})
    data["keyword_analysis"] = _json_loads(data.get("keyword_analysis"), {})
    data["ai_analysis"] = _json_loads(data.get("ai_analysis"), {})
    updated_at = data.get("updated_at")
    if isinstance(updated_at, datetime):
        data["updated_at"] = updated_at.isoformat()
    created_at = data.get("created_at")
    if isinstance(created_at, datetime):
        data["created_at"] = created_at.isoformat()
    return data


def lookup_trend_knowledge(db, product_name: str, product_id: str | None = None) -> dict | None:
    _ensure_trend_knowledge_table(db)
    if product_id:
        row = db.execute(
            text("""
                SELECT * FROM ai_product_trend_knowledge
                WHERE product_id = :product_id AND product_id <> ''
                ORDER BY updated_at DESC
                LIMIT 1
            """),
            {"product_id": str(product_id)},
        ).fetchone()
        if row:
            return _row_to_knowledge(row)

    row = db.execute(
        text("""
            SELECT * FROM ai_product_trend_knowledge
            WHERE product_key = :product_key
            LIMIT 1
        """),
        {"product_key": _product_key(product_name)},
    ).fetchone()
    return _row_to_knowledge(row)


def _candidate_products(db, limit: int, scan_rows: int, offset: int) -> list[dict]:
    rows = db.execute(
        text("""
            WITH sampled AS (
                SELECT product, product_id, shop_name, user_name, video_id,
                       COALESCE(orders, 0) AS orders,
                       COALESCE(video_items_sold, 0) AS sold,
                       COALESCE(vv, 0) AS vv
                FROM tiktok_videos
                WHERE product IS NOT NULL AND TRIM(product) <> ''
                OFFSET :offset
                LIMIT :scan_rows
            )
            SELECT product,
                   MAX(product_id) AS product_id,
                   MAX(shop_name) AS shop_name,
                   MAX(user_name) AS user_name,
                   COUNT(DISTINCT video_id) AS videos,
                   SUM(orders) AS orders,
                   SUM(sold) AS sold,
                   SUM(vv) AS vv
            FROM sampled
            GROUP BY product
            ORDER BY SUM(orders) DESC, SUM(sold) DESC, SUM(vv) DESC
            LIMIT :limit
        """),
        {"limit": int(limit), "scan_rows": int(scan_rows), "offset": int(offset)},
    ).fetchall()
    return [dict(row._mapping) for row in rows]


def enrich_trend_knowledge_batch(
    db,
    *,
    limit: int = 50,
    scan_rows: int = 1000,
    offset: int = 0,
    force: bool = False,
    use_ai: bool = False,
) -> dict:
    """Enrich a bounded batch of product trend knowledge."""
    _ensure_trend_knowledge_table(db)
    limit = max(1, min(int(limit or 50), 200))
    scan_rows = max(limit, min(int(scan_rows or 1000), 5000))
    offset = max(0, int(offset or 0))

    candidates = _candidate_products(db, limit, scan_rows, offset)
    enriched = []
    skipped = []
    failed = []

    for item in candidates:
        product_name = _clean_product_name(item.get("product") or "")
        if not product_name:
            continue
        try:
            existing = lookup_trend_knowledge(db, product_name, product_id=item.get("product_id"))
            if existing and not force:
                skipped.append(product_name)
                continue

            stats = {
                "videos": int(item.get("videos") or 0),
                "orders": int(item.get("orders") or 0),
                "sold": int(item.get("sold") or 0),
                "vv": int(item.get("vv") or 0),
            }
            record = build_product_trend_knowledge(product_name, stats=stats, use_ai=use_ai)
            upsert_trend_knowledge(
                db,
                record,
                product_id=str(item.get("product_id") or ""),
                shop_name=str(item.get("shop_name") or ""),
                user_name=str(item.get("user_name") or ""),
                commit=False,
            )
            enriched.append({
                "product": product_name,
                "source": record.get("source"),
                "confidence": record.get("confidence"),
                "labels": record.get("final_labels") or [],
            })
        except Exception as exc:
            logging.warning("Trend knowledge enrichment failed for %s: %s", product_name, exc)
            failed.append({"product": product_name, "error": str(exc)})

    db.commit()
    return {
        "ok": True,
        "knowledge_version": TREND_KNOWLEDGE_VERSION,
        "limit": limit,
        "scan_rows": scan_rows,
        "offset": offset,
        "use_ai": bool(use_ai),
        "candidate_count": len(candidates),
        "enriched_count": len(enriched),
        "skipped_count": len(skipped),
        "failed_count": len(failed),
        "enriched": enriched[:20],
        "skipped": skipped[:20],
        "failed": failed[:20],
    }
