"""Project queue labels from the immutable input accepted for each run."""

import json

from services.media_workflows.stores.events import clean_event_text

# Kinds with a business type of their own; every other kind reports its kind as the type.
_TYPES = {
    "subscription.run": ("subscription", "订阅"),
    "subscription.batch_run": ("subscription", "批量订阅"),
    "telegram.command": ("telegram_command", "TG Bot 指令"),
    "strm.generate": ("strm", "STRM 生成"),
    "strm.repair": ("strm", "STRM 修复"),
    "library.scan": ("library_scan", "网盘扫描"),
    "library.analyze": ("library_analysis", "目录分析"),
    "share.analyze": ("share_analysis", "分享分析"),
    "share.strm": ("share_strm", "分享 STRM 生成"),
    "playback.cleanup": ("share_cleanup", "分享目录清理"),
    "emby.delete": ("emby_delete", "Emby 媒体删除"),
}
_NAMES = {
    "plan.build": "生成执行计划",
    "plan.execute": "执行计划",
    "strm.task": "STRM 生成",
    "strm.convert": "STRM 转换",
    "strm.cleanup_preview": "STRM 清理预览",
    "maintenance.run": "维护任务",
    "automation.run": "自动任务",
    "playback.rotate": "播放授权轮换",
    "playback.materialize": "准备播放副本",
    "subscription.search": "订阅搜索",
    "subscription.cleanup": "订阅清理",
    "transfer.execute": "转存",
    "acquisition.offline": "离线下载",
    "resource.unlock": "资源解锁",
    "legacy.preview": "旧数据导入预览",
    "legacy.import": "旧数据导入",
    "bot.organization": "Bot 整理",
    "directory.action": "目录操作",
}
# automation.run and maintenance.run report the kind of the definition they run.
_DEFINITION_NAMES = {
    "auto_save": "自动转存",
    "organize": "定时整理",
    "library_poster_refresh": "刷新媒体库海报",
    "cloud_recycle_bin_clear": "清空网盘回收站",
}


def _default(kind: str) -> tuple[str, str]:
    return _TYPES.get(kind) or (kind, _NAMES.get(kind, kind))


def job_display(kind, payload):
    if isinstance(payload, str):
        payload = json.loads(payload)
    payload = payload or {}
    business_type, default = _default(kind)
    source = payload
    if kind.startswith("subscription."):
        source = payload.get("subscription", payload)
    elif kind in {"automation.run", "maintenance.run"}:
        source = payload.get("definition", {})
        business_type = source.get("kind", kind)
        default = _DEFINITION_NAMES.get(business_type, default)
    elif kind == "strm.task":
        business_type, default = "strm", "STRM 生成"
    elif kind.startswith("strm.") or "strm_followup" in payload:
        source = payload.get("strm_followup", payload).get("profile", {})
        business_type, default = "strm", default if kind.startswith("strm.") else "STRM 生成"
    elif kind == "legacy.preview" and isinstance(payload.get("source_instance_id"), str):
        # 几个旧实例的预览并排时靠实例名区分
        default = f"{default}（{payload['source_instance_id']}）"
    name = source.get("display_name") or source.get("name") or source.get("title") or default
    return {"task_name": clean_event_text(str(name))[:256], "task_type": business_type}
