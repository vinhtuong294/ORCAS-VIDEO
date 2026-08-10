from datetime import date

import pytest
from fastapi import HTTPException

from services import entity_analytics as analytics


def _metric_row(**overrides):
    row = {
        "report_days": 2,
        "video_count": 3,
        "videos_posted": 2,
        "total_views": 1000,
        "total_likes": 80,
        "total_comments": 10,
        "total_shares": 10,
        "total_new_followers": 5,
        "total_v_to_l_clicks": 10,
        "total_product_impressions": 200,
        "total_product_clicks": 40,
        "total_unique_customers": 4,
        "total_orders": 10,
        "total_items_sold": 9,
        "total_sku_orders": 8,
        "gmv_video": 50,
        "attributed_gmv": 75,
        "weighted_vfr": 0.3,
        "stored_avg_sku_ctor": 0.9,
    }
    row.update(overrides)
    return row


def test_product_scope_ignores_creator_filter():
    where_sql, params = analytics._build_entity_scope(
        "product",
        entity_id="product-1",
        user_name="Seller A",
        shop_name="Shop A",
        creator_name="Creator A",
    )

    assert "t.product_id" in where_sql
    assert "t.user_name" in where_sql
    assert "t.shop_name" in where_sql
    assert "creator_name" not in where_sql
    assert "creator_name_0" not in params


def test_dimension_filters_trim_request_and_stored_scope_values():
    where_sql, params = analytics._build_entity_scope(
        "product",
        entity_id="product-1",
        user_name=" DuyenNTM ",
        shop_name=" TF106 ",
    )

    assert "TRIM(COALESCE(CAST(t.user_name AS TEXT), ''))" in where_sql
    assert "TRIM(COALESCE(CAST(t.shop_name AS TEXT), ''))" in where_sql
    assert params["user_name_0"] == "DuyenNTM"
    assert params["shop_name_0"] == "TF106"

def test_video_scope_can_include_creator_filter():
    where_sql, params = analytics._build_entity_scope(
        "video",
        entity_id="video-1",
        creator_name="Creator A",
    )

    assert "t.video_id" in where_sql
    assert "t.creator_name" in where_sql
    assert params["creator_name_0"] == "Creator A"


def test_product_without_shop_rejects_ambiguous_match(monkeypatch):
    monkeypatch.setattr(
        analytics,
        "_fetch_mappings",
        lambda *_args, **_kwargs: [
            {"shop_name": "Shop A"},
            {"shop_name": "Shop B"},
        ],
    )

    with pytest.raises(HTTPException) as exc:
        analytics._resolve_product_shop_scope(
            object(),
            "t.product_id = :entity_id",
            {"entity_id": "product-1"},
            None,
        )

    assert exc.value.status_code == 409
    assert "shop_name is required" in str(exc.value.detail)


def test_product_without_shop_resolves_single_match(monkeypatch):
    monkeypatch.setattr(
        analytics,
        "_fetch_mappings",
        lambda *_args, **_kwargs: [{"shop_name": "Shop A"}],
    )

    where_sql, params = analytics._resolve_product_shop_scope(
        object(),
        "t.product_id = :entity_id",
        {"entity_id": "product-1"},
        None,
    )

    assert ":resolved_shop_name" in where_sql
    assert params["resolved_shop_name"] == "Shop A"


def test_video_without_shop_rejects_ambiguous_owner_scope(monkeypatch):
    monkeypatch.setattr(
        analytics,
        "_fetch_mappings",
        lambda *_args, **_kwargs: [
            {"user_name": "Seller A", "shop_name": "Shop A"},
            {"user_name": "Seller B", "shop_name": "Shop A"},
        ],
    )

    with pytest.raises(HTTPException) as exc:
        analytics._resolve_video_shop_scope(
            object(),
            "t.video_id = :entity_id",
            {"entity_id": "video-1"},
            None,
        )

    assert exc.value.status_code == 409
    assert "seller/shop scopes" in str(exc.value.detail)


def test_metrics_are_derived_from_weighted_counts():
    result = analytics._normalize_metrics(_metric_row())

    assert result["video_count"] == 3
    assert result["videos_posted"] == 2
    assert result["avg_ctr"] == 0.2
    assert result["product_click_rate"] == 0.2
    assert result["avg_vtl"] == 0.01
    assert result["avg_vfr"] == 0.3
    assert result["avg_ctor"] == 0.2
    assert result["avg_sku_ctor"] == 0.2
    assert result["avg_gpm"] == 50.0
    assert result["engagement_rate"] == 0.1
    assert result["conversion_rate"] == 0.01
    assert result["click_conversion_rate"] == 0.25
    assert result["orders_per_1k_views"] == 10.0


def test_video_metrics_separate_report_snapshot_presence_from_new_posts():
    metric_sql = " ".join(analytics._metric_select_sql().split())

    assert "COUNT(DISTINCT t.video_id) AS video_count" in metric_sql
    assert "CAST(t.time AS DATE) = CAST(t.report_date AS DATE)" in metric_sql
    assert "AS videos_posted" in metric_sql

    result = analytics._normalize_daily_row(
        _metric_row(
            report_days=1,
            video_count=20,
            videos_posted=2,
            report_date=date(2026, 7, 28),
        )
    )

    assert result["report_date"] == "2026-07-28"
    assert result["video_count"] == 20
    assert result["videos_posted"] == 2

def test_ctor_falls_back_to_stored_sku_rate_without_product_clicks():
    result = analytics._normalize_metrics(
        _metric_row(
            total_product_clicks=0,
            total_sku_orders=0,
            stored_avg_sku_ctor=0.125,
        )
    )

    assert result["avg_ctor"] == 0.125
    assert result["avg_sku_ctor"] == 0.125


