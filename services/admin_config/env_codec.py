from __future__ import annotations

import ipaddress
import json
import re
from typing import Any, Callable, Iterable, Mapping

from core.secret_mask import mask_fully, mask_sensitive
from crawler.scheduler.cron import validate_cron_expr
from services.admin_config.field_registry import FIELD_REGISTRY, AdminConfigField
from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

_INT_LIST_ENV_KEYS = frozenset({"TG_BOT_ALLOWED_USER_IDS", "TG_BOT_ALLOWED_CHAT_IDS"})
_COMPLEX_LIST_ENV_KEYS = frozenset({"HDHIVE_ACCOUNTS"})
_IP_NETWORK_LIST_ENV_KEYS = frozenset({"WEBHOOK_ALLOWED_IPS", "WEBHOOK_TRUSTED_PROXY_IPS"})
_TRUE_BOOL_VALUES = {"1", "true", "yes", "on"}
_FALSE_BOOL_VALUES = {"0", "false", "no", "off"}


def _is_list_default(value: Any) -> bool:
    return isinstance(value, (list, tuple, set))


def _is_partial_mask_placeholder(raw: Any) -> bool:
    """mask_sensitive 的输出（例如 "abcd****wxyz"、"****"）：再遮一次还是它自己。"""
    if not isinstance(raw, str):
        return False
    s = raw.strip()
    return "****" in s and mask_sensitive(s) == s


def _split_legacy_list(raw: str) -> list[str]:
    normalized = raw.replace("\n", ",").replace("\r", ",").replace(";", ",")
    return [part.strip().strip("\"'") for part in normalized.split(",") if part.strip().strip("\"'")]


# HDHive 自动签到排期。planner 拿到无效值不会报保存失败，只会在运行时报错重试或停掉，所以保存时就拦下。
# None 表示删除这一项、回到默认值，总是允许。
_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_HDHIVE_SCHEDULE_MODES = frozenset({"random", "cron"})


