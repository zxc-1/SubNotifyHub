"""定时自动清理：按清理计划逐项执行，不能安全清理的文件跳过并说明原因。

和界面上的清理一样走 clean_plan_service → clean_executor：只有计划判定 allowed 的文件会被处理，
其余文件原样保留，原因写进报告，由通知告诉用户。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.dedup.models.clean_plan import CleanRequest

# 计划里的拦截原因 → 人话。措辞与前端清理预览（features/dedup/cleanPlanView.ts）保持一致；
# 新增拦截码时 tests/unit/dedup/test_scheduled_clean.py 的守护测试会提醒补这里。
SKIP_REASON_TEXT: dict[str, str] = {
    "RECOMMENDED_FILE_NOT_CLEANABLE": "这是保留的版本",
    "REMOTE_OWNERSHIP_UNVERIFIED": "无法确认网盘文件归属，不删除远端",
    "LOCAL_QUARANTINE_REQUIRED": "本地 .strm 隔离失败，远端也不动",
    "LOCAL_PATH_OUTSIDE_ROOT": ".strm 不在允许清理的目录里",
    "LOCAL_PATH_NOT_STRM": "不是 .strm 文件，不做本地隔离",
    "LOCAL_PATH_NOT_ABSOLUTE": ".strm 路径无效",
    "LOCAL_SOURCE_NOT_FOUND": "本地 .strm 文件已不存在",
    "LOCAL_SOURCE_NOT_FILE": "本地路径不是文件",
    "SOURCE_CHANGED_AFTER_PREVIEW": "预览后文件有变化",
    "QUARANTINE_CONFLICT": "隔离区已有同名文件",
    "QUARANTINE_ROOT_NOT_FOUND": "隔离目录未配置或不存在",
    "QUARANTINE_ROOT_INSIDE_MEDIA_ROOT": "隔离目录配置在媒体目录里，已拒绝",
    "QUARANTINE_PATH_OUTSIDE_ROOT": "隔离目标不在隔离目录里",
    "QUARANTINE_PATH_NOT_ABSOLUTE": "隔离目标路径无效",
    "QUARANTINE_PATH_NOT_STRM": "隔离目标不是 .strm",
    "QUARANTINE_COPY_VERIFY_FAILED": "隔离副本校验失败",
    "FILE_NOT_IN_INDEX": "扫描结果里已没有这个文件",
    # 「不是同一集」的拦截码随剧集分组修复（PR #307）引入；先放在这里，两边谁先合并都不会漏翻译
    "DIFFERENT_EPISODE_FROM_KEPT": "和保留的文件不是同一集，不是重复版本",
    "EPISODE_UNVERIFIED_AGAINST_KEPT": "认不出和保留的文件是不是同一集 / 同一段，先不清理",
}

# 计划里没有任何远端 / 本地动作：Emby 指向 NAS 本地的文件，系统删不了
NO_ACTION_REASON = "NAS 本地文件不支持自动清理，需要手动删除"

# 执行阶段的失败码 → 人话（services/dedup/services/clean_executor.py）
FAILURE_REASON_TEXT: dict[str, str] = {
    "REMOTE_FILE_ID_MISSING": "缺少 115 文件 ID",
    "REMOTE_CLIENT_UNAVAILABLE": "115 客户端不可用，请检查 115 Cookie",
    "REMOTE_ACTION_INVALID": "清理动作无效",
    "CLOUD115_OPERATION_FAILED": "115 接口调用失败",
    "LOCAL_QUARANTINE_FAILED": "本地 .strm 隔离失败",
    "LOCAL_QUARANTINE_METADATA_MISSING": "本地 .strm 隔离信息不完整",
}
_REMOTE_UNKNOWN_REASON = "115 没有返回明确结果，请到 115 确认这个文件的状态"
_NOT_FINISHED_REASON = "没有执行完"

_PLAN_STATUS_TEXT = {
    "remote_failed": "网盘操作失败",
    "remote_unknown": "网盘操作结果不确定",
    "local_failed": "本地 .strm 隔离失败",
    "partial": "部分文件没有执行完",
}
_NOT_IN_PLAN_REASON = "清理计划里没有这个文件"


@dataclass(frozen=True, slots=True)
class ScheduledCleanEntry:
    """报告里的一个文件：通知只显示 name（所在目录 + 文件名）和 reason。"""

    file_id: str
    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class ScheduledCleanReport:
    selected: int
    cleaned: int
    cleaned_bytes: int
    skipped: tuple[ScheduledCleanEntry, ...] = ()
    failed: tuple[ScheduledCleanEntry, ...] = ()


class ScheduledCleanError(RuntimeError):
    """清理没有全部成功；report 记下已经清理、失败、跳过了哪些文件，失败通知会列出来。"""

    def __init__(self, message: str, report: ScheduledCleanReport) -> None:
        super().__init__(message)
        self.report = report


async def run_scheduled_clean(*, task_id: str, mode: str) -> ScheduledCleanReport | None:
    """清理定时扫描结果里的非推荐版本；没有选中任何文件时返回 None。"""
    from services.dedup.services.batch_ops import get_batch_ops_service
    from services.dedup.services.clean_executor import get_clean_executor
    from services.dedup.services.clean_plan_service import get_clean_plan_service
    from services.dedup.services.scanner import get_media_scanner

    groups = await get_media_scanner().get_duplicate_groups(task_id)
    if groups is None:
        raise RuntimeError(f"scheduled clean cannot find scan results: {task_id}")
    clean_mode = str(mode or "trash")
    if clean_mode not in {"move", "trash"}:
        raise RuntimeError(f"scheduled clean mode is unsupported: {clean_mode}")
    target_dir = await _move_target_dir() if clean_mode == "move" else None

    # 选文件只读；真正的清理必须冻结成和界面相同的计划再执行，定时任务不能绕过来源校验
    names = _selected_names(get_batch_ops_service().select_all_non_recommended(groups))
    if not names:
        return None
    plan_service = get_clean_plan_service()
    executor = get_clean_executor()
    if plan_service is None or executor is None:
        raise RuntimeError("dedup scheduled clean runtime is not configured")
    request = CleanRequest(file_ids=tuple(names), action=clean_mode, target_dir=target_dir, local_action="quarantine", task_id=str(task_id))
    plan = await plan_service.preview(request)
    return await _execute_allowed(executor, plan, names)


async def _move_target_dir() -> str:
    from services.dedup.stores.config_store import get_config_store

    config = await get_config_store().get_config()
    raw_target_dir = getattr(config, "clean_target_dir", None)
    normalized = str(raw_target_dir).strip() if raw_target_dir is not None else ""
    if not normalized:
        raise RuntimeError("scheduled clean move target_dir must be a numeric cid")
    try:
        int(normalized)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("scheduled clean move target_dir must be a numeric cid") from exc
    return normalized


def _selected_names(selection: Any) -> dict[str, str]:
    """file_id → 通知里显示的名字；同一个文件出现在两组里只算一次。"""
    names: dict[str, str] = {}
    for file in tuple(getattr(selection, "selected_files", ()) or ()):
        file_id = str(getattr(file, "file_id", "") or "").strip()
        if file_id and file_id not in names:
            names[file_id] = _display_name(str(getattr(file, "path", "") or getattr(file, "name", "") or ""), file_id)
    return names


def _display_name(path: str, fallback: str) -> str:
    parts = [part for part in path.replace("\\", "/").split("/") if part]
    return "/".join(parts[-2:]) if parts else fallback


async def _execute_allowed(executor: Any, plan: Any, names: dict[str, str]) -> ScheduledCleanReport:
    items = {str(getattr(item, "file_id", "")): item for item in getattr(plan, "items", ()) or ()}
    allowed = [file_id for file_id in names if bool(getattr(items.get(file_id), "allowed", False))]
    allowed_ids = set(allowed)
    skipped = tuple(
        ScheduledCleanEntry(file_id=file_id, name=name, reason=_skip_reason(items.get(file_id)))
        for file_id, name in names.items()
        if file_id not in allowed_ids
    )
    if not allowed:
        # 一个能清理的都没有：不执行计划，计划 15 分钟后自然过期
        return ScheduledCleanReport(selected=len(names), cleaned=0, cleaned_bytes=0, skipped=skipped)

    result = await executor.execute(plan.plan_id)
    rows = {str(getattr(row, "file_id", "")): row for row in getattr(result, "items", ()) or ()}
    reasons = {file_id: _failure_reason(rows.get(file_id)) for file_id in allowed}
    failed = tuple(ScheduledCleanEntry(file_id=file_id, name=names[file_id], reason=reason) for file_id, reason in reasons.items() if reason)
    status = str(getattr(result, "status", "") or "")
    success_count = int(getattr(result, "success_count", 0) or 0)
    report = ScheduledCleanReport(
        selected=len(names),
        cleaned=success_count,
        cleaned_bytes=sum(int(getattr(items[file_id], "size_bytes", 0) or 0) for file_id in allowed if not reasons[file_id]),
        skipped=skipped,
        failed=failed,
    )
    if status != "completed" or int(getattr(result, "failed_count", 0) or 0) > 0 or success_count < len(allowed):
        raise ScheduledCleanError(_failure_headline(status, success_count, len(allowed)), report)
    return report


def _skip_reason(item: Any) -> str:
    if item is None:
        return _NOT_IN_PLAN_REASON
    warnings = [str(code) for code in getattr(item, "warnings", ()) or ()]
    if not warnings:
        return NO_ACTION_REASON
    texts = [SKIP_REASON_TEXT.get(code, f"不能安全清理（{code}）") for code in warnings]
    return "；".join(dict.fromkeys(texts))


def _failure_reason(row: Any) -> str:
    """allowed 文件执行后的失败原因；成功返回空串。没有逐项结果时交给总数判断。"""
    if row is None:
        return ""
    remote_state = str(getattr(row, "remote_state", "") or "")
    local_state = str(getattr(row, "local_state", "") or "")
    if remote_state == "unknown":
        return _REMOTE_UNKNOWN_REASON
    if remote_state == "failed":
        return _code_text(str(getattr(row, "remote_error_code", "") or ""))
    if local_state == "failed":
        return _code_text(str(getattr(row, "local_error_code", "") or ""))
    if remote_state in {"pending", "running"} or local_state in {"pending", "running"}:
        return _NOT_FINISHED_REASON
    return ""


def _code_text(code: str) -> str:
    return FAILURE_REASON_TEXT.get(code, f"执行失败（{code or '未知原因'}）")


def _failure_headline(status: str, success_count: int, allowed_count: int) -> str:
    cause = _PLAN_STATUS_TEXT.get(status, f"计划状态 {status or 'unknown'}")
    return f"定时清理没有全部成功：{cause}，{allowed_count} 个可清理的文件里成功 {success_count} 个"


def group_by_reason(entries: tuple[ScheduledCleanEntry, ...]) -> list[tuple[str, list[ScheduledCleanEntry]]]:
    """按原因分组，文件多的原因排前面；同样多时保持第一次出现的顺序。"""
    groups: dict[str, list[ScheduledCleanEntry]] = {}
    for entry in entries:
        groups.setdefault(entry.reason, []).append(entry)
    return sorted(groups.items(), key=lambda pair: -len(pair[1]))


def clip_tail(text: str, limit: int) -> str:
    """保留结尾（文件名和扩展名），前面用省略号。"""
    return text if len(text) <= limit else "…" + text[-(limit - 1) :]


def clip_head(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_scheduled_clean_failure(report: ScheduledCleanReport) -> str:
    """失败通知里的清理明细。错误通知只保留 500 字，这里自己控制长度，不让截断切在半行。"""
    lines = [f"已清理 {report.cleaned} 个，失败 {len(report.failed)} 个，跳过 {len(report.skipped)} 个"]
    if report.failed:
        lines.append("失败：")
        lines.extend(f"  • {clip_tail(entry.name, 40)}：{clip_head(entry.reason, 30)}" for entry in report.failed[:3])
        if len(report.failed) > 3:
            lines.append(f"  …还有 {len(report.failed) - 3} 个")
    if report.skipped:
        groups = group_by_reason(report.skipped)
        parts = [f"{clip_head(reason, 30)} {len(entries)} 个" for reason, entries in groups[:3]]
        lines.append("跳过：" + "；".join(parts) + ("；等" if len(groups) > 3 else ""))
    return "\n".join(lines)


def summarize_clean_report(report: ScheduledCleanReport) -> str:
    """日志里的一行摘要。"""
    text = f"选中 {report.selected} 个，已清理 {report.cleaned} 个，跳过 {len(report.skipped)} 个，失败 {len(report.failed)} 个"
    if report.skipped:
        text += "（跳过原因：" + "；".join(f"{reason} {len(entries)} 个" for reason, entries in group_by_reason(report.skipped)) + "）"
    return text
