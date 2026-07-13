"""Loader cấu hình tầng quyết định (SPEC mục 8).

Đọc ``decision_config.yaml`` ở thư mục backend. Nếu file thiếu hoặc lỗi,
fallback về DEFAULTS để app không bao giờ crash chỉ vì thiếu config.
Có cache + ``reload_config()`` để đổi ngưỡng lúc chạy mà không restart.
"""

import os
import logging

try:
    import yaml  # PyYAML
except Exception:  # pragma: no cover - chỉ chạy khi thiếu lib
    yaml = None

# Đường dẫn mặc định: backend/decision_config.yaml
_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "decision_config.yaml",
)

# Giá trị mặc định — phải khớp với decision_config.yaml.
DEFAULTS = {
    "PUSH_TH": 0.25,
    "ITER_TH": 0.08,
    "MIN_EXPOSURE": 500,
    "MIN_VIDEOS": 2,
    "HIGH_EXPOSURE": 3000,
    "TEST_DAYS": 7,
    "TEST_MAX_VIDS": 6,
    "STOP_MIN_VIDS": 6,
    "BREAKOUT_VV": 3000,
    "VV_MIN": 500,
    "FINISH_MIN": 0.02,
    "CTR_MIN": 0.01,
    "CTOR_MIN": 0.01,
    "MIN_DAYS_FOR_BASELINE": 14,
    "BASELINE_WINDOW_DAYS": 14,
    "STAGE": {
        "new_max_days": 7,
        "established_min_days": 14,
        "established_min_impr": 3000,
    },
    "TARGET": {
        "horizon_days": 7,
        "min_items": 2,
    },
    "REASON_BY_STAGE": {
        "content": "Nghẽn ở CONTENT: sửa hook / 3 giây đầu / creative.",
        "product": "Nghẽn ở PRODUCT: sửa product card / thumbnail / pinned CTA.",
        "offer": "Nghẽn ở OFFER: sửa giá / reviews / bundle / PDP.",
        "scale": "Phễu ổn -> đẩy mạnh (scale).",
    },
}

_cache = None


def _deep_merge(base: dict, override: dict) -> dict:
    """Merge override lên base (đệ quy cho dict lồng nhau)."""
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str = None) -> dict:
    """Đọc config từ YAML, merge lên DEFAULTS. Có cache."""
    global _cache
    if _cache is not None and path is None:
        return _cache

    cfg_path = path or _CONFIG_PATH
    file_cfg = {}
    if yaml is None:
        logging.warning("PyYAML chưa cài -> dùng DEFAULTS cho decision config.")
    elif not os.path.exists(cfg_path):
        logging.warning("Không thấy %s -> dùng DEFAULTS.", cfg_path)
    else:
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                file_cfg = yaml.safe_load(f) or {}
        except Exception as e:  # pragma: no cover
            logging.error("Lỗi đọc %s: %s -> dùng DEFAULTS.", cfg_path, e)
            file_cfg = {}

    merged = _deep_merge(DEFAULTS, file_cfg)
    if path is None:
        _cache = merged
    return merged


def reload_config(path: str = None) -> dict:
    """Xoá cache và đọc lại (dùng khi sửa YAML lúc đang chạy)."""
    global _cache
    _cache = None
    return load_config(path)
