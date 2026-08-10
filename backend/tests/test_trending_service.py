import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import routes.trending as trending_routes
import services.trending_service as trending_service
from services.trending_service import (
    ChannelAlreadyExistsError,
    _merge_feed_rows,
    _paginate_trending_rows,
    _sort_trending_rows,
    normalize_channel_handle,
    rank_trending_rows,
)


def test_normalize_channel_handle_rejects_target_urls():
    assert normalize_channel_handle("@jennifer.lynn.sal") == "jennifer.lynn.sal"

    for unsafe in ("https://example.com", "../admin", "has space"):
        try:
            normalize_channel_handle(unsafe)
            assert False, f"{unsafe} should be rejected"
        except ValueError:
            pass


def test_trending_rank_prioritizes_period_views_only():
    now = datetime.now(timezone.utc)
    rows = [
        {
            "channel_id": 1,
            "video_id": "7659674886201281805",
            "view_count": 30_000,
            "like_count": 3_600,
            "comment_count": 400,
            "share_count": 600,
            "previous_view_count": 10_000,
            "previous_like_count": 1_000,
            "previous_comment_count": 100,
            "previous_share_count": 100,
            "previous_captured_at": now - timedelta(hours=2),
            "captured_at": now,
            "posted_at": now - timedelta(hours=8),
            "orders": 25,
            "sold": 31,
            "sell_signal": True,
            "period_metrics": True,
        },
        {
            "channel_id": 2,
            "video_id": "7659674886201281806",
            "view_count": 200_000,
            "like_count": 1_000,
            "comment_count": 10,
            "share_count": 5,
            "previous_view_count": 199_000,
            "previous_captured_at": now - timedelta(hours=2),
            "captured_at": now,
            "posted_at": now - timedelta(days=4),
            "orders": 0,
            "sold": 0,
            "sell_signal": False,
            "period_metrics": True,
        },
    ]

    ranked = rank_trending_rows(rows)

    assert ranked[0]["video_id"] == "7659674886201281806"
    assert ranked[0]["trend_score"] > ranked[1]["trend_score"]
    assert ranked[1]["view_velocity"] == 15_000


def test_period_score_ignores_interactions_and_uses_views_only():
    now = datetime.now(timezone.utc)
    base = {
        "previous_captured_at": now - timedelta(hours=4),
        "captured_at": now,
        "posted_at": now - timedelta(days=2),
        "sell_signal": True,
        "period_metrics": True,
    }

    interaction_rank = rank_trending_rows([
        {
            **base,
            "video_id": "low-interactions",
            "view_count": 20_000,
            "like_count": 100,
            "comment_count": 10,
            "share_count": 5,
        },
        {
            **base,
            "video_id": "high-interactions",
            "view_count": 20_000,
            "like_count": 2_000,
            "comment_count": 200,
            "share_count": 100,
        },
    ])
    view_rank = rank_trending_rows([
        {
            **base,
            "video_id": "low-views",
            "view_count": 5_000,
            "like_count": 500,
            "comment_count": 50,
            "share_count": 25,
        },
        {
            **base,
            "video_id": "high-views",
            "view_count": 50_000,
            "like_count": 500,
            "comment_count": 50,
            "share_count": 25,
        },
    ])

    assert [row["video_id"] for row in interaction_rank] == [
        "low-interactions",
        "high-interactions",
    ]
    assert interaction_rank[0]["trend_score"] == interaction_rank[1]["trend_score"]
    assert interaction_rank[1]["interaction_count"] == 2_300
    assert view_rank[0]["video_id"] == "high-views"


def test_trend_score_is_invariant_to_search_or_cohort_size(monkeypatch):
    monkeypatch.setenv('TRENDING_SCORE_REFERENCE_VIEWS', '1000000')
    now = datetime.now(timezone.utc)
    target = {
        'video_id': 'target',
        'view_count': 20_000,
        'like_count': 100,
        'comment_count': 10,
        'share_count': 5,
        'previous_captured_at': now - timedelta(hours=2),
        'captured_at': now,
        'posted_at': now - timedelta(days=2),
        'sell_signal': True,
        'period_metrics': True,
    }
    larger = {
        **target,
        'video_id': 'larger',
        'view_count': 500_000,
    }

    isolated_score = rank_trending_rows([{**target}])[0]['trend_score']
    cohort = rank_trending_rows([{**target}, larger])
    cohort_score = next(
        row['trend_score'] for row in cohort if row['video_id'] == 'target'
    )

    assert cohort_score == isolated_score


