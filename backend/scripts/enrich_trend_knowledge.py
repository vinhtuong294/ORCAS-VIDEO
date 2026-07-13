"""Run product trend knowledge enrichment from the command line.

Examples:
    python scripts/enrich_trend_knowledge.py --limit 50 --scan-rows 1000
    python scripts/enrich_trend_knowledge.py --limit 20 --use-ai --force
"""

from __future__ import annotations

import argparse
import json
import os
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from database import SessionLocal  # noqa: E402
from services.ai.trend_knowledge import enrich_trend_knowledge_batch  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--scan-rows", type=int, default=1000)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--use-ai", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        result = enrich_trend_knowledge_batch(
            db,
            limit=args.limit,
            scan_rows=args.scan_rows,
            offset=args.offset,
            force=args.force,
            use_ai=args.use_ai,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0 if result.get("ok") else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
