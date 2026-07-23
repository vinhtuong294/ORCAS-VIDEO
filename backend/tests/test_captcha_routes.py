import routes.media as media_routes
from services import media_warmup


def test_status_turns_a_stale_backend_circuit_into_recovery(monkeypatch):
    monkeypatch.setattr(
        media_routes,
        "get_captcha_status",
        lambda: {"status": "idle", "required": False, "solved": False},
    )
    monkeypatch.setattr(
        media_routes,
        "crawler_safety_status",
        lambda: {"captcha_detected": True},
    )

    result = media_routes.captcha_status(_payload={"role": "admin"})

    assert result["status"] == "solved"
    assert result["solved"] is True
    assert result["recoveredFrom"] == "SCRAPER_SESSION_RESET"


def test_resume_accepts_an_idle_scraper_after_session_restart(monkeypatch):
    calls = []
    current = {"status": "idle", "required": False, "solved": False}
    monkeypatch.setattr(media_routes, "get_captcha_status", lambda: current)
    monkeypatch.setattr(
        media_routes,
        "complete_captcha",
        lambda: (_ for _ in ()).throw(AssertionError("idle session must not be completed")),
    )
    monkeypatch.setattr(media_routes, "reset_crawler_captcha", lambda: calls.append("reset"))
    monkeypatch.setattr(
        media_warmup,
        "initialize_media_warmup",
        lambda reason: calls.append(reason) or True,
    )
    monkeypatch.setattr(media_routes, "record_audit", lambda *_args, **_kwargs: calls.append("audit"))

    result = media_routes.captcha_resume(payload={"sub": "admin"}, db=object())

    assert result == {
        "status": "success",
        "captcha": current,
        "recoveryScheduled": True,
    }
    assert calls == ["reset", "captcha_resolved", "audit"]
