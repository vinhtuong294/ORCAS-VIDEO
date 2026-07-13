import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import cache


def setup_function():
    cache.clear_cache()


def test_cached_json_reuses_value():
    calls = []

    first = cache.cached_json(("key",), 60, lambda: calls.append(1) or {"value": 1})
    second = cache.cached_json(("key",), 60, lambda: calls.append(2) or {"value": 2})

    assert first == {"value": 1}
    assert second == {"value": 1}
    assert calls == [1]


def test_clear_cache_prevents_stale_inflight_write():
    started = threading.Event()
    release = threading.Event()
    result = {}

    def slow_factory():
        started.set()
        release.wait(timeout=5)
        return {"value": "old"}

    thread = threading.Thread(
        target=lambda: result.setdefault("old", cache.cached_json(("key",), 60, slow_factory))
    )
    thread.start()
    assert started.wait(timeout=2)

    cache.clear_cache()
    new_value = cache.cached_json(("key",), 60, lambda: {"value": "new"})
    release.set()
    thread.join(timeout=5)

    current = cache.cached_json(("key",), 60, lambda: {"value": "unexpected"})
    assert result["old"] == {"value": "old"}
    assert new_value == {"value": "new"}
    assert current == {"value": "new"}
    assert cache.cache_stats()["stale_writes"] >= 1


def test_cache_is_bounded(monkeypatch):
    monkeypatch.setenv("CACHE_MAX_ENTRIES", "2")

    for index in range(3):
        cache.cached_json((index,), 60, lambda index=index: index)

    stats = cache.cache_stats()
    assert stats["entries"] == 2
    assert stats["evictions"] >= 1


def test_stale_value_returns_while_background_refreshes():
    started = threading.Event()
    release = threading.Event()
    key = ("stale-while-revalidate",)

    cache.cached_json(key, 60, lambda: {"value": "old"})
    cache.clear_cache()

    def refresh():
        started.set()
        release.wait(timeout=5)
        return {"value": "new"}

    stale = cache.cached_json(
        key,
        60,
        lambda: {"value": "unexpected"},
        stale_while_revalidate=True,
        background_factory=refresh,
    )
    assert stale == {"value": "old"}
    assert started.wait(timeout=2)

    release.set()
    current = cache.cached_json(key, 60, lambda: {"value": "unexpected"})
    assert current == {"value": "new"}
    assert cache.cache_stats()["stale_hits"] >= 1
