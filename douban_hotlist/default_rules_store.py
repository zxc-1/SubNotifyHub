from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from core.storage.fs import load_json, save_json
from douban_hotlist.rules import read_auto_rules

_DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "hotlist" / "default_rules.json"


def _normalize(payload: Any) -> Dict[str, Any]:
    raw = payload if isinstance(payload, dict) else {}
    rules = read_auto_rules({"auto_rules": raw})
    if raw.get("auto_top_n") is not None:
        try:
            rules["auto_top_n"] = int(raw.get("auto_top_n"))
        except (TypeError, ValueError):
            pass
    return rules


def load_default_rules() -> Dict[str, Any]:
    data = load_json(_DEFAULT_PATH, {})
    return _normalize(data)


def save_default_rules(payload: Dict[str, Any]) -> Dict[str, Any]:
    normalized = _normalize(payload)
    save_json(_DEFAULT_PATH, normalized)
    return normalized
