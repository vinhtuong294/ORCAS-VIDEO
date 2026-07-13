import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.ai.api as ai_api
import services.ai.tool_chat as tool_chat


def setup_function():
    tool_chat._session_contexts.clear()


def test_multi_metric_question_is_not_truncated_by_video_fast_path():
    result = ai_api._uploaded_video_count_payload(
        object(),
        "TF267 có bao nhiêu đơn, video và account trong 7 ngày?",
    )
    assert result is None


def test_weather_question_is_refused_without_database_or_tools():
    result = ai_api.chat_with_ai(object(), "Thời tiết hôm nay thế nào?")
    assert "không có dữ liệu thời tiết trực tiếp" in result["answer"]
    assert result["source"] == "orcas-local"


def test_session_stores_structured_entity_for_follow_up():
    tool_chat._save_session_ctx(
        "session-1",
        "get_leaderboard",
        {"entity_type": "shop", "metric": "orders", "days": 7},
        "TF158 đang dẫn đầu.",
        {"results": [{"shop_name": "TF158", "user_name": "NhiHTP", "total_orders": 181}]},
    )

    context = tool_chat._get_session_ctx_str("session-1")
    args = tool_chat._apply_session_references(
        "session-1",
        "Shop đó có sản phẩm nào nhiều đơn nhất?",
        "get_top_products",
        {"metric": "orders"},
    )

    assert "current_shop=TF158" in context
    assert args["shop_name"] == "TF158"


def test_route_enrichment_recovers_shop_metric_and_period(monkeypatch):
    monkeypatch.setattr(tool_chat, "_resolve_entity_value", lambda _db, _arg, value: value.upper())
    args = tool_chat._enrich_route_args(
        object(),
        None,
        "Video nào của TF267 có nhiều view nhất trong 14 ngày?",
        "get_top_videos",
        {"creator_name": "TF267"},
    )
    assert args["shop_name"] == "TF267"
    assert args["metric"] == "views"
    assert args["days"] == 14
    assert "creator_name" not in args


def test_causal_order_question_corrects_cadence_route():
    route = tool_chat._normalize_semantic_route(
        "Tại sao TF267 đăng nhiều video nhưng ít đơn?",
        {
            "tool": "get_upload_cadence",
            "args": {"creator_name": "TF267"},
            "needs_synthesis": True,
            "multi_tools": False,
        },
    )
    assert route["tool"] == "get_entity_detail"
    assert route["args"]["entity_type"] == "shop"
    assert route["needs_synthesis"] is True


def test_entity_fallback_contains_all_core_metrics():
    answer = tool_chat._fallback_from_tool_results([{
        "tool": "get_entity_detail",
        "data": {
            "entity_type": "shop",
            "queried": "TF267",
            "days": 7,
            "stats": {
                "shop_name": "TF267",
                "owner": "TrangNTH",
                "orders": 27,
                "sold": 25,
                "videos": 51,
                "creators_in_period": 2,
                "products": 34,
                "total_views": 33463,
            },
        },
    }])

    assert "27 đơn từ video" in answer
    assert "51 video mới đăng" in answer
    assert "2 account" in answer
    assert "34 sản phẩm" in answer
    assert "33,463 view" in answer


def test_leaderboard_fallback_uses_requested_metric():
    answer = tool_chat._fallback_from_tool_results([{
        "tool": "get_leaderboard",
        "data": {
            "metric": "videos",
            "results": [{"shop_name": "TF158", "total_orders": 181, "total_videos": 23}],
        },
    }])
    assert "23 video mới đăng" in answer
    assert "181 đơn" not in answer


def test_order_leaderboard_fallback_names_video_order_metric():
    answer = tool_chat._fallback_from_tool_results([{
        "tool": "get_leaderboard",
        "data": {
            "metric": "orders",
            "results": [{"shop_name": "TF158", "total_orders": 181, "total_videos": 23}],
        },
    }])

    assert "181 đơn từ video" in answer


