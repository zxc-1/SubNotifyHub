from __future__ import annotations

import asyncio
import hashlib
import random
import traceback
from dataclasses import dataclass, field
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional

import httpx

try:
    from core.bool_flags import parse_bool_flag
except ImportError:  # direct-module tests may provide a minimal fake ``core`` package.

    def parse_bool_flag(value: Any, *, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if not text:
            return default
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return default if isinstance(value, str) else bool(value)


from core.logging import get_biz_logger
from core.loop_local import loop_local
from ports.settings_provider import get_settings
from ports.stores import get_kv_store_async
from tg_bot.app.dispatcher import process_update

from .telegram_api import tg_call_json, tg_get_updates, tg_send_message_with_token

biz = get_biz_logger(__name__)

# Ensure share resolver persistence adapter is registered before any share flow runs.
try:
    from tg_bot.infra.share_resolver_repo import register_default_share_resolver_repo

    register_default_share_resolver_repo()
except Exception:
    # Best-effort: do not break polling startup for this.
    biz.detail(
        "ℹ️ 分享解析器仓库注册失败：轮询启动时无法注册默认适配器。可能原因：模块导入失败或依赖未初始化。影响：分享链接解析功能可能不可用",
    )

# Command sync state: cache by token so hot-reload / token switches don't break menus.
_COMMANDS_SYNCED_FOR_TOKEN: str = ""


def _storage_schema_module() -> ModuleType:
    return import_module("tg_bot.storage.schema")


def _failed_updates_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.failed_updates")


def _tgdb_init() -> None:
    _storage_schema_module().init_db()


def _record_failed_update(update_id: int, chat_id: int | None, *, error: str, payload: dict, trace: str) -> None:
    _failed_updates_module().record_failed_update(update_id, chat_id, error=error, payload=payload, trace=trace)


def _purge_failed_updates_throttled(*, max_age_days: int, max_rows: int, interval_sec: int) -> None:
    _failed_updates_module().purge_failed_updates_throttled(
        max_age_days=max_age_days,
        max_rows=max_rows,
        interval_sec=interval_sec,
    )


def _get_commands_lock() -> asyncio.Lock:
    # Loop-local: avoid cross-loop crashes under reload/tests.
    return loop_local("tg_bot:polling_commands_lock", asyncio.Lock)


class OffsetStore:
    """Persist Telegram getUpdates offset to sqlite kv_cache.

    Why:
    - Avoid filesystem races/corruption under concurrent deployments.
    - Share the same persistence backend as other bot caches.
    """

    def __init__(self, token: str):
        t = str(token or "").strip()
        h = hashlib.sha1(t.encode("utf-8")).hexdigest()[:12] if t else "default"
        self.key = f"tg_poll:offset:{h}"

    async def load(self) -> int:
        try:
            v = await get_kv_store_async().get_json(self.key)
            if isinstance(v, dict):
                off = int(v.get("offset") or 0)
                return max(off, 0)
        except (KeyError, ValueError, TypeError, AttributeError, RuntimeError, OSError) as e:
            biz.detail(
                "ℹ️ 轮询偏移量加载失败：无法从 KV 存储读取上次处理位置。可能原因：存储未初始化或数据格式损坏。影响：将从偏移量 0 开始，可能重复处理旧消息",
                key=self.key,
                错误=str(e),
            )
            pass
        return 0

    async def save(self, offset: int) -> None:
        try:
            await get_kv_store_async().set_json(self.key, {"offset": int(offset)})
        except (KeyError, ValueError, TypeError, OSError, RuntimeError) as e:
            biz.detail(
                "ℹ️ 轮询偏移量保存失败：无法将当前处理位置写入 KV 存储。可能原因：存储不可用或磁盘空间不足。影响：重启后可能重复处理部分消息",
                key=self.key,
                偏移量=offset,
                错误=str(e),
            )
            pass


@dataclass(slots=True)
class _PollingRuntime:
    store: Optional[OffsetStore] = None
    offset: int = 0
    backoff: float = 0.5
    processed_since_save: int = 0
    fail_count_by_update_id: Dict[int, int] = field(default_factory=dict)
    last_active: bool = False
    last_token: str = ""


def _extract_chat_id_from_update(upd: Dict[str, Any]) -> Optional[int]:
    """Best-effort: extract chat_id from an update."""
    try:
        if not isinstance(upd, dict):
            return None
        if isinstance(upd.get("message"), dict):
            chat = upd["message"].get("chat")
            if isinstance(chat, dict) and chat.get("id") is not None:
                return int(chat.get("id"))
        if isinstance(upd.get("edited_message"), dict):
            chat = upd["edited_message"].get("chat")
            if isinstance(chat, dict) and chat.get("id") is not None:
                return int(chat.get("id"))
        if isinstance(upd.get("callback_query"), dict):
            msg = upd["callback_query"].get("message")
            if isinstance(msg, dict):
                chat = msg.get("chat")
                if isinstance(chat, dict) and chat.get("id") is not None:
                    return int(chat.get("id"))
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 从更新中提取 chat_id 失败：无法解析消息结构。可能原因：更新格式异常或字段缺失。影响：无法向用户发送错误通知",
            错误=str(e),
        )
        pass
    return None


