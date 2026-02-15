from __future__ import annotations

import asyncio
from typing import Any, Dict

from core.logging import get_biz_logger_adapter
from core.logging.best_effort import best_effort_log
from core.runtime_env import get_ui_prefs_path
from core.storage import load_json, save_json

logger = get_biz_logger_adapter("emby_notifier.services.ui_prefs")


class UiPrefsUsecase:
    @property
    def _path(self):
        return get_ui_prefs_path()

    async def get_prefs(self) -> Dict[str, Any]:
        try:
            prefs = await asyncio.to_thread(load_json, self._path, {})
            if not isinstance(prefs, dict):
                return {}
            return prefs
        except Exception:
            best_effort_log(logger, "ui_prefs: load failed", component="ui_prefs")
            return {}

    async def save_prefs(self, body: Dict[str, Any]) -> None:
        if not isinstance(body, dict):
            raise ValueError("BAD_REQUEST")

        existing = await asyncio.to_thread(load_json, self._path, {})
        if not isinstance(existing, dict):
            existing = {}

        for k, v in body.items():
            if not isinstance(k, str) or not k.startswith("ui_"):
                continue
            if v is None:
                existing.pop(k, None)
            else:
                existing[k] = v

        ok = await asyncio.to_thread(save_json, self._path, existing)
        if not ok:
            raise RuntimeError("WRITE_FAILED")


def get_ui_prefs_usecase() -> UiPrefsUsecase:
    return UiPrefsUsecase()
