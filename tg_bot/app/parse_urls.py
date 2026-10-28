from __future__ import annotations

import asyncio
import inspect
import re
from dataclasses import asdict
from importlib import import_module
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from core.http import async_request_with_retry, get_http_client
from core.log_helper import log_helper
from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)

EXCEPTION_POLICY = (
    "URL 解析入口=degrade-with-log",
    "telegra helper=degrade-with-log",
    "share normalize=degrade-with-log",
)


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tg_bot.app.parse_urls.")
    return f"{owner}:{reason}"


@log_helper
def _warn_parse_urls(
    message: str,
    *,
    site: str,
    reason: str,
    exception_policy: str,
    exc: BaseException | None = None,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    if exc is not None and exc_info is False:
        exc_info = True
    owner_reason = _owner_reason(site, reason)
    from core.exceptions import build_degraded_context

    biz.warn_once(
        message,
        key=f"tg_bot.app.parse_urls:{owner_reason}",
        site=site,
        reason=owner_reason,
        exception_policy=exception_policy,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=owner_reason,
                recovered_by="tg_bot.app.parse_urls.warn_once",
                impact_scope="url_parse_entry",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


def _url_patterns_module():
    return import_module("tg_bot.common.url_patterns")


def extract_hdhive_url(*args: Any, **kwargs: Any) -> Any:
    return _url_patterns_module().extract_hdhive_url(*args, **kwargs)


def _parser_share_module():
    return import_module("tg_bot.common.parser_share")


def _parser_cloud115_module():
    return import_module("tg_bot.common.parser_cloud115")


def extract_cloud115_offline_urls(*args: Any, **kwargs: Any) -> Any:
    return _parser_cloud115_module().extract_cloud115_offline_urls(*args, **kwargs)


def _parser_urls_module():
    return import_module("tg_bot.common.parser_urls")


def _url_classifier_module():
    try:
        return import_module("tg_bot.common.url_classifier")
    except ModuleNotFoundError:
        return None


def _extract_http_urls_with_context(*args: Any, **kwargs: Any) -> Any:
    return _parser_urls_module()._extract_http_urls_with_context(*args, **kwargs)


def resolve_page_share_urls(*args: Any, **kwargs: Any) -> Any:
    return _parser_share_module().resolve_page_share_urls(*args, **kwargs)


def normalize_share_url_set(*args: Any, **kwargs: Any) -> Any:
    return _parser_share_module().normalize_share_url_set(*args, **kwargs)


def _classify_http_urls(http_ctx: list[tuple[str, str]]):
    module = _url_classifier_module()
    if module is not None and hasattr(module, "classify_http_urls"):
        return module.classify_http_urls(http_ctx, hdhive_extractor=extract_hdhive_url)

    hdhive_urls: list[str] = []
    for url, _ctx in http_ctx:
        ex = extract_hdhive_url(url)
        if ex and ex not in hdhive_urls:
            hdhive_urls.append(ex)
    return SimpleNamespace(hdhive_urls=hdhive_urls, http_other_urls=[], http_other_ctx={})


_TELEGRA_SITE = "tg_bot.app.parse_urls._resolve_telegra_share_urls"


def _new_telegra_stats() -> Dict[str, int]:
    return {
        "total": 0,
        "ok": 0,
        "no_share": 0,
        "has_offline": 0,
        "offline_urls": 0,
        "forbidden": 0,
        "rate_limited": 0,
        "timeout": 0,
        "http_error": 0,
        "error": 0,
        "client_error": 0,
        "suspect_offline": 0,
    }


def _html_to_text(html: str) -> str:
    import html as _html

    text = str(html or "")
    try:
        text = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", text)
        text = re.sub(r"(?i)</\s*p\s*>", "\n", text)
        text = re.sub(r"(?i)<\s*wbr\s*/?\s*>", "", text)
        text = re.sub(r"(?is)<[^>]{1,500}>", " ", text)
        return _html.unescape(text)
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]HTML 转文本失败：无法将 HTML 内容转换为纯文本。"
            "可能原因：正则表达式错误、HTML 反转义失败、或文本编码异常。"
            "影响：使用原始 HTML 内容继续处理,可能包含 HTML 标签",
            site=f"{_TELEGRA_SITE}.html_to_text",
            reason="html_to_text_failed",
            exception_policy="best-effort",
            exc=exc,
        )
        return text


