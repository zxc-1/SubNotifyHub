from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict

from core.exceptions.policy import build_runtime_policy_details_if_known
from core.logging import get_biz_logger
from core.metrics import metrics
from notifier.errors import categorize_exc
from notifier.worker_types import TaskEnvelope
from settings.runtime import get_settings

biz = get_biz_logger(__name__)
_append_lock = threading.Lock()


@contextmanager
def _deadletter_file_lock(path: Path):
    # Recovery rollback must exclude every writer, including other processes.
    # Unsupported locking is a visible persistence failure, never a no-op.
    with path.with_suffix(".lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _append_deadletter(path: Path, line: str) -> None:
    with _append_lock, _deadletter_file_lock(path):
        start = path.stat().st_size if path.exists() else 0
        prefix = ""
        if start:
            with path.open("rb") as stream:
                stream.seek(-1, os.SEEK_END)
                if stream.read(1) != b"\n":
                    # Preserve an interrupted historical tail without allowing
                    # it to consume this otherwise valid recovery record.
                    prefix = "\n"
        text = prefix + line
        try:
            with path.open("a", encoding="utf-8") as stream:
                if stream.write(text) != len(text):
                    raise OSError("incomplete deadletter append")
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException as exc:
            try:
                # The append stream is closed before truncating, so buffered
                # bytes cannot be flushed back after rollback.
                if path.exists():
                    with path.open("r+b") as stream:
                        stream.truncate(start)
                        stream.flush()
                        os.fsync(stream.fileno())
            except OSError as rollback_error:
                exc.add_note(f"deadletter rollback failed: {type(rollback_error).__name__}")
            raise


def _json_safe_value(value: Any, *, depth: int = 0) -> Any:
    """Return a JSON-serializable representation for nested deadletter payloads."""
    if depth > 8:
        return repr(value)[:500]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, str):
        return value[:2000] + "…(truncated)" if len(value) > 2000 else value
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            try:
                out[str(k)] = _json_safe_value(v, depth=depth + 1)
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
        return [_json_safe_value(v, depth=depth + 1) for v in value]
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


def safe_payload_for_deadletter(payload: Any) -> Any:
    """Best-effort JSON-safe payload for dead-letter files."""
    try:
        if isinstance(payload, dict):
            return _json_safe_value(payload)
        if payload is None or isinstance(payload, (str, int, float, bool)):
            return _json_safe_value(payload)
        # pydantic models
        if hasattr(payload, "model_dump"):
            try:
                return _json_safe_value(payload.model_dump())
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
                return _json_safe_value(payload.dict())  # type: ignore[attr-defined]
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


def write_deadletter(*, reason: str, env: TaskEnvelope, exc: BaseException | None = None, strict: bool = False, preserve_payload: bool = False) -> None:
    """Append a dead-letter record; strict callers retain ownership on I/O failure.

    preserve_payload is for already validated, JSON-safe recovery payloads.
    Ordinary webhook deadletters keep their existing bounded serialization.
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
            "payload": env.payload if preserve_payload else safe_payload_for_deadletter(env.payload),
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
        _append_deadletter(path, json.dumps(record, ensure_ascii=False) + "\n")
        metrics.inc("notify_deadletter_written")
    except Exception:
        metrics.inc("notify_deadletter_write_failed")
        biz.warn("⚠️ 写入死信文件失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        if strict:
            raise


async def write_deadletter_async(
    *, reason: str, env: TaskEnvelope, exc: BaseException | None = None, strict: bool = False, preserve_payload: bool = False
) -> None:
    """Write dead-letter in a thread to avoid blocking the asyncio event loop."""
    try:
        options = {"strict": strict, "preserve_payload": preserve_payload} if strict or preserve_payload else {}
        await asyncio.to_thread(write_deadletter, reason=reason, env=env, exc=exc, **options)
    except Exception:
        if strict:
            raise
        biz.detail(
            "ℹ️ 异步写入死信文件失败：无法在后台线程中完成死信文件写入。可能原因：线程池繁忙或 I/O 操作失败。影响：该失败任务的信息可能丢失，无法后续重放",
            exc_info=True,
        )
        return
