from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict

from core.exceptions.policy import build_runtime_policy_details_if_known
from core.logging import get_biz_logger
from core.metrics import metrics
from notifier.errors import categorize_exc, unsent_remainder
from notifier.worker_types import TaskEnvelope
from settings.runtime import get_settings

biz = get_biz_logger(__name__)

# 合并通知的死信存的是渲染好、要原样补发的成品，截断会把 HTML 标签切坏；其他死信是原始回调，长字段照旧截断。
_STR_LIMIT = 2000
_STR_LIMIT_BY_KIND = {"aggregate": 8000}
# 部分送达时剩下的那部分也是要原样补发的成品：截断就少发几个字，放宽到够好几段消息
_UNSENT_STR_LIMIT = 20000


def _json_safe_value(value: Any, *, depth: int = 0, max_str: int = _STR_LIMIT) -> Any:
    """Return a JSON-serializable representation for nested deadletter payloads."""
    if depth > 8:
        return repr(value)[:500]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, str):
        return value[:max_str] + "…(truncated)" if len(value) > max_str else value
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            try:
                out[str(k)] = _json_safe_value(v, depth=depth + 1, max_str=max_str)
            except Exception:
                biz.detail(
                    "ℹ️ 序列化 payload 字段失败：无法将 payload 中的某个字段转换为 JSON 格式。"
                    "可能原因：字段值包含不可序列化的对象。"
                    "影响：将使用 repr() 作为备选，可能丢失部分信息",
                    key=str(k),
                    exc_info=True,
                )
                out[str(k)] = repr(v)[:500]
        return out
    if isinstance(value, (list, tuple, set)):
        return [_json_safe_value(v, depth=depth + 1, max_str=max_str) for v in value]
    return repr(value)[:500]


def prune_deadletter_files() -> None:
    """Best-effort deadletter retention cleanup.

    Does not raise; failures should never affect startup.
    """
    try:
        s = get_settings()
        dl_dir = Path(str(s.NOTIFIER_DEADLETTER_DIR or "/data/deadletter"))
        if not dl_dir.exists() or not dl_dir.is_dir():
            return

        retention_days = int(getattr(s, "DEADLETTER_RETENTION_DAYS", 14) or 0)
        max_files = int(getattr(s, "DEADLETTER_MAX_FILES", 200) or 0)

        files = sorted(
            [p for p in dl_dir.glob("notify_deadletter_*.jsonl") if p.is_file()],
            key=lambda p: p.stat().st_mtime,
        )
        if not files:
            return

        # retention
        if retention_days > 0:
            cutoff = time.time() - float(retention_days) * 86400.0
            for p in list(files):
                try:
                    if p.stat().st_mtime < cutoff:
                        p.unlink(missing_ok=True)
                except Exception:
                    biz.detail(
                        "ℹ️ 删除过期死信文件失败：无法删除超过保留期限的死信文件。"
                        "可能原因：文件被占用、权限不足或磁盘 I/O 错误。"
                        "影响：旧文件将保留，可能占用额外磁盘空间",
                        file=str(p),
                        exc_info=True,
                    )
                    pass

        # refresh file list after retention
        files = sorted(
            [p for p in dl_dir.glob("notify_deadletter_*.jsonl") if p.is_file()],
            key=lambda p: p.stat().st_mtime,
        )

        # cap by max_files (delete oldest first)
        if max_files > 0 and len(files) > max_files:
            for p in files[: max(0, len(files) - max_files)]:
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    biz.detail(
                        "ℹ️ 删除超量死信文件失败：无法删除超过数量限制的死信文件。可能原因：文件被占用、权限不足或磁盘 I/O 错误。影响：文件数量可能超过配置上限",
                        file=str(p),
                        exc_info=True,
                    )
                    pass
    except Exception:
        biz.detail(
            "ℹ️ 死信文件清理失败：无法完成死信目录的清理操作。可能原因：目录不存在、权限不足或配置错误。影响：死信文件可能累积，建议手动检查",
            exc_info=True,
        )


def safe_payload_for_deadletter(payload: Any, *, max_str: int = _STR_LIMIT) -> Any:
    """Best-effort JSON-safe payload for dead-letter files."""
    try:
        if isinstance(payload, dict):
            return _json_safe_value(payload, max_str=max_str)
        if payload is None or isinstance(payload, (str, int, float, bool)):
            return _json_safe_value(payload, max_str=max_str)
        # pydantic models
        if hasattr(payload, "model_dump"):
            try:
                return _json_safe_value(payload.model_dump(), max_str=max_str)
            except Exception:
                biz.detail(
                    "ℹ️ model_dump 失败：无法使用 Pydantic model_dump() 序列化 payload。"
                    "可能原因：模型包含不可序列化的字段或循环引用。"
                    "影响：将尝试其他序列化方法",
                    exc_info=True,
                )
                pass
        if hasattr(payload, "dict"):
            try:
                return _json_safe_value(payload.dict(), max_str=max_str)  # type: ignore[attr-defined]
            except Exception:
                biz.detail(
                    "ℹ️ dict() 失败：无法使用 dict() 方法序列化 payload。可能原因：对象的 dict() 方法抛出异常。影响：将使用 repr() 作为最终备选",
                    exc_info=True,
                )
                pass
        return repr(payload)[:2000]
    except Exception:
        biz.detail(
            "ℹ️ 序列化 payload 失败：无法将 payload 转换为任何可存储格式。"
            "可能原因：payload 对象结构异常或包含不可序列化的内容。"
            "影响：死信记录中的 payload 将显示为占位符",
            exc_info=True,
        )
        return "<unserializable payload>"