def test_data_quality_reports_calendar_gaps_and_unavailable_vtl():
    summary = analytics._normalize_metrics(
        _metric_row(total_v_to_l_clicks=0)
    )
    daily = [
        {"report_date": "2026-07-01"},
        {"report_date": "2026-07-03"},
    ]

    result = analytics._data_quality(
        daily,
        date(2026, 7, 1),
        date(2026, 7, 3),
        summary,
    )

    assert result == {
        "observed_days": 2,
        "calendar_days": 3,
        "coverage_ratio": 0.6667,
        "missing_dates": ["2026-07-02"],
        "is_complete": False,
        "observed_start_date": "2026-07-01",
        "observed_end_date": "2026-07-03",
        "unavailable_metrics": ["avg_vtl"],
    }


def test_invalid_or_inverted_date_range_is_rejected():
    with pytest.raises(HTTPException) as invalid:
        analytics._resolve_date_range(
            "07/01/2026",
            "2026-07-03",
            "2026-06-01",
            "2026-07-28",
        )
    assert invalid.value.status_code == 400

    with pytest.raises(HTTPException) as inverted:
        analytics._resolve_date_range(
            "2026-07-04",
            "2026-07-03",
            "2026-06-01",
            "2026-07-28",
        )
    assert inverted.value.status_code == 400


def test_date_range_is_bounded_and_protects_previous_period():
    with pytest.raises(HTTPException) as overlong:
        analytics._resolve_date_range(
            "2020-01-01",
            "2024-01-01",
            "2020-01-01",
            "2024-01-01",
        )
    assert overlong.value.status_code == 400
    assert str(analytics.MAX_ANALYTICS_RANGE_DAYS) in str(overlong.value.detail)

    with pytest.raises(HTTPException) as too_early:
        analytics._resolve_date_range(
            "0001-01-01",
            "0001-01-01",
            "0001-01-01",
            "0001-01-01",
        )
    assert too_early.value.status_code == 400
    assert "too early" in str(too_early.value.detail)

def test_default_date_range_uses_latest_available_thirty_days():
    start, end = analytics._resolve_date_range(
        None,
        None,
        "2026-01-01",
        "2026-07-28",
    )

    assert start == date(2026, 6, 29)
    assert end == date(2026, 7, 28)


def test_explicit_date_range_is_preserved():
    start, end = analytics._resolve_date_range(
        "2026-07-01",
        "2026-07-03",
        "2026-01-01",
        "2026-07-28",
    )

    assert start == date(2026, 7, 1)
    assert end == date(2026, 7, 3)


def test_lifetime_date_range_uses_entity_available_bounds():
    start, end = analytics._resolve_date_range(
        None,
        None,
        "2026-01-01",
        "2026-07-28",
        range_mode="lifetime",
    )

    assert start == date(2026, 1, 1)
    assert end == date(2026, 7, 28)


@pytest.mark.parametrize(
    ("start_date", "end_date"),
    [
        ("2026-07-01", None),
        (None, "2026-07-28"),
        ("2026-07-01", "2026-07-28"),
    ],
)
def test_lifetime_date_range_rejects_explicit_dates(start_date, end_date):
    with pytest.raises(HTTPException) as conflict:
        analytics._resolve_date_range(
            start_date,
            end_date,
            "2026-01-01",
            "2026-07-28",
            range_mode="lifetime",
        )

    assert conflict.value.status_code == 400
    assert "must be omitted" in str(conflict.value.detail)


def test_unknown_range_mode_is_rejected():
    with pytest.raises(HTTPException) as invalid_mode:
        analytics._resolve_date_range(
            None,
            None,
            "2026-01-01",
            "2026-07-28",
            range_mode="all",
        )

    assert invalid_mode.value.status_code == 400
    assert "range_mode" in str(invalid_mode.value.detail)


def test_lifetime_date_range_respects_maximum_span():
    with pytest.raises(HTTPException) as overlong:
        analytics._resolve_date_range(
            None,
            None,
            "2020-01-01",
            "2024-01-01",
            range_mode="lifetime",
        )

    assert overlong.value.status_code == 400
    assert str(analytics.MAX_ANALYTICS_RANGE_DAYS) in str(overlong.value.detail)


@pytest.mark.parametrize(
    ("range_kwargs", "expected_mode"),
    [
        ({}, "default"),
        (
            {"start_date": "2026-07-02", "end_date": "2026-07-03"},
            "explicit",
        ),
        ({"range_mode": "lifetime"}, "lifetime"),
    ],
)
def test_entity_analytics_response_reports_range_mode(
    monkeypatch,
    range_kwargs,
    expected_mode,
):
    monkeypatch.setattr(
        analytics,
        "_resolve_product_shop_scope",
        lambda _db, where_sql, params, _shop_name: (where_sql, params),
    )
    monkeypatch.setattr(
        analytics,
        "_entity_metadata",
        lambda *_args, **_kwargs: {
            "available_start_date": "2026-07-01",
            "available_end_date": "2026-07-30",
            "product_id": "product-1",
            "product": "Product 1",
        },
    )
    monkeypatch.setattr(
        analytics,
        "_summary_for_period",
        lambda *_args, **_kwargs: {},
    )
    monkeypatch.setattr(
        analytics,
        "_daily_for_period",
        lambda *_args, **_kwargs: [],
    )
    monkeypatch.setattr(
        analytics,
        "_top_videos_for_product",
        lambda *_args, **_kwargs: [],
    )
    monkeypatch.setattr(
        analytics,
        "_data_quality",
        lambda *_args, **_kwargs: {},
    )

    result = analytics.get_entity_analytics(
        object(),
        "product",
        entity_id="product-1",
        **range_kwargs,
    )

    assert result["range"]["mode"] == expected_mode
