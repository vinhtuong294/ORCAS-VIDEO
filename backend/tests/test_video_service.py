import os
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.video_service import get_original_detail, validate_report_date_range


def test_original_detail_replaces_nan_before_json_serialization(monkeypatch):
    frame = pd.DataFrame([{
        "user_name": "DuyenNTM",
        "shop_name": "Shop A",
        "creator_name": "Creator A",
        "product": "Product A",
        "video_id": "video-1",
        "time": None,
        "vv": 10,
        "likes": 1,
        "orders": 0,
        "video_items_sold": 0,
        "click_through_rate": None,
        "v_to_l_rate": np.nan,
        "video_finish_rate": 0.123456,
        "click_to_order_rate": None,
        "report_date": pd.Timestamp("2026-07-07"),
    }])
    monkeypatch.setattr(pd, "read_sql", lambda *_args, **_kwargs: frame.copy())
    db = SimpleNamespace(connection=lambda: object())

    result = get_original_detail(db, None, None, "DuyenNTM", None, None, None)
    row = result["results"][0]

    assert row["click_through_rate"] is None
    assert row["v_to_l_rate"] is None
    assert row["click_to_order_rate"] is None
    assert row["video_finish_rate"] == 0.1235
    assert row["time"] is None
    assert row["report_date"] == "2026-07-07 00:00:00"


def test_report_date_must_be_inside_export_range():
    valid = validate_report_date_range("2026-07-01 ~ 2026-07-07", "2026-07-07")
    invalid = validate_report_date_range("2026-07-01 ~ 2026-07-07", "2026-07-08")

    assert valid["match"] is True
    assert invalid == {
        "match": False,
        "file_range": "2026-07-01 ~ 2026-07-07",
        "report_date": "2026-07-08",
    }
