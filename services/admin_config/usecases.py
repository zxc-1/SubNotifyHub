from __future__ import annotations

from dataclasses import dataclass, field
from inspect import isawaitable
from typing import Any, Callable, Iterable, Mapping

import forward_bridge.http_client
from core.admin_settings import ENV_PATH
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.storage import load_env_file, update_env_file
from ports.settings_provider import get_settings, reload_settings, reload_settings_strict
from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS


async def _maybe_await(value: Any) -> Any:
    return await value if isawaitable(value) else value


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
        status_builder: Callable[[Any], dict[str, Any]] | None = None,
        next_run_fetcher: Callable[[], Any] | None = None,
        env_loader: Callable[[], Mapping[str, str]] | None = None,
        env_updater: Callable[..., Any] = update_env_file,
        reload_settings_fn: Callable[[], Any] = reload_settings,
        strict_reload_settings_fn: Callable[[], Any] = reload_settings_strict,
        runtime_applicator: Callable[..., Any] | None = None,
        iter_payload_fields: Callable[[dict[str, Any]], Iterable[tuple[str, str, Any]]] | None = None,
        config_projection_fields: Mapping[str, Iterable[str]] | None = None,
        config_projection_overrides: Mapping[str, Mapping[str, Any]] | None = None,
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
        self.status_builder = status_builder or self._build_default_status
        self.next_run_fetcher = next_run_fetcher
        self.env_loader = env_loader or (lambda: load_env_file(env_path) or {})
        self.env_updater = env_updater
        self.reload_settings_fn = reload_settings_fn
        self.strict_reload_settings_fn = strict_reload_settings_fn
        self.runtime_applicator = runtime_applicator
        self.iter_payload_fields = iter_payload_fields or self._iter_payload_fields
        self.config_projection_fields = config_projection_fields or DEFAULT_PUBLIC_CONFIG_FIELDS
        self.config_projection_overrides = config_projection_overrides or {}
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

    def _default_value_encoder(self, value: Any, *, env_key: str) -> str | None:
        return self.codec.to_env_value(value, env_key=env_key)

    def _build_default_config(self, settings: Any) -> dict[str, Any]:
        return self.codec.build_public_config(
            settings,
            projection_fields=self.config_projection_fields,
            overrides=self.config_projection_overrides,
        )

    @staticmethod
    def _read_setting_text(settings: Any, env_key: str) -> str:
        try:
            return str(getattr(settings, env_key, "") or "")
        except (AttributeError, TypeError):
            return ""

    def _build_default_status(self, settings: Any) -> dict[str, bool]:
        emby_url = self._read_setting_text(settings, "EMBY_BASE_URL").strip()
        emby_key = self._read_setting_text(settings, "EMBY_API_KEY").strip()
        tg_token = self._read_setting_text(settings, "TG_BOT_TOKEN").strip()
        tg_chat = self._read_setting_text(settings, "TG_CHAT_ID").strip()
        tmdb_key = self._read_setting_text(settings, "TMDB_API_KEY").strip()
        cloud115_cookie = self._read_setting_text(settings, "CLOUD115_COOKIE").strip()

        forward_ok = bool(forward_bridge.http_client.have_token())

        return {
            "emby_connected": bool(emby_url and emby_key),
            "tg_connected": bool(tg_token and tg_chat),
            "tmdb_configured": bool(tmdb_key),
            "cloud115_configured": bool(cloud115_cookie),
            "forward_ok": forward_ok,
        }

    async def build_unified_config(self) -> dict[str, Any]:
        log_fetch("📥 统一配置：读取当前配置")
        settings = self.settings_provider()
        config = dict(await _maybe_await(self.config_builder(settings)) or {})
        try:
            status = dict(await _maybe_await(self.status_builder(settings)) or {})
        except Exception as e:
            if hasattr(self.logger, "warn_once"):
                self.logger.warn_once(
                    "⚠️ 读取统一配置状态探测失败：页面将按降级状态继续返回。建议：检查 forward/status 相关依赖与日志字段中的错误类型。",
                    key="admin:config_status_probe_failed",
                    错误=type(e).__name__,
                    exc_info=True,
                )
            status = {
                "emby_connected": False,
                "tg_connected": False,
                "tmdb_configured": False,
                "cloud115_configured": False,
                "forward_ok": False,
            }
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

        log_ok("✅ 统一配置：读取完成")
        return {"config": config, "status": status}

    async def _load_old_env_snapshot(self) -> dict[str, str]:
        try:
            return dict(await _maybe_await(self.env_loader()) or {})
        except Exception as exc:
            if hasattr(self.logger, "warn"):
                self.logger.warn(
                    "⚠️ 读取当前配置快照失败：回滚能力受限（仍将继续保存）。建议：检查 .env 是否可读；如需可靠回滚请先修复后重试。",
                    文件=str(self.env_path),
                    错误=type(exc).__name__,
                )
            return {}

    def _resolve_env_value(self, *, env_key: str, value: Any, old_env: Mapping[str, str], user: str) -> str | None:
        if env_key == "HDHIVE_ACCOUNTS" and callable(self.hdhive_merger):
            return self.hdhive_merger(old_raw=old_env.get(env_key, ""), incoming=value, user=user)
        return self.value_encoder(value, env_key=env_key)

    def _collect_env_changes(
        self,
        *,
        payload: dict[str, Any],
        old_env: Mapping[str, str],
        user: str,
    ) -> tuple[dict[str, str | None], list[str]]:
        changes: dict[str, str | None] = {}
        changed_keys: list[str] = []
        for group, field_name, value in self.iter_payload_fields(payload):
            mapping = self.config_key_mapping.get(group)
            if not mapping:
                continue
            env_key = mapping.get(field_name)
            if not env_key:
                continue
            if isinstance(value, str):
                value0 = value.strip()
                if value0 and (self.inline_hint_checker(value0) or "*" in value0):
                    continue

            env_value = self._resolve_env_value(env_key=env_key, value=value, old_env=old_env, user=user)
            old_value = old_env.get(env_key)
            if (old_value is None and env_value is None) or (str(old_value or "") == str(env_value or "")):
                continue
            changes[env_key] = env_value
            changed_keys.append(env_key)
        return changes, changed_keys

    async def _persist_env_changes(self, changes: Mapping[str, str | None]) -> dict[str, Any] | None:
        try:
            persisted = bool(await _maybe_await(self.env_updater(changes, verify=True)))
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

    async def _apply_runtime_changes(self, *, app: Any | None, changed_keys: list[str]) -> dict[str, Any] | None:
        try:
            await _maybe_await(self.reload_settings_fn())
            if callable(self.runtime_applicator):
                try:
                    await _maybe_await(self.runtime_applicator(app, changed_keys))
                except TypeError:
                    await _maybe_await(self.runtime_applicator(app))
        except Exception as exc:
            if hasattr(self.logger, "fail"):
                self.logger.fail(
                    "❌ 保存配置后校验失败：新配置无法生效，正在回滚到旧配置。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "可能原因：配置格式错误（列表/数字/URL 等）或缺少必需项。"
                    "建议：检查刚修改的字段并重新保存。",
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

        old_env = await self._load_old_env_snapshot()
        changes, changed_keys = self._collect_env_changes(payload=payload, old_env=old_env, user=user)
        if not changed_keys:
            return {"ok": True, "flash": {"title": "无变更", "body": "未检测到配置变更"}}

        persist_error = await self._persist_env_changes(changes)
        if persist_error is not None:
            return persist_error

        apply_error = await self._apply_runtime_changes(app=app, changed_keys=changed_keys)
        if apply_error is not None:
            await self._rollback_env_changes(old_env=old_env, changed_keys=changed_keys)
            return apply_error

        return await self._build_save_success_response(changed_keys)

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