def test_trending_rank_ignores_sold_counts():
    now = datetime.now(timezone.utc)
    common = {
        "view_count": 50_000,
        "like_count": 4_000,
        "comment_count": 200,
        "share_count": 300,
        "previous_view_count": 40_000,
        "previous_like_count": 3_000,
        "previous_comment_count": 150,
        "previous_share_count": 200,
        "previous_captured_at": now - timedelta(hours=2),
        "captured_at": now,
        "posted_at": now - timedelta(hours=12),
        "orders": 5,
        "sell_signal": True,
    }
    rows = [
        {
            **common,
            "channel_id": 1,
            "video_id": "low-sold",
            "sold": 0,
        },
        {
            **common,
            "channel_id": 2,
            "video_id": "high-sold",
            "sold": 10_000,
        },
    ]

    ranked = rank_trending_rows(rows)

    assert [row["video_id"] for row in ranked] == [
        "low-sold",
        "high-sold",
    ]
    assert ranked[0]["trend_score"] == ranked[1]["trend_score"]


def test_live_product_reference_is_exposed_and_fact_product_is_preserved():
    live_rows = [{
        "channel_id": 1,
        "video_id": "7659674886201281805",
        "channel_handle": "creator",
        "title": "Selling video",
        "product_id": "1732479416426860940",
        "product_name": "Comfort Colors Tee",
        "product_status": "ready",
        "product_checked_at": datetime.now(timezone.utc),
        "sell_signal": True,
    }, {
        "channel_id": 2,
        "video_id": "7659674886201281806",
        "channel_handle": "creator_two",
        "title": "Another selling video",
        "product_id": None,
        "product_name": None,
        "product_status": "pending",
        "product_checked_at": None,
        "sell_signal": True,
    }]
    fact_rows = [{
        "channel_id": 2,
        "video_id": "7659674886201281806",
        "channel_handle": "creator_two",
        "product_id": "1732479416426860941",
        "product_name": "Fact Product",
        "sold": 0,
        "orders": 0,
        "product_clicks": 1,
    }]

    merged = {
        (row["channel_id"], row["video_id"]): row
        for row in _merge_feed_rows(live_rows, fact_rows)
    }

    live_product = merged[(1, "7659674886201281805")]
    fact_product = merged[(2, "7659674886201281806")]
    assert live_product["product_name"] == "Comfort Colors Tee"
    assert live_product["product_status"] == "ready"
    assert fact_product["product_id"] == "1732479416426860941"
    assert fact_product["product_name"] == "Fact Product"
    assert fact_product["product_status"] == "ready"
    assert live_product["sold_data_available"] is False
    assert fact_product["sold_data_available"] is True




def test_snapshot_metrics_override_summed_report_totals():
    live_rows = [{
        "channel_id": 7,
        "video_id": "7667874172407729422",
        "channel_handle": "trendifyclosetshop_usa",
        "view_count": 17_500,
        "like_count": 300,
        "comment_count": 10,
        "share_count": 20,
        "total_view_count": 846_000,
        "total_like_count": 14_000,
        "total_comment_count": 100,
        "total_share_count": 500,
        "period_data_complete": True,
        "period_data_points": 3,
        "sell_signal": True,
    }]
    fact_rows = [{
        "channel_id": 7,
        "video_id": "7667874172407729422",
        "channel_handle": "trendifyclosetshop_usa",
        "view_count": 533_796,
        "like_count": 41_000,
        "comment_count": 900,
        "share_count": 2_000,
        "sold": 12,
        "orders": 8,
        "product_clicks": 4,
    }]

    merged = _merge_feed_rows(
        live_rows,
        fact_rows,
        prefer_live_period_metrics=True,
    )[0]

    assert merged["view_count"] == 17_500
    assert merged["total_view_count"] == 846_000
    assert merged["period_data_complete"] is True
    assert merged["period_data_points"] == 3
    assert merged["sold"] == 12


