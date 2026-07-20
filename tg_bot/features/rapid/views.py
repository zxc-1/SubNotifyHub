from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from services.netdisk_rapid.models import RapidShareListing

    from .pick_jobs import RapidPickJob


def _rapid_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


def build_rapid_menu_text() -> str:
    return "⚡ 秒传任务\n\n请选择："


def build_rapid_menu_keyboard() -> dict[str, Any]:
    prefix = _rapid_cb_prefix()
    menu_prefix = str(import_module("tg_bot.callbacks.prefixes").CBPrefix.MENU)
    return {
        "inline_keyboard": [
            [{"text": "➕ 新建秒传", "callback_data": f"{prefix}new"}],
            [
                {"text": "📋 任务列表", "callback_data": f"{prefix}list:all"},
                {"text": "❌ 失败任务", "callback_data": f"{prefix}list:failed"},
            ],
            [{"text": "📂 目标目录", "callback_data": f"{prefix}dir"}],
            [
                {"text": "🔎 配置检查", "callback_data": f"{prefix}config"},
                {"text": "❓ 使用说明", "callback_data": f"{prefix}help"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{menu_prefix}go:main"}],
        ]
    }


_PICK_PAGE_SIZE = 8


def _format_size(size: Any) -> str:
    try:
        value = int(size)
    except (TypeError, ValueError):
        return "-"
    if value <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    amount = float(value)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"


def build_picker_text(job: "RapidPickJob", listing: "RapidShareListing", *, page_size: int = _PICK_PAGE_SIZE) -> str:
    entries = listing.entries
    file_count = sum(1 for entry in entries if not entry.is_dir)
    dir_count = sum(1 for entry in entries if entry.is_dir)
    current = getattr(job, "current_label", "根目录") or "根目录"
    lines = [
        f"📂 分享内容（{file_count} 文件 · {dir_count} 目录）",
        f"位置：{current}",
        "",
    ]
    page = max(0, int(getattr(job, "page", 0)))
    start = page * page_size
    for entry in entries[start : start + page_size]:
        if entry.is_dir:
            lines.append(f"📁 {entry.name}/")
        else:
            mark = "✅" if entry.ref in job.selected else "▫️"
            lines.append(f"{mark} {entry.name}  {_format_size(entry.size)}")
    total_pages = max(1, (len(entries) + page_size - 1) // page_size)
    if total_pages > 1:
        lines.append("")
        lines.append(f"第 {page + 1}/{total_pages} 页 · 已选 {len(job.selected)}")
    return "\n".join(lines)


def build_picker_keyboard(job: "RapidPickJob", listing: "RapidShareListing", *, page_size: int = _PICK_PAGE_SIZE) -> dict[str, Any]:
    prefix = _rapid_cb_prefix()
    token = job.token
    entries = listing.entries
    page = max(0, int(getattr(job, "page", 0)))
    start = page * page_size
    rows: list[list[dict[str, str]]] = []
    for index in range(start, min(start + page_size, len(entries))):
        entry = entries[index]
        if entry.is_dir:
            rows.append(
                [
                    {"text": f"📁 {entry.name}", "callback_data": f"{prefix}din:{token}:{index}"},
                    {"text": "整传", "callback_data": f"{prefix}dall:{token}:{index}"},
                    {"text": "进入", "callback_data": f"{prefix}din:{token}:{index}"},
                ]
            )
        else:
            mark = "✅" if entry.ref in job.selected else "▫️"
            rows.append([{"text": f"{mark} {entry.name}", "callback_data": f"{prefix}pick:{token}:{index}"}])
    total_pages = max(1, (len(entries) + page_size - 1) // page_size)
    if total_pages > 1:
        nav: list[dict[str, str]] = []
        if page > 0:
            nav.append({"text": "⬅️ 上一页", "callback_data": f"{prefix}ppage:{token}:{page - 1}"})
        if page + 1 < total_pages:
            nav.append({"text": "下一页 ➡️", "callback_data": f"{prefix}ppage:{token}:{page + 1}"})
        if nav:
            rows.append(nav)
    if job.breadcrumb:
        rows.append([{"text": "⬆️ 返回上层", "callback_data": f"{prefix}pup:{token}"}])
    rows.append(
        [
            {"text": "☑️ 全选本页", "callback_data": f"{prefix}pall:{token}"},
            {"text": "清空", "callback_data": f"{prefix}pclr:{token}"},
        ]
    )
    rows.append(
        [
            {"text": f"✅ 秒传选中（{len(job.selected)}）", "callback_data": f"{prefix}go:{token}"},
            {"text": "❌ 取消", "callback_data": f"{prefix}pcancel:{token}"},
        ]
    )
    return {"inline_keyboard": rows}
