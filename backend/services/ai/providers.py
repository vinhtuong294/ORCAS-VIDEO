"""services.ai.providers — tách từ ai_service.py (giữ nguyên logic)."""

import os
import re
import json
import logging
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from decimal import Decimal

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import text

from services.prediction_service import run_prediction
from services.anomaly_service import detect_anomalies


from services.ai.prompts import *  # noqa: F401,F403

AI_ENV_PATH_LOCAL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".env")
load_dotenv(AI_ENV_PATH_LOCAL, override=False)

__all__ = ['AI_ENV_PATH', 'GEMINI_ENDPOINT', 'DEFAULT_MODEL', 'NVIDIA_ENDPOINT', 'NVIDIA_MODEL', 'PROVIDER_TIMEOUT_SECONDS', '_extract_json', '_text_panel', '_call_nvidia_deepseek_json', '_gemini_api_keys', '_call_gemini_json', '_call_ai_json']

AI_ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

NVIDIA_ENDPOINT = os.getenv("NVIDIA_ENDPOINT", "https://integrate.api.nvidia.com/v1/chat/completions")

NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "deepseek-ai/deepseek-v4-flash")

PROVIDER_TIMEOUT_SECONDS = int(os.getenv("AI_PROVIDER_TIMEOUT_SECONDS", "8"))


def _gemini_thinking_config(model):
    """Use the model-family-specific thinking control for short JSON tasks."""
    model_name = str(model or "").strip().lower()
    if model_name.startswith("gemini-3"):
        level = os.getenv("GEMINI_THINKING_LEVEL", "minimal").strip().lower()
        if level not in {"minimal", "low", "medium", "high"}:
            level = "minimal"
        return {"thinkingLevel": level}
    return {"thinkingBudget": 0}

def _extract_json(text_value):
    if not text_value:
        return None

    cleaned = text_value.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fenced:
        cleaned = fenced.group(1).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                return None
    return None

def _text_panel(text_value):
    cleaned = (text_value or "").strip()
    cleaned = re.sub(r"^```(?:json|text)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    # The model sometimes emits a (possibly truncated) JSON object even here.
    # Never surface raw JSON to the user — salvage the human-readable answer.
    if cleaned.startswith("{"):
        parsed = _extract_json(cleaned)
        if isinstance(parsed, dict):
            return {
                "title": str(parsed.get("title") or "Trò chuyện").strip(),
                "answer": str(parsed.get("answer") or parsed.get("summary") or "").strip(),
                "reasons": parsed.get("reasons") or [],
                "top_items": parsed.get("top_items") or [],
                "next_actions": parsed.get("next_actions") or [],
            }
        # Truncated/invalid JSON: pull the "answer" string out by hand if present.
        match = re.search(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)', cleaned)
        if match:
            answer = (
                match.group(1)
                .replace('\\"', '"').replace("\\n", "\n").replace("\\t", " ")
            )
            return {"title": "Trò chuyện", "answer": answer.strip(),
                    "reasons": [], "top_items": [], "next_actions": []}
        # Nothing readable to recover from the JSON blob.
        cleaned = "Mình chưa kịp soạn xong câu trả lời, bạn thử hỏi lại giúp mình nhé."

    return {
        "title": "Trò chuyện",
        "answer": cleaned,
        "reasons": [],
        "top_items": [],
        "next_actions": [],
    }

def _call_nvidia_deepseek_json(
    prompt,
    system_prompt=ANALYST_SYSTEM_PROMPT,
    temperature=0.35,
    max_tokens=900,
    allow_text_fallback=False,
):
    api_key = (
        os.getenv("NVIDIA_DEEPSEEK_API_KEY")
        or os.getenv("NVIDIA_API_KEY")
        or os.getenv("DEEPSEEK_API_KEY")
    )
    if not api_key:
        return None, None

    body = {
        "model": NVIDIA_MODEL,
        "messages": [
            {
                "role": "system",
                "content": system_prompt,
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "top_p": 0.95,
        "max_tokens": max_tokens,
        "stream": False,
    }

    request = urllib.request.Request(
        NVIDIA_ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=PROVIDER_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text_value = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = _extract_json(text_value)
        if isinstance(parsed, dict):
            return parsed, "nvidia-deepseek"
        if allow_text_fallback and text_value.strip():
            return _text_panel(text_value), "nvidia-deepseek"
    except urllib.error.HTTPError as exc:
        logging.warning("NVIDIA DeepSeek HTTP fallback: %s", exc)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        logging.warning("NVIDIA DeepSeek analysis fallback: %s", exc)

    return None, None

def _gemini_api_keys():
    keys = []
    raw_keys = os.getenv("GEMINI_API_KEYS", "")
    for item in raw_keys.replace(";", ",").split(","):
        key = item.strip()
        if key and key not in keys:
            keys.append(key)

    single_key = os.getenv("GEMINI_API_KEY", "").strip()
    if single_key and single_key not in keys:
        keys.append(single_key)
    return keys

def _call_gemini_json(
    prompt,
    system_prompt=ANALYST_SYSTEM_PROMPT,
    temperature=0.35,
    max_tokens=900,
    allow_text_fallback=False,
):
    api_keys = _gemini_api_keys()
    if not api_keys:
        return None, None

    body = {
        "systemInstruction": {
            "parts": [{
                "text": system_prompt
            }]
        },
        "contents": [{
            "role": "user",
            "parts": [{"text": prompt}],
        }],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
            "responseMimeType": "application/json",
            "thinkingConfig": _gemini_thinking_config(DEFAULT_MODEL),
        },
    }

    for index, api_key in enumerate(api_keys, start=1):
        request = urllib.request.Request(
            GEMINI_ENDPOINT.format(model=DEFAULT_MODEL),
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=PROVIDER_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
            parts = payload.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            text_value = "\n".join(part.get("text", "") for part in parts)
            parsed = _extract_json(text_value)
            if isinstance(parsed, dict):
                return parsed, "gemini"
            if allow_text_fallback and text_value.strip():
                return _text_panel(text_value), "gemini"
            # The model replied but with unusable JSON; another key would just
            # repeat the same output, so stop trying the rest.
            break
        except urllib.error.HTTPError as exc:
            logging.warning("Gemini HTTP fallback for key #%s: %s", index, exc)
            # Only quota/auth errors are key-specific and worth another key.
            # Any other HTTP status repeats across keys, so fail fast.
            if exc.code not in (401, 403, 429):
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            logging.warning("Gemini analysis fallback for key #%s: %s", index, exc)
            # A network timeout / unreachable endpoint hits every key the same
            # way; retrying the others only multiplies the wait.
            break

    return None, None

def _call_ai_json(
    prompt,
    fallback,
    system_prompt=ANALYST_SYSTEM_PROMPT,
    temperature=0.15,
    max_tokens=900,
    allow_text_fallback=False,
):
    payload, source = _call_nvidia_deepseek_json(
        prompt,
        system_prompt=system_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        allow_text_fallback=allow_text_fallback,
    )
    if source:
        return payload, source

    payload, source = _call_gemini_json(
        prompt,
        system_prompt=system_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        allow_text_fallback=allow_text_fallback,
    )
    if source:
        return payload, source

    return fallback, "local"