def test_feed_excludes_videos_without_a_complete_snapshot_boundary(monkeypatch):
    complete = {
        "channel_id": 1,
        "video_id": "complete",
        "channel_handle": "creator",
        "view_count": 2_500,
        "like_count": 100,
        "comment_count": 10,
        "share_count": 5,
        "total_view_count": 38_577,
        "total_like_count": 1_000,
        "total_comment_count": 100,
        "total_share_count": 50,
        "period_data_complete": True,
        "period_data_points": 2,
        "sell_signal": True,
    }
    incomplete = {
        **complete,
        "video_id": "incomplete",
        "view_count": 99_999,
        "period_data_complete": False,
        "period_data_points": 1,
    }
    fact_rows = [{
        "channel_id": 1,
        "video_id": "complete",
        "channel_handle": "creator",
        "view_count": 500_000,
    }, {
        "channel_id": 1,
        "video_id": "incomplete",
        "channel_handle": "creator",
        "view_count": 900_000,
    }, {
        "channel_id": 1,
        "video_id": "fact-only",
        "channel_handle": "creator",
        "view_count": 1_000_000,
    }]
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)
    monkeypatch.setattr(
        trending_service,
        "_load_live_feed_rows",
        lambda *_args, **_kwargs: [complete, incomplete],
    )
    monkeypatch.setattr(
        trending_service,
        "_load_fact_feed_rows",
        lambda *_args, **_kwargs: fact_rows,
    )
    monkeypatch.setattr(
        trending_service,
        "trending_bot_status",
        lambda _db: {"running": False},
    )

    result = trending_service.get_trending_feed(
        object(),
        start_date="2026-08-05",
        end_date="2026-08-06",
        selling_only=False,
    )

    assert result["total"] == 1
    assert result["videos"][0]["video_id"] == "complete"
    assert result["videos"][0]["view_count"] == 2_500
    assert result["videos"][0]["total_view_count"] == 38_577
    assert result["fact_rows"] == 2
    assert result["summary"]["measurement_candidates"] == 2
    assert result["summary"]["measurable_videos"] == 1
    assert result["summary"]["excluded_incomplete"] == 1


def test_live_feed_query_counts_actual_saved_snapshots():
    db = _FakeTrendingDb([_RowsResult([])])

    trending_service._load_live_feed_rows(
        db,
        start_date="2026-08-05",
        end_date="2026-08-06",
        window_hours=None,
        group_name="ALL",
        channel="",
    )

    statement = db.executions[0][0]
    assert "period_snapshot_counts AS" in statement
    assert "COUNT(*) AS data_points" in statement
    assert "snapshot_counts.data_points AS period_data_points" in statement


    assert statement.count('s.is_valid = TRUE') == 2
    assert 'baseline.view_count = 0' in statement
    assert 'first.view_count = 0' in statement


