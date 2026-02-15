from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import HTTPException, status

from core.admin_settings import ADMIN_BOOL_KEYS, ADMIN_LIST_KEYS, ENV_PATH, FORWARD_BOOL_KEYS
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.secret_mask import mask_sensitive
from core.storage import load_env_file
from ports.settings_provider import get_settings, reload_settings


class AdminSettingsUsecase:
    """Usecases backing admin settings/config endpoints.

    Note: This usecase may accept a FastAPI Request for form parsing, but it does
    not depend on admin routes.
    """

    async def save_admin_settings(self, request: Any) -> Dict[str, Any]:
        """Persist settings into .env and hot-reload runtime."""
        form = await request.form()
        env_path = ENV_PATH
        log_run(f"settings: save -> {env_path}")

        required_base_keys = {"EMBY_BASE_URL", "EMBY_API_KEY"}
        sensitive_keys = {"TG_BOT_TOKEN", "EMBY_API_KEY", "TMDB_API_KEY", "WEBHOOK_SECRET"}

        old_env: Dict[str, str] = await asyncio.to_thread(load_env_file, env_path)

        settings = get_settings()
        env_required: Dict[str, str] = {k: str(getattr(settings, k, "") or "") for k in required_base_keys}

        updates: Dict[str, str] = {}
        for k, v in form.items():
            if k in ADMIN_BOOL_KEYS:
                updates[k] = "true" if str(v).lower() in {"1", "true", "on", "yes"} else "false"
            elif k in ADMIN_LIST_KEYS:
                updates[k] = str(v or "").strip()
            else:
                updates[k] = str(v or "").strip()

        merged_effective = {**old_env, **updates}
        for k, cur_v in env_required.items():
            if str(cur_v or "").strip():
                continue
            if not str(merged_effective.get(k, "") or "").strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Missing required setting: {k}",
                )

        masked = {k: (mask_sensitive(v) if k in sensitive_keys else v) for k, v in updates.items()}

        try:
            from core.storage import update_env_file

            await asyncio.to_thread(update_env_file, env_path, updates)
            reload_settings()
        except Exception as e:
            logger.detail("save_admin_settings: failed to update env file", exc_info=True)
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e

        log_ok("settings: saved")
        return {"ok": True, "updated": masked}

    async def save_forward_settings(self, request: Any) -> Dict[str, Any]:
        """Persist Forward settings into .env and hot-reload runtime."""
        form = await request.form()
        env_path = ENV_PATH
        log_run(f"forward: save -> {env_path}")

        updates: Dict[str, str] = {}
        for k, v in form.items():
            if k in FORWARD_BOOL_KEYS:
                updates[k] = "true" if str(v).lower() in {"1", "true", "on", "yes"} else "false"
            else:
                updates[k] = str(v or "").strip()

        try:
            from core.storage import update_env_file

            await asyncio.to_thread(update_env_file, env_path, updates)
            reload_settings()
        except Exception as e:
            logger.detail("save_forward_settings: failed to update env file", exc_info=True)
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e

        log_ok("forward: saved")
        return {"ok": True, "updated": updates}

    async def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        log_run("settings.update")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid payload")
        try:
            from core.storage import update_env_file

            changes = {str(k): None if v is None else str(v) for k, v in payload.items()}
            ok = update_env_file(changes, verify=True)
            if not ok:
                raise HTTPException(status_code=500, detail="failed to persist env")
            reload_settings()
        except HTTPException:
            raise
        except Exception as e:
            logger.detail("settings update failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to update settings") from e
        log_ok("settings.update")
        s = get_settings()
        return {"settings": mask_sensitive(s.to_dict() if hasattr(s, "to_dict") else dict(s.__dict__))}

    async def get_config_json(self) -> Dict[str, Any]:
        log_fetch("settings.config.json")
        s = get_settings()
        log_ok("settings.config.json")
        return {"settings": mask_sensitive(s.to_dict() if hasattr(s, "to_dict") else dict(s.__dict__))}

    async def get_status_json(self) -> Dict[str, Any]:
        """Return app info for UI status card.

        Keep it settings-based so this usecase does not depend on FastAPI Request.
        """
        log_fetch("settings.status.json")
        s = get_settings()
        info = {
            "app_name": str(getattr(s, "APP_NAME", "SubNotifyHub") or "SubNotifyHub"),
            "app_version": str(getattr(s, "APP_VERSION", "") or ""),
        }
        log_ok("settings.status.json")
        return info
