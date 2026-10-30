from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from inspect import Parameter, isawaitable, signature
from typing import Any, Callable, Iterable, Mapping

from pydantic import ValidationError as PydanticValidationError

from core.admin_settings import ENV_PATH
from core.env_secrets import EnvSecretError, default_key_path, describe_env_values, open_env_values
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.storage import load_env_file, update_env_file
from ports.settings_provider import get_settings, reload_settings, reload_settings_strict
from services.admin_config.env_codec import AdminConfigEnvCodec, hhmm_minutes
from services.admin_config.field_registry import FIELD_REGISTRY
from services.admin_config.hdhive_accounts import hdhive_accounts_for_export, parse_hdhive_accounts_raw
from services.admin_config.schema import DEFAULT_EXPORT_CONFIG_FIELDS, DEFAULT_PUBLIC_CONFIG_FIELDS


async def _maybe_await(value: Any) -> Any:
    return await value if isawaitable(value) else value


def _update_env_for_config_page(changes: Mapping[str, str | None], *, verify: bool) -> bool:
    # 密钥丢了时让它抛出来，配置页才能告诉用户是哪些值解不开
    return update_env_file(changes, verify=verify, raise_secret_errors=True)


def _runtime_apply_failures(result: Any) -> list[str]:
    if result is None:
        return []
    if isinstance(result, Mapping):
        ok = result.get("ok", True)
        failures = result.get("failures") or result.get("failure") or result.get("reason") or result.get("detail")
    else:
        ok = getattr(result, "ok", True)
        failures = getattr(result, "failures", None) or getattr(result, "failure", None) or getattr(result, "reason", None)
    if ok is not False:
        return []
    if isinstance(failures, str):
        return [failures]
    if isinstance(failures, Iterable):
        return [str(item) for item in failures if str(item or "").strip()]
    return ["runtime_apply_failed"]


def _runtime_applicator_call_kwargs(applicator: Callable[..., Any]) -> dict[str, bool]:
    params = list(signature(applicator).parameters.values())
    positional = {
        Parameter.POSITIONAL_ONLY,
        Parameter.POSITIONAL_OR_KEYWORD,
    }
    supports_positional_changed_keys = any(param.kind == Parameter.VAR_POSITIONAL for param in params) or sum(param.kind in positional for param in params) >= 2
    supports_keyword_changed_keys = any(param.kind == Parameter.VAR_KEYWORD or param.name == "changed_keys" for param in params)
    return {
        "positional": supports_positional_changed_keys,
        "keyword": supports_keyword_changed_keys,
    }


@dataclass(slots=True)
class AdminConfigSaveResult:
    updated_keys: list[str] = field(default_factory=list)
    restart_required_keys: list[str] = field(default_factory=list)
    flash_title: str = ""
    flash_body: str = ""

    def to_response(self) -> dict[str, Any]:
        return {
            "ok": True,
            "flash": {"title": self.flash_title, "body": self.flash_body},
            "restart_required_keys": list(self.restart_required_keys),
        }


