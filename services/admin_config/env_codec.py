from __future__ import annotations

import json
from typing import Any, Mapping

from core.secret_mask import mask_sensitive
from services.admin_config.field_registry import FIELD_REGISTRY, AdminConfigField

_INT_LIST_ENV_KEYS = frozenset({"TG_BOT_ALLOWED_USER_IDS"})


def _is_list_default(value: Any) -> bool:
    return isinstance(value, (list, tuple, set))


def _split_legacy_list(raw: str) -> list[str]:
    normalized = raw.replace("\n", ",").replace("\r", ",").replace(";", ",")
    return [part.strip().strip("\"'") for part in normalized.split(",") if part.strip().strip("\"'")]


class AdminConfigEnvCodec:
    def __init__(
        self,
        field_registry: Mapping[str, Mapping[str, AdminConfigField]] | None = None,
    ) -> None:
        registry = field_registry or FIELD_REGISTRY
        self._field_registry = registry
        self._sensitive_fields = {
            (section, field_name)
            for section, fields in registry.items()
            for field_name, field in fields.items()
            if field.sensitive
        }
        self._sensitive_env_keys = {
            field.env_key
            for fields in registry.values()
            for field in fields.values()
            if field.sensitive
        }
        self._list_env_keys = {
            field.env_key
            for fields in registry.values()
            for field in fields.values()
            if _is_list_default(field.default)
        }

    def is_sensitive_field(self, section: str, field_name: str) -> bool:
        return (str(section or ""), str(field_name or "")) in self._sensitive_fields

    def mask_if_needed(self, section: str, field_name: str, raw: Any) -> Any:
        if self.is_sensitive_field(section, field_name):
            return mask_sensitive(raw)
        return raw

    def mask_env_mapping(self, values: Mapping[str, Any]) -> dict[str, Any]:
        masked: dict[str, Any] = {}
        for key, value in (values or {}).items():
            key0 = str(key or "").strip().upper()
            masked[str(key)] = mask_sensitive(value) if key0 in self._sensitive_env_keys else value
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
                except Exception:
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
                except Exception:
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
