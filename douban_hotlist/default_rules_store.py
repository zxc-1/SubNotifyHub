from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from core.data_paths import resolve_file_with_data_fallback
from core.storage.fs import load_json, save_json

from .config_validation import validate_auto_rules

_LEGACY_PATH = Path(__file__).resolve().parents[1] / "data" / "hotlist" / "default_rules.json"


def _normalize(payload: Any) -> Dict[str, Any]:
    rules = validate_auto_rules(payload, allow_legacy=True)
    # Older templates stored this display-only field. Copies contain active rules.
    rules.pop("region", None)
    return rules


def _default_path() -> Path:
    return resolve_file_with_data_fallback("/data/hotlist/default_rules.json", fallback_name="hotlist/default_rules.json")[0]


def load_default_rules() -> Dict[str, Any]:
    path = _default_path()
    data = load_json(path if path.exists() else _LEGACY_PATH, {})
    return _normalize(data)


def save_default_rules(payload: Dict[str, Any]) -> Dict[str, Any]:
    normalized = validate_auto_rules(payload)
    path = _default_path()
    if not save_json(path, normalized):
        raise OSError(f"无法保存热榜默认规则: {path}")
    return normalized
