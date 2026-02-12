from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException, status

from core.logging.admin_ops import logger, log_fetch, log_ok, log_run
from core.secret_mask import mask_sensitive
from ports.settings_provider import get_settings, reload_settings


class AdminConfigUsecase:
    """Usecases for unified admin config APIs.

    Keeps route handlers thin; centralizes config assembly, validation, persistence,
    and consistent error mapping.
    """

    async def get_config_json(self) -> Dict[str, Any]:
        log_fetch("config.json")
        s = get_settings()
        data = {
            "settings": mask_sensitive(s.to_dict() if hasattr(s, "to_dict") else dict(s.__dict__)),
        }
        log_ok("config.json")
        return data

    async def save_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        log_run("config.save")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid payload")
        settings_patch = payload.get("settings") or {}
        if not isinstance(settings_patch, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid settings")

        try:
            from core.storage import update_env_file

            changes = {str(k): None if v is None else str(v) for k, v in settings_patch.items()}
            ok = update_env_file(changes, verify=True)
            if not ok:
                raise HTTPException(status_code=500, detail="failed to persist env")
            reload_settings()
        except HTTPException:
            raise
        except Exception as e:
            logger.detail("config save failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to save config") from e

        log_ok("config.save")
        return await self.get_config_json()
