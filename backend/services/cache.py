import logging
import os
import time
from collections import OrderedDict
from threading import Event, Lock, Thread


_CACHE = OrderedDict()
_INFLIGHT = {}
_LOCK = Lock()
_GENERATION = 0
_STATS = {
    "hits": 0,
    "misses": 0,
    "evictions": 0,
    "stale_writes": 0,
    "stale_hits": 0,
    "background_refreshes": 0,
    "background_errors": 0,
}


def _max_entries():
    return max(1, int(os.getenv("CACHE_MAX_ENTRIES", "128")))


def _prune_locked(now):
    while len(_CACHE) > _max_entries():
        _CACHE.popitem(last=False)
        _STATS["evictions"] += 1


def _store_value_locked(key, value, ttl_seconds, generation, inflight):
    if generation == _GENERATION:
        _CACHE[key] = {
            "expires_at": time.monotonic() + ttl_seconds,
            "value": value,
        }
        _CACHE.move_to_end(key)
        _prune_locked(time.monotonic())
    else:
        _STATS["stale_writes"] += 1
    inflight["value"] = value


def _refresh_in_background(key, ttl_seconds, factory, generation, inflight_key, inflight):
    try:
        value = factory()
        with _LOCK:
            _store_value_locked(key, value, ttl_seconds, generation, inflight)
    except Exception as exc:
        logging.exception("Background cache refresh failed for %r", key)
        with _LOCK:
            _STATS["background_errors"] += 1
            inflight["error"] = exc
    finally:
        with _LOCK:
            _INFLIGHT.pop(inflight_key, None)
            inflight["event"].set()


def cached_json(
    key,
    ttl_seconds,
    factory,
    *,
    stale_while_revalidate=False,
    background_factory=None,
):
    now = time.monotonic()
    background = None
    stale_value = None
    has_stale_value = False
    with _LOCK:
        _prune_locked(now)
        generation = _GENERATION
        hit = _CACHE.get(key)
        if hit and hit["expires_at"] > now:
            _CACHE.move_to_end(key)
            _STATS["hits"] += 1
            return hit["value"]

        inflight_key = (generation, key)
        inflight = _INFLIGHT.get(inflight_key)
        if stale_while_revalidate and hit is not None:
            _CACHE.move_to_end(key)
            _STATS["stale_hits"] += 1
            stale_value = hit["value"]
            has_stale_value = True
            if inflight is None:
                inflight = {"event": Event(), "value": None, "error": None}
                _INFLIGHT[inflight_key] = inflight
                _STATS["background_refreshes"] += 1
                background = Thread(
                    target=_refresh_in_background,
                    args=(
                        key,
                        ttl_seconds,
                        background_factory or factory,
                        generation,
                        inflight_key,
                        inflight,
                    ),
                    daemon=True,
                )
        else:
            _STATS["misses"] += 1
            if inflight is None:
                inflight = {"event": Event(), "value": None, "error": None}
                _INFLIGHT[inflight_key] = inflight
                owner = True
            else:
                owner = False

    if has_stale_value:
        if background is not None:
            background.start()
        return stale_value

    if not owner:
        completed = inflight["event"].wait(timeout=300)
        if not completed:
            raise TimeoutError("Timed out waiting for cached computation.")
        if inflight.get("error") is not None:
            raise inflight["error"]
        with _LOCK:
            hit = _CACHE.get(key)
            if hit and hit["expires_at"] > time.monotonic():
                _CACHE.move_to_end(key)
                return hit["value"]
        return inflight.get("value")

    try:
        value = factory()

        with _LOCK:
            _store_value_locked(key, value, ttl_seconds, generation, inflight)
        return value
    except Exception as exc:
        with _LOCK:
            inflight["error"] = exc
        raise
    finally:
        with _LOCK:
            _INFLIGHT.pop(inflight_key, None)
            inflight["event"].set()


def clear_cache():
    global _GENERATION
    with _LOCK:
        _GENERATION += 1
        for item in _CACHE.values():
            item["expires_at"] = 0
        return _GENERATION


def cache_generation():
    with _LOCK:
        return _GENERATION


def cache_stats():
    with _LOCK:
        now = time.monotonic()
        live_entries = sum(item["expires_at"] > now for item in _CACHE.values())
        return {
            **_STATS,
            "generation": _GENERATION,
            "entries": len(_CACHE),
            "live_entries": live_entries,
            "stale_entries": len(_CACHE) - live_entries,
            "inflight": len(_INFLIGHT),
            "max_entries": _max_entries(),
        }
