"""通知死信：在配置页列出、逐条补发或标记已处理。

死信是 notifier 写的 /data/deadletter/notify_deadletter_YYYYMMDD.jsonl（notifier/worker_deadletter.py），
一行一条，只追加。记录 ID 是「日期:行号:这一行的哈希前 12 位」：文件被清理、改写后 ID 对不上就当找不到，
不会补发错的那一条。已处理（补发过或标记过）记在 KV 里，到期和死信文件的保留期一起过期。

补发和 tools.replay_deadletter 的规则一致：
- 合并通知（kind=aggregate_notification）：payload.content 是渲染好的成品，按当前配置建渠道直接发（不再合并、不去重）
- Emby 回调：原样放回通知队列重新处理；直接推送的通知内容（如 MediaHelp）按通知内容放回队列
- 都不查入队去重：要补发说明人已经确认没收到
- 补发时又超时 / 5xx：可能已经到了，记成「补发结果不明」，仍算待处理，再点补发要先去 TG 核对
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from pydantic import ValidationError

from core.exceptions.base import AppException
from core.logging import get_biz_logger
from notifier.aggregation_delivery import AGGREGATION_DEADLETTER_KIND, content_from_deadletter, recovery_content
from notifier.errors import is_delivery_unknown, unsent_remainder
from notifier.worker_deadletter import _append_deadletter, is_webhook_payload
from settings.runtime import get_settings

biz = get_biz_logger(__name__)

_FILE_RE = re.compile(r"^notify_deadletter_(\d{8})\.jsonl$")
_ID_RE = re.compile(r"^(\d{8}):(\d{1,7}):([0-9a-f]{12})$")
_MAX_ITEMS = 200
_KV_PREFIX = "notify:deadletter:handled:"

REPLAY_WEBHOOK = "webhook"
REPLAY_CONTENT = "content"
REPLAY_AGGREGATE = "aggregate"
REPLAY_NONE = "none"

# 可能已经送到 TG 的：补发前要先去 TG 核对，免得发出第二条
_MAYBE_DELIVERED = {"delivery_unknown", "aggregate_delivery_unknown", "worker_cancelled_in_flight"}
# 服务停止时合并通知的死信：已经开始发（attempts>0）就说不准有没有送到，还没开始发（attempts=0）就是没发
_STOPPED_AGGREGATE = {"aggregate_cancelled", "aggregate_shutdown"}
_STOPPED_AGGREGATE_SENDING_TEXT = "服务停止时合并通知正在发或在等重试：可能已经送到，先去 TG 核对"
_REASON_TEXT = {
    "delivery_unknown": "送达不明（5xx 或超时）：可能已经送到，先去 TG 核对",
    "worker_cancelled_in_flight": "服务停止时正在处理：可能已经送到，先去 TG 核对",
    "worker_stopped_queued": "服务停止时还在队列里，没发出去",
    "aggregate_delivery_unknown": "合并通知送达不明：可能已经送到，先去 TG 核对",
    "aggregate_non_retryable": "合并通知没发出去（不会自动重试）",
    "aggregate_max_retries_exceeded": "合并通知重试次数用完仍没发出去",
    "aggregate_cancelled": "服务停止时合并通知还没发",
    "aggregate_shutdown": "服务停止时合并通知还没发",
    "max_retries_exceeded": "重试次数用完仍没发出去",
    "handler_non_retryable": "处理失败（不会自动重试）",
    "queue_full_no_wait": "通知队列满了，没入队",
    "queue_full_timeout": "通知队列满了，等待超时没入队",
    "retry_requeue_queue_full": "重试时队列满了",
    "retry_requeue_worker_stopped": "重试前服务停止了",
    "retry_schedule_failed": "安排重试失败",
    "worker_loop_unexpected": "通知处理出现意外错误",
}


# 接口返回的错误码（前端按码区分提示）
CODE_NOT_FOUND = "DEADLETTER_NOT_FOUND"
CODE_REPLAY_FAILED = "DEADLETTER_REPLAY_FAILED"
CODE_RESEND_UNKNOWN = "DEADLETTER_RESEND_UNKNOWN"
CODE_ALREADY_HANDLED = "DEADLETTER_ALREADY_HANDLED"
CODE_REPLAY_BUSY = "DEADLETTER_REPLAY_BUSY"
CODE_PARTIALLY_RESENT = "DEADLETTER_PARTIALLY_RESENT"

# 「补发结果不明」不算处理完：仍在待处理里，只是提示先去 TG 核对
_ACTION_RESEND_UNKNOWN = "resend_unknown"
# 补发又只发出去一部分：剩下的另记一条新死信，原来那条就算处理完了
_ACTION_PARTIALLY_RESENT = "partially_resent"
_RESEND_UNKNOWN_NOTE = "；上次补发结果不明（超时或 5xx），可能已经送到，先去 TG 核对"
# 原因本来就写了「可能已经送到，先去 TG 核对」的，只补一句，不重复
_RESEND_UNKNOWN_NOTE_SHORT = "；上次补发结果也不明（超时或 5xx）"
_HTML_TAG = re.compile(r"<[^<>]{1,200}>")
_ALREADY_TEXT = {
    "resent": "这条已经补发过了",
    "requeued": "这条已经重新排队补发过了",
    "dismissed": "这条已经标记处理了",
    _ACTION_PARTIALLY_RESENT: "这条补发时发出去了一部分，剩下的已经另记成一条",
}

# 正在补发的记录：同一条同时点两次（两个标签页）只发一次。单进程部署，进程内集合就够
_REPLAYING: set[str] = set()
# 补发一条合并通知最多等这么久（下载封面、传图、分段各是一次 TG 调用，单次最长 30 秒），超时按结果不明处理。
# 前端等得比这久（CONFIG_TIMEOUTS.deadletterReplay），总能拿到这里的结果
_RESEND_TIMEOUT_SEC = 100.0


class DeadletterNotFoundError(LookupError):
    """记录不存在，或文件已变（ID 对不上）。"""


class DeadletterReplayError(RuntimeError):
    """没补发成功；消息直接给用户看，code 给前端区分提示。"""

    def __init__(self, message: str, *, code: str = CODE_REPLAY_FAILED) -> None:
        super().__init__(message)
        self.code = code


def _dl_dir() -> Path:
    return Path(str(getattr(get_settings(), "NOTIFIER_DEADLETTER_DIR", "") or "/data/deadletter"))


def _record_id(day: str, lineno: int, line: str) -> str:
    return f"{day}:{lineno}:{hashlib.sha1(line.encode('utf-8')).hexdigest()[:12]}"


def _parse_line(line: str) -> Optional[dict[str, Any]]:
    try:
        rec = json.loads(line)
    except (ValueError, TypeError):
        return None
    return rec if isinstance(rec, dict) else None


def _read_lines(path: Path) -> list[str]:
    # 只按 \n 分行（和写入方、tools.replay_deadletter 一致）：ensure_ascii=False 写下的 U+2028/U+0085
    # 会原样落盘，str.splitlines() 会把这样的一行劈成两段坏 JSON
    return path.read_text(encoding="utf-8").split("\n")


def _iter_day(path: Path, day: str) -> Iterable[tuple[str, dict[str, Any]]]:
    try:
        lines = _read_lines(path)
    except (OSError, UnicodeDecodeError):
        return []
    out: list[tuple[str, dict[str, Any]]] = []
    for lineno, raw in enumerate(lines):
        line = raw.strip()
        rec = _parse_line(line) if line else None
        if rec is not None:
            out.append((_record_id(day, lineno, line), rec))
    return out


def _find(record_id: str) -> dict[str, Any]:
    m = _ID_RE.match(str(record_id or ""))
    if not m:
        raise DeadletterNotFoundError(record_id)
    day, lineno = m.group(1), int(m.group(2))
    try:
        lines = _read_lines(_dl_dir() / f"notify_deadletter_{day}.jsonl")
    except (OSError, UnicodeDecodeError) as exc:
        raise DeadletterNotFoundError(record_id) from exc
    if lineno >= len(lines):
        raise DeadletterNotFoundError(record_id)
    line = lines[lineno].strip()
    rec = _parse_line(line)
    if rec is None or _record_id(day, lineno, line) != record_id:
        raise DeadletterNotFoundError(record_id)
    return rec


def _is_aggregate(rec: dict[str, Any]) -> bool:
    return str(rec.get("kind") or "") == AGGREGATION_DEADLETTER_KIND


def _title(rec: dict[str, Any]) -> str:
    payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    if _is_aggregate(rec) and isinstance(payload.get("content"), dict):
        # 合并通知的成品在 payload.content 里
        payload = payload["content"]
    item = payload.get("Item") or payload.get("item") or {}
    item_name = item.get("Name") or item.get("name") if isinstance(item, dict) else ""
    for value in (payload.get("display_title"), payload.get("series_name"), rec.get("item_name"), item_name):
        if value:
            return str(value)[:120]
    lines = str(payload.get("text") or "").strip().splitlines()
    return lines[0][:120] if lines else ""


def _replay_mode(rec: dict[str, Any]) -> str:
    payload = rec.get("payload")
    if not isinstance(payload, dict):
        return REPLAY_NONE
    if _is_aggregate(rec):
        return REPLAY_AGGREGATE
    if is_webhook_payload(payload):
        return REPLAY_WEBHOOK
    return REPLAY_CONTENT if str(payload.get("text") or "").strip() else REPLAY_NONE


def _handled_key(record_id: str) -> str:
    return _KV_PREFIX + record_id


def _get_handled(record_id: str) -> Optional[dict[str, Any]]:
    from core.storage.blob_store import get_kv_store

    value = get_kv_store().get_json(_handled_key(record_id))
    return value if isinstance(value, dict) else None


def _mark_handled(record_id: str, *, action: str, user: str) -> None:
    from core.storage.blob_store import get_kv_store

    # 和死信文件一起过期：文件被清理后，这条记录也不会再出现
    retention_days = int(getattr(get_settings(), "DEADLETTER_RETENTION_DAYS", 14) or 14)
    value = {"action": action, "user": str(user or ""), "at": int(time.time())}
    get_kv_store().set_json(_handled_key(record_id), value, ttl_sec=(retention_days + 2) * 86400)


def _handled_state(record_id: str) -> tuple[Optional[dict[str, Any]], bool]:
    """(已处理记录或 None, 上次补发结果是否不明)；补发结果不明的仍算待处理。"""
    handled = _get_handled(record_id)
    if handled is not None and handled.get("action") == _ACTION_RESEND_UNKNOWN:
        return None, True
    return handled, False


def _plain_error(text: object, limit: int) -> str:
    """网关回的整页 HTML（502 Bad Gateway 之类）去掉标签、压成一行，页面和日志里才看得懂。"""
    return " ".join(_HTML_TAG.sub(" ", str(text or "")).split())[:limit]


def _listed_error(rec: dict[str, Any]) -> object:
    """给人看的失败原因：worker 记在 error；合并通知不抄异常正文，只留发送层拼的 Telegram 错误（payload.failure.message）。"""
    if rec.get("error"):
        return rec.get("error")
    payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    failure = payload.get("failure") if _is_aggregate(rec) and isinstance(payload.get("failure"), dict) else {}
    return failure.get("message") or ""


def _attempts(rec: dict[str, Any]) -> int:
    return int(rec.get("attempts") or 0) if str(rec.get("attempts") or "0").isdigit() else 0


def _reason_text(reason: str, attempts: int) -> tuple[str, bool]:
    """(给人看的原因, 是否可能已经送到)。"""
    if reason in _STOPPED_AGGREGATE and attempts > 0:
        return _STOPPED_AGGREGATE_SENDING_TEXT, True
    return _REASON_TEXT.get(reason, reason or "未知原因"), reason in _MAYBE_DELIVERED


def _summary(record_id: str, rec: dict[str, Any], handled: Optional[dict[str, Any]], *, resend_unknown: bool = False) -> dict[str, Any]:
    reason = str(rec.get("reason") or "")
    attempts = _attempts(rec)
    reason_text, maybe = _reason_text(reason, attempts)
    if resend_unknown:
        # 原因本来就写了「可能已经送到，先去 TG 核对」的，只补一句，不重复
        reason_text += _RESEND_UNKNOWN_NOTE_SHORT if maybe else _RESEND_UNKNOWN_NOTE
    return {
        "id": record_id,
        "ts": int(rec.get("ts") or 0) if str(rec.get("ts") or "0").isdigit() else 0,
        "reason": reason,
        "reason_text": reason_text,
        "maybe_delivered": resend_unknown or maybe,
        "title": _title(rec),
        "attempts": attempts,
        "error": _plain_error(_listed_error(rec), 300),
        "replay": _replay_mode(rec),
        # 前面的部分已经发出去了（notifier 的 worker_deadletter 写的）：补发只发剩下的
        "partial_sent": rec.get("partial_sent") is True,
        "handled": handled,
    }


def list_deadletters(*, include_handled: bool = False) -> dict[str, Any]:
    """最新的在前，最多 200 条；pending 是还没处理的条数（全部文件里的）。"""
    root = _dl_dir()
    days = sorted(
        ((m.group(1), p) for p in (root.iterdir() if root.is_dir() else []) if (m := _FILE_RE.match(p.name)) and p.is_file()),
        reverse=True,
    )
    items: list[dict[str, Any]] = []
    pending = 0
    truncated = False
    for day, path in days:
        for record_id, rec in reversed(list(_iter_day(path, day))):
            handled, resend_unknown = _handled_state(record_id)
            if handled is None:
                pending += 1
            elif not include_handled:
                continue
            if len(items) < _MAX_ITEMS:
                items.append(_summary(record_id, rec, handled, resend_unknown=resend_unknown))
            else:
                truncated = True
    return {"items": items, "pending": pending, "truncated": truncated}


def dismiss_deadletter(record_id: str, *, user: str) -> None:
    """标记已处理，不补发（人已经确认 TG 收到了，或者不需要了）。已经处理过的保持原样（不把「已补发」改成「已标记」）。"""
    rec = _find(record_id)
    handled, _ = _handled_state(record_id)
    if handled is not None:
        biz.detail("死信已经处理过，保持原来的处理记录。", 记录=record_id, 处理方式=handled.get("action"), 用户=user or None)
        return
    _mark_handled(record_id, action="dismissed", user=user)
    biz.info("ℹ️ 死信已标记为已处理（没有补发）。", 记录=record_id, 原因=str(rec.get("reason") or ""), 用户=user or None)


async def replay_deadletter(app: Any, record_id: str, *, user: str) -> dict[str, Any]:
    """补发一条；成功后标记已处理。没补发成功时抛 DeadletterReplayError，记录保持待处理。"""
    rec = await asyncio.to_thread(_find, record_id)
    mode = _replay_mode(rec)
    if mode == REPLAY_NONE:
        raise DeadletterReplayError("这条死信没有可以补发的内容（没记下原始回调或通知内容），只能标记已处理")
    # 从这里到加入 _REPLAYING 之间没有 await：同一条的两次补发不会都走过检查
    if record_id in _REPLAYING:
        raise DeadletterReplayError("这条正在补发，稍等一会儿再看", code=CODE_REPLAY_BUSY)
    handled, _ = _handled_state(record_id)
    if handled is not None:
        text = _ALREADY_TEXT.get(str(handled.get("action") or ""), "这条已经处理过了")
        raise DeadletterReplayError(f"{text}（可能是在别的页面处理的）", code=CODE_ALREADY_HANDLED)
    # 单条通知排队后由 worker 发：先按当前配置建一次渠道，发不出去（演练模式、TG 没配好）就别排队，免得记成已补发又多一条死信
    channel = _replay_channel(app)
    _REPLAYING.add(record_id)
    try:
        if mode == REPLAY_AGGREGATE:
            await _resend(record_id, rec, channel, user=user)
            action = "resent"
        else:
            _requeue(app, rec, mode)
            action = "requeued"
        _mark_handled(record_id, action=action, user=user)
    finally:
        _REPLAYING.discard(record_id)
    biz.ok("✅ 死信已补发。", 记录=record_id, 方式=action, 原因=str(rec.get("reason") or ""), 用户=user or None)
    return {"ok": True, "action": action}


def _requeue(app: Any, rec: dict[str, Any], mode: str) -> None:
    from domain.models import NotificationContent

    worker = getattr(getattr(app, "state", None), "notifier_worker", None)
    requeue = getattr(worker, "requeue_for_replay", None)
    if not callable(requeue):
        raise DeadletterReplayError("通知队列没在运行，没法补发；服务完全启动后再试")
    payload: Any = rec["payload"]
    if mode == REPLAY_CONTENT:
        try:
            payload = NotificationContent.model_validate({k: v for k, v in payload.items() if not str(k).startswith("_")})
        except ValidationError as exc:
            raise DeadletterReplayError("记下的通知内容不完整，没法补发") from exc
    if not requeue(payload):
        raise DeadletterReplayError("通知队列已满，稍后再试")


def _maybe_delivered(exc: BaseException) -> bool:
    # TimeoutError 是 OSError：补发总时限到了、或多渠道发送的单渠道超时，请求可能已经到了 TG
    return is_delivery_unknown(exc) or isinstance(exc, TimeoutError)


def _failure_text(exc: BaseException, limit: int, *, timed_out: bool) -> str:
    """页面和日志里看的失败原因：总时限到了写多少秒没发完；没有消息的超时不显示英文类名。"""
    if timed_out:
        return f"超过 {_RESEND_TIMEOUT_SEC:g} 秒没发完，已不再等待"
    text = _plain_error(exc, limit)
    if text:
        return text
    return "发送超时" if isinstance(exc, TimeoutError) else type(exc).__name__


async def _resend(record_id: str, rec: dict[str, Any], channel: Any, *, user: str) -> None:
    try:
        content = content_from_deadletter(rec)
    except ValueError as exc:  # 含 pydantic 的 ValidationError：格式不对或成品不完整
        raise DeadletterReplayError("记下的合并通知不完整，没法补发") from exc
    deadline = asyncio.timeout(_RESEND_TIMEOUT_SEC)
    try:
        async with deadline:
            await channel.send(content)
    except asyncio.CancelledError as cancelled:
        # 请求被打断（切走页面、服务在停）：前面的部分已经发出去时只留剩下的部分，否则整条按结果不明记下；取消照样往外抛
        rest = unsent_remainder(cancelled)
        saved = rest is not None and _save_unsent_rest(
            record_id, rec, rest, maybe=True, error="请求被打断（补发时前面的部分已经发出去了）", error_type="CancelledError", user=user
        )
        if not saved:
            _mark_handled(record_id, action=_ACTION_RESEND_UNKNOWN, user=user)
        raise
    except (RuntimeError, OSError, ValueError, AppException) as exc:
        timed_out = deadline.expired()
        _keep_unsent_rest(record_id, rec, exc, timed_out=timed_out, user=user)
        if _maybe_delivered(exc):
            _mark_handled(record_id, action=_ACTION_RESEND_UNKNOWN, user=user)
            biz.warn(
                "⚠️ 死信补发结果不明：可能已经送到。建议先去 TG 核对，确认没收到再在配置页补发。",
                记录=record_id,
                错误=_failure_text(exc, 200, timed_out=timed_out),
                用户=user or None,
            )
            raise DeadletterReplayError(
                f"补发结果不明（{_failure_text(exc, 160, timed_out=timed_out)}）：可能已经送到，先去 TG 核对再决定要不要再补发",
                code=CODE_RESEND_UNKNOWN,
            ) from exc
        raise DeadletterReplayError(f"补发失败：{_failure_text(exc, 300, timed_out=timed_out)}") from exc


def _append_record(record: dict[str, Any]) -> None:
    root = _dl_dir()
    root.mkdir(parents=True, exist_ok=True)
    # 和 notifier 写死信用同一把锁：同时往当天的文件追加时不会把两行写串
    _append_deadletter(root / f"notify_deadletter_{time.strftime('%Y%m%d')}.jsonl", json.dumps(record, ensure_ascii=False) + "\n")


def _save_unsent_rest(record_id: str, rec: dict[str, Any], rest: dict[str, Any], *, maybe: bool, error: str, error_type: str, user: str) -> bool:
    """剩下的部分另记一条新死信（还是合并通知的恢复格式，带原标题、次数加一），原来那条标成「已补发一部分」；
    写不进去返回 False，原来那条不动。"""
    from domain.models import NotificationContent

    original = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    content = original.get("content") if isinstance(original.get("content"), dict) else {}
    rest = {**{k: content[k] for k in ("display_title", "series_name") if content.get(k)}, **rest}
    record = {
        "ts": int(time.time()),
        "reason": "aggregate_delivery_unknown" if maybe else "aggregate_non_retryable",
        "trace_id": str(rec.get("trace_id") or ""),
        "kind": AGGREGATION_DEADLETTER_KIND,
        "media_sig": str(rec.get("media_sig") or ""),
        "dedup_key": str(rec.get("dedup_key") or ""),
        "attempts": _attempts(rec) + 1,
        # 恢复格式不变（schema / delivery_id 照旧），只有 content 换成剩下的部分；成品不截断
        "payload": {**original, "content": recovery_content(NotificationContent.model_validate(rest))},
        "partial_sent": True,
        "original_payload": rec.get("payload"),
        "error_type": error_type,
        "error": error,
    }
    try:
        _append_record(record)
    except OSError as write_exc:
        biz.warn(
            "⚠️ 死信补发只发出去一部分，剩下的部分写不进新死信：原来那条仍在待处理。建议：检查死信目录的写权限和磁盘空间，先去 TG 核对再补发。",
            记录=record_id,
            原因=type(write_exc).__name__,
            用户=user or None,
        )
        return False
    _mark_handled(record_id, action=_ACTION_PARTIALLY_RESENT, user=user)
    biz.warn(
        "⚠️ 死信补发只发出去一部分：剩下的部分已另记成一条新死信，原来那条已标成处理完。建议：先去 TG 核对，再在配置页补发新的那条。",
        记录=record_id,
        错误=error[:200],
        用户=user or None,
    )
    return True


def _keep_unsent_rest(record_id: str, rec: dict[str, Any], exc: BaseException, *, timed_out: bool, user: str) -> None:
    """补发时前面的部分已经发出去、后面一段失败：剩下的另记一条新死信，原来那条标成已处理；不是这种情况直接返回。"""
    rest = unsent_remainder(exc)
    if rest is None and timed_out:
        # 总时限到了：asyncio 把带着剩余部分的取消换成了 TimeoutError，原来的在 __cause__ 里。
        # 渠道自己抛的超时不往里找：那里挂的剩余部分可能只代表多渠道里的一个渠道
        rest = unsent_remainder(exc.__cause__)
    if rest is None:
        return
    maybe = _maybe_delivered(exc)
    error = f"{_failure_text(exc, 400, timed_out=timed_out)}（补发时前面的部分已经发出去了）"
    if not _save_unsent_rest(record_id, rec, rest, maybe=maybe, error=error, error_type=type(exc).__name__, user=user):
        # 剩下的没存下来：原来那条不能算处理完，记成补发结果不明，再补发前先去 TG 核对
        _mark_handled(record_id, action=_ACTION_RESEND_UNKNOWN, user=user)
        raise DeadletterReplayError(
            "补发时前面的部分已经发出去了，但剩下的部分没存下来：这条仍在待处理，再补发会整条重发，先去 TG 核对",
            code=CODE_RESEND_UNKNOWN,
        ) from exc
    if maybe:
        raise DeadletterReplayError(
            "补发时前面的部分已经发出去了，正在发的那一段说不准到没到：剩下的部分已另记成一条，先去 TG 核对，确认没收到再补发新的那条",
            code=CODE_PARTIALLY_RESENT,
        ) from exc
    raise DeadletterReplayError(
        "补发时前面的部分已经发出去了，后面的没发成：剩下的部分已另记成一条，列表里只补发它就行",
        code=CODE_PARTIALLY_RESENT,
    ) from exc


def _replay_channel(app: Any) -> Any:
    """按当前配置建通知渠道（和启动时同一个注册表，带 TG caller）；不套合并和去重，直接发。"""
    from notifier.notifier_factory import build_base_notifier
    from notifier.notifiers.base import DummyNotifier
    from notifier.telegram.telegram_notifier import TelegramNotifier

    registry = getattr(getattr(app, "state", None), "notifier_registry", None)
    try:
        channel = build_base_notifier(get_settings(), registry=registry)
    except AppException as exc:
        raise DeadletterReplayError(f"通知渠道配置有问题，没法补发：{str(exc)[:200]}") from exc
    if isinstance(channel, DummyNotifier):
        raise DeadletterReplayError("现在是演练模式（NOTIFIER_DRY_RUN），什么都不会发出去；关掉后再补发")
    if isinstance(channel, TelegramNotifier):
        s = get_settings()
        missing = [key for key in ("TG_BOT_TOKEN", "TG_CHAT_ID") if not str(getattr(s, key, "") or "").strip()]
        if missing:
            raise DeadletterReplayError(f"Telegram 机器人还没配好（缺 {'、'.join(missing)}），没法补发；先在配置页「Telegram Bot」填好再补发")
    return channel


__all__ = [
    "DeadletterNotFoundError",
    "DeadletterReplayError",
    "dismiss_deadletter",
    "list_deadletters",
    "replay_deadletter",
]
