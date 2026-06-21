"""Cloud115 persistence helpers.

This module is responsible for persisting and reading Cloud115 runtime settings:
- cookie persistence
- default target directory persistence

It is intentionally kept side-effect small and testable.
"""

from __future__ import annotations

import asyncio
import os
from typing import Optional, Tuple

from core.logging import get_biz_logger
from core.storage import update_env_file
from integrations.cloud115.client import Cloud115Client
from ports.settings_provider import get_settings
from settings.runtime import reload_settings

biz = get_biz_logger(__name__)


def _persist_env_local(changes: dict[str, str | None]) -> bool:
    """Persist key changes into .env atomically-ish and reload settings."""
    try:
        ok = update_env_file(changes, verify=True)
        if ok:
            # Keep process env consistent with .env updates.
            # Note: Settings precedence is ENV > .env; if a deployment sets a key
            # via docker-compose env, writing .env alone will NOT take effect.
            # Updating os.environ makes the change effective for the running process.
            for k, v in (changes or {}).items():
                kk = str(k or "").strip()
                if not kk:
                    continue
                if v is None:
                    os.environ.pop(kk, None)
                else:
                    os.environ[kk] = str(v)
            # Marker: indicates this process has applied runtime env patching.
            os.environ.setdefault("SNH_RUNTIME_ENV_PATCHED", "1")
            reload_settings()
        return bool(ok)
    except Exception:
        biz.detail(
            "ℹ️ [环境变量持久化]失败：无法将配置更改写入 .env 文件。"
            "可能原因：文件权限不足、磁盘空间不足、文件被锁定、或写入过程中发生异常。"
            "影响：配置更改未保存，重启后将丢失，需要重新设置",
            exc_info=True,
        )
        return False


def _persist_cloud115_cookie(cookie: str) -> bool:
    """Persist CLOUD115_COOKIE into .env and reload settings."""
    # Normalize to avoid strict cookie parser issues (e.g. '; ' => ';').
    cookie = ";".join([p.strip() for p in str(cookie or "").split(";") if p.strip()])
    if not cookie:
        return False
    return _persist_env_local({"CLOUD115_COOKIE": cookie})


def _persist_cloud115_dir(dir_cid: str, dir_name: Optional[str] = None) -> bool:
    """Persist 115 offline target directory into .env and reload settings.

    Runtime settings use CLOUD115_DIR_MODE + CLOUD115_TARGET_WP_PATH_ID.
    Older versions used CLOUD115_DIR_CID (kept for backward-compat read).

    dir_cid:
      - "0" => reset to default directory
      - ">0" => set a custom wp_path_id
    """

    dir_cid = (dir_cid or "").strip()
    if not dir_cid.isdigit():
        return False

    cid = int(dir_cid)
    changes: dict[str, str | None] = {}

    if cid <= 0:
        changes["CLOUD115_DIR_MODE"] = "default"
        changes["CLOUD115_TARGET_WP_PATH_ID"] = "0"
        changes["CLOUD115_TARGET_WP_PATH_NAME"] = None
        # keep backward-compat key clean
        changes["CLOUD115_DIR_CID"] = None
    else:
        changes["CLOUD115_DIR_MODE"] = "custom"
        changes["CLOUD115_TARGET_WP_PATH_ID"] = str(cid)
        if isinstance(dir_name, str) and dir_name.strip():
            changes["CLOUD115_TARGET_WP_PATH_NAME"] = dir_name.strip()[:200]
        # don't write deprecated key; but clean it if it exists
        changes["CLOUD115_DIR_CID"] = None

    return _persist_env_local(changes)


async def persist_cloud115_cookie_async(cookie: str) -> bool:
    """Persist CLOUD115_COOKIE using a background thread (avoid blocking event loop)."""
    return await asyncio.to_thread(_persist_cloud115_cookie, cookie)


async def persist_cloud115_dir_async(dir_cid: str, dir_name: Optional[str] = None) -> bool:
    """Persist 115 target directory using a background thread (avoid blocking event loop)."""
    return await asyncio.to_thread(_persist_cloud115_dir, dir_cid, dir_name)


def current_cloud115_cookie() -> str:
    """Read the current effective Cloud115 cookie from settings."""
    s = get_settings()
    return str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()


async def verify_cloud115_cookie_async(cookie: str) -> tuple[bool, str]:
    """Best-effort verify the effective Cloud115 cookie against downpath API."""
    if not cookie:
        return False, "未读取到当前运行态 Cookie"
    client = None
    try:
        client = Cloud115Client(cookie)
        await asyncio.wait_for(client.get_downpath(force_refresh=True), timeout=15)
        return True, "OK"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:120]}"
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                biz.detail(
                    "ℹ️ [Cloud115 客户端关闭]失败：Cookie 校验已完成，但 HTTP 客户端关闭失败。影响：可能短暂占用连接资源",
                    exc_info=True,
                )


def _pick_dir_wp_path_id() -> Tuple[str, str]:
    """Return current directory selection mode and id."""
    s = get_settings()
    try:
        mode = str(getattr(s, "CLOUD115_DIR_MODE", "default") or "default").strip().lower()
    except (AttributeError, TypeError) as e:
        biz.detail(
            "ℹ️ [目录模式配置读取]失败：无法读取 CLOUD115_DIR_MODE 配置项。"
            "可能原因：配置项不存在、类型异常、或 settings 对象未初始化。"
            "影响：将使用默认目录模式 (default)",
            reason=type(e).__name__,
        )
        mode = "default"

    try:
        wp = int(getattr(s, "CLOUD115_TARGET_WP_PATH_ID", 0) or 0)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ [目标目录 ID 配置读取]失败：无法读取 CLOUD115_TARGET_WP_PATH_ID 配置。"
            "可能原因：配置值不是数字、配置项不存在、或类型转换失败。"
            "影响：将使用默认目录 ID (0)",
            reason=type(e).__name__,
        )
        wp = 0

    if mode == "custom" and wp > 0:
        return "custom", str(wp)
    return "default", "0"


def _current_dir_label() -> str:
    """Human readable directory selection label for UI."""
    s = get_settings()
    mode, wp = _pick_dir_wp_path_id()
    if mode == "custom":
        name = str(getattr(s, "CLOUD115_TARGET_WP_PATH_NAME", "") or "").strip()
        if name:
            return f"自定义：{name} (cid={wp})"
        return f"自定义（cid={wp}）"
    return "115 默认目录"


async def _cloud115_resolve_wp_path_id(client: Cloud115Client) -> Tuple[str, str, str]:
    """Resolve current working path from settings.

    Returns: (mode, wp_path_id, human_label)

    NOTE: The client arg is kept for signature compatibility.
    """
    mode, wp = _pick_dir_wp_path_id()
    if mode == "default":
        return "default", "0", "115 默认目录"

    s = get_settings()
    name = str(getattr(s, "CLOUD115_TARGET_WP_PATH_NAME", "") or "").strip()
    label = f"自定义：{name} (cid={wp})" if name else f"自定义 (cid={wp})"
    return "custom", wp, label


__all__ = [
    "_persist_env_local",
    "_persist_cloud115_cookie",
    "_persist_cloud115_dir",
    "persist_cloud115_cookie_async",
    "persist_cloud115_dir_async",
    "current_cloud115_cookie",
    "verify_cloud115_cookie_async",
    "_pick_dir_wp_path_id",
    "_current_dir_label",
    "_cloud115_resolve_wp_path_id",
]