def test_trending_rows_support_server_sorting_and_pagination():
    rows = [
        {
            "video_id": "newest",
            "posted_at": "2026-07-31T12:00:00+00:00",
            "view_count": 1_000,
            "view_velocity": 20,
            "engagement_rate": 0.03,
            "trend_score": 55,
            "sold": 0,
            "sold_data_available": False,
            "channel_handle": "zeta",
            "product_name": "Shirt Z",
        },
        {
            "video_id": "oldest",
            "posted_at": "2026-07-29T12:00:00+00:00",
            "view_count": 5_000,
            "view_velocity": 40,
            "engagement_rate": 0.06,
            "trend_score": 75,
            "sold": 12,
            "sold_data_available": True,
            "channel_handle": "alpha",
            "product_name": "Shirt A",
        },
        {
            "video_id": "unknown-date",
            "posted_at": None,
            "view_count": 2_500,
            "view_velocity": 30,
            "engagement_rate": 0.04,
            "trend_score": 65,
            "sold": 3,
            "sold_data_available": True,
            "channel_handle": "middle",
            "product_name": None,
        },
    ]

    newest, field, direction = _sort_trending_rows(
        rows, sort_by="posted_at", sort_direction="desc"
    )
    oldest, _, _ = _sort_trending_rows(
        rows, sort_by="posted_at", sort_direction="asc"
    )
    by_views, _, _ = _sort_trending_rows(
        rows, sort_by="view_count", sort_direction="asc"
    )
    by_sold, _, _ = _sort_trending_rows(
        rows, sort_by="sold", sort_direction="desc"
    )
    default_rank, default_field, default_direction = _sort_trending_rows(rows)
    page_rows, pagination = _paginate_trending_rows(by_views, page=2, page_size=2)

    assert (field, direction) == ("posted_at", "desc")
    assert [row["video_id"] for row in newest] == ["newest", "oldest", "unknown-date"]
    assert [row["video_id"] for row in oldest] == ["oldest", "newest", "unknown-date"]
    assert [row["video_id"] for row in by_views] == ["newest", "unknown-date", "oldest"]
    assert [row["video_id"] for row in by_sold] == ["oldest", "unknown-date", "newest"]
    assert (default_field, default_direction) == ("view_count", "desc")
    assert [row["video_id"] for row in default_rank] == ["oldest", "unknown-date", "newest"]
    assert [row["video_id"] for row in page_rows] == ["oldest"]
    assert pagination == {"page": 2, "page_size": 2, "page_start": 3, "page_end": 3, "total_pages": 2}

class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar(self):
        return self.value


class _RowsResult:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def one(self):
        return self.rows[0]


class _FakeTrendingDb:
    def __init__(self, results):
        self.results = list(results)
        self.executions = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, params=None):
        self.executions.append((str(statement), params or {}))
        return self.results.pop(0)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_add_channel_rejects_normalized_duplicate_without_mutating(monkeypatch):
    db = _FakeTrendingDb([_ScalarResult(None)])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)

    with pytest.raises(ChannelAlreadyExistsError, match=r"@Existing\.Channel already exists"):
        trending_service.add_trending_channel(
            db,
            group_name="JAGUAR",
            channel_handle="  @@Existing.Channel  ",
            display_name="Must not overwrite",
            is_large=True,
            created_by="tester",
        )

    statement, params = db.executions[0]
    assert "ON CONFLICT (normalized_handle) DO NOTHING" in statement
    assert "DO UPDATE" not in statement
    assert params["normalized_handle"] == "existing.channel"
    assert db.commits == 0


def test_bulk_channel_create_rejects_existing_handles_before_any_insert(monkeypatch):
    db = _FakeTrendingDb([_RowsResult([{"normalized_handle": "existing.channel"}])])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)

    with pytest.raises(ChannelAlreadyExistsError, match=r"@Existing\.Channel already exists"):
        trending_service.bulk_upsert_trending_channels(
            db,
            [
                {"group_name": "ORCAS", "channel_handle": "new.channel"},
                {"group_name": "VIPER", "channel_handle": " @Existing.Channel "},
            ],
            created_by="tester",
        )

    assert len(db.executions) == 1
    assert "SELECT normalized_handle" in db.executions[0][0]
    assert db.commits == 0


def test_bulk_channel_create_does_not_commit_partial_rows_on_race(monkeypatch):
    db = _FakeTrendingDb([
        _RowsResult([]),
        _ScalarResult(101),
        _ScalarResult(None),
    ])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)

    with pytest.raises(ChannelAlreadyExistsError, match=r"@second\.channel already exists"):
        trending_service.bulk_upsert_trending_channels(
            db,
            [
                {"group_name": "ORCAS", "channel_handle": "first.channel"},
                {"group_name": "ORCAS", "channel_handle": "second.channel"},
            ],
        )

    assert db.commits == 0


def test_create_channel_route_returns_409_for_duplicate(monkeypatch):
    db = _FakeTrendingDb([])

    def reject_duplicate(*_args, **_kwargs):
        raise ChannelAlreadyExistsError("existing.channel")

    monkeypatch.setattr(trending_routes, "add_trending_channel", reject_duplicate)
    body = trending_routes.TrendingChannelInput(
        group_name="ORCAS",
        channel_handle="@Existing.Channel",
    )

    with pytest.raises(HTTPException) as exc_info:
        trending_routes.create_trending_channel(body, payload={"sub": "tester"}, db=db)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "Channel @existing.channel already exists."
    assert db.rollbacks == 1


