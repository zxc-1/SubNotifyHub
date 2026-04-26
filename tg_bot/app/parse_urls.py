from __future__ import annotations

import asyncio
import re
from dataclasses import asdict
from importlib import import_module
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from core.http import async_request_with_retry, get_http_client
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


async def _resolve_telegra_share_urls(urls: List[str]) -> tuple[List[str], List[str], List[str], Dict[str, int]]:
    """Resolve telegra.ph entries into 115 share URLs / offline links / HDHive links.

    Returns: (share_urls, offline_urls, hdhive_urls, stats)

    NOTE: keep this function crash-free; callers decide how to message users.
    """
    out: List[str] = []
    out_offline: List[str] = []
    out_hdhive: List[str] = []
    stats: Dict[str, int] = {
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

        s = str(html or "")
        try:
            s = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", s)
            s = re.sub(r"(?i)</\s*p\s*>", "\n", s)
            s = re.sub(r"(?i)<\s*wbr\s*/?\s*>", "", s)
            s = re.sub(r"(?is)<[^>]{1,500}>", " ", s)
            s = _html.unescape(s)
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]HTML 转文本失败：无法将 HTML 内容转换为纯文本。"
                "可能原因：正则表达式错误、HTML 反转义失败、或文本编码异常。"
                "影响：使用原始 HTML 内容继续处理,可能包含 HTML 标签",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.html_to_text",
                reason="html_to_text_failed",
                exception_policy="best-effort",
                exc=exc,
            )
            pass
        return s

    async def _process_one(u: str) -> None:
        nonlocal out, out_offline, out_hdhive
        u = str(u or "").strip()
        if not u:
            return
        stats["total"] += 1
        try:
            # get_http_client() is async (creates/returns a shared AsyncClient). Must await.
            client = await get_http_client()
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]获取 HTTP 客户端失败：无法创建或获取 HTTP 客户端实例。"
                "可能原因：HTTP 客户端初始化失败、网络配置错误、或资源不足。"
                "影响：无法访问该 Telegraph 页面,跳过处理",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.get_http_client",
                reason="telegra_http_client_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            stats["client_error"] += 1
            return

        s = get_settings()
        timeout = float(getattr(s, "TELEGRA_TIMEOUT", 6.0) or 6.0)

        try:
            resp = await async_request_with_retry(
                client,
                "GET",
                u,
                params={},
                timeout=timeout,
                max_attempts=2,
                backoff=(0.0, 0.5),
            )
        except Exception as exc:
            is_timeout = isinstance(exc, (TimeoutError, asyncio.TimeoutError))
            _warn_parse_urls(
                "ℹ️ [URL解析]请求 Telegraph 页面失败：无法拉取页面内容。影响：该页面会被跳过。",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.fetch_telegra_page",
                reason="telegra_page_fetch_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            stats["timeout" if is_timeout else "error"] += 1
            return

        try:
            code = int(getattr(resp, "status_code", 0) or 0)
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]获取响应状态码失败：无法从 HTTP 响应中提取状态码。"
                "可能原因：响应对象结构异常、属性访问失败、或数据类型转换错误。"
                "影响：将状态码视为 0,该页面会被跳过",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.read_status_code",
                reason="telegra_status_code_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            code = 0

        if code != 200:
            if code == 403:
                stats["forbidden"] += 1
            elif code == 429:
                stats["rate_limited"] += 1
            else:
                stats["http_error"] += 1
            return

        try:
            html = getattr(resp, "text", "") or ""
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]获取响应文本失败：无法从 HTTP 响应中提取文本内容。"
                "可能原因：响应对象结构异常、文本编码错误、或属性访问失败。"
                "影响：使用空字符串继续处理,无法提取任何链接",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.read_response_text",
                reason="telegra_response_text_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            html = ""

        # Normalize into plain text (also removes <wbr> etc), so extraction works even
        # when URLs are split by HTML tags or formatted in code blocks.
        txt_plain = _html_to_text(html)

        # HDHive extractor: scan both hrefs and plain text.
        # This enables "telegra -> HDHive" routing.
        try:
            for classified in (
                _classify_http_urls(list(_extract_http_urls_with_context(txt_plain) or [])),
                _classify_http_urls(list(_extract_http_urls_with_context(html) or [])),
            ):
                for ex in list(getattr(classified, "hdhive_urls", []) or []):
                    if ex and ex not in out_hdhive:
                        out_hdhive.append(ex)
        except Exception as exc:
            _warn_parse_urls(
                "⚠️ [URL解析]提取 HDHive 链接失败：无法从 telegra 页面内容中识别 HDHive 链接。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "可能原因：HTML/文本格式异常、URL 提取器失败、或 HDHive 匹配规则错误。"
                "影响：该页面中的 HDHive 链接可能无法被识别",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.extract_hdhive",
                reason="hdhive_extract_failed",
                exception_policy="best-effort",
                exc=exc,
                stage="telegra_parse",
            )

        try:
            share_urls = list(resolve_page_share_urls(html=html, plain_text=txt_plain) or [])
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]解析页面分享链接失败：无法从 telegra 页面内容中生成规范化分享链接集合。"
                "可能原因：分享解析 helper 异常、页面内容格式异常、或链接规范化失败。"
                "影响：该页面的分享链接无法被识别,返回空列表",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.resolve_page_share_urls",
                reason="page_share_url_resolve_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
            share_urls = []

        # Offline extractor: allow both href links and plain text
        offline_urls: list[str] = []
        try:
            offline_urls = list(extract_cloud115_offline_urls(txt_plain) or [])
        except Exception as exc:
            _warn_parse_urls(
                "ℹ️ [URL解析]提取离线 URL 失败：无法从页面文本中提取离线下载链接。"
                "可能原因：文本格式异常、正则表达式匹配失败、或链接被 HTML 标签拆分。"
                "影响：离线下载链接无法被识别,用户需要手动复制链接",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.extract_offline_urls",
                reason="offline_url_extract_failed",
                exception_policy="best-effort",
                exc=exc,
            )
            offline_urls = []

        if offline_urls:
            stats["has_offline"] += 1
            stats["offline_urls"] += len(offline_urls)
            for x in offline_urls:
                if x and x not in out_offline:
                    out_offline.append(x)
        else:
            # heuristic: page contains protocol hints but extracted none
            if re.search(r"(?i)\b(ed2k|magnet:|thunder:|ftp://|http://|https://)\b", txt_plain or ""):
                stats["suspect_offline"] += 1

        if not share_urls:
            stats["no_share"] += 1
            return
        stats["ok"] += 1
        for x in share_urls:
            if x and x not in out:
                out.append(x)

    res = await asyncio.gather(*[_process_one(u) for u in (urls or [])], return_exceptions=True)
    for _r in res:
        if isinstance(_r, Exception):
            _warn_parse_urls(
                f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(_r).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.gather_task",
                reason="telegra_task_failed",
                exception_policy="degrade-with-log",
                exc=_r,
                错误=str(_r),
            )
    err_n = 0
    for r in res or []:
        if isinstance(r, Exception):
            err_n += 1
            _warn_parse_urls(
                "ℹ️ [URL解析]并行处理 telegra 页面失败：子任务返回异常。可能原因：网络错误/超时/解析异常。影响：该页面可能无法解析出分享/离线链接",
                site="tg_bot.app.parse_urls._resolve_telegra_share_urls.gather_task_detail",
                reason="telegra_task_returned_exception",
                exception_policy="degrade-with-log",
                exc=r,
                error_type=type(r).__name__,
            )
    if err_n:
        stats["error"] = int(stats.get("error", 0) or 0) + int(err_n)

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