# Emby 回调里才有值的键。worker 记下的通知内容（NotificationContent）也有 event 键，只是多半是空的
_WEBHOOK_PAYLOAD_KEYS = ("Item", "item", "Event", "event", "NotificationType")


def is_webhook_payload(payload: Dict[str, Any]) -> bool:
    """死信 payload 是不是 Emby 回调（补发要重新走解析）；通知内容（有 text）直接发。

    通知内容一定有 text，Emby 回调没有：先看 text。只看「有没有这个键」会把通知内容当成回调，
    按回调补发生成不出内容，悄悄丢掉还算补发成功。
    """
    if str(payload.get("text") or "").strip():
        return False
    return any(payload.get(key) for key in _WEBHOOK_PAYLOAD_KEYS)


def _keep_only_unsent_part(record: Dict[str, Any], exc: BaseException | None) -> None:
    """前面的部分已经发出去了：payload 换成没确认送达的部分（配置页补发只发它），原 payload 挪到 original_payload。

    partial_sent=true 表示这条通知前面的部分（图片+说明、前几段文字）已经发出去了；
    payload 是 NotificationContent 形状（text=剩下的文字、prefer_text_only=True，带原通知的 display_title/series_name）。
    """
    remainder = unsent_remainder(exc)
    if remainder is None:
        return
    record["partial_sent"] = True
    record["original_payload"] = record.get("payload")
    record["payload"] = safe_payload_for_deadletter(remainder, max_str=_UNSENT_STR_LIMIT)


def write_deadletter(*, reason: str, env: TaskEnvelope, exc: BaseException | None = None) -> bool:
    """Append a dead-letter record to a jsonl file (best-effort); returns whether it was written.

    写失败只记日志和指标、不往外抛：调用方要根据返回值说清「已写入死信」还是「没记下来」。
    """
    try:
        dl_dir = Path(str(get_settings().NOTIFIER_DEADLETTER_DIR or "/data/deadletter"))
        dl_dir.mkdir(parents=True, exist_ok=True)
        day = time.strftime("%Y%m%d")
        path = dl_dir / f"notify_deadletter_{day}.jsonl"
        record = {
            "ts": int(time.time()),
            "reason": str(reason or ""),
            "trace_id": str(env.trace_id or ""),
            "kind": str(env.kind or ""),
            "event": str(env.event or ""),
            "media_sig": str(env.media_sig or ""),
            "dedup_key": str(env.dedup_key or ""),
            "attempts": int(env.attempts or 0),
            "payload": safe_payload_for_deadletter(env.payload, max_str=_STR_LIMIT_BY_KIND.get(str(env.kind or ""), _STR_LIMIT)),
        }
        # Stable identifiers for easier grep/filter/replay.
        try:
            if isinstance(env.payload, dict):
                it = env.payload.get("Item") or env.payload.get("item") or {}
                if isinstance(it, dict):
                    record.update(
                        {
                            "library_id": str(env.payload.get("LibraryId") or env.payload.get("libraryId") or "") or "",
                            "item_id": str(it.get("Id") or it.get("id") or "") or "",
                            "item_type": str(it.get("Type") or it.get("type") or "") or "",
                            "item_name": str(it.get("Name") or it.get("name") or "") or "",
                            "item_path": str(it.get("Path") or it.get("path") or "") or "",
                        }
                    )
        except Exception:
            biz.detail(
                "ℹ️ 提取 payload 标识符失败：无法从 payload 中提取 Item 相关的标识信息。"
                "可能原因：payload 结构与预期不符或字段缺失。"
                "影响：死信记录中将缺少部分标识信息，但不影响主要内容",
                exc_info=True,
            )
            pass
        _keep_only_unsent_part(record, exc)
        if exc is not None:
            record.update(
                {
                    "error_type": type(exc).__name__,
                    "error_category": categorize_exc(exc),
                    "error": str(exc)[:500],
                }
            )
        runtime_policy = build_runtime_policy_details_if_known(getattr(exc, "error_code", None), trace_id=str(env.trace_id or ""))
        if runtime_policy is not None:
            record.update(runtime_policy)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        metrics.inc("notify_deadletter_written")
        return True
    except Exception:
        metrics.inc("notify_deadletter_write_failed")
        biz.warn("⚠️ 写入死信文件失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        return False


async def write_deadletter_async(*, reason: str, env: TaskEnvelope, exc: BaseException | None = None) -> None:
    """Write dead-letter in a thread to avoid blocking the asyncio event loop."""
    try:
        await asyncio.to_thread(write_deadletter, reason=reason, env=env, exc=exc)
    except Exception:
        biz.detail(
            "ℹ️ 异步写入死信文件失败：无法在后台线程中完成死信文件写入。可能原因：线程池繁忙或 I/O 操作失败。影响：该失败任务的信息可能丢失，无法后续重放",
            exc_info=True,
        )
        return