class _WriteOnlyTrendingDb:
    def __init__(self):
        self.executions = []
        self.commits = 0

    def execute(self, statement, params=None):
        self.executions.append((str(statement), params or {}))
        return _ScalarResult(None)

    def commit(self):
        self.commits += 1


def test_channel_scan_skips_missing_view_measurements(monkeypatch):
    db = _WriteOnlyTrendingDb()
    monkeypatch.setattr(trending_service, 'ensure_trending_schema', lambda _db: None)

    saved = trending_service._persist_channel_scan(
        db,
        {'id': 7, 'channel_handle': 'orcas.aff'},
        {
            'scanned_at': '2026-08-06T00:00:00Z',
            'videos': [{
                'video_id': '7659674886201281000',
                'title': 'Metadata without counters',
                'view_count': None,
            }],
        },
    )

    assert saved == 0
    assert not any(
        'INSERT INTO trending_videos' in statement
        or 'INSERT INTO trending_video_snapshots' in statement
        for statement, _params in db.executions
    )
    assert db.executions[-1][1]['video_count'] == 0
    assert db.commits == 1


def test_full_channel_backfill_persists_every_video_and_completion(monkeypatch):
    db = _WriteOnlyTrendingDb()
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)
    videos = [{
        "video_id": str(7659674886201281000 + index),
        "title": f"Video {index}",
        "view_count": 1000 - index,
    } for index in range(30)]

    saved = trending_service._persist_channel_scan(
        db,
        {"id": 7, "channel_handle": "orcas.aff"},
        {
            "scanned_at": "2026-08-06T00:00:00Z",
            "crawl_mode": "backfill",
            "backfill_complete": True,
            "backfill_stop_reason": "end_of_profile",
            "videos": videos,
        },
    )

    insert_calls = [call for call in db.executions if "INSERT INTO trending_videos" in call[0]]
    channel_update = db.executions[-1]
    assert saved == 30
    assert len(insert_calls) == 30
    assert channel_update[1]["video_count"] == 30
    assert channel_update[1]["is_backfill"] is True
    assert channel_update[1]["backfill_complete"] is True
    assert db.commits == 1


def test_partial_backfill_doubles_limit_and_ready_channel_uses_fast_snapshot(monkeypatch):
    calls = []

    def fake_fetch(username, **kwargs):
        calls.append((username, kwargs))
        return {
            "scanned_at": "2026-08-06T00:00:00Z",
            "crawl_mode": "backfill" if kwargs["backfill"] else "latest",
            "backfill_complete": False,
            "backfill_stop_reason": "limit_reached",
            "videos": [],
        }

    monkeypatch.setattr(trending_service, "fetch_local_crawler_channel", fake_fetch)
    monkeypatch.setenv("TRENDING_BACKFILL_INITIAL_VIDEOS", "50")
    monkeypatch.setenv("TRENDING_BACKFILL_MAX_VIDEOS", "5000")
    monkeypatch.setenv("TRENDING_VIDEOS_PER_CHANNEL", "12")

    trending_service._fetch_one_channel({
        "channel_handle": "orcas.aff",
        "backfill_status": "partial",
        "backfill_video_count": 80,
    })
    trending_service._fetch_one_channel({
        "channel_handle": "fieldgoal.wear",
        "backfill_status": "ready",
        "backfill_video_count": 700,
    })

    assert calls[0][1]["backfill"] is True
    assert calls[0][1]["limit"] == 160
    assert calls[1][1]["backfill"] is False
    assert calls[1][1]["limit"] == 12