async def ensure_polling_mode(token: Optional[str] = None) -> None:
    """Ensure bot is in polling mode by disabling webhook (idempotent)."""
    try:
        s = get_settings()
        mode = str(getattr(s, "TG_BOT_MODE", "polling") or "polling").strip().lower()
        if mode != "polling":
            return
        data = await tg_call_json(
            "deleteWebhook",
            token=token,
            json_payload={"drop_pending_updates": parse_bool_flag(getattr(s, "TG_BOT_POLL_DROP_PENDING_UPDATES", True), default=True)},
        )
        if isinstance(data, dict) and data.get("ok") is True:
            biz.ok(
                "✅ 切换 Telegram 轮询模式：deleteWebhook 调用成功，后续将通过 getUpdates 主动拉取新消息。无需操作。",
                stage="tg_polling",
            )
        else:
            biz.detail("deleteWebhook 响应", stage="tg_polling", resp=str(data)[:180])
    except httpx.HTTPError as e:
        biz.warn(
            "⚠️ 切换 Telegram 轮询模式失败：deleteWebhook 网络错误，将在下次循环自动重试。建议检查 Telegram 连通性/代理设置。",
            stage="tg_polling",
            err=type(e).__name__,
            impact="non_fatal",
        )
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 切换轮询模式失败：deleteWebhook 调用过程中发生异常。可能原因：配置读取失败或参数格式错误。影响：可能同时存在 Webhook 和轮询，导致消息重复",
            错误=str(e),
        )


async def ensure_bot_commands(token: str) -> None:
    """Sync Telegram command menu (private/group), cached by token."""
    global _COMMANDS_SYNCED_FOR_TOKEN

    token = str(token or "").strip()
    if not token:
        return
    if _COMMANDS_SYNCED_FOR_TOKEN == token:
        return

    async with _get_commands_lock():
        if _COMMANDS_SYNCED_FOR_TOKEN == token:
            return
        try:
            private_resp = await tg_call_json(
                "setMyCommands",
                token=token,
                json_payload={
                    "commands": _build_commands_private(),
                    "scope": {"type": "all_private_chats"},
                },
            )
            group_resp = await tg_call_json(
                "setMyCommands",
                token=token,
                json_payload={
                    "commands": _build_commands_group(),
                    "scope": {"type": "all_group_chats"},
                },
            )
            private_ok = isinstance(private_resp, dict) and private_resp.get("ok") is True
            group_ok = isinstance(group_resp, dict) and group_resp.get("ok") is True
            if not (private_ok and group_ok):
                biz.warn(
                    "⚠️ 同步 Telegram 命令菜单未完成：Bot API 返回非 ok 响应，已保留重试机会。建议检查 setMyCommands 参数/权限/限流。",
                    stage="tg_polling",
                    private_ok=private_ok,
                    group_ok=group_ok,
                    private_resp=str(private_resp)[:180],
                    group_resp=str(group_resp)[:180],
                    impact="menu_may_missing",
                )
                return
            _COMMANDS_SYNCED_FOR_TOKEN = token
            biz.ok(
                "✅ Telegram 命令菜单已同步：已更新私聊/群聊命令列表，用户可在输入框看到 /start、/help 等提示。无需操作。",
                stage="tg_polling",
            )
        except httpx.HTTPError as e:
            biz.warn(
                "⚠️ 同步 Telegram 命令菜单失败：网络错误导致 setMyCommands 未完成，菜单可能暂不显示。建议检查 Telegram 连通性/代理后稍后重试。",
                stage="tg_polling",
                err=type(e).__name__,
                impact="menu_may_missing",
            )
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail(
                "ℹ️ 同步机器人命令菜单失败：setMyCommands 调用过程中发生异常。"
                "可能原因：命令列表格式错误或配置读取失败。"
                "影响：用户在聊天框中可能看不到命令提示，但命令仍可使用",
                错误=str(e),
            )


