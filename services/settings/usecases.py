from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any, Dict

from fastapi import HTTPException, status

from core.admin_settings import ADMIN_BOOL_KEYS, ADMIN_LIST_KEYS, ENV_PATH, FORWARD_BOOL_KEYS
from core.env_codec import to_env_value
from core.exceptions import build_degraded_context
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.secret_mask import mask_sensitive
from core.storage import load_env_file, update_env_file
from ports.settings_provider import get_settings, reload_settings, reload_settings_strict

_R4A_SETTINGS_EXCEPTION_POLICY = "settings snapshot load=fail-fast; rollback reload=best-effort"


def _settings_policy_log_kwargs(
    *,
    key: str,
    site: str,
    reason: str,
    exception_policy: str,
    exc: Exception | None = None,
    exc_info: bool | None = None,
    **extra: object,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "key": key,
        "site": site,
        "reason": reason,
        "exception_policy": exception_policy,
        "degraded": asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="services.settings.exception_policy",
                impact_scope="settings_write",
            )
        ),
    }
    if exc is not None:
        payload["原因"] = type(exc).__name__
        payload["错误"] = str(exc)[:200]
        payload["exc_info"] = True if exc_info is None else bool(exc_info)
    elif exc_info is not None:
        payload["exc_info"] = bool(exc_info)
    payload.update({str(k): v for k, v in extra.items() if v is not None})
    return payload