async def _get_telegra_client(stats: Dict[str, int]) -> Any | None:
    try:
        return await get_http_client()
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]获取 HTTP 客户端失败：无法创建或获取 HTTP 客户端实例。"
            "可能原因：HTTP 客户端初始化失败、网络配置错误、或资源不足。"
            "影响：无法访问该 Telegraph 页面,跳过处理",
            site=f"{_TELEGRA_SITE}.get_http_client",
            reason="telegra_http_client_failed",
            exception_policy="degrade-with-log",
            exc=exc,
        )
        stats["client_error"] += 1
        return None


async def _fetch_telegra_response(url: str, stats: Dict[str, int]) -> Any | None:
    client = await _get_telegra_client(stats)
    if client is None:
        return None
    timeout = float(getattr(get_settings(), "TELEGRA_TIMEOUT", 6.0) or 6.0)
    try:
        return await async_request_with_retry(client, "GET", url, params={}, timeout=timeout, max_attempts=2, backoff=(0.0, 0.5))
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]请求 Telegraph 页面失败：无法拉取页面内容。影响：该页面会被跳过。",
            site=f"{_TELEGRA_SITE}.fetch_telegra_page",
            reason="telegra_page_fetch_failed",
            exception_policy="degrade-with-log",
            exc=exc,
        )
        stats["timeout" if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) else "error"] += 1
        return None


def _telegra_status_code(resp: Any) -> int:
    try:
        return int(getattr(resp, "status_code", 0) or 0)
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]获取响应状态码失败：无法从 HTTP 响应中提取状态码。"
            "可能原因：响应对象结构异常、属性访问失败、或数据类型转换错误。"
            "影响：将状态码视为 0,该页面会被跳过",
            site=f"{_TELEGRA_SITE}.read_status_code",
            reason="telegra_status_code_failed",
            exception_policy="degrade-with-log",
            exc=exc,
        )
        return 0


def _record_non_ok_status(code: int, stats: Dict[str, int]) -> None:
    if code == 403:
        stats["forbidden"] += 1
    elif code == 429:
        stats["rate_limited"] += 1
    else:
        stats["http_error"] += 1


def _telegra_response_text(resp: Any) -> str:
    try:
        return getattr(resp, "text", "") or ""
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]获取响应文本失败：无法从 HTTP 响应中提取文本内容。"
            "可能原因：响应对象结构异常、文本编码错误、或属性访问失败。"
            "影响：使用空字符串继续处理,无法提取任何链接",
            site=f"{_TELEGRA_SITE}.read_response_text",
            reason="telegra_response_text_failed",
            exception_policy="degrade-with-log",
            exc=exc,
        )
        return ""


def _append_unique(target: list[str], values: list[str]) -> None:
    for value in values:
        if value and value not in target:
            target.append(value)


def _extract_hdhive_links(*, html: str, plain_text: str, out_hdhive: list[str]) -> None:
    try:
        classified_items = (
            _classify_http_urls(list(_extract_http_urls_with_context(plain_text) or [])),
            _classify_http_urls(list(_extract_http_urls_with_context(html) or [])),
        )
        for classified in classified_items:
            _append_unique(out_hdhive, list(getattr(classified, "hdhive_urls", []) or []))
    except Exception as exc:
        _warn_parse_urls(
            "⚠️ [URL解析]提取 HDHive 链接失败：无法从 telegra 页面内容中识别 HDHive 链接。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：HTML/文本格式异常、URL 提取器失败、或 HDHive 匹配规则错误。影响：该页面中的 HDHive 链接可能无法被识别",
            site=f"{_TELEGRA_SITE}.extract_hdhive",
            reason="hdhive_extract_failed",
            exception_policy="best-effort",
            exc=exc,
            stage="telegra_parse",
        )


def _resolve_page_share_urls_safe(*, html: str, plain_text: str) -> list[str]:
    try:
        return list(resolve_page_share_urls(html=html, plain_text=plain_text) or [])
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]解析页面分享链接失败：无法从 telegra 页面内容中生成规范化分享链接集合。"
            "可能原因：分享解析 helper 异常、页面内容格式异常、或链接规范化失败。影响：该页面的分享链接无法被识别,返回空列表",
            site=f"{_TELEGRA_SITE}.resolve_page_share_urls",
            reason="page_share_url_resolve_failed",
            exception_policy="degrade-with-log",
            exc=exc,
        )
        return []


def _extract_offline_urls_safe(plain_text: str) -> list[str]:
    try:
        return list(extract_cloud115_offline_urls(plain_text) or [])
    except Exception as exc:
        _warn_parse_urls(
            "ℹ️ [URL解析]提取离线 URL 失败：无法从页面文本中提取离线下载链接。"
            "可能原因：文本格式异常、正则表达式匹配失败、或链接被 HTML 标签拆分。影响：离线下载链接无法被识别,用户需要手动复制链接",
            site=f"{_TELEGRA_SITE}.extract_offline_urls",
            reason="offline_url_extract_failed",
            exception_policy="best-effort",
            exc=exc,
        )
        return []


