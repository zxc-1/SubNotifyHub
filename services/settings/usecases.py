from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import HTTPException, status

from core.admin_settings import ADMIN_BOOL_KEYS, ADMIN_LIST_KEYS, ENV_PATH, FORWARD_BOOL_KEYS
from core.env_codec import to_env_value
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.secret_mask import mask_sensitive
from core.storage import load_env_file, update_env_file
from ports.settings_provider import get_settings, reload_settings, reload_settings_strict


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
                文件=str(env_path),
                原因=type(e).__name__,
                exc_info=True,
            )
            old_env = {}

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
                文件=str(env_path),
                原因=type(e).__name__,
                exc_info=True,
            )
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e

        # Strict reload for validation; rollback on failure
        try:
            await asyncio.to_thread(reload_settings_strict)
        except Exception as e:
            logger.fail(
                "❌ 配置校验失败：你保存的配置无法生效，已触发自动回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议：检查刚修改的字段格式（尤其是列表/数字/URL），修复后再保存。",
                原因=type(e).__name__,
                错误=str(e)[:200],
                exc_info=True,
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
                    文件=str(env_path),
                    原因=type(e2).__name__,
                    exc_info=True,
                )

            # best-effort reload old config back
            try:
                await asyncio.to_thread(reload_settings)
            except Exception:
                logger.warn_once(
                    "⚠️ 非关键异常已忽略：回滚后重新加载配置失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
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
        except Exception:
            logger.fail(
                "❌ 读取当前 .env 快照失败：保存后可能无法回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                文件=str(env_path),
                exc_info=True,
            )
            old_env = {}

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
                文件=str(env_path),
                原因=type(e).__name__,
                exc_info=True,
            )
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e

        try:
            await asyncio.to_thread(reload_settings_strict)
        except Exception as e:
            logger.fail(
                "❌ Forward 配置校验失败：已自动回滚。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                原因=type(e).__name__,
                错误=str(e)[:200],
                exc_info=True,
            )
            rollback: Dict[str, str | None] = {}
            for k in changed_keys:
                rollback[k] = old_env.get(k) if k in old_env else None
            try:
                await asyncio.to_thread(update_env_file, rollback, verify=False)
            except Exception:
                logger.fail("❌ Forward 配置回滚失败：请手动检查 .env。", 文件=str(env_path), exc_info=True)
            try:
                await asyncio.to_thread(reload_settings)
            except Exception:
                logger.warn_once(
                    "⚠️ 非关键异常已忽略：回滚后重新加载配置失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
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
        except Exception:
            old_env = {}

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
                原因=type(e).__name__,
                错误=str(e)[:200],
                exc_info=True,
            )
            # rollback
            rollback = {k: (old_env.get(k) if k in old_env else None) for k in changes.keys()}
            try:
                update_env_file(rollback, verify=False)
                reload_settings()
            except Exception:
                logger.fail("❌ 配置回滚失败：请手动检查 .env。", exc_info=True)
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
