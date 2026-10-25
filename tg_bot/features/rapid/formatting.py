from __future__ import annotations

from typing import Any

from services.netdisk_rapid.sanitization import redact_sensitive_text


def format_bytes(value: Any) -> str:
    try:
        size = int(value or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    amount = float(size)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"


def format_batch_terminal_notification(ctx: Any, batch: Any, *, status: str) -> str:
    target_label = ctx.target_label or "-"
    batch_id = str(getattr(batch, "batch_id", "") or ctx.batch_id)
    total = int(getattr(batch, "total_count", 0) or 0)
    success = int(getattr(batch, "success_count", 0) or 0)
    failed = int(getattr(batch, "failed_count", 0) or 0)
    skipped = int(getattr(batch, "skipped_count", 0) or 0)
    cancelled = int(getattr(batch, "cancelled_count", 0) or 0)
    header = {
        "success": "✅ 批量秒传完成",
        "partial_success": "⚠️ 批量秒传部分成功",
        "failed": "❌ 批量秒传失败",
        "cancelled": "⚠️ 批量秒传已取消",
    }.get(status, "批量秒传已结束")
    lines = [
        header,
        f"目标：{target_label}",
        f"批次：{batch_id}",
        f"共 {total} · 成功 {success} · 失败 {failed}",
    ]
    if skipped:
        lines.append(f"跳过 {skipped}")
    if cancelled:
        lines.append(f"取消 {cancelled}")
    if status in {"failed", "partial_success"} and getattr(batch, "error_code", None):
        lines.append(f"错误码：{batch.error_code}")
        if getattr(batch, "error_message", None):
            lines.append(f"原因：{batch.error_message}")
        if not total:
            lines.append("尚未创建文件任务，请稍后重新提交分享目录。")
    if failed:
        lines.append("失败项可在 /rapid → 失败任务 中逐个重试。")
    return redact_sensitive_text("\n".join(lines))
