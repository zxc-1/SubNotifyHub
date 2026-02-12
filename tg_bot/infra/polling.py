
from __future__ import annotations

import asyncio
import hashlib
import os
import random
import time
import traceback
 
from typing import Any, Dict, List, Optional

import httpx

from core.logging import get_biz_logger
from core.http import get_http_client
from core.rate_limiter import get_telegram_limiter
from core.loop_local import loop_local
from ports.stores import get_kv_store, get_kv_store_async
from ports.settings_provider import get_settings
from tg_bot.app.dispatcher import process_update
from tg_bot.storage import record_failed_update, purge_failed_updates_throttled, init_db as _tgdb_init
from .telegram_api import tg_call_json, tg_get_updates, tg_send_message_with_token


biz = get_biz_logger(__name__)

# Ensure share resolver persistence adapter is registered before any share flow runs.
try:
    from tg_bot.infra.share_resolver_repo import register_default_share_resolver_repo

    register_default_share_resolver_repo()
except Exception:
    # Best-effort: do not break polling startup for this.
    biz.detail(
        "ℹ️ 分享解析器仓库注册失败：轮询启动时无法注册默认适配器。"
        "可能原因：模块导入失败或依赖未初始化。"
        "影响：分享链接解析功能可能不可用",
    )

# Command sync state: cache by token so hot-reload / token switches don't break menus.
_COMMANDS_SYNCED_FOR_TOKEN: str = ""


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
                "ℹ️ 轮询偏移量加载失败：无法从 KV 存储读取上次处理位置。"
                "可能原因：存储未初始化或数据格式损坏。"
                "影响：将从偏移量 0 开始，可能重复处理旧消息",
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
                "ℹ️ 轮询偏移量保存失败：无法将当前处理位置写入 KV 存储。"
                "可能原因：存储不可用或磁盘空间不足。"
                "影响：重启后可能重复处理部分消息",
                key=self.key,
                偏移量=offset,
                错误=str(e),
            )
            pass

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
            "ℹ️ 从更新中提取 chat_id 失败：无法解析消息结构。"
            "可能原因：更新格式异常或字段缺失。"
            "影响：无法向用户发送错误通知",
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
            json_payload={
                "drop_pending_updates": bool(
                    getattr(s, "TG_BOT_POLL_DROP_PENDING_UPDATES", True)
                )
            },
        )
        if data.get("ok") is True:
            biz.ok("✅ 已切换到轮询模式（删除 Webhook 成功），将主动拉取新消息")
        else:
            biz.detail("deleteWebhook 响应", stage="tg_polling", resp=str(data)[:180])
    except httpx.HTTPError as e:
        biz.warning("⚠️ 切换到轮询模式时网络错误，将在下次循环重试", stage="tg_polling", err=type(e).__name__, impact="non_fatal")
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 切换轮询模式失败：deleteWebhook 调用过程中发生异常。"
            "可能原因：配置读取失败或参数格式错误。"
            "影响：可能同时存在 Webhook 和轮询，导致消息重复",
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
            await tg_call_json(
                "setMyCommands",
                token=token,
                json_payload={
                    "commands": _build_commands_private(),
                    "scope": {"type": "all_private_chats"},
                },
            )
            await tg_call_json(
                "setMyCommands",
                token=token,
                json_payload={
                    "commands": _build_commands_group(),
                    "scope": {"type": "all_group_chats"},
                },
            )
            _COMMANDS_SYNCED_FOR_TOKEN = token
            biz.ok("✅ Telegram 机器人命令菜单已同步，用户可以在聊天框中看到 /start、/help 等命令提示")
        except httpx.HTTPError as e:
            biz.warning("⚠️ 同步机器人命令菜单时网络错误，菜单可能不显示", stage="tg_polling", err=type(e).__name__, impact="menu_may_missing")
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