class AdminSettingsUsecase:
    """Usecases backing admin settings/config endpoints.

    设计目标：
    - 管理后台保存配置必须“先校验再生效”；失败要回滚
    - 配置格式问题必须在日志中可见（不允许静默吞没）
    - 写入 .env 时，所有 list 字段统一写成 JSON 数组字符串
    """

    async def save_admin_settings(self, request: Any) -> Dict[str, Any]:
        """Persist settings into .env and hot-reload runtime (with rollback)."""

        form = await request.form()
        env_path = ENV_PATH
        log_run("保存配置：设置页面", 文件=str(env_path))

        required_base_keys = {"EMBY_BASE_URL", "EMBY_API_KEY"}
        sensitive_keys = {"TG_BOT_TOKEN", "EMBY_API_KEY", "TMDB_API_KEY", "WEBHOOK_SECRET", "CLOUD115_COOKIE"}

        # Snapshot current env for rollback
        try:
            old_env: Dict[str, str] = await asyncio.to_thread(load_env_file, env_path)
        except Exception as e:
            logger.fail(
                "❌ 读取当前 .env 快照失败：保存后可能无法回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "可能原因：文件不存在/权限不足/磁盘异常。",
                **_settings_policy_log_kwargs(
                    key="services.settings.save_admin_settings:settings_snapshot_load_failed",
                    site="services.settings.save_admin_settings.load_snapshot",
                    reason="settings_snapshot_load_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
                文件=str(env_path),
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="failed to load current env snapshot",
            ) from e

        settings = get_settings()
        env_required: Dict[str, str] = {k: str(getattr(settings, k, "") or "") for k in required_base_keys}

        updates: Dict[str, str | None] = {}
        for k, v in form.items():
            key = str(k or "").strip()
            if not key:
                continue
            if key in ADMIN_BOOL_KEYS:
                updates[key] = "true" if str(v).lower() in {"1", "true", "on", "yes"} else "false"
            elif key in ADMIN_LIST_KEYS:
                # Canonical list storage: JSON array
                updates[key] = to_env_value(key, v, list_keys=ADMIN_LIST_KEYS)
            else:
                updates[key] = to_env_value(key, v, list_keys=None)

        merged_effective = {**old_env, **{k: ("" if v is None else str(v)) for k, v in updates.items()}}
        for k, cur_v in env_required.items():
            if str(cur_v or "").strip():
                continue
            if not str(merged_effective.get(k, "") or "").strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Missing required setting: {k}",
                )

        # Masked response payload
        masked = {k: (mask_sensitive(str(v)) if k in sensitive_keys and v is not None else v) for k, v in updates.items()}

        # Persist
        changed_keys = [k for k, v in updates.items() if (old_env.get(k) if v is not None else None) != (None if v is None else str(v))]
        changes = {k: (None if updates[k] is None else str(updates[k])) for k in updates}

        try:
            ok = await asyncio.to_thread(update_env_file, changes, verify=True)
            if not ok:
                raise HTTPException(status_code=500, detail="failed to persist env")
        except HTTPException:
            raise
        except Exception as e:
            logger.fail(
                "❌ 写入配置失败：无法更新 .env（保存未生效）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "可能原因：文件权限不足、磁盘空间不足、文件被锁定。",
                **_settings_policy_log_kwargs(
                    key="services.settings.save_admin_settings:settings_write_failed",
                    site="services.settings.save_admin_settings.write_env",
                    reason="settings_write_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
                文件=str(env_path),
            )
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e

        # Strict reload for validation; rollback on failure
        try:
            await asyncio.to_thread(reload_settings_strict)
        except Exception as e:
            logger.fail(
                "❌ 配置校验失败：你保存的配置无法生效，已触发自动回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议：检查刚修改的字段格式（尤其是列表/数字/URL），修复后再保存。",
                **_settings_policy_log_kwargs(
                    key="services.settings.save_admin_settings:settings_strict_reload_failed",
                    site="services.settings.save_admin_settings.strict_reload",
                    reason="settings_strict_reload_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
            )

            rollback: Dict[str, str | None] = {}
            for k in changed_keys:
                rollback[k] = old_env.get(k) if k in old_env else None

            try:
                await asyncio.to_thread(update_env_file, rollback, verify=False)
            except Exception as e2:
                logger.fail(
                    "❌ 回滚失败：无法恢复 .env 的旧值。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "影响：当前 .env 可能处于不一致状态，请手动检查。",
                    **_settings_policy_log_kwargs(
                        key="services.settings.save_admin_settings:settings_rollback_failed",
                        site="services.settings.save_admin_settings.rollback_env",
                        reason="settings_rollback_failed",
                        exception_policy="degrade-with-log",
                        exc=e2,
                    ),
                    文件=str(env_path),
                )

            # best-effort reload old config back
            try:
                await asyncio.to_thread(reload_settings)
            except Exception as e2:
                logger.warn_once(
                    "⚠️ 非关键异常已忽略：回滚后重新加载配置失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    **_settings_policy_log_kwargs(
                        key="services.settings.save_admin_settings:settings_reload_after_rollback_failed",
                        site="services.settings.save_admin_settings.reload_after_rollback",
                        reason="settings_reload_after_rollback_failed",
                        exception_policy="best-effort",
                        exc=e2,
                    ),
                )

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"配置校验失败：{type(e).__name__}: {e}",
            ) from e

        log_ok("✅ 保存配置完成：设置页面（已热重载生效）", 更新项=len(changed_keys))
        return {"ok": True, "updated": masked}

    async def save_forward_settings(self, request: Any) -> Dict[str, Any]:
        """Persist Forward settings into .env and hot-reload runtime (with rollback)."""

        form = await request.form()
        env_path = ENV_PATH
        log_run("保存配置：Forward 页面", 文件=str(env_path))

        # Snapshot for rollback
        try:
            old_env: Dict[str, str] = await asyncio.to_thread(load_env_file, env_path)
        except Exception as e:
            logger.fail(
                "❌ 读取当前 .env 快照失败：保存后可能无法回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                **_settings_policy_log_kwargs(
                    key="services.settings.save_forward_settings:settings_snapshot_load_failed",
                    site="services.settings.save_forward_settings.load_snapshot",
                    reason="settings_snapshot_load_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
                文件=str(env_path),
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="failed to load current env snapshot",
            ) from e

        updates: Dict[str, str | None] = {}
        for k, v in form.items():
            key = str(k or "").strip()
            if not key:
                continue
            if key in FORWARD_BOOL_KEYS:
                updates[key] = "true" if str(v).lower() in {"1", "true", "on", "yes"} else "false"
            else:
                updates[key] = to_env_value(key, v, list_keys=None)

        changed_keys = [k for k, v in updates.items() if (old_env.get(k) if v is not None else None) != (None if v is None else str(v))]
        changes = {k: (None if updates[k] is None else str(updates[k])) for k in updates}

        try:
            ok = await asyncio.to_thread(update_env_file, changes, verify=True)
            if not ok:
                raise HTTPException(status_code=500, detail="failed to persist env")
        except HTTPException:
            raise
        except Exception as e:
            logger.fail(
                "❌ 写入 Forward 配置失败：无法更新 .env。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                **_settings_policy_log_kwargs(
                    key="services.settings.save_forward_settings:settings_write_failed",
                    site="services.settings.save_forward_settings.write_env",
                    reason="settings_write_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
                文件=str(env_path),
            )
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e

        try:
            await asyncio.to_thread(reload_settings_strict)
        except Exception as e:
            logger.fail(
                "❌ Forward 配置校验失败：已自动回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                **_settings_policy_log_kwargs(
                    key="services.settings.save_forward_settings:settings_strict_reload_failed",
                    site="services.settings.save_forward_settings.strict_reload",
                    reason="settings_strict_reload_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
            )
            rollback: Dict[str, str | None] = {}
            for k in changed_keys:
                rollback[k] = old_env.get(k) if k in old_env else None
            try:
                await asyncio.to_thread(update_env_file, rollback, verify=False)
            except Exception as e2:
                logger.fail(
                    "❌ Forward 配置回滚失败：请手动检查 .env。",
                    **_settings_policy_log_kwargs(
                        key="services.settings.save_forward_settings:settings_rollback_failed",
                        site="services.settings.save_forward_settings.rollback_env",
                        reason="settings_rollback_failed",
                        exception_policy="degrade-with-log",
                        exc=e2,
                    ),
                    文件=str(env_path),
                )
            try:
                await asyncio.to_thread(reload_settings)
            except Exception as e2:
                logger.warn_once(
                    "⚠️ 非关键异常已忽略：回滚后重新加载配置失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    **_settings_policy_log_kwargs(
                        key="services.settings.save_forward_settings:settings_reload_after_rollback_failed",
                        site="services.settings.save_forward_settings.reload_after_rollback",
                        reason="settings_reload_after_rollback_failed",
                        exception_policy="best-effort",
                        exc=e2,
                    ),
                )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"配置校验失败：{type(e).__name__}: {e}",
            ) from e

        log_ok("✅ 保存 Forward 配置完成（已热重载生效）", 更新项=len(changed_keys))
        return {"ok": True, "updated": {k: ("" if v is None else str(v)) for k, v in updates.items()}}

    async def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        log_run("▶️ 更新配置：批量更新并热重载")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid payload")

        # Snapshot for rollback
        try:
            old_env: Dict[str, str] = await asyncio.to_thread(load_env_file, ENV_PATH)
        except Exception as e:
            logger.fail(
                "❌ 读取当前 .env 快照失败：更新配置已中止，避免在无法回滚的状态下继续写入。"
                "建议：请先检查 .env 文件权限、磁盘状态和日志字段中的原因，修复后再重试。",
                **_settings_policy_log_kwargs(
                    key="services.settings.update_settings:settings_snapshot_load_failed",
                    site="services.settings.update_settings.load_snapshot",
                    reason="settings_snapshot_load_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
                文件=str(ENV_PATH),
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="failed to load current env snapshot",
            ) from e

        # Normalize changes; list keys -> JSON arrays
        changes: Dict[str, str | None] = {}
        for k, v in payload.items():
            key = str(k or "").strip()
            if not key:
                continue
            if key in ADMIN_LIST_KEYS:
                changes[key] = to_env_value(key, v, list_keys=ADMIN_LIST_KEYS)
            else:
                changes[key] = None if v is None else str(v)

        try:
            ok = update_env_file({k: (None if v is None else str(v)) for k, v in changes.items()}, verify=True)
            if not ok:
                raise HTTPException(status_code=500, detail="failed to persist env")
            reload_settings_strict()
        except HTTPException:
            raise
        except Exception as e:
            logger.fail(
                "❌ 更新配置失败：新配置无法生效，已尝试回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                **_settings_policy_log_kwargs(
                    key="services.settings.update_settings:settings_update_failed",
                    site="services.settings.update_settings.persist_or_reload",
                    reason="settings_update_failed",
                    exception_policy="fail-fast",
                    exc=e,
                ),
            )
            # rollback
            rollback = {k: (old_env.get(k) if k in old_env else None) for k in changes.keys()}
            try:
                update_env_file(rollback, verify=False)
                reload_settings()
            except Exception as e2:
                logger.fail(
                    "❌ 配置回滚失败：请手动检查 .env。",
                    **_settings_policy_log_kwargs(
                        key="services.settings.update_settings:settings_rollback_failed",
                        site="services.settings.update_settings.rollback_env",
                        reason="settings_rollback_failed",
                        exception_policy="degrade-with-log",
                        exc=e2,
                    ),
                )
            raise HTTPException(status_code=500, detail="failed to update settings") from e

        log_ok("✅ 更新配置完成（已生效）")
        s = get_settings()
        return {"settings": mask_sensitive(s.to_dict() if hasattr(s, "to_dict") else dict(s.__dict__))}

    async def get_config_json(self) -> Dict[str, Any]:
        log_fetch("📥 设置接口：读取配置（JSON）")
        s = get_settings()
        log_ok("✅ 设置接口：读取配置完成")
        return {"settings": mask_sensitive(s.to_dict() if hasattr(s, "to_dict") else dict(s.__dict__))}

    async def get_status_json(self) -> Dict[str, Any]:
        """Return app info for UI status card."""
        log_fetch("📥 设置接口：获取运行状态")
        s = get_settings()
        info = {
            "app_name": str(getattr(s, "APP_NAME", "SubNotifyHub") or "SubNotifyHub"),
            "app_version": str(getattr(s, "APP_VERSION", "") or ""),
        }
        log_ok("✅ 设置接口：运行状态获取完成")
        return info
