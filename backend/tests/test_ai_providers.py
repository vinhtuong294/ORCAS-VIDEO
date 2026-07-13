import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.ai.providers import _gemini_thinking_config


def test_gemini_3_uses_thinking_level(monkeypatch):
    monkeypatch.delenv("GEMINI_THINKING_LEVEL", raising=False)

    assert _gemini_thinking_config("gemini-3.5-flash") == {"thinkingLevel": "minimal"}


def test_gemini_25_disables_thinking_for_short_json():
    assert _gemini_thinking_config("gemini-2.5-flash") == {"thinkingBudget": 0}


def test_invalid_gemini_3_thinking_level_falls_back(monkeypatch):
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "invalid")

    assert _gemini_thinking_config("gemini-3.5-flash") == {"thinkingLevel": "minimal"}