def _record_offline_urls(*, offline_urls: list[str], plain_text: str, out_offline: list[str], stats: Dict[str, int]) -> None:
    if offline_urls:
        stats["has_offline"] += 1
        stats["offline_urls"] += len(offline_urls)
        _append_unique(out_offline, offline_urls)
    elif re.search(r"(?i)\b(ed2k|magnet:|thunder:|ftp://|http://|https://)\b", plain_text or ""):
        stats["suspect_offline"] += 1


async def _process_one(u: str, *, out: list[str], out_offline: list[str], out_hdhive: list[str], stats: Dict[str, int]) -> None:
    url = str(u or "").strip()
    if not url:
        return
    stats["total"] += 1
    resp = await _fetch_telegra_response(url, stats)
    if resp is None:
        return
    try:
        code = _telegra_status_code(resp)
        if code != 200:
            _record_non_ok_status(code, stats)
            return
        html = _telegra_response_text(resp)
        plain_text = _html_to_text(html)
        _extract_hdhive_links(html=html, plain_text=plain_text, out_hdhive=out_hdhive)
        share_urls = _resolve_page_share_urls_safe(html=html, plain_text=plain_text)
        _record_offline_urls(
            offline_urls=_extract_offline_urls_safe(plain_text),
            plain_text=plain_text,
            out_offline=out_offline,
            stats=stats,
        )
        if not share_urls:
            stats["no_share"] += 1
            return
        stats["ok"] += 1
        _append_unique(out, share_urls)
    finally:
        close = getattr(resp, "aclose", None)
        if callable(close):
            try:
                maybe_awaitable = close()
                if inspect.isawaitable(maybe_awaitable):
                    await maybe_awaitable
            except Exception as exc:
                _warn_parse_urls(
                    "ℹ️ [URL解析]关闭 Telegraph 响应失败：已忽略。",
                    site=f"{_TELEGRA_SITE}.close_response",
                    reason="telegra_response_close_failed",
                    exception_policy="best-effort",
                    exc=exc,
                )


def _warn_telegra_gather_exception(exc: Exception) -> None:
    _warn_parse_urls(
        f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(exc).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        site=f"{_TELEGRA_SITE}.gather_task",
        reason="telegra_task_failed",
        exception_policy="degrade-with-log",
        exc=exc,
        错误=str(exc),
    )
    _warn_parse_urls(
        "ℹ️ [URL解析]并行处理 telegra 页面失败：子任务返回异常。可能原因：网络错误/超时/解析异常。影响：该页面可能无法解析出分享/离线链接",
        site=f"{_TELEGRA_SITE}.gather_task_detail",
        reason="telegra_task_returned_exception",
        exception_policy="degrade-with-log",
        exc=exc,
        error_type=type(exc).__name__,
    )


async def _resolve_telegra_share_urls(urls: List[str]) -> tuple[List[str], List[str], List[str], Dict[str, int]]:
    """Resolve telegra.ph entries into 115 share URLs / offline links / HDHive links."""
    out: list[str] = []
    out_offline: list[str] = []
    out_hdhive: list[str] = []
    stats = _new_telegra_stats()
    results = await asyncio.gather(
        *[_process_one(url, out=out, out_offline=out_offline, out_hdhive=out_hdhive, stats=stats) for url in (urls or [])],
        return_exceptions=True,
    )
    errors = [result for result in results if isinstance(result, Exception)]
    for error in errors:
        _warn_telegra_gather_exception(error)
    if errors:
        stats["error"] = int(stats.get("error", 0) or 0) + len(errors)
    return out, out_offline, out_hdhive, stats