def test_video_history_uses_latest_snapshot_per_hour_and_preserves_raw_change(monkeypatch):
    now = datetime(2026, 8, 7, 10, 0, tzinfo=timezone.utc)
    metadata = {
        "channel_id": 7,
        "video_id": "7667874172407729422",
        "title": "Tracked video",
        "thumbnail_url": "https://example.com/thumb.jpg",
        "canonical_url": None,
        "posted_at": now - timedelta(days=2),
        "product_id": None,
        "product_name": None,
        "captured_at": now - timedelta(minutes=20),
        "channel_handle": "trendifyclosetshop_usa",
        "display_name": None,
        "group_name": "ORCAS",
        "is_large": False,
    }
    baseline = {
        "captured_at": datetime(2026, 8, 7, 7, 55, tzinfo=timezone.utc),
        "view_count": 100,
        "like_count": 10,
        "comment_count": 1,
        "share_count": 1,
    }
    period_rows = [{
        "captured_at": datetime(2026, 8, 7, 8, 10, tzinfo=timezone.utc),
        "view_count": 110,
        "like_count": 11,
        "comment_count": 1,
        "share_count": 1,
    }, {
        "captured_at": datetime(2026, 8, 7, 8, 50, tzinfo=timezone.utc),
        "view_count": 130,
        "like_count": 13,
        "comment_count": 2,
        "share_count": 1,
    }, {
        "captured_at": datetime(2026, 8, 7, 9, 40, tzinfo=timezone.utc),
        "view_count": 170,
        "like_count": 17,
        "comment_count": 3,
        "share_count": 2,
    }]
    db = _FakeTrendingDb([
        _RowsResult([metadata]),
        _RowsResult([baseline]),
        _RowsResult(period_rows),
    ])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)
    monkeypatch.setattr(trending_service, "_utc_now", lambda: now)

    result = trending_service.get_trending_video_history(
        db,
        video_id=metadata["video_id"],
        channel_id=7,
        hours=24,
    )

    assert result["range"]["bucket"] == "hour"
    assert result["range"]["bucket_timezone"] == "GMT-07:00"
    assert result["range"]["storage_timezone"] == "UTC"
    assert result["points"][0]["hour"].isoformat() == "2026-08-07T01:00:00-07:00"
    assert result["data_quality"]["raw_snapshots"] == 3
    assert result["data_quality"]["hourly_points"] == 2
    assert result["data_quality"]["status"] == "complete"
    assert [point["view_count"] for point in result["points"]] == [130, 170]
    assert [point["view_change"] for point in result["points"]] == [30, 40]
    assert [point["growth_from_start"] for point in result["points"]] == [30, 70]
    assert result["summary"]["start_views"] == 100
    assert result["summary"]["end_views"] == 170
    assert result["summary"]["current_views"] == 170
    assert result["summary"]["net_view_change"] == 70
    assert result["summary"]["positive_view_growth"] == 70
    assert result["video"]["canonical_url"].endswith(
        "/@trendifyclosetshop_usa/video/7667874172407729422"
    )


def test_video_history_uses_one_calendar_slot_per_us_day(monkeypatch):
    now = datetime(2026, 8, 7, 10, 0, tzinfo=timezone.utc)
    metadata = {
        "channel_id": 9,
        "video_id": "7667607080911654175",
        "title": "Daily history",
        "captured_at": now,
        "channel_handle": "softchaos.studios",
        "group_name": "JAGUAR",
    }
    baseline = {
        "captured_at": datetime(2026, 8, 1, 6, 55, tzinfo=timezone.utc),
        "view_count": 100,
        "like_count": 10,
        "comment_count": 1,
        "share_count": 1,
    }
    period_rows = [{
        "captured_at": datetime(2026, 8, 3, 16, 0, tzinfo=timezone.utc),
        "view_count": 120,
        "like_count": 12,
        "comment_count": 1,
        "share_count": 1,
    }, {
        "captured_at": datetime(2026, 8, 4, 3, 0, tzinfo=timezone.utc),
        "view_count": 130,
        "like_count": 13,
        "comment_count": 2,
        "share_count": 1,
    }, {
        "captured_at": datetime(2026, 8, 5, 19, 0, tzinfo=timezone.utc),
        "view_count": 170,
        "like_count": 17,
        "comment_count": 3,
        "share_count": 2,
    }, {
        "captured_at": datetime(2026, 8, 7, 8, 0, tzinfo=timezone.utc),
        "view_count": 210,
        "like_count": 21,
        "comment_count": 4,
        "share_count": 3,
    }]
    db = _FakeTrendingDb([
        _RowsResult([metadata]),
        _RowsResult([baseline]),
        _RowsResult(period_rows),
    ])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)
    monkeypatch.setattr(trending_service, "_utc_now", lambda: now)

    result = trending_service.get_trending_video_history(
        db,
        video_id=metadata["video_id"],
        channel_id=9,
        hours=168,
    )

    assert result["range"]["bucket"] == "day"
    assert result["range"]["start_at"].isoformat() == "2026-08-01T07:00:00+00:00"
    assert [point["day"] for point in result["points"]] == [
        "2026-08-01",
        "2026-08-02",
        "2026-08-03",
        "2026-08-04",
        "2026-08-05",
        "2026-08-06",
        "2026-08-07",
    ]
    assert [point["view_count"] for point in result["points"]] == [
        None,
        None,
        130,
        None,
        170,
        None,
        210,
    ]
    assert result["data_quality"]["hourly_points"] == 0
    assert result["data_quality"]["daily_points"] == 3
    assert result["data_quality"]["calendar_points"] == 7
    assert result["data_quality"]["missing_buckets"] == 4
    assert result["data_quality"]["status"] == "partial"
    assert result["summary"]["start_views"] == 100
    assert result["summary"]["end_views"] == 210
    assert result["summary"]["net_view_change"] == 110


