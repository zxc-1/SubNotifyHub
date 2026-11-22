"""论坛图床镜像：同一张图在一组域名下路径相同、内容相同，主域名连不上时换镜像。

2026-10-29 实测 sehuatang 帖子图床 tu.ymawv.la（占画廊 URL 的 43%）从宿主机和容器都连不上，
tu.ewrewej.la / tu.ldkms.la 同路径可达，30/30 抽样尺寸相同、dHash 距离 0。
两个镜像都有防盗链：不带帖子 referer 返回 403，所以镜像候选必须沿用原 URL 的 referer。
成功过的域名记下来，后续请求先试它，避免每张图都先在不可达的域名上失败一次。偏好存在封面缓存
目录的 mirror_hosts.json 里，重启后接着用（部署只有单容器 APP_ROLE=all，进程内状态即全局状态）。
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from core.suppress import suppress

_MIRROR_GROUPS: tuple[tuple[str, ...], ...] = (("tu.ymawv.la", "tu.ewrewej.la", "tu.ldkms.la"),)

MIRROR_STATE_FILE = "mirror_hosts.json"

# 镜像组下标 -> 上次下载成功的域名；None 表示还没从磁盘读过
_preferred_hosts: dict[int, str] | None = None


def _group_index(host: str) -> int | None:
    for index, group in enumerate(_MIRROR_GROUPS):
        if host in group:
            return index
    return None


def _state_path() -> Path:
    from crawler.cover_cache import cache_dir  # 调用时再导入：cover_cache 依赖本模块

    return cache_dir() / MIRROR_STATE_FILE


def _load_preferences() -> dict[int, str]:
    """读不了、格式不对、或域名已不在组里的记录一律忽略。文件按组内第一个域名存，组的顺序变了也对得上。"""
    try:
        saved = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    preferences: dict[int, str] = {}
    for index, group in enumerate(_MIRROR_GROUPS):
        host = saved.get(group[0])
        if isinstance(host, str) and host in group:
            preferences[index] = host
    return preferences


def _preferences() -> dict[int, str]:
    global _preferred_hosts
    if _preferred_hosts is None:
        _preferred_hosts = _load_preferences()
    return _preferred_hosts


def _save_preferences(preferences: dict[int, str]) -> None:
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({_MIRROR_GROUPS[i][0]: host for i, host in preferences.items()}), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        suppress(site="crawler/forum_image_mirrors:save_preferences", exc=exc, fallback=None)


def mirror_candidates(url: str) -> list[str]:
    """按尝试顺序返回 url 及其镜像：上次成功的域名在前，其次原 URL，再按组内顺序。

    不在镜像组里、带端口或 userinfo 的 URL 原样返回（单元素列表）。"""
    if not url:
        return []
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    group_index = _group_index(host)
    if group_index is None or parts.netloc.lower() != host:
        return [url]
    group = _MIRROR_GROUPS[group_index]
    preferred = _preferences().get(group_index)
    hosts = dict.fromkeys(h for h in (preferred, host, *group) if h)
    return [url if candidate == host else urlunsplit(parts._replace(netloc=candidate)) for candidate in hosts]


def remember_good_host(url: str) -> None:
    host = (urlsplit(url).hostname or "").lower()
    group_index = _group_index(host)
    if group_index is None:
        return
    preferences = _preferences()
    if preferences.get(group_index) != host:
        preferences[group_index] = host
        _save_preferences(preferences)


__all__ = ["MIRROR_STATE_FILE", "mirror_candidates", "remember_good_host"]
