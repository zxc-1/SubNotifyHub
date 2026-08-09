"""Cloud115 offline submit flow.

Responsibilities:
- offline URL dedup logic
- submit tasks to Cloud115
- compose receipt messages

This module keeps the public entrypoint stable while delegating the heavy
lifting to focused internal helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from typing import List, Optional

from core.logging import get_biz_logger
from tg_bot.common.outmsg import TgOutMessage

from .flow_types import Cloud115OfflineCommand
from .offline_prepare import normalize_offline_urls, prepare_offline_command
from .offline_receipts import build_offline_receipts
from .offline_submit_flow import maybe_poll_submit_confirmation, resolve_target_directory, submit_filtered_urls
from .persistence import _current_dir_label

biz = get_biz_logger(__name__)


def _offline_dedup_flow_module():
    return import_module("tg_bot.features.cloud115.offline_dedup_flow")


def _dup_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.C115_DUP)


def _copy_cb_prefix():
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.C115_COPY)


def _submit_result(
    messages: List[TgOutMessage],
    error_code: Optional[str],
    *,
    terminal: bool = True,
):
    try:
        result_cls = import_module("tg_bot.features.cloud115.flow_types").Cloud115OfflineSubmitResult
    except (AttributeError, ImportError):  # pragma: no cover - compatibility for legacy direct-submodule fakes

        @dataclass(slots=True)
        class _FallbackCloud115OfflineSubmitResult:
            messages: list[TgOutMessage]
            error_code: str | None
            terminal: bool = True

        result_cls = _FallbackCloud115OfflineSubmitResult
    return result_cls(messages=list(messages or []), error_code=error_code, terminal=terminal)


def _terminal_submit_error_code(state) -> Optional[str]:
    failed = list(getattr(state, "failed", []) or [])
    if not failed:
        return None
    succeeded = list(getattr(state, "succeeded", []) or [])
    return "partial_failure" if succeeded else "submit_failed"


async def handle_cloud115_offline(
    chat_id: int,
    urls: List[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
) -> List[TgOutMessage]:
    """Create offline tasks in 115 and return user-facing message(s)."""
    result = await handle_cloud115_offline_result(
        chat_id,
        urls,
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )
    return list(result.messages)


async def handle_cloud115_offline_result(
    chat_id: int,
    urls: List[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
):
    """Create offline tasks in 115 and return messages plus a terminal status code."""
    command = Cloud115OfflineCommand(
        chat_id=chat_id,
        urls=normalize_offline_urls(urls),
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )
    if not command.urls:
        return _submit_result(
            [TgOutMessage.plain("❌ 未识别到离线链接（magnet/ed2k/http(s)/ftp/thunder/qqdl/flashget）")],
            "invalid_input",
        )

    state, early_msgs = await prepare_offline_command(command)
    if early_msgs is not None:
        return _submit_result(list(early_msgs), None)
    if not state.cookie:
        return _submit_result([TgOutMessage.plain("❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录")], "missing_cookie")

    state.dedup_result = await _offline_dedup_flow_module().apply_dedup(
        urls=command.urls,
        chat_id=command.chat_id,
        user_id=command.user_id,
        label=state.label or _current_dir_label(),
        dup_persistent=state.dup_persistent,
        dup_window_min=state.dup_window_min,
        dup_cb_prefix=_dup_cb_prefix(),
        wp_path_id_override=command.wp_path_id_override,
    )
    dedup_result = state.dedup_result
    if dedup_result and dedup_result.early_msgs:
        return _submit_result(list(dedup_result.early_msgs), None)

    client = None
    try:
        from integrations.cloud115.client import Cloud115Client

        client = Cloud115Client(state.cookie)
        await resolve_target_directory(client, command=command, state=state)
        await submit_filtered_urls(client, command=command, state=state)
        # H5: 持久化去重会在过滤阶段提前 bump seen 计数；对提交失败的链接必须回退，
        # 否则用户重发会被误判为“已提交过”而静默跳过（任务从未进 115 队列却被丢弃）。
        if state.dup_persistent and state.failed:
            failed_urls = [str(url or "") for (url, _reason) in state.failed]
            await _offline_dedup_flow_module().rollback_failed_seen_counts(failed_urls)
        await maybe_poll_submit_confirmation(client, state=state)
        return _submit_result(build_offline_receipts(command, state), _terminal_submit_error_code(state))
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    exc_info=True,
                )


def __getattr__(name: str):
    if name == "offline_dedup_flow":
        return _offline_dedup_flow_module()
    if name == "_DUP_CB_PREFIX":
        return _dup_cb_prefix()
    if name == "COPY_CB_PREFIX":
        return _copy_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"offline_dedup_flow", "_DUP_CB_PREFIX", "COPY_CB_PREFIX"})
