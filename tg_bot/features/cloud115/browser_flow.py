from __future__ import annotations

from typing import Any, Dict, Iterable, List, Tuple

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)


async def fetch_child_folders(*, cookie: str, current_cid: int, offset: int, page: int) -> Tuple[List[object], int]:
    settings = get_settings()
    try:
        timeout = float(getattr(settings, "CLOUD115_API_TIMEOUT_SEC", 30.0) or 30.0)
    except (TypeError, ValueError):
        timeout = 30.0
    client = Cloud115Client(cookie, timeout=timeout)
    try:
        folders, total = await client.list_child_folders(current_cid, offset=offset, limit=page)
        return list(folders), int(total or 0)
    finally:
        try:
            await client.close()
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                exc_info=True,
            )


def cache_visible_folder_names(meta: Dict[str, Any], folders: Iterable[Any]) -> None:
    try:
        name_map = meta.get("name_map") or {}
        for folder in list(folders)[:200]:
            cid = int(getattr(folder, "file_id", 0) or 0)
            name = str(getattr(folder, "name", "") or "").strip()
            if cid > 0 and name:
                name_map[str(cid)] = name
        meta["name_map"] = name_map
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def build_path_text(stack: List[Dict[str, Any]]) -> str:
    return " / ".join(str((item or {}).get("name") or "").strip() for item in (stack or []) if str((item or {}).get("name") or "").strip()) or "根目录"