async def run_polling(stop_event: asyncio.Event) -> None:
    """Main polling loop (robust).

    - Stores offset in sqlite kv_cache.
    - Long-polls getUpdates with timeout.
    - Processes each update through tg_bot.service.process_update.

    NOTE:
    - This task stays alive even if TG_BOT_TOKEN is missing or inbound is disabled,
      so toggling settings at runtime won't require a process restart.
    """
    # Offset MUST be scoped to bot token; we store it in sqlite kv_cache (thread-safe, WAL).
    store: Optional[OffsetStore] = None
    offset: int = 0

    backoff = 0.5
    processed_since_save = 0

    # update_id -> consecutive failure count (prevents stuck polling on a bad update)
    fail_count_by_update_id: Dict[int, int] = {}

    last_active: bool = False
    last_token: str = ""

    biz.detail("开始启动 Telegram 消息轮询服务", stage="tg_polling", 初始偏移量=offset)

    while not stop_event.is_set():
        s = get_settings()
        token = str(getattr(s, "TG_BOT_TOKEN", "") or "").strip()
        enabled = bool(getattr(s, "TG_BOT_INBOUND_ENABLED", False))
        mode = str(getattr(s, "TG_BOT_MODE", "polling") or "polling").strip().lower()

        # Idle until settings are ready.
        if not token or not enabled or mode != "polling":
            if last_active:
                reason = []
                if not token:
                    reason.append("未配置 TG_BOT_TOKEN")
                if not enabled:
                    reason.append("TG_BOT_INBOUND_ENABLED=false")
                if mode != "polling":
                    reason.append(f"模式={mode}")
                biz.detail("Telegram 轮询服务进入空闲状态", stage="tg_polling", 原因=",".join(reason))
                last_active = False
            # Avoid hot-looping when config is intentionally disabled/missing.
            if not token:
                await asyncio.sleep(30.0)
            elif not enabled:
                await asyncio.sleep(10.0)
            else:
                await asyncio.sleep(10.0)
            continue

        # Transition idle -> active (or token switched)
        if (not last_active) or (token != last_token):
            last_token = token

            # Switch offset store when token changes (isolation between bots).
            store = OffsetStore(token)
            try:
                offset = await store.load()
            except Exception:
                biz.detail(
                    "ℹ️ 异步加载轮询偏移量失败：无法在线程中执行加载操作。"
                    "可能原因：线程池资源不足或存储访问异常。"
                    "影响：将从偏移量 0 开始，可能重复处理旧消息",
                )
                offset = 0
            processed_since_save = 0
            try:
                fail_count_by_update_id.clear()
            except RuntimeError as e:
                biz.detail(
                    "ℹ️ 清理失败计数字典失败：无法重置更新失败计数器。"
                    "可能原因：字典正在被其他协程迭代。"
                    "影响：可能保留旧的失败计数，不影响功能",
                    错误=str(e),
                )
                pass
            biz.detail("加载轮询偏移量", stage="tg_polling", 偏移量=offset)
            try:
                await ensure_polling_mode(token=token)
            except httpx.HTTPError as e:
                biz.warning("⚠️ 切换到轮询模式时网络错误，将在下次循环重试", stage="tg_polling", err=type(e).__name__)
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 切换轮询模式失败：ensure_polling_mode 调用过程中发生异常。"
                    "可能原因：配置读取失败或参数格式错误。"
                    "影响：可能同时存在 Webhook 和轮询",
                    错误=str(e),
                )
            try:
                await ensure_bot_commands(token)
            except httpx.HTTPError as e:
                biz.warning("⚠️ 同步机器人命令菜单时网络错误", stage="tg_polling", err=type(e).__name__)
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 同步机器人命令菜单失败：ensure_bot_commands 调用过程中发生异常。"
                    "可能原因：命令列表格式错误或配置读取失败。"
                    "影响：用户可能看不到命令提示",
                    错误=str(e),
                )

            biz.ok("✅ Telegram 消息轮询服务启动完成，开始监听新消息", 偏移量=offset)
            last_active = True
            backoff = 0.5

        poll_timeout = int(getattr(s, "TG_BOT_POLL_TIMEOUT", 25) or 25)
        poll_timeout = max(5, min(60, poll_timeout))

        try:
            updates = await tg_get_updates(token, offset=offset, timeout=poll_timeout)
            if stop_event.is_set():
                break

            if not updates:
                processed_since_save = 0
                continue

            # process sequentially to preserve ordering
            for upd in updates:
                if stop_event.is_set():
                    break
                if not isinstance(upd, dict):
                    continue
                uid = 0
                try:
                    uid = int(upd.get('update_id') or 0)
                except (ValueError, TypeError, AttributeError) as e:
                    biz.detail(
                        "ℹ️ 解析更新 ID 失败：无法从 Telegram 更新中提取 update_id。"
                        "可能原因：更新格式异常或字段缺失。"
                        "影响：该更新将被跳过",
                        错误=str(e),
                    )
                    uid = 0
                if uid <= 0:
                    continue

                try:
                    await process_update(upd)
                    # success -> advance offset
                    fail_count_by_update_id.pop(uid, None)
                    offset = max(offset, uid + 1)
                    processed_since_save += 1
                    continue
                except httpx.HTTPError as e:
                    # Retryable network-ish errors: retry a few times without advancing offset
                    cnt = int(fail_count_by_update_id.get(uid, 0)) + 1
                    fail_count_by_update_id[uid] = cnt
                    if len(fail_count_by_update_id) > 500:
                        fail_count_by_update_id.clear()
                    biz.warning(f"⚠️ 处理 Telegram 消息时遇到临时错误（第 {cnt} 次），将自动重试", 消息ID=uid, 错误=type(e).__name__)
                    if cnt < 3:
                        # do not advance offset; break to re-poll this update later
                        break
                    trace = traceback.format_exc()
                    err = f'{type(e).__name__}: {e}'
                except Exception as e:
                    trace = traceback.format_exc()
                    err = f'{type(e).__name__}: {e}'

                # Non-retryable (or retried out): record + notify, then advance offset
                try:
                    await asyncio.to_thread(_tgdb_init)
                    chat_id = _extract_chat_id_from_update(upd)
                    await asyncio.to_thread(record_failed_update, uid, chat_id, error=err, payload=upd, trace=trace)
                except Exception:
                    biz.detail(
                        "ℹ️ 记录失败更新失败：无法将处理失败的消息保存到数据库。"
                        "可能原因：数据库连接失败或磁盘空间不足。"
                        "影响：该失败记录将丢失，无法后续排查",
                    )

                try:
                    chat_id = _extract_chat_id_from_update(upd)
                    if chat_id is not None:
                        await tg_send_message_with_token(chat_id, '⚠️ 处理失败：内部错误（已记录日志）', token=token)
                except Exception:
                    biz.detail(
                        "ℹ️ 发送错误通知失败：无法向用户发送处理失败的提示消息。"
                        "可能原因：网络连接问题或 Telegram API 限流。"
                        "影响：用户可能不知道消息处理失败",
                    )

                offset = max(offset, uid + 1)
                processed_since_save += 1

            if processed_since_save >= 1 and store is not None:
                await store.save(offset)
                processed_since_save = 0

            # Best-effort purge expired kv_cache entries (shared store)
            try:
                await get_kv_store_async().purge_expired(max_delete=200)
            except (KeyError, ValueError, TypeError, OSError) as e:
                biz.detail(
                    "ℹ️ 清理过期缓存失败：无法删除 KV 存储中的过期条目。"
                    "可能原因：存储访问异常或并发冲突。"
                    "影响：过期数据可能占用额外存储空间",
                    错误=str(e),
                )
                pass

            # Periodic dead-letter cleanup (throttled inside storage)
            try:
                await asyncio.to_thread(purge_failed_updates_throttled, max_age_days=30, max_rows=5000, interval_sec=3600)
            except (KeyError, ValueError, TypeError, OSError) as e:
                biz.detail(
                    "ℹ️ 清理失败更新记录失败：无法删除过期的失败更新记录。"
                    "可能原因：数据库访问异常或并发冲突。"
                    "影响：旧的失败记录可能占用额外存储空间",
                    错误=str(e),
                )
                pass

            backoff = 0.5

        except asyncio.CancelledError:
            break
        except httpx.ReadTimeout:
            # Normal for long-polling under some networks; just continue.
            await asyncio.sleep(0.2)
            continue
        except (httpx.ConnectTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            await asyncio.sleep(min(backoff, 10.0) + random.random())
            backoff = min(backoff * 1.5, 20.0)
            continue
        except Exception:
            biz.fail("❌ Telegram 轮询循环异常，将自动退避重试", stage="tg_polling", backoff=backoff, exc_info=True)
            await asyncio.sleep(min(backoff, 20.0) + random.random())
            backoff = min(backoff * 2.0, 25.0)

    # final save
    if store is not None:
        try:
            await store.save(offset)
        except Exception:
            biz.detail(
                "ℹ️ 最终保存轮询偏移量失败：关闭时无法保存当前处理位置。"
                "可能原因：存储不可用或线程池已关闭。"
                "影响：下次启动可能重复处理部分消息",
            )

    biz.ok("✅ Telegram 消息轮询服务已停止", 偏移量=offset)
