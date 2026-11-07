from __future__ import annotations

import re
from importlib import import_module
from types import ModuleType
from typing import Dict

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client

from .extract import (
    _extract_magnet_btih_with_reason,
    _extract_task_hint_from_resp,
    _offline_key,
    _offline_title_and_brief,
)
from .flow_types import Cloud115OfflineCommand, Cloud115OfflineState
from .offline_submit_poll import poll_confirm
from .persistence import _cloud115_resolve_wp_path_id

biz = get_biz_logger(__name__)


def _resp_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.offline_submit_resp")


async def resolve_target_directory(
    client: Cloud115Client,
    *,
    command: Cloud115OfflineCommand,
    state: Cloud115OfflineState,
) -> None:
    if command.wp_path_id_override is not None:
        try:
            wp_path_id = int(command.wp_path_id_override)
        except (TypeError, ValueError):
            wp_path_id = 0
        if wp_path_id > 0:
            state.wp_path_id = wp_path_id
            state.label = f"单次指定目录 (cid={wp_path_id})"
            return
    try:
        _mode, wp, label = await _cloud115_resolve_wp_path_id(client)
        state.label = label
        try:
            wp_int = int(wp or 0)
        except (TypeError, ValueError) as e:
            biz.detail(
                "ℹ️ [工作路径 ID 转换]失败：无法将解析的工作路径 ID 转换为整数。"
                "可能原因：解析返回了非数字值、None、或其他无效类型。"
                "影响：将使用默认目录 (0)，任务会提交到 115 默认目录",
                input=wp,
                reason=type(e).__name__,
            )
            wp_int = 0
        state.wp_path_id = wp_int if wp_int > 0 else None
    except Exception as e:
        biz.warn_once(
            "cloud115: 解析工作目录失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )
        state.wp_path_id = None
        state.label = "115 默认目录"


# 链接已经交给 115 以后超时：请求可能已经到了 115、任务已经建上，回执不能说成「提交失败」让人重发
# （磁力重发会被回「任务已存在」再报一次失败，HTTP 链接可能建出第二个任务）。
UNCERTAIN_SUBMIT_REASON = "115 没有及时回应，可能已经提交：先到 115 离线列表看看，没有再重发"
_UNCERTAIN_GROUP = "115 没有及时回应（可能已经提交，先到 115 离线列表看看）"
# 请求发出去以后的超时：客户端的总时限（TimeoutError）、SDK 的读 / 写超时。连接超时时请求还没发出去，照常算失败。
_SENT_TIMEOUT_NAMES = frozenset({"ReadTimeout", "WriteTimeout"})


def is_uncertain_submit_error(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or type(exc).__name__ in _SENT_TIMEOUT_NAMES


def _parse_submit_error(exc: Exception) -> str:
    if is_uncertain_submit_error(exc):
        return UNCERTAIN_SUBMIT_REASON
    reason = ""
    try:
        if isinstance(exc, OSError) and len(getattr(exc, "args", [])) >= 2 and isinstance(exc.args[1], dict):
            payload = exc.args[1]
            reason = str(payload.get("message") or payload.get("msg") or payload.get("error") or payload.get("state") or "").strip()
        if not reason:
            reason = str(exc).strip()
    except (AttributeError, KeyError, TypeError) as parse_err:
        biz.detail(
            "ℹ️ [错误信息解析]失败：无法从异常对象中提取详细错误信息。"
            "可能原因：异常对象结构异常、缺少预期字段、或类型不匹配。"
            "影响：将使用异常的字符串表示作为错误原因",
            reason=type(parse_err).__name__,
        )
        reason = str(exc).strip()
    if "错误的链接" in reason:
        return "错误的链接（可能被 TG 换行/空格打断，建议重新复制发送）"
    if "cookie" in reason.lower() or "login" in reason.lower() or "重新登录" in reason:
        return "登录已失效（请先 /115login 刷新）"
    if len(reason) > 90:
        return reason[:88] + "…"
    return reason or "失败"


def _build_success_item(*, url: str, submit_url: str, key: str, title: str, brief: str, task_hint: str) -> Dict[str, str]:
    return {
        "url": url,
        "submit_url": submit_url,
        "key": key,
        "title": title,
        "brief": brief,
        "task_hint": task_hint,
    }


def canonical_submit_url(url: str) -> tuple[str, str, str]:
    """交给 115 的链接和去重键：磁力只留 btih（tr / dn 等参数和 TG 拆出来的空格都去掉）。

    返回 (提交用的链接, 去重键, 错误)；错误不为空时这条链接不能提交（错误已写成回执里的原因）。
    重复确认的「仍然提交」也用它，和正常提交交给 115 的是同一个链接。
    """
    original_url = str(url or "").strip()
    if original_url.lower().startswith("magnet"):
        btih, reason = _extract_magnet_btih_with_reason(original_url)
        if not btih:
            return "", "", f"错误的链接（{reason}）"
        return f"magnet:?xt=urn:btih:{btih}", f"magnet:{btih.lower()}", ""
    return original_url, _offline_key(original_url), ""


async def submit_filtered_urls(
    client: Cloud115Client,
    *,
    command: Cloud115OfflineCommand,
    state: Cloud115OfflineState,
) -> None:
    dedup_result = state.dedup_result
    filtered = list((dedup_result.filtered if dedup_result else []) or [])
    for url in filtered:
        original_url = str(url or "").strip()
        if not original_url:
            continue
        submit_url, key, bad_link = canonical_submit_url(original_url)
        if bad_link:
            state.failed.append((original_url, bad_link))
            continue
        try:
            response = await client.add_offline_url(submit_url, wp_path_id=state.wp_path_id)
            task_hint = _extract_task_hint_from_resp(response)
            title, brief = _offline_title_and_brief(original_url)
            response_title = _resp_module().extract_title_from_resp(response) or title
            normalized_title = (response_title or "").strip() or (brief or "").strip() or "link"
            state.succeeded.append(
                _build_success_item(
                    url=original_url,
                    submit_url=submit_url,
                    key=key,
                    title=normalized_title,
                    brief=brief,
                    task_hint=task_hint,
                )
            )
        except Exception as e:
            state.failed.append((original_url, _parse_submit_error(e)))


async def maybe_poll_submit_confirmation(client: Cloud115Client, *, state: Cloud115OfflineState) -> None:
    if not state.poll_on_submit:
        state.confirm_msg = ""
        return
    try:
        state.confirm_msg = await poll_confirm(client, succeeded=state.succeeded)
    except Exception:
        biz.warn(
            "⚠️ 离线队列确认失败：未能从 115 读取离线任务列表，回执将不显示队列确认信息。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：网络抖动、115 接口临时不可用、或登录已失效。"
            "建议：可稍后发送 /queue 查看离线队列，或先 /115login 刷新登录。",
            功能="离线队列确认",
        )
        state.confirm_msg = ""


def magnet_btih_snippet(url: str) -> str:
    low = (url or "").lower()
    if "btih" not in low:
        return "magnet"
    match = re.search(r"(?i)btih\s*[:：]\s*([^&\s]+)", url)
    if not match:
        match = re.search(r"(?i)xt=urn:btih:([^&\s]+)", url)
    if not match:
        return "magnet"
    raw = match.group(1)
    clean = re.sub(r"[\s+]+", "", raw or "")
    if not clean:
        return "magnet"
    if len(clean) <= 16:
        return f"btih:{clean}"
    return f"btih:{clean[:8]}…{clean[-8:]}"


def failed_reason_group(reason: str) -> tuple[str, str]:
    normalized = (reason or "").strip()
    if normalized == UNCERTAIN_SUBMIT_REASON:
        return _UNCERTAIN_GROUP, "可能已经提交"
    lowered = normalized.lower()
    if ("btih" in lowered and "长度" in normalized) or ("长度异常" in normalized):
        return "BTIH 长度不对（应为 40HEX 或 32Base32）", normalized
    if "btih" in lowered and ("非法字符" in normalized or "含非法" in normalized):
        return "BTIH 含非法字符（不是 HEX/Base32）", normalized
    if "btih" in lowered and ("未找到" in normalized or "为空" in normalized or "缺" in normalized):
        return "缺少 BTIH", normalized
    return "其他错误", normalized
