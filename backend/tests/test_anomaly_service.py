import os
import sys
from datetime import date

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.anomaly_service import _detect_order_breakout, _detect_order_collapse


def _row(product, day, sold):
    return {
        "user_name": "seller",
        "shop_name": "shop",
        "creator_name": "creator",
        "product": product,
        "dkey": day,
        "sold_day": sold,
    }


def test_order_collapse_keeps_only_recent_qualified_products():
    frame = pd.DataFrame([
        _row("collapsed", date(2026, 7, 1), 10),
        _row("collapsed", date(2026, 7, 2), 8),
        _row("collapsed", date(2026, 7, 3), 2),
        _row("healthy", date(2026, 7, 1), 10),
        _row("healthy", date(2026, 7, 2), 8),
        _row("healthy", date(2026, 7, 3), 7),
        _row("below-floor", date(2026, 7, 1), 4),
        _row("below-floor", date(2026, 7, 3), 0),
        _row("stale", date(2026, 6, 28), 10),
        _row("stale", date(2026, 6, 29), 0),
    ])

    alerts = _detect_order_collapse(frame, date(2026, 7, 3))

    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["entity"]["product"] == "collapsed"
    assert alert["metrics"] == {
        "peak_daily_sold": 10,
        "latest_daily_sold": 2,
        "drop_pct": 80.0,
        "peak_date": "2026-07-01",
    }
    assert alert["report_date"] == "2026-07-03"


def test_order_breakout_creates_product_opportunity():
    frame = pd.DataFrame([
        {**_row("winner", date(2026, 7, 1), 1), "orders_day": 1},
        {**_row("winner", date(2026, 7, 2), 1), "orders_day": 2},
        {**_row("winner", date(2026, 7, 3), 1), "orders_day": 8},
        {**_row("steady", date(2026, 7, 1), 1), "orders_day": 2},
        {**_row("steady", date(2026, 7, 2), 1), "orders_day": 2},
        {**_row("steady", date(2026, 7, 3), 1), "orders_day": 3},
    ])

    alerts = _detect_order_breakout(frame, date(2026, 7, 3))

    assert len(alerts) == 1
    assert alerts[0]["type"] == "order_breakout"
    assert alerts[0]["kind"] == "opportunity"
    assert alerts[0]["scope"] == "product"
    assert alerts[0]["entity"]["product"] == "winner"
    assert alerts[0]["metrics"]["latest_daily_orders"] == 8
