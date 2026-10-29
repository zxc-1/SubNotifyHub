"""论坛图床镜像：同一张图在一组域名下路径相同、内容相同，主域名连不上时换镜像。

2026-10-29 实测 sehuatang 帖子图床 tu.ymawv.la（占画廊 URL 的 43%）从宿主机和容器都连不上，
tu.ewrewej.la / tu.ldkms.la 同路径可达，30/30 抽样尺寸相同、dHash 距离 0。
两个镜像都有防盗链：不带帖子 referer 返回 403，所以镜像候选必须沿用原 URL 的 referer。
成功过的域名记在进程内存里，后续请求先试它，避免每张图都先在不可达的域名上失败一次
（部署只有单容器 APP_ROLE=all，进程内状态即全局状态）。
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

_MIRROR_GROUPS: tuple[tuple[str, ...], ...] = (("tu.ymawv.la", "tu.ewrewej.la", "tu.ldkms.la"),)

# 镜像组下标 -> 上次下载成功的域名
_preferred_hosts: dict[int, str] = {}


def _group_index(host: str) -> int | None:
    for index, group in enumerate(_MIRROR_GROUPS):
        if host in group:
            return index
    return None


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
    preferred = _preferred_hosts.get(group_index)
    hosts = dict.fromkeys(h for h in (preferred, host, *group) if h)
    return [url if candidate == host else urlunsplit(parts._replace(netloc=candidate)) for candidate in hosts]


def remember_good_host(url: str) -> None:
    host = (urlsplit(url).hostname or "").lower()
    group_index = _group_index(host)
    if group_index is not None:
        _preferred_hosts[group_index] = host


__all__ = ["mirror_candidates", "remember_good_host"]