def hhmm_minutes(raw: Any) -> int | None:
    """严格的 HH:MM 转成当天的分钟数；不是 HH:MM 返回 None。"""
    if not isinstance(raw, str):
        return None
    m = _HHMM_RE.match(raw.strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _is_valid_schedule_mode(raw: Any) -> bool:
    if raw is None:
        return True
    # 留空时 planner 按 random 处理
    return isinstance(raw, str) and (not raw.strip() or raw.strip().lower() in _HDHIVE_SCHEDULE_MODES)


def _is_valid_window_time(raw: Any) -> bool:
    return raw is None or hhmm_minutes(raw) is not None


def _is_valid_cron(raw: Any) -> bool:
    if raw is None:
        return True
    if not isinstance(raw, str):
        return False
    # 留空时 planner 用默认的 5 9 * * *
    return not raw.strip() or validate_cron_expr(raw)[0]


_ENV_VALUE_VALIDATORS: dict[str, Callable[[Any], bool]] = {
    "HDHIVE_CHECKIN_SCHEDULE_MODE": _is_valid_schedule_mode,
    "HDHIVE_CHECKIN_RANDOM_WINDOW_START": _is_valid_window_time,
    "HDHIVE_CHECKIN_RANDOM_WINDOW_END": _is_valid_window_time,
    "HDHIVE_CHECKIN_CRON": _is_valid_cron,
}


class AdminConfigEnvCodec:
    def __init__(
        self,
        field_registry: Mapping[str, Mapping[str, AdminConfigField]] | None = None,
    ) -> None:
        registry = field_registry or FIELD_REGISTRY
        self._field_registry = registry
        self._sensitive_fields = {(section, field_name) for section, fields in registry.items() for field_name, field in fields.items() if field.sensitive}
        self._sensitive_env_keys = {field.env_key for fields in registry.values() for field in fields.values() if field.sensitive}
        self._full_mask_fields = {
            (section, field_name) for section, fields in registry.items() for field_name, field in fields.items() if field.sensitive and field.mask == "full"
        }
        self._full_mask_env_keys = {field.env_key for fields in registry.values() for field in fields.values() if field.sensitive and field.mask == "full"}
        self._list_env_keys = {field.env_key for fields in registry.values() for field in fields.values() if _is_list_default(field.default)}

    def build_public_config(
        self,
        settings: Any,
        *,
        overrides: Mapping[str, Mapping[str, Any]] | None = None,
        projection_fields: Mapping[str, Iterable[str]] | None = None,
        reveal_secrets: bool = False,
    ) -> dict[str, dict[str, Any]]:
        config: dict[str, dict[str, Any]] = {}
        overrides0 = overrides or {}
        projection_fields0 = projection_fields or DEFAULT_PUBLIC_CONFIG_FIELDS

        for section, field_names in projection_fields0.items():
            section_overrides = overrides0.get(section, {})
            section_values: dict[str, Any] = {}

            for field_name in field_names:
                if field_name in section_overrides:
                    section_values[field_name] = self._resolve_override(section_overrides[field_name], settings)
                    continue
                section_values[field_name] = self.read_field_value(settings, section=section, field_name=field_name, reveal_secrets=reveal_secrets)

            for field_name, value in section_overrides.items():
                if field_name in section_values:
                    continue
                section_values[field_name] = self._resolve_override(value, settings)

            config[section] = section_values

        for section, fields in overrides0.items():
            config.setdefault(section, {})
            for field_name, value in fields.items():
                if field_name in config[section]:
                    continue
                config[section][field_name] = self._resolve_override(value, settings)

        return config

    def read_field_value(self, settings: Any, *, section: str, field_name: str, reveal_secrets: bool = False) -> Any:
        field = self._field_registry.get(section, {}).get(field_name)
        if field is None:
            return None

        raw = getattr(settings, field.env_key, field.default)
        if field.env_key in _COMPLEX_LIST_ENV_KEYS:
            return []
        if field.env_key in self._list_env_keys:
            return self.decode_list_value(raw, env_key=field.env_key)

        value = self._coerce_scalar(raw, default=field.default)
        if field.sensitive and not reveal_secrets:
            return mask_fully(value) if field.mask == "full" else mask_sensitive(value)
        return value

    def is_sensitive_field(self, section: str, field_name: str) -> bool:
        return (str(section or ""), str(field_name or "")) in self._sensitive_fields

    def validate_field_value(self, *, section: str, field_name: str, value: Any) -> str | None:
        field = self._field_registry.get(section, {}).get(field_name)
        if field is None:
            return None
        if field.env_key == "REX_SESSION_TTL_DAYS":
            if not (type(value) is int or isinstance(value, str) and value.strip().isascii() and value.strip().isdigit()):
                return f"{section}.{field_name}"
            try:
                if not 1 <= int(value) <= 365:
                    return f"{section}.{field_name}"
            except ValueError:
                return f"{section}.{field_name}"
        if isinstance(field.default, bool) and not self._is_valid_bool_value(value):
            return f"{section}.{field_name}"
        if field.env_key == "TG_BOT_ALLOWED_CHAT_IDS" and not self._is_valid_allowed_chat_ids_value(value):
            return f"{section}.{field_name}"
        if field.env_key in _IP_NETWORK_LIST_ENV_KEYS and not self._is_valid_ip_network_list(value, env_key=field.env_key):
            return f"{section}.{field_name}"
        validator = _ENV_VALUE_VALIDATORS.get(field.env_key)
        if validator is not None and not validator(value):
            return f"{section}.{field_name}"
        return None

    def mask_if_needed(self, section: str, field_name: str, raw: Any) -> Any:
        """保存/导入时判断提交值是不是遮挡占位串（usecases._should_skip_masked_value 用）。

        整串遮挡的字段遇到首尾各 4 位的旧占位串（改成整串遮挡之前导出的脱敏文件里就是这种）原样返回，
        让它被识别成「没改」，不会把占位串当成新密码写进去。给页面看的值走 read_field_value，一律 "****"。
        """
        if not self.is_sensitive_field(section, field_name):
            return raw
        if (str(section or ""), str(field_name or "")) not in self._full_mask_fields:
            return mask_sensitive(raw)
        if _is_partial_mask_placeholder(raw):
            return str(raw).strip()
        return mask_fully(raw)

    def mask_env_mapping(self, values: Mapping[str, Any]) -> dict[str, Any]:
        masked: dict[str, Any] = {}
        for key, value in (values or {}).items():
            key0 = str(key or "").strip().upper()
            if key0 in self._full_mask_env_keys:
                masked[str(key)] = mask_fully(value)
            elif key0 in self._sensitive_env_keys:
                masked[str(key)] = mask_sensitive(value)
            else:
                masked[str(key)] = value
        return masked

    def decode_list_value(self, raw: Any, *, env_key: str) -> list[str] | list[int]:
        env_key0 = str(env_key or "").strip().upper()
        if env_key0 in _INT_LIST_ENV_KEYS:
            return self._decode_int_list(raw)
        return self._decode_string_list(raw)

    def to_env_value(self, value: Any, *, env_key: str) -> str | None:
        env_key0 = str(env_key or "").strip().upper()
        if not env_key0:
            return None
        if value is None:
            return None
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return str(int(value)) if value.is_integer() else str(value)
        if env_key0 in self._list_env_keys:
            items = self.decode_list_value(value, env_key=env_key0)
            return json.dumps(items, ensure_ascii=False)
        if isinstance(value, (list, tuple, set)):
            return json.dumps(list(value), ensure_ascii=False)
        return str(value)

    @staticmethod
    def _resolve_override(value: Any, settings: Any) -> Any:
        return value(settings) if callable(value) else value

    @staticmethod
    def _coerce_bool(raw: Any, *, default: bool) -> bool:
        if raw is None:
            return default
        if isinstance(raw, bool):
            return raw
        try:
            text = str(raw).strip().lower()
        except (AttributeError, TypeError, ValueError):
            return default
        if not text:
            return default
        if text in _TRUE_BOOL_VALUES:
            return True
        if text in _FALSE_BOOL_VALUES:
            return False
        return bool(raw) if not isinstance(raw, str) else False

    @staticmethod
    def _is_valid_bool_value(raw: Any) -> bool:
        if raw is None or isinstance(raw, bool):
            return True
        try:
            text = str(raw).strip().lower()
        except (AttributeError, TypeError, ValueError):
            return False
        if not text:
            return True
        return text in _TRUE_BOOL_VALUES or text in _FALSE_BOOL_VALUES

    @staticmethod
    def _is_valid_ip_network_list(raw: Any, *, env_key: str) -> bool:
        env_key0 = str(env_key or "").strip().upper()
        items = AdminConfigEnvCodec._decode_int_list(raw) if env_key0 in _INT_LIST_ENV_KEYS else AdminConfigEnvCodec._decode_string_list(raw)
        for item in items:
            try:
                ipaddress.ip_network(str(item), strict=False)
            except (TypeError, ValueError):
                return False
        return True

    @staticmethod
    def _is_valid_allowed_chat_ids_value(raw: Any) -> bool:
        if raw is None:
            return True
        if isinstance(raw, str):
            text = raw.strip()
            if not text or text == "[]":
                return True
            return bool(AdminConfigEnvCodec._decode_int_list(text))
        if isinstance(raw, (list, tuple, set)):
            configured = any(str(item).strip() for item in raw if item is not None)
            return not configured or bool(AdminConfigEnvCodec._decode_int_list(raw))
        return bool(AdminConfigEnvCodec._decode_int_list(raw))

    @staticmethod
    def _coerce_scalar(raw: Any, *, default: Any) -> Any:
        if isinstance(default, bool):
            return AdminConfigEnvCodec._coerce_bool(raw, default=default)

        if isinstance(default, int) and not isinstance(default, bool):
            if raw is None:
                return default
            try:
                return int(raw)
            except (AttributeError, TypeError, ValueError):
                return default

        if isinstance(default, float):
            if raw is None:
                return default
            try:
                return float(raw)
            except (AttributeError, TypeError, ValueError):
                return default

        try:
            if raw is None:
                return default
            text = str(raw)
            return text if text else str(default)
        except (AttributeError, TypeError):
            return default

    @staticmethod
    def _decode_int_list(raw: Any) -> list[int]:
        if raw is None:
            return []
        if isinstance(raw, (list, tuple, set)):
            iterable = raw
        else:
            text = str(raw).strip()
            if not text:
                return []
            if text.startswith("["):
                try:
                    data = json.loads(text)
                    iterable = data if isinstance(data, list) else [data]
                except json.JSONDecodeError:
                    iterable = _split_legacy_list(text.strip("[]"))
            else:
                iterable = _split_legacy_list(text)

        values: list[int] = []
        for item in iterable:
            try:
                values.append(int(item))
            except (TypeError, ValueError):
                continue
        return values

    @staticmethod
    def _decode_string_list(raw: Any) -> list[str]:
        if raw is None:
            return []
        if isinstance(raw, (list, tuple, set)):
            iterable = raw
        else:
            text = str(raw).strip()
            if not text:
                return []
            if text.startswith("["):
                try:
                    data = json.loads(text)
                    iterable = data if isinstance(data, list) else [data]
                except json.JSONDecodeError:
                    iterable = _split_legacy_list(text.strip("[]"))
            else:
                iterable = _split_legacy_list(text)

        values: list[str] = []
        for item in iterable:
            text = str(item).strip().strip("\"'")
            if text:
                values.append(text)
        return values


__all__ = ["AdminConfigEnvCodec"]
