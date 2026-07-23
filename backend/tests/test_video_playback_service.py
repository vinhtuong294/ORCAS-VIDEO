import io
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from services import video_playback_service as playback


ASSET = {
    "user_name": "Seller A",
    "shop_name": "Shop A",
    "entity_type": "video",
    "entity_id": "7659572980258721038",
    "status": "ready",
    "canonical_url": "https://www.tiktok.com/@merrymotion/video/7659572980258721038",
}


def test_playback_token_round_trip_and_path():
    token = playback.create_video_playback_token(ASSET, now=1000, secret="test-secret")
    payload = playback.verify_video_playback_token(token, now=1001, secret="test-secret")

    assert payload["username"] == "merrymotion"
    assert payload["video_id"] == ASSET["entity_id"]
    path = playback.create_video_playback_path(ASSET, now=1000, secret="test-secret")
    assert path.startswith("/media/video/play?token=")


def test_playback_token_rejects_tampering_and_expiry():
    token = playback.create_video_playback_token(ASSET, now=1000, secret="test-secret")
    with pytest.raises(ValueError, match="VIDEO_PLAYBACK_TOKEN_INVALID"):
        playback.verify_video_playback_token(f"{token[:-1]}x", now=1001, secret="test-secret")
    with pytest.raises(ValueError, match="VIDEO_PLAYBACK_TOKEN_EXPIRED"):
        playback.verify_video_playback_token(
            token,
            now=1000 + playback.PLAYBACK_TOKEN_TTL_SECONDS + 1,
            secret="test-secret",
        )


def test_playback_path_requires_ready_video_with_valid_canonical_url():
    assert playback.create_video_playback_path({**ASSET, "status": "failed"}) is None
    assert playback.create_video_playback_path({**ASSET, "entity_type": "product"}) is None
    assert playback.create_video_playback_path({**ASSET, "canonical_url": "https://example.com/video"}) is None


def test_open_playback_stream_forwards_range_and_api_key(monkeypatch):
    captured = {}

    class Response(io.BytesIO):
        status = 206
        headers = {
            "Content-Type": "video/mp4",
            "Content-Length": "1024",
            "Content-Range": "bytes 0-1023/5000",
            "Accept-Ranges": "bytes",
        }

    class Opener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return Response(b"x" * 1024)

    monkeypatch.setattr(playback.urllib.request, "build_opener", lambda *_args: Opener())
    monkeypatch.setenv("TIKTOK_SCRAPER_BASE_URL", "http://scraper:3000")
    monkeypatch.setenv("TIKTOK_SCRAPER_API_KEY", "api-key")
    result = playback.open_video_playback_stream(
        "merrymotion",
        ASSET["entity_id"],
        range_header="bytes=0-1023",
    )

    query = parse_qs(urlsplit(captured["request"].full_url).query)
    assert query == {"username": ["merrymotion"], "videoId": [ASSET["entity_id"]]}
    assert captured["request"].get_header("Range") == "bytes=0-1023"
    assert captured["request"].get_header("X-api-key") == "api-key"
    assert result.status_code == 206
    assert result.headers["Content-Range"] == "bytes 0-1023/5000"
    result.response.close()


def test_enqueue_video_prefetch_posts_bounded_json_with_api_key(monkeypatch):
    captured = {}

    class Response(io.BytesIO):
        status = 202

        def __init__(self):
            super().__init__(json.dumps({
                "status": "accepted",
                "items": [{"videoId": ASSET["entity_id"], "status": "queued"}],
            }).encode("utf-8"))

    class Opener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return Response()

    monkeypatch.setattr(playback.urllib.request, "build_opener", lambda *_args: Opener())
    monkeypatch.setenv("TIKTOK_SCRAPER_BASE_URL", "http://scraper:3000")
    monkeypatch.setenv("TIKTOK_SCRAPER_API_KEY", "api-key")

    result = playback.enqueue_video_prefetch([{
        "username": "merrymotion",
        "videoId": ASSET["entity_id"],
    }])

    request = captured["request"]
    assert request.full_url == "http://scraper:3000/api/video-prefetch"
    assert request.method == "POST"
    assert request.get_header("X-api-key") == "api-key"
    assert json.loads(request.data) == {
        "items": [{"username": "merrymotion", "videoId": ASSET["entity_id"]}]
    }
    assert result["status"] == "accepted"


def test_enqueue_video_prefetch_rejects_oversized_or_invalid_batches():
    with pytest.raises(ValueError, match="items must contain"):
        playback.enqueue_video_prefetch([])
    with pytest.raises(ValueError, match="items must contain"):
        playback.enqueue_video_prefetch([
            {"username": "creator", "videoId": str(7659572980258721038 + index)}
            for index in range(playback.VIDEO_PREFETCH_MAX_ITEMS + 1)
        ])
    with pytest.raises(ValueError, match="VIDEO_PLAYBACK_USERNAME_INVALID"):
        playback.enqueue_video_prefetch([{
            "username": "../unsafe",
            "videoId": ASSET["entity_id"],
        }])
