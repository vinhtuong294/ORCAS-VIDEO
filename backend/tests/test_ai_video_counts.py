import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.ai.api as ai_api
from services.ai.panels import _notable_fallback_insights, _shop_insight_row


def test_shop_insight_distinguishes_uploaded_and_observed_videos():
    insight = _shop_insight_row(
        {
            "shop_name": "TF267",
            "orders": 27,
            "sold": 25,
            "products": 34,
            "videos": 51,
            "observed_videos": 248,
        },
        "warning",
        "Shop TF267 cần xem lại.",
    )

    assert insight["item"]["videos"] == 51
    assert insight["item"]["uploaded_videos"] == 51
    assert insight["item"]["observed_videos"] == 248
    assert insight["item"]["video_metric"] == "uploaded"
    assert insight["item"]["video_orders"] == 27
    assert insight["item"]["order_metric"] == "video_attributed"


def test_analyze_recomputes_stale_shop_video_count(monkeypatch):
    monkeypatch.setattr(ai_api, "_store_stats", lambda *_args, **_kwargs: [{
        "shop_name": "TF267",
        "orders": 27,
        "sold": 25,
        "products": 34,
        "videos": 51,
        "observed_videos": 248,
    }])
    monkeypatch.setattr(ai_api, "_store_drilldown_context", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(ai_api, "_light_data_quality", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        ai_api,
        "_call_ai_json",
        lambda _prompt, fallback, *_args, **_kwargs: (fallback, "local"),
    )

    result = ai_api.analyze_insight(object(), {
        "sentence": "Shop TF267 nhiều video nhưng ra đơn yếu, nên xem lại.",
        "item": {
            "shop_name": "TF267",
            "orders": 27,
            "videos": 248,
            "period": "weekly",
        },
    })

    assert "51 video mới đăng" in result["answer"]
    assert "248 video được theo dõi" in result["answer"]
    assert "248 video mới đăng" not in result["answer"]
    assert "27 đơn từ video" in result["answer"]


def test_analyze_recomputes_stale_seller_video_count(monkeypatch):
    monkeypatch.setattr(ai_api, "_seller_stats", lambda *_args, **_kwargs: [{
        "user_name": "TrangNTH",
        "orders": 42,
        "creators": 4,
        "videos": 104,
        "observed_videos": 528,
    }])
    monkeypatch.setattr(ai_api, "_light_data_quality", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        ai_api,
        "_call_ai_json",
        lambda _prompt, fallback, *_args, **_kwargs: (fallback, "local"),
    )

    result = ai_api.analyze_insight(object(), {
        "sentence": "TrangNTH có video nhưng đơn còn thấp, cần hỗ trợ.",
        "item": {
            "user_name": "TrangNTH",
            "orders": 42,
            "videos": 101,
            "period": "weekly",
        },
    })

    assert "104 video mới đăng" in result["answer"]
    assert "528 video được theo dõi" in result["answer"]
    assert "101 video mới đăng" not in result["answer"]
    assert "42 đơn từ video" in result["answer"]


def test_verified_insights_use_video_order_leaders_and_scope_language():
    stores = [
        {"shop_name": "TF158", "user_name": "NhiHTP", "orders": 181, "sold": 170, "videos": 23},
        {"shop_name": "TF188", "user_name": "TrangNTH", "orders": 12, "sold": 10, "videos": 30},
    ]
    sellers = [
        {"user_name": "DuyenNTM", "orders": 363, "videos": 75},
        {"user_name": "NhiHTP", "orders": 357, "videos": 66},
    ]

    admin_insights = _notable_fallback_insights(stores, sellers, period="weekly")
    assert admin_insights[0]["item"]["shop_name"] == "TF158"
    assert "đơn từ video" in admin_insights[0]["sentence"]
    assert "toàn hệ thống" in admin_insights[0]["sentence"]
    assert admin_insights[2]["item"]["user_name"] == "DuyenNTM"
    assert "đơn từ video" in admin_insights[2]["sentence"]

    scoped_insights = _notable_fallback_insights(
        stores[:1],
        sellers[1:],
        period="weekly",
        seller_scope="NhiHTP",
    )
    assert "trong phạm vi NhiHTP" in scoped_insights[0]["sentence"]
    assert "không so sánh với seller ngoài phạm vi" in scoped_insights[1]["sentence"]


def test_daily_insights_do_not_delegate_leader_selection_to_gemini(monkeypatch):
    monkeypatch.setattr(ai_api, "_store_stats", lambda *_args, **_kwargs: [
        {"shop_name": "TF158", "orders": 181, "sold": 170, "videos": 23},
        {"shop_name": "TF188", "orders": 12, "sold": 10, "videos": 30},
    ])
    monkeypatch.setattr(ai_api, "_seller_stats", lambda *_args, **_kwargs: [
        {"user_name": "DuyenNTM", "orders": 363, "videos": 75},
        {"user_name": "NhiHTP", "orders": 357, "videos": 66},
    ])
    monkeypatch.setattr(ai_api, "_light_data_quality", lambda _db: {})
    monkeypatch.setattr(
        ai_api,
        "_call_ai_json",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("Gemini must not select leaders")),
    )

    result = ai_api.get_daily_insights(object(), period="weekly")

    assert result["source"] == "orcas-analytics"
    assert result["insights"][0]["item"]["shop_name"] == "TF158"
    assert result["insights"][2]["item"]["user_name"] == "DuyenNTM"
    assert all("đơn từ video" in question for question in result["quick_questions"])


def test_chat_answers_shop_uploaded_video_count_without_gemini(monkeypatch):
    monkeypatch.setattr(ai_api, "_all_shops_from_table", lambda _db: {"TF267": "TrangNTH"})
    monkeypatch.setattr(ai_api, "_store_stats", lambda *_args, **_kwargs: [{
        "shop_name": "TF267",
        "videos": 51,
        "observed_videos": 248,
    }])
    monkeypatch.setattr(ai_api, "_light_data_quality", lambda _db: {
        "latest_report_date": "2026-07-08",
    })

    for question in (
        "TF267 up bao nhiêu video trong 7 ngày qua?",
        "Số lượng video shop TF267 upload trong 7 ngày qua là bao nhiêu?",
    ):
        result = ai_api._uploaded_video_count_payload(object(), question)
        assert result["analysis_mode"] == "read_only_uploaded_video_count"
        assert "đăng mới 51 video" in result["answer"]
        assert "theo dõi 248 video" in result["answer"]
        assert result["top_items"][0]["value"] == "51"
