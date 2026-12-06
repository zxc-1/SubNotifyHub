"""Chinese names the task center shows for job steps and progress phases.

Step keys stay internal identifiers that handlers resume from; only these names are for people.
A handler can name one step itself with a string "label" in that step's checkpoint.
"""

import re
from collections.abc import Callable

from services.media_workflows.stores.events import clean_event_text

_UNNAMED = "其他步骤"
_NAMES = {
    # 订阅每一轮的阶段；第二次尝试起 key 带尝试序号，复核后重做的再带复核版本
    "metadata": "读取影视信息",
    "inventory_library": "扫描订阅目录",
    "inventory": "清点已有内容",
    "upgrade_inventory": "记下可升级的旧版本",
    "search": "搜索资源",
    "search_query": "确定搜索词",
    "select": "选择资源",
    "select.reconciled": "核对选中的资源",
    "acquire": "获取资源",
    "verify": "核对收到的文件",
    "delivery_library": "扫描收到的文件",
    "organize": "整理文件",
    "strm": "生成 STRM",
    "finalize": "收尾",
    "write": "写入 STRM 文件",
    # 目录、分享和整理
    "scan": "扫描目录",
    "analyze": "识别媒体",
    "share_manifest": "读取分享里的文件",
    "share_scan": "扫描分享",
    "receive_plan": "生成转存计划",
    "receive": "转存",
    "organization_binding": "占用整理用的网盘账号",
    "source_cleanup": "清理源文件",
    "stage_cleanup": "删除整理用的暂存目录",
    # 获取资源
    "transfer": "秒传",
    "promote": "移到目标目录",
    "offline_add": "提交离线下载",
    "offline_dependencies": "等待离线下载完成",
    # STRM
    "artifacts": "登记 STRM 文件",
    "sync_cleanup": "清理失效的 STRM 文件",
    "mapping_cleanup": "清理旧映射的 STRM 文件",
    "convert": "转换 STRM 文件",
    "play_copy": "复制播放文件",
    # 其他任务
    "cloud": "删除网盘文件",
    "bot.started": "回复机器人：已开始处理",
    "manual_resource_result": "记下解锁结果",
    "legacy_preview": "生成导入预览",
    "legacy_search_config": "导入搜索设置",
    "maintenance_targets": "准备维护目标",
}
_ORGANIZE_PHASES = {"scan": "扫描整理来源", "analyze": "识别整理来源", "plan": "生成整理计划", "execute": "执行整理计划"}


def _attempt(attempt: str | None, review: str | None) -> str:
    notes = [f"第 {attempt} 次尝试"] if attempt and int(attempt) > 1 else []
    if review is not None:
        notes.append("复核后重做")
    return f"（{'，'.join(notes)}）" if notes else ""


def _attempt_of_named(match: re.Match[str]) -> str | None:
    name = _NAMES.get(match["base"])
    return name + _attempt(match["attempt"], match["review"]) if name else None


def _ordinal(match: re.Match[str]) -> int:
    """Indices in these keys count from 0."""
    return int(match["index"]) + 1


type _Namer = Callable[[re.Match[str]], str | None]
# Checked in order against the whole key
_PATTERNS: tuple[tuple[re.Pattern[str], _Namer], ...] = (
    (re.compile(r"source\.(?P<rank>\d+)(?:\.(?P<attempt>\d+))?"), lambda m: f"搜索第 {m['rank']} 个来源" + _attempt(m["attempt"], None)),
    (re.compile(r"(?P<base>[a-z_]+)\.(?P<attempt>\d+)(?:\.review\.(?P<review>\d+))?"), _attempt_of_named),
    (re.compile(r"scan_read_error:\d+"), lambda m: "记下读取失败的目录"),
    (re.compile(r"organize:.+:(?P<phase>scan|analyze|plan|execute)"), lambda m: _ORGANIZE_PHASES[m["phase"]]),
    (re.compile(r"share_strm:.+"), lambda m: "生成分享的 STRM 文件"),
    (re.compile(r"strm:.+"), lambda m: "生成 STRM"),
    (re.compile(r".+:old:.+"), lambda m: "删除被替换的旧版本"),
    (re.compile(r".+:replacement:.+:name"), lambda m: "新版本改成正式文件名"),
    (re.compile(r".+:refetch-name"), lambda m: "给重找的文件改名"),
    (re.compile(r".+:remove:(?P<index>\d+)"), lambda m: f"删除第 {_ordinal(m)} 个文件"),
    (re.compile(r".+:restore:(?P<index>\d+)"), lambda m: f"恢复第 {_ordinal(m)} 个文件名"),
    (re.compile(r"cleanup_claim:(?P<index>\d+)"), lambda m: f"登记待清理的第 {_ordinal(m)} 个文件"),
    (re.compile(r"entry:(?P<index>\d+)"), lambda m: f"处理第 {_ordinal(m)} 项"),
    (re.compile(r"action_(?P<index>\d+)"), lambda m: f"整理操作 {_ordinal(m)}"),
    (re.compile(r"playroot:.+:(?P<index>\d+)"), lambda m: f"创建第 {_ordinal(m)} 级播放目录"),
    (re.compile(r"staging_[0-9a-f]+"), lambda m: "创建暂存目录"),
    (re.compile(r"receive_[0-9a-f]+"), lambda m: "提交转存"),
    (re.compile(r"delivery_[0-9a-f]+"), lambda m: "移到目标目录"),
    (re.compile(r"delete_stage_.+"), lambda m: "删除播放暂存目录"),
    (re.compile(r"delete_.+"), lambda m: "删除播放副本"),
    (re.compile(r"legacy_backup_.+"), lambda m: "备份旧数据文件"),
    (re.compile(r"unlock:.+"), lambda m: "解锁资源"),
    (re.compile(r"maintenance:.+"), lambda m: "维护操作"),
    (re.compile(r"subscription:.+"), lambda m: "运行订阅"),
    (re.compile(r"send:\d+"), lambda m: "发送消息"),
)


_MAINTENANCE_OPERATIONS = {"poster": "刷新海报", "recycle": "清空回收站"}


def maintenance_operation_label(operation: dict) -> str | None:
    """一个维护操作步骤显示的名字，例如「清空回收站：<账号>」；操作没记名字时返回 None。

    维护任务把它写进步骤的 checkpoint；名字写进 checkpoint 之前跑的任务，视图按操作回执里记的操作补上。
    """
    name = operation.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return clean_event_text(f"{_MAINTENANCE_OPERATIONS.get(operation.get('operation'), '维护操作')}：{name.strip()}")


def step_label(key: str, checkpoint: dict | None = None) -> str:
    """The name a step or progress phase shows: the handler's own label, else the name its key pattern has."""
    own = (checkpoint or {}).get("label")
    if isinstance(own, str) and own.strip():
        return clean_event_text(own.strip())
    if name := _NAMES.get(key):
        return name
    for pattern, name_of in _PATTERNS:
        if (match := pattern.fullmatch(key)) and (name := name_of(match)):
            return name
    return _UNNAMED
