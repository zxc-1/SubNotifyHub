from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from core.bool_flags import parse_bool_flag

from .constants import (
    DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SEC,
    DEFAULT_CIRCUIT_BREAKER_THRESHOLD,
    DEFAULT_PROFILE,
    HTTP_MODE,
    PAGE_STATE_SUCCESS,
    VALID_MODES,
)
from .exceptions import PolicyNotFoundError
from .models import ALLOWED_CACHE_SCOPES, ALLOWED_RUNTIME_HINT_KEYS, AccessPolicy, PageRequest

_VALID_STEALTH_BACKENDS = {"cloakbrowser", "undetected_chromedriver"}
_DEFAULT_BACKEND_CAPABILITIES = {
    "undetected_chromedriver": {"persistent_session": 3, "js_heavy": 3, "fast_boot": 1},
    "cloakbrowser": {"persistent_session": 3, "js_heavy": 3, "fast_boot": 1},
}


class PolicyResolver:
    def __init__(self, config_path: str | None = None) -> None:
        self._config_path = config_path
        self._profiles, self._domain_rules, self._backend_capabilities = self._load()

    def _load(self) -> tuple[dict[str, AccessPolicy], list[dict[str, Any]], dict[str, dict[str, int]]]:
        raw_path = Path(self._config_path) if self._config_path else Path(__file__).with_name("profiles.yaml")
        raw = yaml.safe_load(raw_path.read_text(encoding="utf-8")) or {}
        profiles_block = raw.get("profiles") or raw
        domain_rules = list(raw.get("domain_rules", []))
        backend_capabilities = self._load_backend_capabilities(raw.get("backend_capabilities", {}))

        profiles: dict[str, AccessPolicy] = {}
        for name, spec in profiles_block.items():
            primary_mode = str(spec.get("primary_mode", HTTP_MODE))
            if primary_mode not in VALID_MODES:
                raise ValueError(f"Invalid primary_mode for profile '{name}': {primary_mode}")
            stealth_backend = str(spec.get("stealth_backend", "undetected_chromedriver"))
            if stealth_backend not in _VALID_STEALTH_BACKENDS:
                raise ValueError(f"Invalid stealth_backend for profile '{name}': {stealth_backend}")
            allowed_backends = self._coerce_allowed_backends(spec.get("allowed_stealth_backends"), stealth_backend)
            profiles[name] = AccessPolicy(
                name=name,
                primary_mode=primary_mode,
                allow_stealth_fallback=parse_bool_flag(spec.get("allow_stealth_fallback", True), default=True),
                timeout_ms=int(spec.get("timeout_ms", 15000)),
                use_session=parse_bool_flag(spec.get("use_session", True), default=True),
                session_required=parse_bool_flag(spec.get("session_required", False), default=False),
                cache_ttl_sec=int(spec.get("cache_ttl_sec", 0)),
                cache_policy=str(spec.get("cache_policy", "policy")),
                cache_scope=self._coerce_cache_scope(spec.get("cache_scope", "request")),
                cache_failure_ttl_sec=int(spec.get("cache_failure_ttl_sec", 0)),
                stealth_backend=stealth_backend,
                allowed_stealth_backends=allowed_backends,
                stealth_configs={backend_name: dict(spec.get(backend_name, {})) for backend_name in _VALID_STEALTH_BACKENDS},
                default_wait_selector=spec.get("default_wait_selector"),
                default_require_visible_text=parse_bool_flag(spec.get("default_require_visible_text", False), default=False),
                default_runtime_hints=self.sanitize_runtime_hints(spec.get("default_runtime_hints") or spec.get("runtime_hints") or {}),
                owner=spec.get("owner"),
                notes=spec.get("notes"),
                circuit_breaker_threshold=int(spec.get("circuit_breaker_threshold", DEFAULT_CIRCUIT_BREAKER_THRESHOLD)),
                circuit_breaker_cooldown_sec=int(spec.get("circuit_breaker_cooldown_sec", DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SEC)),
            )
        return profiles, domain_rules, backend_capabilities

    def _load_backend_capabilities(self, raw: dict[str, Any]) -> dict[str, dict[str, int]]:
        merged = {name: dict(spec) for name, spec in _DEFAULT_BACKEND_CAPABILITIES.items()}
        for backend_name, spec in (raw or {}).items():
            if backend_name not in _VALID_STEALTH_BACKENDS:
                continue
            merged[backend_name].update({key: int(value) for key, value in dict(spec).items() if isinstance(value, int)})
        return merged

    @staticmethod
    def sanitize_runtime_hints(hints: dict[str, Any] | None) -> dict[str, Any]:
        if not hints:
            return {}
        return {key: value for key, value in dict(hints).items() if key in ALLOWED_RUNTIME_HINT_KEYS and value is not None}

    @staticmethod
    def _coerce_allowed_backends(value: Any, fallback: str) -> tuple[str, ...]:
        if value is None:
            return (fallback,)
        items = [str(item).strip() for item in value if str(item).strip() in _VALID_STEALTH_BACKENDS]
        if fallback not in items:
            items.insert(0, fallback)
        return tuple(dict.fromkeys(items)) if items else (fallback,)

    @staticmethod
    def _coerce_cache_scope(value: Any) -> str:
        scope = str(value or "request")
        if scope not in ALLOWED_CACHE_SCOPES:
            raise ValueError(f"Invalid cache_scope: {scope}")
        return scope

    @staticmethod
    def _backend_is_available(name: str) -> bool:
        if name in sys.modules:
            return True
        if name == "cloakbrowser":
            module_names = ("cloakbrowser",)
        elif name == "undetected_chromedriver":
            module_names = ("undetected_chromedriver",)
        else:
            module_names = (name,)
        return any(importlib.util.find_spec(module_name) is not None for module_name in module_names)

    def get_policy_by_name(self, name: str) -> AccessPolicy:
        try:
            return self._profiles[name]
        except KeyError as exc:
            raise PolicyNotFoundError(f"Unknown policy/profile: {name}") from exc

    def resolve_rule(self, request: PageRequest) -> dict[str, Any] | None:
        host = (urlparse(request.url).hostname or "").lower()
        path = urlparse(request.url).path or "/"
        for idx, rule in enumerate(self._domain_rules):
            if not self._rule_matches(rule, request=request, host=host, path=path):
                continue
            normalized = dict(rule)
            normalized.setdefault("rule_id", f"rule_{idx + 1}")
            return normalized
        return None

    @staticmethod
    def _rule_matches(rule: dict[str, Any], *, request: PageRequest, host: str, path: str) -> bool:
        source = str(rule.get("source") or "").strip().lower()
        if source and source != str(request.source or "").strip().lower():
            return False

        host_match = str(rule.get("host") or rule.get("match") or "").strip().lower()
        host_suffix = str(rule.get("host_suffix") or "").strip().lower()
        path_prefix = rule.get("path_prefix")
        purpose = str(rule.get("purpose") or "").strip().lower()
        if purpose and purpose != str(request.purpose or "").strip().lower():
            return False

        if host_match:
            if host_match.startswith("*."):
                suffix = host_match[1:]
                if not host.endswith(suffix):
                    return False
            elif host_match.startswith("."):
                if not host.endswith(host_match):
                    return False
            elif host_match != host:
                return False
        if host_suffix:
            suffix = host_suffix.lstrip(".")
            if host != suffix and not host.endswith("." + suffix):
                return False
        if path_prefix and not path.startswith(path_prefix):
            return False
        return True

    def resolve_policy(self, request: PageRequest) -> AccessPolicy:
        rule = self.resolve_rule(request)
        base = self.get_policy_by_name((rule or {}).get("profile", DEFAULT_PROFILE))
        if not rule:
            return base
        return self._apply_rule_overrides(base, rule)

    def _apply_scalar_overrides(self, updated: AccessPolicy, rule: dict[str, Any]) -> None:
        scalar_fields = {
            "timeout_ms": int,
            "use_session": lambda value: parse_bool_flag(value, default=updated.use_session),
            "session_required": lambda value: parse_bool_flag(value, default=updated.session_required),
            "cache_ttl_sec": int,
            "cache_policy": str,
            "cache_failure_ttl_sec": int,
            "require_visible_text": lambda value: parse_bool_flag(value, default=updated.default_require_visible_text),
            "owner": str,
            "notes": str,
            "circuit_breaker_threshold": int,
            "circuit_breaker_cooldown_sec": int,
        }
        attr_names = {"wait_selector": "default_wait_selector", "require_visible_text": "default_require_visible_text"}
        for key, caster in scalar_fields.items():
            if key in rule:
                setattr(updated, attr_names.get(key, key), caster(rule[key]))
        if "wait_selector" in rule:
            updated.default_wait_selector = str(rule.get("wait_selector") or "")
        if "cache_scope" in rule:
            updated.cache_scope = self._coerce_cache_scope(rule.get("cache_scope"))

    def _apply_runtime_hints_override(self, updated: AccessPolicy, rule: dict[str, Any]) -> None:
        if "runtime_hints" not in rule:
            return
        merged_hints = dict(updated.default_runtime_hints)
        merged_hints.update(self.sanitize_runtime_hints(rule.get("runtime_hints") or {}))
        updated.default_runtime_hints = merged_hints

    def _apply_stealth_backend_overrides(self, updated: AccessPolicy, rule: dict[str, Any]) -> None:
        if "allowed_stealth_backends" in rule:
            updated.allowed_stealth_backends = self._coerce_allowed_backends(rule.get("allowed_stealth_backends"), updated.stealth_backend)
        if "stealth_backend" not in rule or str(rule["stealth_backend"]) not in _VALID_STEALTH_BACKENDS:
            return
        updated.stealth_backend = str(rule["stealth_backend"])
        if updated.stealth_backend not in updated.allowed_stealth_backends:
            updated.allowed_stealth_backends = (updated.stealth_backend, *updated.allowed_stealth_backends)

    def _apply_backend_config_overrides(self, updated: AccessPolicy, rule: dict[str, Any]) -> None:
        for backend_name in _VALID_STEALTH_BACKENDS:
            if backend_name not in rule:
                continue
            merged_config = dict(updated.stealth_configs.get(backend_name, {}))
            merged_config.update(dict(rule.get(backend_name) or {}))
            updated.stealth_configs[backend_name] = merged_config

    def _apply_rule_overrides(self, policy: AccessPolicy, rule: dict[str, Any]) -> AccessPolicy:
        updated = replace(policy)
        self._apply_scalar_overrides(updated, rule)
        self._apply_runtime_hints_override(updated, rule)
        self._apply_stealth_backend_overrides(updated, rule)
        self._apply_backend_config_overrides(updated, rule)
        return updated

    def resolve_runtime_hints(self, request: PageRequest, policy: AccessPolicy) -> dict[str, Any]:
        merged = dict(policy.default_runtime_hints)
        merged.update(self.sanitize_runtime_hints(request.runtime_hints))
        return merged

    def resolve_stealth_backend(self, request: PageRequest, policy: AccessPolicy) -> str:
        return self.resolve_stealth_backends(request, policy)[0]

    def resolve_stealth_backends(self, request: PageRequest, policy: AccessPolicy) -> tuple[str, ...]:
        explicit = str(request.stealth_backend or "").strip()
        if explicit:
            if explicit not in _VALID_STEALTH_BACKENDS:
                raise ValueError(f"Unsupported stealth_backend: {explicit}")
            return (explicit,)

        candidates = list(policy.allowed_stealth_backends or (policy.stealth_backend,))
        candidates = [candidate for candidate in candidates if candidate in _VALID_STEALTH_BACKENDS]
        if not candidates:
            candidates = [policy.stealth_backend or "undetected_chromedriver"]

        hints = self.resolve_runtime_hints(request, policy)
        weights = {"persistent_session": 0, "js_heavy": 0, "fast_boot": 0}
        if request.session_key or policy.session_required:
            weights["persistent_session"] += 2
        if request.require_visible_text:
            weights["js_heavy"] += 1
        wait_strategy = str(hints.get("wait_strategy") or "").strip()
        if wait_strategy in {"render_complete", "network_idle"}:
            weights["js_heavy"] += 2
        if wait_strategy == "interactive":
            weights["fast_boot"] += 2
        if hints.get("resource_policy") == "minimal":
            weights["fast_boot"] += 1

        ranked: list[tuple[int, bool, int, str]] = []
        for index, backend in enumerate(candidates):
            capabilities = self._backend_capabilities.get(backend, {})
            score = sum(weights[name] * capabilities.get(name, 0) for name in weights)
            ranked.append((score, backend == policy.stealth_backend, -index, backend))
        ranked.sort(reverse=True)

        ranked_names = [item[-1] for item in ranked]
        available = [backend for backend in ranked_names if self._backend_is_available(backend)]
        if available:
            return tuple(available)
        return tuple(ranked_names)

    def resolve_cache_ttl(self, policy: AccessPolicy, *, snapshot_state: str) -> int:
        if policy.cache_policy == "bypass":
            return 0
        if snapshot_state != PAGE_STATE_SUCCESS:
            return max(0, int(policy.cache_failure_ttl_sec))
        return max(0, int(policy.cache_ttl_sec))

    def list_domain_rules(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for idx, rule in enumerate(self._domain_rules):
            policy = self._apply_rule_overrides(
                self.get_policy_by_name(rule.get("profile", DEFAULT_PROFILE)),
                dict(rule),
            )
            rows.append(
                {
                    "rule_id": rule.get("rule_id") or f"rule_{idx + 1}",
                    "source": rule.get("source") or "*",
                    "host": rule.get("host") or rule.get("host_suffix") or rule.get("match") or "*",
                    "path_prefix": rule.get("path_prefix") or "/",
                    "profile": policy.name,
                    "primary_mode": policy.primary_mode,
                    "session_required": policy.session_required,
                    "cache_policy": policy.cache_policy,
                    "cache_scope": policy.cache_scope,
                    "allowed_stealth_backends": list(policy.allowed_stealth_backends),
                    "owner": policy.owner,
                    "notes": policy.notes,
                }
            )
        return rows