def _build_commands_private() -> List[Dict[str, str]]:
    """Commands shown in private chats (keep minimal; others are hidden but usable)."""
    return [
        {"command": "start", "description": "打开主菜单"},
        {"command": "help", "description": "帮助与用法"},
        {"command": "crawler", "description": "采集投递"},
        {"command": "account", "description": "账号信息（MediaHelp/115 登录态）"},
        {"command": "lixian", "description": "离线下载菜单（magnet/115）"},
        {"command": "link", "description": "分享链接/绑定菜单"},
        {"command": "115login", "description": "115 扫码登录"},
    ]


def _build_commands_group() -> List[Dict[str, str]]:
    """Commands shown in group chats (keep minimal)."""
    return [
        {"command": "start", "description": "打开主菜单"},
        {"command": "help", "description": "帮助与用法"},
    ]


def _poll_timeout(settings: Any) -> int:
    try:
        timeout = int(getattr(settings, "TG_BOT_POLL_TIMEOUT", 25) or 25)
    except (TypeError, ValueError):
        timeout = 25
    return max(5, min(60, timeout))


def _polling_reasons(token: str, enabled: bool, mode: str) -> list[str]:
    reasons: list[str] = []
    if not token:
        reasons.append("未配置 TG_BOT_TOKEN")
    if not enabled:
        reasons.append("TG_BOT_INBOUND_ENABLED=false")
    if mode != "polling":
        reasons.append(f"模式={mode}")
    return reasons


async def _enter_polling_idle_state(runtime: _PollingRuntime, *, token: str, enabled: bool, mode: str) -> None:
    if runtime.last_active:
        biz.detail("Telegram 轮询服务进入空闲状态", stage="tg_polling", 原因=",".join(_polling_reasons(token, enabled, mode)))
        runtime.last_active = False
    await asyncio.sleep(30.0 if not token else 10.0)


async def _load_offset_store(token: str) -> tuple[OffsetStore, int]:
    store = OffsetStore(token)
    try:
        offset = await store.load()
    except Exception:
        biz.detail(
            "ℹ️ 异步加载轮询偏移量失败：无法在线程中执行加载操作。可能原因：线程池资源不足或存储访问异常。影响：将从偏移量 0 开始，可能重复处理旧消息",
        )
        offset = 0
    return store, offset


def _clear_fail_counts(runtime: _PollingRuntime) -> None:
    try:
        runtime.fail_count_by_update_id.clear()
    except RuntimeError as e:
        biz.detail(
            "ℹ️ 清理失败计数字典失败：无法重置更新失败计数器。可能原因：字典正在被其他协程迭代。影响：可能保留旧的失败计数，不影响功能",
            错误=str(e),
        )


async def _sync_polling_entrypoints(token: str) -> None:
    try:
        await ensure_polling_mode(token=token)
    except httpx.HTTPError as e:
        biz.warn(
            "⚠️ 切换 Telegram 轮询模式失败：网络错误导致 deleteWebhook 未完成，将在下次循环自动重试。建议检查 Telegram 连通性/代理设置。",
            stage="tg_polling",
            err=type(e).__name__,
        )
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 切换轮询模式失败：ensure_polling_mode 调用过程中发生异常。可能原因：配置读取失败或参数格式错误。影响：可能同时存在 Webhook 和轮询",
            错误=str(e),
        )

    try:
        await ensure_bot_commands(token)
    except httpx.HTTPError as e:
        biz.warn(
            "⚠️ 同步 Telegram 命令菜单失败：网络错误导致 setMyCommands 未完成，菜单可能暂不显示。建议检查 Telegram 连通性/代理后稍后重试。",
            stage="tg_polling",
            err=type(e).__name__,
        )
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 同步机器人命令菜单失败：ensure_bot_commands 调用过程中发生异常。可能原因：命令列表格式错误或配置读取失败。影响：用户可能看不到命令提示",
            错误=str(e),
        )


