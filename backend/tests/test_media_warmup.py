from services import media_warmup
from services.media_warmup import _candidate_batches, _candidate_sql


def _item(entity_type, entity_id, user_name, shop_name):
    return {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "user_name": user_name,
        "shop_name": shop_name,
    }


def test_candidate_batches_deduplicate_provider_work_and_bound_request_size():
    candidates = [
        _item("product", "1", "seller-a", "shop-a"),
        _item("product", "1", "seller-b", "shop-b"),
        _item("product", "2", "seller-a", "shop-a"),
        _item("product", "3", "seller-a", "shop-a"),
        _item("video", "4", "seller-a", "shop-a"),
    ]

    batches = _candidate_batches(candidates, max_unique_entities=2, max_items=3)

    assert [len(batch) for batch in batches] == [3, 2]
    assert [
        len({(item["entity_type"], item["entity_id"]) for item in batch})
        for batch in batches
    ] == [2, 2]


def test_candidate_batches_split_a_single_entity_with_many_scopes():
    candidates = [
        _item("product", "1", f"seller-{index}", f"shop-{index}")
        for index in range(5)
    ]

    batches = _candidate_batches(candidates, max_unique_entities=3, max_items=2)

    assert [len(batch) for batch in batches] == [2, 2, 1]


def test_candidate_sql_can_select_products_only_and_apply_limit():
    sql = _candidate_sql(("product",), limited=True)

    assert "'product'::TEXT" in sql
    assert "'video'::TEXT" not in sql
    assert "LIMIT :max_items" in sql
    assert "media_assets" in sql
    assert "TRIM(CAST(t.product_id AS TEXT)) ~ '^[0-9]+$'" in sql
    assert ":retry_failed_assets" in sql
    assert ":retry_captcha_assets" in sql
    assert ":refresh_ready_assets" in sql


def test_candidate_sql_filters_invalid_video_ids():
    sql = _candidate_sql(("video",), limited=False)

    assert "TRIM(CAST(t.video_id AS TEXT)) ~ '^[0-9]+$'" in sql
    assert "LIMIT :max_items" not in sql


def test_captcha_recovery_is_queued_while_another_warmup_is_running(monkeypatch):
    class ActiveWorker:
        @staticmethod
        def is_alive():
            return True

    previous_state = media_warmup.media_warmup_status()
    monkeypatch.setattr(media_warmup, "_WORKER", ActiveWorker())
    monkeypatch.setattr(media_warmup, "_PENDING_REASON", None)
    try:
        media_warmup._update_state(reason="video_data_changed", pending_reason=None)

        scheduled = media_warmup.initialize_media_warmup(reason="captcha_resolved")

        assert scheduled is True
        assert media_warmup._PENDING_REASON == "captcha_resolved"
        assert media_warmup.media_warmup_status()["pending_reason"] == "captcha_resolved"
    finally:
        media_warmup._update_state(**previous_state)
