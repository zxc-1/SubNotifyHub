"""Render only public media names and verified result counts."""

import re

from pydantic import ByteSize

from domain.media_workflows.delivery import DeliveryEvent
from domain.utils.episode_agg import format_episode_keys
from ports.notification_delivery import NotificationContent
from services.media_workflows.stores.events import clean_event_text

_MANAGEMENT_TITLES = {
    "media.subscription.created": "订阅已创建",
    "media.subscription.updated": "订阅设置已更新",
    "media.subscription.paused": "订阅已暂停",
    "media.subscription.resumed": "订阅已恢复",
    "media.subscription.archived": "订阅已归档",
}


def format_media_delivery(event: DeliveryEvent) -> NotificationContent:
    fields = event.payload
    if fields.get("kind") == "media.notification.test":
        return NotificationContent(event.event_id, "测试通知", "媒体工作流通知渠道测试。")
    title = fields.get("display_name") or fields.get("title")
    title = clean_event_text(title) if isinstance(title, str) else ""
    if caption := _MANAGEMENT_TITLES.get(fields.get("kind")):
        return NotificationContent(event.event_id, caption, title)
    if fields.get("kind") == "media.telegram_command.finished":
        caption = {"succeeded": "TG 指令完成", "cancelled": "TG 指令已取消"}.get(fields.get("state"), "TG 指令失败")
        lines = []
        if bot := fields.get("bot_username"):
            lines.append("机器人 @" + clean_event_text(str(bot)))
        if command := fields.get("command"):
            lines.append("指令 " + clean_event_text(str(command)))
        detail = fields.get("response_received") or fields.get("error_code") or "任务已结束"
        lines.append(clean_event_text(str(detail)))
        return NotificationContent(event.event_id, caption + (" · " + title if title else ""), "\n".join(lines))
    counts = fields.get("counts") or fields
    labels = {"hits": "发现资源", "verified": "已核验", "changed": "STRM 更新", "artifacts": "已生成 STRM", "failed": "失败", "unknown": "待核验"}
    lines = [f"{label} {counts[key]}" for key, label in labels.items() if type(counts.get(key)) is int]
    if type(counts.get("saved_files")) is int:
        saved = f"新保存文件 {counts['saved_files']} 个"
        if type(counts.get("saved_bytes")) is int:
            saved += f"（{ByteSize(counts['saved_bytes']).human_readable(separator=' ')}）"
        lines.insert(0, saved)
    if episodes := format_episode_keys(fields.get("saved_episodes") or ()):
        lines.append(f"本次保存 {episodes}")
    caption = "订阅更新" if event.subscription_id else "媒体库更新"
    if fields.get("kind") == "media.subscription.failed":
        caption = "订阅部分失败" if fields.get("job_state") == "partial_success" else "订阅失败"
        code = fields.get("error_code")
        if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", code):
            lines.append(f"失败原因 {code}")
    return NotificationContent(event.event_id, caption + (" · " + title if title else ""), "\n".join(lines) or "状态已更新")