def format_telegra_failure_tip(stats: Dict[str, int], total: int, ok_n: int) -> str:
    parts: list[str] = []
    n_no = int(stats.get("no_share", 0) or 0)
    n_403 = int(stats.get("forbidden", 0) or 0)
    n_429 = int(stats.get("rate_limited", 0) or 0)
    n_to = int(stats.get("timeout", 0) or 0)
    n_he = int(stats.get("http_error", 0) or 0)
    n_ce = int(stats.get("client_error", 0) or 0)
    n_er = int(stats.get("error", 0) or 0)
    n_sus = int(stats.get("suspect_offline", 0) or 0)

    if n_no:
        parts.append(f"• 200但无分享：{n_no}（页面里未找到 115 分享链接）")
    if n_403:
        parts.append(f"• 403：{n_403}（可能被拒绝/需要验证/地区限制）")
    if n_429:
        parts.append(f"• 429：{n_429}（触发限流，稍后再试）")
    if n_to:
        parts.append(f"• 超时：{n_to}（网络不稳或 telegra 响应慢）")
    if n_he:
        parts.append(f"• HTTP异常：{n_he}（非200状态码）")
    if n_ce:
        parts.append(f"• 客户端异常：{n_ce}（HTTP客户端不可用）")
    if n_er:
        parts.append(f"• 其他错误：{n_er}")

    n_off_total = int(stats.get("offline_urls", 0) or 0)
    n_off_pages = int(stats.get("has_offline", 0) or 0)

    if ok_n <= 0 and n_off_total > 0:
        head = f"✅ telegra 未找到 115 分享，但解析到离线链接：{n_off_total}（来自 {n_off_pages} 页）。"
    elif ok_n <= 0 and n_sus > 0 and n_off_total <= 0:
        head = f"⚠️ telegra 未找到 115 分享，且有 {n_sus} 页疑似包含离线链接但解析失败。"
        parts.append("• 可能原因：链接被 <br>/<wbr> 拆行、或缺少 ed2k 结尾 '|/'")
        parts.append("• 建议：打开 telegra 页面复制『原始链接』，或把直达链接单独发给机器人")
    else:
        head = "⚠️ telegra 未解析到 115 分享：" if ok_n <= 0 else f"⚠️ telegra 有 {total - ok_n}/{total} 条未解析："

    if not parts:
        return head
    return head + "\n" + "\n".join(parts[:8])


async def resolve_telegra_and_normalize_url_sets(
    *,
    share_urls: List[str],
    telegra_urls: List[str],
    offline_urls: List[str],
) -> tuple[List[str], List[str], List[str], Optional[str]]:
    """Resolve telegra URLs and merge into share/offline/hdhive URL sets.

    Returns (share_urls, offline_urls, hdhive_urls, tip_text).
    """
    tip = None
    hdhive_urls: List[str] = []
    share_urls_normalized = False
    if telegra_urls:
        resolved, resolved_offline, resolved_hdhive, stats = await _resolve_telegra_share_urls(list(telegra_urls))
        raw_share_urls = list(share_urls or []) + list(resolved or [])
        try:
            share_urls = normalize_share_url_set(raw_share_urls)
        except Exception as exc:
            _warn_parse_urls(
                "⚠️ [URL解析]规范化分享 URL 集合失败：已回退为原始顺序去重结果。建议：检查 parser_share.normalize_share_url_set。",
                site="tg_bot.app.parse_urls.resolve_telegra_and_normalize_url_sets.normalize_share_url_set",
                reason="share_url_normalize_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            share_urls = list(dict.fromkeys(str(u).strip() for u in raw_share_urls if str(u).strip()))
            share_urls_normalized = True
        for u in resolved_offline or []:
            if u and u not in offline_urls:
                offline_urls.append(u)
        for u in resolved_hdhive or []:
            if u and u not in hdhive_urls:
                hdhive_urls.append(u)

        fail_total = 0
        try:
            fail_total = int(stats.get("total", 0) or 0) - int(stats.get("ok", 0) or 0)
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]计算失败数量失败：无法统计 Telegraph 页面解析失败的数量。"
                "可能原因：统计数据结构异常、数值类型转换错误、或字典键缺失。"
                "影响：失败提示信息可能不准确,但不影响链接解析结果",
                site="tg_bot.app.parse_urls.resolve_telegra_and_normalize_url_sets.count_failures",
                reason="telegra_failure_count_failed",
                exception_policy="best-effort",
                exc=exc,
            )
            fail_total = 0
        if fail_total:
            tip = format_telegra_failure_tip(
                stats,
                int(stats.get("total", len(telegra_urls)) or len(telegra_urls)),
                int(stats.get("ok", 0) or 0),
            )

    if not share_urls_normalized:
        try:
            share_urls = normalize_share_url_set(list(share_urls or []))
        except Exception as exc:
            _warn_parse_urls(
                "⚠️ [URL解析]规范化最终分享 URL 集合失败：已回退为原始顺序去重结果。建议：检查 parser_share.normalize_share_url_set。",
                site="tg_bot.app.parse_urls.resolve_telegra_and_normalize_url_sets.normalize_final_share_url_set",
                reason="final_share_url_normalize_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            share_urls = list(dict.fromkeys(str(u).strip() for u in (share_urls or []) if str(u).strip()))
    return share_urls, offline_urls, hdhive_urls, tip
