from __future__ import annotations

from typing import Any

from douban_hotlist.config_validation import RULE_ALIASES, RULE_FIELDS, number, validate_auto_rules
from douban_hotlist.rules import normalize_keywords

KEYWORD_RULE_ALIASES = {
    "kw_black": "kw_black",
    "black": "kw_black",
    "block": "kw_black",
    "kw_white": "kw_white",
    "white": "kw_white",
    "allow": "kw_white",
    "tag_black": "tag_black",
    "genre_black": "tag_black",
    "tags_black": "tag_black",
    "type_black": "tag_black",
    "tag_white": "tag_white",
    "genre_white": "tag_white",
    "tags_white": "tag_white",
    "type_white": "tag_white",
}
FLOAT_RULE_ALIASES = {"min_rating", "rating"}
INT_RULE_ALIASES = {"auto_top_n", "autotop", "auto_top"}
MEDIA_RULE_ALIASES = {"media", "media_type", "type"}
YEAR_RULE_ALIASES = {"year", "years"}
YEAR_MIN_RULE_ALIASES = {"year_min", "ymin"}
YEAR_MAX_RULE_ALIASES = {"year_max", "ymax"}


def _rule_bool(value: object, *, default: bool = False) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


def toggle_rule_flag(rules: dict[str, Any], key: str) -> bool:
    key0 = str(key or "").strip().lower()
    if key0 == "block_unrated":
        rules["block_unrated"] = not _rule_bool(rules.get("block_unrated"), default=False)
        return True
    if key0 == "strict_meta":
        rules["strict_meta"] = not _rule_bool(rules.get("strict_meta"), default=True)
        return True
    return False


def clear_rule_field(rules: dict[str, Any], key: str) -> bool:
    key0 = str(key or "").strip().lower()
    if key0 in {"kw_white", "kw_black", "tag_white", "tag_black"}:
        rules.pop(key0, None)
        return True
    if key0 in {"year", "years"}:
        rules.pop("year_min", None)
        rules.pop("year_max", None)
        return True
    return False


def apply_rule_assignment(rules: dict[str, Any], key: str, value: str) -> None:
    key0 = str(key or "").strip().lower()
    value0 = str(value or "").strip()
    if _apply_scalar_rule(rules, key0, value0):
        return

    keyword_field = KEYWORD_RULE_ALIASES.get(key0)
    if keyword_field:
        _set_keyword_rule(rules, keyword_field, value0)
        return

    if key0 in MEDIA_RULE_ALIASES:
        _set_media_rule(rules, value0)
        return
    if key0 in YEAR_RULE_ALIASES:
        _set_year_rule(rules, value0)
        return
    if key0 in YEAR_MIN_RULE_ALIASES:
        _set_year_bound(rules, bound="min", value=value0)
        return
    if key0 in YEAR_MAX_RULE_ALIASES:
        _set_year_bound(rules, bound="max", value=value0)
        return
    if key0 in {"block_unrated", "strict_meta"}:
        rules.update(validate_auto_rules({key0: value0}))
        return
    raise ValueError(f"未知规则字段: {key}")


def apply_rule_tokens(rules: dict[str, Any], tokens: list[str]) -> dict[str, Any]:
    updated = dict(rules or {})
    for token in tokens:
        if "=" not in token:
            raise ValueError(f"规则参数无效: {token}")
        key, value = token.split("=", 1)
        if key.strip().lower() in {"del", "delete"}:
            continue
        apply_rule_assignment(updated, key, value)
    return validate_auto_rules(updated, allow_legacy=True)


def collect_deleted_rule_keys(tokens: list[str]) -> list[str]:
    deleted: list[str] = []
    for token in tokens:
        if not token.lower().startswith("del="):
            continue
        deleted.extend([item.strip() for item in token[4:].split(",") if item.strip()])
    return deleted


def remove_rule_keys(rules: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    updated = dict(rules or {})
    for key in keys:
        normalized = RULE_ALIASES.get(str(key).strip(), str(key).strip())
        if normalized not in RULE_FIELDS and normalized != "region":
            raise ValueError(f"未知规则字段: {key}")
        updated.pop(normalized, None)
    return updated


def _apply_scalar_rule(rules: dict[str, Any], key: str, value: str) -> bool:
    if key in FLOAT_RULE_ALIASES:
        _set_float_rule(rules, "min_rating", value)
        return True
    if key in INT_RULE_ALIASES:
        _set_positive_int_rule(rules, "auto_top_n", value)
        return True
    return False


def _set_keyword_rule(rules: dict[str, Any], field: str, value: str) -> None:
    rules[field] = normalize_keywords(value)
    if not rules.get(field):
        rules.pop(field, None)


def _set_float_rule(rules: dict[str, Any], field: str, value: str) -> None:
    if not value or value.lower() in {"null", "none"}:
        rules.pop(field, None)
        return
    rules[field] = number(value, field, maximum=10)


def _set_positive_int_rule(rules: dict[str, Any], field: str, value: str) -> None:
    if not value or value.lower() in {"null", "none", "unlimited", "all", "不限"}:
        rules[field] = None
        return
    rules[field] = number(value, field, integer=True, minimum=1, maximum=100)


def _set_media_rule(rules: dict[str, Any], value: str) -> None:
    if not value or value.lower() in {"any", "all", "*", "不限", "null", "none"}:
        rules.pop("media", None)
        return
    rules.update(validate_auto_rules({"media": value}))


def _set_year_rule(rules: dict[str, Any], value: str) -> None:
    if not value:
        rules.pop("year_min", None)
        rules.pop("year_max", None)
        return
    if "-" in value:
        left, right = value.split("-", 1)
        _set_year_bound(rules, bound="min", value=left)
        _set_year_bound(rules, bound="max", value=right)
        return
    year = number(value, "year", integer=True, minimum=1, maximum=9999)
    rules["year_min"] = year
    rules["year_max"] = year


def _set_year_bound(rules: dict[str, Any], *, bound: str, value: str) -> None:
    field = "year_min" if bound == "min" else "year_max"
    if not value:
        rules.pop(field, None)
        return
    rules[field] = number(value, field, integer=True, minimum=1, maximum=9999)
