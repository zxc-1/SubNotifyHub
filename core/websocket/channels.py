"""WebSocket 频道定义。

频道是客户端订阅的逻辑单位。约定用点分命名空间，参数化频道用构造函数生成，
避免业务层手写字符串拼接出错。Phase 1 仅 Rapid / Dedup，Phase 2 追加 Crawler。
"""

from __future__ import annotations

# ---- Netdisk Rapid（秒传任务）----
# 所有秒传任务的状态变更都推到这一个频道，前端按 task_id patch 本地列表。
RAPID_TASKS = "rapid.tasks"

# ---- Dedup（媒体去重扫描）----
# 扫描进度/终态按 task_id 分频道，前端只订阅当前正在跟踪的扫描任务。
_DEDUP_SCAN_PREFIX = "dedup.scan."


def dedup_scan_channel(task_id: str) -> str:
    """构造某个扫描任务的频道名：``dedup.scan.<task_id>``。"""
    return f"{_DEDUP_SCAN_PREFIX}{task_id}"


def is_dedup_scan_channel(channel: str) -> bool:
    """判断频道是否为 dedup 扫描频道（用于订阅鉴权/路由）。"""
    return channel.startswith(_DEDUP_SCAN_PREFIX)


# ---- Crawler（NSFW 爬虫任务）----
# 所有爬虫任务的状态变更都推到这一个频道，前端按 plan_id 匹配更新。
CRAWLER_TASKS = "crawler.tasks"

# ---- Hotlist（豆瓣热榜快照）----
# 所有热榜快照的更新都推到这一个频道，前端按 list_key 匹配更新。
HOTLIST_SNAPSHOTS = "hotlist.snapshots"

# ---- Config（115 二维码登录）----
# 每个二维码登录会话有独立频道，前端订阅自己的 qid 频道接收状态变化。
_CONFIG_CLOUD115_QR_PREFIX = "config.cloud115.qr."


def config_cloud115_qr_channel(qid: str) -> str:
    """构造 115 二维码登录频道：``config.cloud115.qr.<qid>``。"""
    return f"{_CONFIG_CLOUD115_QR_PREFIX}{qid}"


def is_config_cloud115_qr_channel(channel: str) -> bool:
    """判断频道是否为 115 二维码登录频道。"""
    return channel.startswith(_CONFIG_CLOUD115_QR_PREFIX)


# ---- Dashboard（仪表盘专属事件）----
# Dashboard 健康状态和最近入库的专属推送频道。
DASHBOARD_HEALTH = "dashboard.health"
DASHBOARD_RECENT = "dashboard.recent"


def is_subscribable_channel(channel: str) -> bool:
    """判断频道是否在允许订阅的白名单内。

    单管理员鉴权模型下，已登录即可订阅任意已知频道；此函数只拦截未知/越界频道名，
    防止客户端订阅任意字符串污染订阅表。后续阶段在此扩展新频道。
    """
    if channel == RAPID_TASKS:
        return True
    if channel == CRAWLER_TASKS:
        return True
    if channel == HOTLIST_SNAPSHOTS:
        return True
    if channel == DASHBOARD_HEALTH:
        return True
    if channel == DASHBOARD_RECENT:
        return True
    if is_dedup_scan_channel(channel) and len(channel) > len(_DEDUP_SCAN_PREFIX):
        # 必须带非空 task_id，``dedup.scan.`` 裸前缀不可订阅。
        return True
    if is_config_cloud115_qr_channel(channel) and len(channel) > len(_CONFIG_CLOUD115_QR_PREFIX):
        # 必须带非空 qid，``config.cloud115.qr.`` 裸前缀不可订阅。
        return True
    return False


__all__ = [
    "RAPID_TASKS",
    "CRAWLER_TASKS",
    "HOTLIST_SNAPSHOTS",
    "DASHBOARD_HEALTH",
    "DASHBOARD_RECENT",
    "dedup_scan_channel",
    "is_dedup_scan_channel",
    "config_cloud115_qr_channel",
    "is_config_cloud115_qr_channel",
    "is_subscribable_channel",
]
