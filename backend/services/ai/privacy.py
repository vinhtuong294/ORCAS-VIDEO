"""services.ai.privacy — tách từ ai_service.py (giữ nguyên logic)."""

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


__all__ = ['PROVIDER_IDENTIFIER_FIELDS', '_provider_safe_value', '_replace_raw_identifiers', '_provider_safe_payload', '_restore_provider_aliases']

PROVIDER_IDENTIFIER_FIELDS = {
    "product": "Product",
    "shop_name": "Shop",
    "user_name": "Seller",
    "creator_name": "Creator",
    "video_id": "Video",
    "name": "Item",
}

def _provider_safe_value(field, value, aliases):
    if value is None:
        return value
    if field not in PROVIDER_IDENTIFIER_FIELDS:
        return value
    key = (field, str(value))
    if key not in aliases:
        prefix = PROVIDER_IDENTIFIER_FIELDS[field]
        aliases[key] = f"{prefix} {sum(1 for item in aliases if item[0] == field) + 1}"
    return aliases[key]

def _replace_raw_identifiers(text_value, aliases):
    redacted = text_value
    replacements = []
    for (_, raw), alias in aliases.items():
        replacements.append((raw, alias))
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9'._-]*", raw)
        for size in (3, 2):
            if len(tokens) >= size:
                fragment = " ".join(tokens[:size])
                if len(fragment) >= 8:
                    replacements.append((fragment, alias))
    replacements = sorted(
        set(replacements),
        key=lambda item: len(item[0]),
        reverse=True,
    )
    for raw, alias in replacements:
        if raw:
            redacted = re.sub(re.escape(raw), alias, redacted, flags=re.IGNORECASE)
    return redacted

def _provider_safe_payload(value, aliases=None):
    aliases = aliases if aliases is not None else {}
    if isinstance(value, list):
        return [_provider_safe_payload(item, aliases) for item in value]
    if isinstance(value, tuple):
        return [_provider_safe_payload(item, aliases) for item in value]
    if isinstance(value, dict):
        return {
            key: _provider_safe_payload(_provider_safe_value(key, item, aliases), aliases)
            for key, item in value.items()
        }
    if isinstance(value, str):
        return _replace_raw_identifiers(value, aliases)
    return value

def _restore_provider_aliases(value, aliases):
    replacements = sorted(
        ((alias, raw) for (_, raw), alias in aliases.items()),
        key=lambda item: len(item[0]),
        reverse=True,
    )
    if isinstance(value, list):
        return [_restore_provider_aliases(item, aliases) for item in value]
    if isinstance(value, dict):
        return {key: _restore_provider_aliases(item, aliases) for key, item in value.items()}
    if isinstance(value, str):
        restored = value
        for alias, raw in replacements:
            restored = restored.replace(alias, raw)
        return restored
    return value