def test_video_history_uses_end_minus_start_instead_of_summing_segments(monkeypatch):
    now = datetime(2026, 8, 7, 11, 0, tzinfo=timezone.utc)
    metadata = {
        "channel_id": 1,
        "video_id": "7659674886201281805",
        "title": "Correction example",
        "captured_at": now,
        "channel_handle": "creator",
        "group_name": "ORCAS",
    }
    rows = [{
        "captured_at": datetime(2026, 8, 7, 8, 30, tzinfo=timezone.utc),
        "view_count": 1_000,
        "like_count": 100,
        "comment_count": 10,
        "share_count": 5,
    }, {
        "captured_at": datetime(2026, 8, 7, 9, 30, tzinfo=timezone.utc),
        "view_count": 1_100,
        "like_count": 105,
        "comment_count": 10,
        "share_count": 5,
    }, {
        "captured_at": datetime(2026, 8, 7, 10, 30, tzinfo=timezone.utc),
        "view_count": 1_080,
        "like_count": 104,
        "comment_count": 10,
        "share_count": 5,
    }]
    db = _FakeTrendingDb([
        _RowsResult([metadata]),
        _RowsResult([]),
        _RowsResult(rows),
    ])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)
    monkeypatch.setattr(trending_service, "_utc_now", lambda: now)

    result = trending_service.get_trending_video_history(
        db,
        video_id=metadata["video_id"],
        hours=24,
    )

    assert result["points"][0]["view_change"] is None
    assert result["points"][1]["view_change"] == 100
    assert result["points"][2]["view_change"] == -20
    assert result["points"][2]["views_gained"] == 0
    assert result["points"][2]["growth_from_start"] == 80
    assert result["summary"]["start_views"] == 1_000
    assert result["summary"]["end_views"] == 1_080
    assert result["summary"]["net_view_change"] == 80
    assert result["summary"]["positive_view_growth"] == 80
    assert result["summary"]["view_corrections"] == -20


def test_bot_status_targets_one_hour_channel_rotation(monkeypatch):
    counts = {
        "active_channels": 92,
        "scanned_24h": 92,
        "captcha_channels": 0,
        "backfill_ready_channels": 37,
        "backfill_pending_channels": 55,
        "backfill_videos": 20_000,
    }
    products = {
        "product_videos_ready": 100,
        "product_videos_pending": 20,
    }
    db = _FakeTrendingDb([_RowsResult([counts]), _RowsResult([products])])
    monkeypatch.setattr(trending_service, "ensure_trending_schema", lambda _db: None)
    monkeypatch.delenv("TRENDING_BOT_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("TRENDING_SCAN_MAX_CHANNELS_PER_RUN", raising=False)

    status = trending_service.trending_bot_status(db)

    assert status["scan_interval_seconds"] == 900
    assert status["channels_per_run"] == 24
    assert status["sampling_target_minutes"] == 60
    assert status["estimated_channel_refresh_minutes"] == 60