def test_semantic_router_executes_selected_tool_and_keeps_context(monkeypatch):
    monkeypatch.setattr(tool_chat, "_gemini_api_keys", lambda: ["test-key"])
    monkeypatch.setattr(tool_chat, "_light_data_quality", lambda _db: {"latest_report_date": "2026-07-08"})
    monkeypatch.setattr(tool_chat, "_resolve_entity_value", lambda _db, _arg, value: value)
    monkeypatch.setattr(tool_chat, "_router_call", lambda *_args, **_kwargs: {
        "tool": "get_entity_detail",
        "args": {"entity_type": "shop", "name": "TF267", "days": 7},
        "needs_synthesis": False,
        "multi_tools": False,
    })
    monkeypatch.setattr(tool_chat, "_run_tool", lambda *_args, **_kwargs: {
        "entity_type": "shop",
        "queried": "TF267",
        "days": 7,
        "stats": {
            "shop_name": "TF267",
            "owner": "TrangNTH",
            "orders": 27,
            "sold": 25,
            "videos": 51,
            "creators_in_period": 2,
            "products": 34,
            "total_views": 33463,
        },
    })

    result = tool_chat.chat_with_ai_tools(
        object(),
        "TF267 có bao nhiêu đơn, video và account trong 7 ngày?",
        session_id="session-2",
    )

    assert "27 đơn" in result["answer"]
    assert "51 video mới đăng" in result["answer"]
    assert "current_shop=TF267" in tool_chat._get_session_ctx_str("session-2")


def test_tool_scope_guard_rejects_foreign_seller_without_querying_db():
    assert tool_chat._tool_args_outside_scope(
        object(),
        "get_entity_detail",
        {"entity_type": "seller", "name": "NghiaBH", "days": 7},
        "NhiHTP",
    ) is True
    assert tool_chat._tool_args_outside_scope(
        object(),
        "get_entity_detail",
        {"entity_type": "seller", "name": "NhiHTP", "days": 7},
        "NhiHTP",
    ) is False


def test_semantic_router_blocks_foreign_seller_before_tool_execution(monkeypatch):
    monkeypatch.setattr(tool_chat, "_gemini_api_keys", lambda: ["test-key"])
    monkeypatch.setattr(tool_chat, "_light_data_quality", lambda _db: {"latest_report_date": "2026-07-08"})
    monkeypatch.setattr(tool_chat, "_router_call", lambda *_args, **_kwargs: {
        "tool": "get_entity_detail",
        "args": {"entity_type": "seller", "name": "NghiaBH", "days": 7},
        "needs_synthesis": False,
        "multi_tools": False,
    })

    def fail_if_queried(*_args, **_kwargs):
        raise AssertionError("Foreign seller query must not reach a data tool")

    monkeypatch.setattr(tool_chat, "_run_tool", fail_if_queried)

    result = tool_chat.chat_with_ai_tools(
        object(),
        "NghiaBH shops?",
        user_name="NhiHTP",
    )

    assert result["source"] == "orcas-scope-guard"
    assert result["analysis_mode"] == "seller_scope_denied"
    assert "NhiHTP" in result["answer"]


def test_chat_scope_preflight_runs_before_uploaded_video_fast_path(monkeypatch):
    blocked = {
        "title": "",
        "answer": "blocked",
        "source": "orcas-scope-guard",
    }
    monkeypatch.setattr(
        tool_chat,
        "scoped_chat_guard_response",
        lambda _db, _message, _scope: blocked,
    )

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("Fast path must not run after scope denial")

    monkeypatch.setattr(ai_api, "_uploaded_video_count_payload", fail_if_called)

    result = ai_api.chat_with_ai(
        object(),
        "Shop TF238 has how many orders?",
        user_name="NhiHTP",
    )

    assert result is blocked


class FakeScalarRows:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self

    def all(self):
        return self.values


class FakeScopedEntityDb:
    def execute(self, statement, _params=None):
        sql = str(statement)
        if "FROM sellers" in sql:
            return FakeScalarRows(["NhiHTP", "NghiaBH", "DuyenNTM"])
        if "SELECT shop_name FROM shops" in sql:
            return FakeScalarRows(["TF158", "Tiktok6", "TSU121"])
        raise AssertionError(f"Unexpected scope query: {sql}")


def test_message_scope_guard_blocks_foreign_entities_without_blocking_product_codes():
    db = FakeScopedEntityDb()

    assert tool_chat._message_targets_outside_scope(
        db, "NghiaBH shops?", "NhiHTP"
    ) is True
    assert tool_chat._message_targets_outside_scope(
        db, "Shop cua Nghia co gi?", "NhiHTP"
    ) is True
    assert tool_chat._message_targets_outside_scope(
        db, "Shop TF238 co bao nhieu video?", "NhiHTP"
    ) is True
    assert tool_chat._message_targets_outside_scope(
        db, "Shop TF158 co bao nhieu video?", "NhiHTP"
    ) is False
    assert tool_chat._message_targets_outside_scope(
        db, "iPhone15 dang trend khong?", "NhiHTP"
    ) is False