class AdminConfigUsecase:
    """Canonical usecase for unified admin config APIs."""

    def __init__(
        self,
        *,
        settings_provider: Callable[[], Any] = get_settings,
        config_builder: Callable[[Any], dict[str, Any]] | None = None,
        next_run_fetcher: Callable[[], Any] | None = None,
        env_loader: Callable[[], Mapping[str, str]] | None = None,
        env_updater: Callable[..., Any] = _update_env_for_config_page,
        reload_settings_fn: Callable[[], Any] = reload_settings,
        strict_reload_settings_fn: Callable[[], Any] = reload_settings_strict,
        runtime_applicator: Callable[..., Any] | None = None,
        post_apply_hook: Callable[..., Any] | None = None,
        iter_payload_fields: Callable[[dict[str, Any]], Iterable[tuple[str, str, Any]]] | None = None,
        config_projection_fields: Mapping[str, Iterable[str]] | None = None,
        config_projection_overrides: Mapping[str, Mapping[str, Any]] | None = None,
        async_config_projection_overrides: Mapping[str, Mapping[str, Any]] | None = None,
        config_key_mapping: Mapping[str, Mapping[str, str]] | None = None,
        codec: AdminConfigEnvCodec | None = None,
        value_encoder: Callable[..., str | None] | None = None,
        inline_hint_checker: Callable[[str], bool] | None = None,
        hdhive_merger: Callable[..., str | None] | None = None,
        restart_keys_resolver: Callable[[list[str]], Iterable[str]] | None = None,
        env_path: Any = ENV_PATH,
        route_logger: Any = logger,
    ) -> None:
        self.settings_provider = settings_provider
        self.config_builder = config_builder or self._build_default_config
        self.next_run_fetcher = next_run_fetcher
        self.env_loader = env_loader or (lambda: load_env_file(env_path) or {})
        self.env_updater = env_updater
        self.reload_settings_fn = reload_settings_fn
        self.strict_reload_settings_fn = strict_reload_settings_fn
        self.runtime_applicator = runtime_applicator
        self.post_apply_hook = post_apply_hook
        self.iter_payload_fields = iter_payload_fields or self._iter_payload_fields
        self.config_projection_fields = config_projection_fields or DEFAULT_PUBLIC_CONFIG_FIELDS
        self.config_projection_overrides = config_projection_overrides or {}
        self.async_config_projection_overrides = async_config_projection_overrides or {}
        self.config_key_mapping = config_key_mapping or {}
        self.codec = codec or AdminConfigEnvCodec()
        self.value_encoder = value_encoder or self._default_value_encoder
        self.inline_hint_checker = inline_hint_checker or (lambda value: False)
        self.hdhive_merger = hdhive_merger
        self.restart_keys_resolver = restart_keys_resolver or (lambda changed_keys: [])
        self.env_path = env_path
        self.logger = route_logger

    @staticmethod
    def _iter_payload_fields(payload: dict[str, Any]) -> Iterable[tuple[str, str, Any]]:
        if not isinstance(payload, dict):
            return []
        fields: list[tuple[str, str, Any]] = []
        for group, group_data in payload.items():
            if not isinstance(group, str) or not isinstance(group_data, dict):
                continue
            for field_name, value in group_data.items():
                if isinstance(field_name, str):
                    fields.append((group, field_name, value))
        return fields

    @staticmethod
    def _invalid_group_payloads(payload: dict[str, Any]) -> list[str]:
        invalid: list[str] = []
        if not isinstance(payload, dict):
            return invalid
        for group, group_data in payload.items():
            if not isinstance(group, str) or not isinstance(group_data, dict):
                invalid.append(str(group))
        return invalid

    def _default_value_encoder(self, value: Any, *, env_key: str) -> str | None:
        return self.codec.to_env_value(value, env_key=env_key)

    def _build_default_config(self, settings: Any) -> dict[str, Any]:
        return self.codec.build_public_config(
            settings,
            projection_fields=self.config_projection_fields,
            overrides=self.config_projection_overrides,
        )

    async def _apply_async_projection_overrides(self, config: dict[str, Any], settings: Any) -> None:
        for section, fields in (self.async_config_projection_overrides or {}).items():
            section_values = config.get(section)
            if not isinstance(section_values, dict):
                section_values = {}
                config[section] = section_values
            for field_name, resolver in fields.items():
                section_values[field_name] = await _maybe_await(resolver(settings)) if callable(resolver) else resolver

    async def build_unified_config(self) -> dict[str, Any]:
        log_fetch("📥 统一配置：读取当前配置")
        settings = self.settings_provider()
        config = dict(await _maybe_await(self.config_builder(settings)) or {})
        await self._apply_async_projection_overrides(config, settings)
        if isinstance(config.get("hdhive"), dict):
            config["hdhive"].setdefault("checkin_next_run_at", "")
            config["hdhive"].setdefault("checkin_planned_for_date", "")

        if callable(self.next_run_fetcher):
            try:
                schedule = await _maybe_await(self.next_run_fetcher())
                if isinstance(schedule, dict):
                    hdhive_config = config.get("hdhive") if isinstance(config.get("hdhive"), dict) else {}
                    hdhive_config["checkin_next_run_at"] = str(schedule.get("next_run_at") or "")
                    hdhive_config["checkin_planned_for_date"] = str(schedule.get("planned_for_date") or "")
                    config["hdhive"] = hdhive_config
            except Exception as e:
                if hasattr(self.logger, "warn_once"):
                    self.logger.warn_once(
                        "⚠️ 获取 HDHive 自动签到下一次运行时间失败：页面将不显示 next_run。建议：如需排查请查看 traceback；必要时可重启服务。",
                        key="admin:hdhive_next_run_fetch_failed",
                        错误=type(e).__name__,
                        exc_info=True,
                    )

        unreadable = await self._unreadable_secrets()
        log_ok("✅ 统一配置：读取完成")
        return {"config": config, "unreadable_secrets": unreadable}

    async def _unreadable_secrets(self) -> list[dict[str, Any]]:
        """.env 里解不开的密文（密钥丢了或对不上）。配置页据此提示用户重新填写；只给键名和原因，不给值。"""
        try:
            raw = dict(await _maybe_await(self.env_loader()) or {})
            states = describe_env_values(raw, key_file=default_key_path())
        except (OSError, ValueError, TypeError, EnvSecretError) as exc:
            if hasattr(self.logger, "warn_once"):
                self.logger.warn_once(
                    "⚠️ 检查 .env 里的密文能否解开失败：配置页不会提示解不开的值。建议：检查 .env 和密钥文件是否可读。",
                    key="admin:config_unreadable_secrets_check_failed",
                    错误=type(exc).__name__,
                )
            return []
        locations = self._env_key_locations()
        entries: list[dict[str, Any]] = []
        for env_key, state in states.items():
            if not state.startswith("unreadable:"):
                continue
            group, field_name = locations.get(env_key, (None, None))
            entries.append({"env_key": env_key, "group": group, "field": field_name, "reason": state.removeprefix("unreadable:")})
        return entries

    async def _load_old_env_snapshot(self) -> dict[str, str] | None:
        # 先解密：「密码留空沿用旧密码」、变更判断、脱敏值跳过都按明文比较；解不开的保留密文，回滚时原样写回。
        try:
            return open_env_values(dict(await _maybe_await(self.env_loader()) or {}), keep_unreadable=True)
        except Exception as exc:
            if hasattr(self.logger, "warn"):
                self.logger.warn(
                    "⚠️ 读取当前配置快照失败：保存已中止，避免在无法可靠回滚的状态下写入新配置。建议：检查 .env 是否可读后重试。",
                    文件=str(self.env_path),
                    错误=type(exc).__name__,
                )
            return None

    def _resolve_env_value(self, *, env_key: str, value: Any, old_env: Mapping[str, str], user: str) -> str | None:
        if env_key == "HDHIVE_ACCOUNTS" and callable(self.hdhive_merger):
            return self.hdhive_merger(old_raw=old_env.get(env_key, ""), incoming=value, user=user)
        return self.value_encoder(value, env_key=env_key)

    def _should_skip_masked_value(self, *, group: str, field_name: str, value: Any, old_value: str | None) -> bool:
        if not isinstance(value, str):
            return False
        value0 = value.strip()
        if "*" not in value0:
            return False
        if not self.codec.is_sensitive_field(group, field_name):
            return False
        # 纯星号占位符（前端常见的 "****"/"********" 等未改动标记）一律跳过。
        if value0 and set(value0) == {"*"}:
            return True
        # 脱敏占位符是 mask 的不动点（mask(x)==x）：形如 "open****K2EP"，真实密钥不是。
        # 凡输入本身已是脱敏形态就跳过——无论此前是否存过旧值，杜绝前端回填的脱敏值
        # 被当真值写入（old_value 为 None 时尤其致命，会把假密钥持久化成真凭据）。
        if value0 == str(self.codec.mask_if_needed(group, field_name, value0)):
            return True
        if old_value is None:
            return False
        return value0 == str(self.codec.mask_if_needed(group, field_name, old_value))

    def _collect_env_changes(
        self,
        *,
        payload: dict[str, Any],
        old_env: Mapping[str, str],
        user: str,
    ) -> tuple[dict[str, str | None], list[str], list[str]]:
        changes: dict[str, str | None] = {}
        changed_keys: list[str] = []
        unknown_fields: list[str] = []
        for group, field_name, value in self.iter_payload_fields(payload):
            mapping = self.config_key_mapping.get(group)
            if not mapping:
                unknown_fields.append(f"{group}.{field_name}")
                continue
            env_key = mapping.get(field_name)
            if not env_key:
                unknown_fields.append(f"{group}.{field_name}")
                continue
            if self._should_skip_masked_value(group=group, field_name=field_name, value=value, old_value=old_env.get(env_key)):
                continue
            invalid_value = self.codec.validate_field_value(section=group, field_name=field_name, value=value)
            if invalid_value:
                raise ValueError(invalid_value)
            if isinstance(value, str):
                value0 = value.strip()
                if value0 and self.inline_hint_checker(value0):
                    continue

            env_value = self._resolve_env_value(env_key=env_key, value=value, old_env=old_env, user=user)
            old_value = old_env.get(env_key)
            if (old_value is None and env_value is None) or (str(old_value or "") == str(env_value or "")):
                continue
            changes[env_key] = env_value
            changed_keys.append(env_key)
        return changes, changed_keys, unknown_fields

    def _check_hdhive_window(self, payload: dict[str, Any]) -> None:
        """随机窗口要求开始早于结束（不支持跨午夜）；只改了一端时，和当前生效的另一端比。"""
        window_fields = ("checkin_random_window_start", "checkin_random_window_end")
        incoming = {name: value for group, name, value in self.iter_payload_fields(payload) if group == "hdhive" and name in window_fields}
        if not incoming:
            return
        settings = self.settings_provider()
        minutes: list[int | None] = []
        for name in window_fields:
            field = FIELD_REGISTRY["hdhive"][name]
            raw = incoming[name] if name in incoming else getattr(settings, field.env_key, None)
            minutes.append(hhmm_minutes(field.default if raw is None else raw))
        start, end = minutes
        # 没改的那一端如果本来就不是 HH:MM，这里不替它报错，交给单字段校验和运行时提示。
        if start is not None and end is not None and start >= end:
            raise ValueError("hdhive.checkin_random_window_start")

    async def _persist_env_changes(self, changes: Mapping[str, str | None]) -> dict[str, Any] | None:
        try:
            persisted = bool(await _maybe_await(self.env_updater(changes, verify=True)))
        except EnvSecretError as exc:
            # 不是写盘失败：密钥丢了或对不上，原因里有键名和处理办法，不用堆栈
            if hasattr(self.logger, "warn"):
                self.logger.warn(
                    "⚠️ 保存配置已取消：.env 里的密文用不了，没有写入任何改动。建议：按提示恢复密钥文件，或把列出的值一起重新填写后保存。",
                    文件=str(self.env_path),
                    原因=str(exc),
                )
            return {"ok": False, "detail": f"保存已取消：{exc}"}
        except Exception as exc:
            if hasattr(self.logger, "fail"):
                self.logger.fail(
                    "❌ 写入配置失败：无法更新 .env，配置未生效。建议：检查 ENV 挂载路径写权限/磁盘空间/文件是否被占用后重试。",
                    文件=str(self.env_path),
                    错误=type(exc).__name__,
                    exc_info=True,
                )
            return {"ok": False, "detail": f"写入配置失败: {type(exc).__name__}: {exc}"}
        if not persisted:
            return {"ok": False, "detail": "写入配置失败: update_env_file returned false"}
        return None

    def _env_key_locations(self) -> dict[str, tuple[str, str]]:
        """环境变量名 → 配置页上的 (group, field)。"""
        return {env_key: (group, field_name) for group, fields in self.config_key_mapping.items() for field_name, env_key in fields.items()}

    def _rejected_field(self, exc: PydanticValidationError, changed_keys: list[str]) -> str | None:
        """Settings 拒绝的值对应到配置页字段 group.field：先找这次改过的键，找不到再找别的；都不在配置页上返回 None。"""
        locations = self._env_key_locations()
        rejected = [str(err["loc"][0]) for err in exc.errors() if err.get("loc")]
        for env_key in sorted(rejected, key=lambda key: key not in changed_keys):
            if env_key in locations:
                group, field_name = locations[env_key]
                return f"{group}.{field_name}"
        return None

    def _log_reload_failed(self, exc: Exception) -> None:
        if hasattr(self.logger, "fail"):
            self.logger.fail(
                "❌ 保存配置后校验失败：新配置无法生效，正在回滚到旧配置。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "可能原因：配置格式错误（列表/数字/URL 等）或缺少必需项。"
                "建议：检查刚修改的字段并重新保存。",
                错误类型=type(exc).__name__,
                exc_info=True,
            )

    async def _apply_runtime_changes(self, *, app: Any | None, changed_keys: list[str]) -> dict[str, Any] | None:
        try:
            await _maybe_await(self.strict_reload_settings_fn())
            apply_result = None
            if callable(self.runtime_applicator):
                call_style = _runtime_applicator_call_kwargs(self.runtime_applicator)
                if call_style["positional"]:
                    apply_result = await _maybe_await(self.runtime_applicator(app, changed_keys))
                elif call_style["keyword"]:
                    apply_result = await _maybe_await(self.runtime_applicator(app, changed_keys=changed_keys))
                else:
                    apply_result = await _maybe_await(self.runtime_applicator(app))
            apply_failures = _runtime_apply_failures(apply_result)
            if apply_failures:
                detail = ", ".join(apply_failures[:5])
                if hasattr(self.logger, "fail"):
                    self.logger.fail(
                        "❌ 保存配置后热应用失败：新配置只部分生效，正在回滚到旧配置。建议：查看 runtime apply 失败原因后重试。",
                        failures=detail,
                    )
                return {"ok": False, "detail": f"配置热应用失败: {detail}"}
        except PydanticValidationError as exc:
            self._log_reload_failed(exc)
            # 点名字段：前端换成「「通知器」里的「队列容量」值无效」并切过去聚焦（完整原因在日志里）
            rejected = self._rejected_field(exc, changed_keys)
            if rejected:
                return {"ok": False, "detail": f"invalid config value: {rejected}"}
            return {"ok": False, "detail": f"配置校验失败: {type(exc).__name__}: {exc}"}
        except Exception as exc:
            self._log_reload_failed(exc)
            return {"ok": False, "detail": f"配置校验失败: {type(exc).__name__}: {exc}"}
        return None

    async def _run_post_apply_hook(self, *, app: Any | None, changed_keys: list[str]) -> dict[str, Any] | None:
        if not callable(self.post_apply_hook):
            return None
        try:
            params = list(signature(self.post_apply_hook).parameters)
            if len(params) >= 2:
                await _maybe_await(self.post_apply_hook(app, changed_keys))
            else:
                await _maybe_await(self.post_apply_hook(app))
        except Exception as exc:
            if hasattr(self.logger, "fail"):
                self.logger.fail(
                    "❌ 保存配置后运行后置生效钩子失败：新配置无法完整生效，正在回滚到旧配置。建议：查看后置钩子错误并重试。",
                    错误类型=type(exc).__name__,
                    exc_info=True,
                )
            return {"ok": False, "detail": f"配置校验失败: {type(exc).__name__}: {exc}"}
        return None

    async def _rollback_env_changes(self, *, old_env: Mapping[str, str], changed_keys: list[str]) -> None:
        rollback = {key: old_env.get(key) for key in changed_keys}
        try:
            await _maybe_await(self.env_updater(rollback, verify=False))
        except Exception:
            if hasattr(self.logger, "warn"):
                self.logger.warn(
                    "⚠️ 配置回滚失败：无法恢复 .env 旧值。建议：手动恢复 .env 或从备份回滚；然后重启服务以确保一致性。",
                    文件=str(self.env_path),
                    exc_info=True,
                )
        try:
            await _maybe_await(self.reload_settings_fn())
        except Exception as reload_error:
            if hasattr(self.logger, "warn"):
                self.logger.warn(
                    "⚠️ 回滚后重新加载配置失败：服务可能仍处于异常配置状态。建议：检查 .env 内容并手动修复后重启；必要时进入救援模式排查。",
                    错误类型=type(reload_error).__name__,
                    exc_info=True,
                )

    async def _build_save_success_response(self, changed_keys: list[str]) -> dict[str, Any]:
        restart_keys = list(await _maybe_await(self.restart_keys_resolver(changed_keys)) or [])
        flash_body = f"配置已保存（更新 {len(changed_keys)} 项）"
        if restart_keys:
            preview = ", ".join(restart_keys[:6])
            more = "…" if len(restart_keys) > 6 else ""
            flash_body += f"；其中 {len(restart_keys)} 项建议重启生效：{preview}{more}"

        result = AdminConfigSaveResult(
            updated_keys=list(changed_keys),
            restart_required_keys=restart_keys,
            flash_title="已保存",
            flash_body=flash_body,
        )
        return result.to_response()

    async def save_unified_config(self, payload: dict[str, Any], *, app: Any | None, user: str) -> dict[str, Any]:
        log_run("▶️ 统一配置：保存并热重载")
        if not isinstance(payload, dict):
            return {"ok": False, "detail": "invalid payload"}
        invalid_groups = self._invalid_group_payloads(payload)
        if invalid_groups:
            preview = ", ".join(invalid_groups[:10])
            more = "…" if len(invalid_groups) > 10 else ""
            return {"ok": False, "detail": f"invalid config group payload: {preview}{more}"}

        old_env = await self._load_old_env_snapshot()
        if old_env is None:
            return {"ok": False, "detail": "读取当前配置快照失败，已中止保存"}

        try:
            changes, changed_keys, unknown_fields = self._collect_env_changes(payload=payload, old_env=old_env, user=user)
            self._check_hdhive_window(payload)
        except ValueError as exc:
            return {"ok": False, "detail": f"invalid config value: {exc}"}
        if unknown_fields:
            preview = ", ".join(unknown_fields[:10])
            more = "…" if len(unknown_fields) > 10 else ""
            return {"ok": False, "detail": f"unknown config field: {preview}{more}"}
        if not changed_keys:
            return {"ok": True, "flash": {"title": "无变更", "body": "未检测到配置变更"}}

        persist_error = await self._persist_env_changes(changes)
        if persist_error is not None:
            return persist_error

        apply_error = await self._apply_runtime_changes(app=app, changed_keys=changed_keys)
        if apply_error is not None:
            await self._rollback_env_changes(old_env=old_env, changed_keys=changed_keys)
            return apply_error

        post_apply_error = await self._run_post_apply_hook(app=app, changed_keys=changed_keys)
        if post_apply_error is not None:
            await self._rollback_env_changes(old_env=old_env, changed_keys=changed_keys)
            return post_apply_error

        return await self._build_save_success_response(changed_keys)

    async def export_config(self, *, include_secrets: bool) -> dict[str, Any]:
        """导出配置为带 meta 头的明文信封。

        include_secrets=False：完整保留可迁移字段，敏感值脱敏，用于非密钥配置参考/备份。
        include_secrets=True：敏感标量字段返回明文，且 HDHIVE_ACCOUNTS 用生 JSON 解析为含明文密码的
        账号列表（覆盖默认的脱敏 hdhive override），用于跨实例真实迁移。调用方负责口令加密。
        """
        settings = self.settings_provider()
        overrides: dict[str, Mapping[str, Any]] = dict(self.config_projection_overrides or {})
        hdhive_over = dict(overrides.get("hdhive") or {})
        if include_secrets:

            def _hdhive_plain(s: Any) -> list[dict[str, Any]]:
                return parse_hdhive_accounts_raw(str(getattr(s, "HDHIVE_ACCOUNTS", "") or ""))

            hdhive_over["hdhive_accounts"] = _hdhive_plain
        else:
            hdhive_over.setdefault("hdhive_accounts", hdhive_accounts_for_export)
        overrides["hdhive"] = hdhive_over

        config = self.codec.build_public_config(
            settings,
            projection_fields=DEFAULT_EXPORT_CONFIG_FIELDS,
            overrides=overrides,
            reveal_secrets=include_secrets,
        )
        return {
            "ok": True,
            "meta": {
                "app": "SubNotifyHub",
                "kind": "config-export",
                "schema_version": 2,
                "includes_secrets": include_secrets,
                "exported_at": datetime.now(timezone.utc).isoformat(),
            },
            "config": config,
        }

    def _filter_import_config(self, config: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        filtered: dict[str, dict[str, Any]] = {}
        ignored: list[str] = []
        for group, group_data in config.items():
            if not isinstance(group, str) or not isinstance(group_data, dict):
                raise ValueError(f"无效的配置导出文件：config.{group} 必须是对象")
            known_fields = self.config_key_mapping.get(group, {})
            accepted: dict[str, Any] = {}
            for field_name, value in group_data.items():
                if isinstance(field_name, str) and field_name in known_fields:
                    accepted[field_name] = value
                else:
                    ignored.append(f"{group}.{field_name}")
            if accepted:
                filtered[group] = accepted
        ignored.sort()
        return filtered, ignored

    async def import_config(self, payload: dict[str, Any], *, app: Any | None, user: str) -> dict[str, Any]:
        """校验导出文件信封后，把 config 段走 save_unified_config 落库并热重载。

        只接受 meta.kind == config-export 的文件；config 必须是嵌套 {group:{field}} 结构。
        明文密钥（不含 '*'）会正常写入；脱敏值（含 '*'）由 save 链路的 masked-skip 自动保留旧值。
        """
        if not isinstance(payload, dict):
            raise ValueError("无效的配置导出文件：必须是 JSON 对象")
        meta = payload.get("meta")
        if not isinstance(meta, dict) or meta.get("kind") != "config-export":
            raise ValueError("无效的配置导出文件：缺少 meta.kind=config-export")
        schema_version = meta.get("schema_version")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version not in {1, 2}:
            raise ValueError("无效的配置导出文件：仅支持 schema_version 1 或 2")
        config = payload.get("config")
        if not isinstance(config, dict):
            raise ValueError("无效的配置导出文件：缺少 config 字段")
        filtered, ignored_fields = self._filter_import_config(config)
        result = await self.save_unified_config(filtered, app=app, user=user)
        return {**result, "ignored_fields": ignored_fields}

    async def get_config_json(self) -> dict[str, Any]:
        """Backward-compatible legacy API."""
        return await self.build_unified_config()

    async def save_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Backward-compatible legacy API."""
        try:
            old_env = dict(load_env_file(ENV_PATH) or {})
        except Exception:
            old_env = {}

        settings_patch = payload.get("settings") or {}
        if not isinstance(settings_patch, dict):
            return {"ok": False, "detail": "invalid settings"}

        changes: dict[str, str | None] = {}
        for key, value in settings_patch.items():
            key0 = str(key or "").strip()
            if not key0:
                continue
            changes[key0] = self.value_encoder(value, env_key=key0)

        try:
            ok = update_env_file(changes, verify=True)
            if not ok:
                return {"ok": False, "detail": "failed to persist env"}
            reload_settings_strict()
        except Exception as e:
            rollback = {key: old_env.get(key) if key in old_env else None for key in changes}
            try:
                update_env_file(rollback, verify=False)
                reload_settings()
            except Exception:
                if hasattr(self.logger, "fail"):
                    self.logger.fail("❌ 回滚失败：请手动检查 .env。", exc_info=True)
            return {"ok": False, "detail": f"配置校验失败：{type(e).__name__}: {e}"}

        return await self.get_config_json()