async def _activate_polling(runtime: _PollingRuntime, token: str) -> None:
    runtime.last_token = token
    runtime.store, runtime.offset = await _load_offset_store(token)
    runtime.processed_since_save = 0
    _clear_fail_counts(runtime)
    biz.detail("加载轮询偏移量", stage="tg_polling", 偏移量=runtime.offset)
    await _sync_polling_entrypoints(token)
    biz.ok(
        "✅ Telegram 消息轮询已启动：轮询服务进入监听状态（offset=%s）。无需操作。",
        runtime.offset,
        偏移量=runtime.offset,
    )
    runtime.last_active = True
    runtime.backoff = 0.5


def _extract_update_id(upd: Dict[str, Any]) -> int:
    try:
        return int(upd.get("update_id") or 0)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 解析更新 ID 失败：无法从 Telegram 更新中提取 update_id。可能原因：更新格式异常或字段缺失。影响：该更新将被跳过",
            错误=str(e),
        )
        return 0


def _advance_offset(runtime: _PollingRuntime, uid: int) -> None:
    runtime.offset = max(runtime.offset, uid + 1)
    runtime.processed_since_save += 1


def _should_retry_update(runtime: _PollingRuntime, uid: int, error: httpx.HTTPError) -> bool:
    count = int(runtime.fail_count_by_update_id.get(uid, 0)) + 1
    runtime.fail_count_by_update_id[uid] = count
    if len(runtime.fail_count_by_update_id) > 500:
        runtime.fail_count_by_update_id.clear()
    biz.warn(
        f"⚠️ 处理 Telegram 消息时遇到临时错误（第 {count} 次），将自动重试：详情见字段。",
        消息ID=uid,
        错误=type(error).__name__,
    )
    return count < 3


async def record_failed_update_and_notify(
    *,
    token: str,
    uid: int,
    upd: Dict[str, Any],
    error: str,
    trace: str,
) -> None:
    """update 处理失败、不再重试时调用：写进失败表，并回发消息的人一句「处理失败」。轮询和 webhook 共用。"""
    try:
        await asyncio.to_thread(_tgdb_init)
        chat_id = _extract_chat_id_from_update(upd)
        await asyncio.to_thread(_record_failed_update, uid, chat_id, error=error, payload=upd, trace=trace)
    except Exception:
        biz.detail(
            "ℹ️ 记录失败更新失败：无法将处理失败的消息保存到数据库。可能原因：数据库连接失败或磁盘空间不足。影响：该失败记录将丢失，无法后续排查",
        )

    try:
        chat_id = _extract_chat_id_from_update(upd)
        if chat_id is not None:
            await tg_send_message_with_token(
                chat_id,
                "❌ 处理失败：内部错误（已记录日志）。\n建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。",
                token=token,
            )
    except Exception:
        biz.detail(
            "ℹ️ 发送错误通知失败：无法向用户发送处理失败的提示消息。可能原因：网络连接问题或 Telegram API 限流。影响：用户可能不知道消息处理失败",
        )


async def _process_single_update(runtime: _PollingRuntime, token: str, upd: Dict[str, Any]) -> bool:
    uid = _extract_update_id(upd)
    if uid <= 0:
        return True

    try:
        await process_update(upd)
        runtime.fail_count_by_update_id.pop(uid, None)
        _advance_offset(runtime, uid)
        return True
    except httpx.HTTPError as e:
        if _should_retry_update(runtime, uid, e):
            return False
        trace = traceback.format_exc()
        error = f"{type(e).__name__}: {e}"
    except Exception as e:
        trace = traceback.format_exc()
        error = f"{type(e).__name__}: {e}"

    await record_failed_update_and_notify(token=token, uid=uid, upd=upd, error=error, trace=trace)
    _advance_offset(runtime, uid)
    return True


async def _process_update_batch(runtime: _PollingRuntime, token: str, updates: list[Any], stop_event: asyncio.Event) -> None:
    for upd in updates:
        if stop_event.is_set():
            break
        if not isinstance(upd, dict):
            continue
        if not await _process_single_update(runtime, token, upd):
            break


async def _flush_polling_state(runtime: _PollingRuntime) -> None:
    if runtime.processed_since_save >= 1 and runtime.store is not None:
        await runtime.store.save(runtime.offset)
        runtime.processed_since_save = 0


async def _run_polling_maintenance() -> None:
    try:
        await get_kv_store_async().purge_expired(max_delete=200)
    except (KeyError, ValueError, TypeError, OSError) as e:
        biz.detail(
            "ℹ️ 清理过期缓存失败：无法删除 KV 存储中的过期条目。可能原因：存储访问异常或并发冲突。影响：过期数据可能占用额外存储空间",
            错误=str(e),
        )

    try:
        await asyncio.to_thread(_purge_failed_updates_throttled, max_age_days=30, max_rows=5000, interval_sec=3600)
    except (KeyError, ValueError, TypeError, OSError) as e:
        biz.detail(
            "ℹ️ 清理失败更新记录失败：无法删除过期的失败更新记录。可能原因：数据库访问异常或并发冲突。影响：旧的失败记录可能占用额外存储空间",
            错误=str(e),
        )


async def _handle_polling_loop_error(runtime: _PollingRuntime, exc: Exception) -> None:
    if isinstance(exc, httpx.ReadTimeout):
        await asyncio.sleep(0.2)
        return
    if isinstance(exc, (httpx.ConnectTimeout, httpx.ConnectError, httpx.RemoteProtocolError)):
        await asyncio.sleep(min(runtime.backoff, 10.0) + random.random())
        runtime.backoff = min(runtime.backoff * 1.5, 20.0)
        return
    biz.fail(
        "❌ Telegram 轮询循环异常：轮询处理发生未捕获异常，将自动退避重试（backoff=%s）。建议查看异常堆栈与网络状态。",
        runtime.backoff,
        stage="tg_polling",
        backoff=runtime.backoff,
        exc_info=True,
    )
    await asyncio.sleep(min(runtime.backoff, 20.0) + random.random())
    runtime.backoff = min(runtime.backoff * 2.0, 25.0)


async def _save_final_offset(runtime: _PollingRuntime) -> None:
    if runtime.store is None:
        return
    try:
        await runtime.store.save(runtime.offset)
    except Exception:
        biz.detail(
            "ℹ️ 最终保存轮询偏移量失败：关闭时无法保存当前处理位置。可能原因：存储不可用或线程池已关闭。影响：下次启动可能重复处理部分消息",
        )


async def run_polling(stop_event: asyncio.Event) -> None:
    """Main polling loop (robust).

    - Stores offset in sqlite kv_cache.
    - Long-polls getUpdates with timeout.
    - Processes each update through tg_bot.service.process_update.

    NOTE:
    - This task stays alive even if TG_BOT_TOKEN is missing or inbound is disabled,
      so toggling settings at runtime won't require a process restart.
    """
    runtime = _PollingRuntime()
    biz.detail("开始启动 Telegram 消息轮询服务", stage="tg_polling", 初始偏移量=runtime.offset)

    while not stop_event.is_set():
        s = get_settings()
        token = str(getattr(s, "TG_BOT_TOKEN", "") or "").strip()
        enabled = parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False)
        mode = str(getattr(s, "TG_BOT_MODE", "polling") or "polling").strip().lower()

        if not token or not enabled or mode != "polling":
            await _enter_polling_idle_state(runtime, token=token, enabled=enabled, mode=mode)
            continue

        if (not runtime.last_active) or (token != runtime.last_token):
            await _activate_polling(runtime, token)

        try:
            updates = await tg_get_updates(token, offset=runtime.offset, timeout=_poll_timeout(s))
            if stop_event.is_set():
                break

            if not updates:
                runtime.processed_since_save = 0
                continue

            await _process_update_batch(runtime, token, updates, stop_event)
            await _flush_polling_state(runtime)
            await _run_polling_maintenance()
            runtime.backoff = 0.5

        except asyncio.CancelledError:
            break
        except Exception as exc:
            await _handle_polling_loop_error(runtime, exc)

    await _save_final_offset(runtime)

    biz.ok(
        "✅ Telegram 消息轮询已停止：轮询循环已退出并完成最终 offset 保存（offset=%s）。无需操作。",
        runtime.offset,
        偏移量=runtime.offset,
    )
