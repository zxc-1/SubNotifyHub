from __future__ import annotations

import asyncio
import re
from importlib import import_module
from typing import Dict, List, Optional

from core.http import async_request_with_retry, get_http_client
from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)


def _url_patterns_module():
    return import_module("tg_bot.common.url_patterns")


def extract_hdhive_url(*args, **kwargs):
    return _url_patterns_module().extract_hdhive_url(*args, **kwargs)


def _parser_module():
    return import_module("tg_bot.common.parser")


def _extract_valid_share_urls(*args, **kwargs):
    return _parser_module()._extract_valid_share_urls(*args, **kwargs)


def _parser_cloud115_module():
    return import_module("tg_bot.common.parser_cloud115")


def extract_cloud115_offline_urls(*args, **kwargs):
    return _parser_cloud115_module().extract_cloud115_offline_urls(*args, **kwargs)


def _parser_urls_module():
    return import_module("tg_bot.common.parser_urls")


def _extract_http_urls_with_context(*args, **kwargs):
    return _parser_urls_module()._extract_http_urls_with_context(*args, **kwargs)


def _dedup_share_urls_prefer_password(urls: List[str]) -> List[str]:
    """Dedup share URLs by share_code, preferring URLs that include password.

    This is a pure helper used by router: keep order stable and prefer the
    URL that contains password if multiple share URLs point to the same code.
    """
    urls = [str(u or "").strip() for u in (urls or []) if str(u or "").strip()]
    if not urls:
        return []
    if len(urls) == 1:
        return list(urls)
    try:
        from integrations.share115 import build_share_url, parse_share_url, pick_share_host_from_url
    except Exception:
        # best-effort fallback
        biz.detail(
            "ℹ️ [URL解析]导入 share115 模块失败：无法加载分享链接解析模块。"
            "可能原因：模块文件缺失、导入路径错误、或模块初始化失败。"
            "影响：使用简单去重逻辑,可能无法正确处理带密码的分享链接",
            exc_info=True,
        )
        out: List[str] = []
        seen: set[str] = set()
        for u in urls:
            if u not in seen:
                seen.add(u)
                out.append(u)
        return out

    def _host_rank(h: str) -> int:
        hh = str(h or "").lower()
        if hh.endswith("115cdn.com"):
            return 3
        if hh.endswith("115.com"):
            return 2
        if hh.endswith("anxia.com"):
            return 1
        return 0

    best: dict[str, dict[str, str]] = {}
    order: List[str] = []
    misc: List[str] = []
    seen_misc: set[str] = set()

    for u in urls:
        sc, rc = parse_share_url(u)
        if sc:
            sc2 = str(sc).strip()
            rc2 = str(rc or "").strip()
            host2 = pick_share_host_from_url(u)
            if sc2 not in best:
                order.append(sc2)
                best[sc2] = {"rc": rc2, "host": host2, "url": build_share_url(sc2, rc2 or None, host2)}
            else:
                cur = best[sc2] or {}
                old_rc = str(cur.get("rc") or "").strip()
                old_host = str(cur.get("host") or "").strip() or "115.com"

                if _host_rank(host2) > _host_rank(old_host):
                    old_host = host2
                    cur["host"] = old_host
                if (not old_rc and rc2) or (old_rc and rc2 and old_rc != rc2):
                    old_rc = rc2
                    cur["rc"] = old_rc

                cur["url"] = build_share_url(sc2, old_rc or None, old_host)
                best[sc2] = cur
        else:
            if u not in seen_misc:
                seen_misc.add(u)
                misc.append(u)

    out: List[str] = []
    for sc in order:
        try:
            out.append(best[sc]["url"])
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]构建分享 URL 失败：无法重新组装分享链接。"
                "可能原因：share_code 格式异常、URL 构建函数逻辑错误、或参数缺失。"
                "影响：该分享链接会被跳过,用户需要检查链接格式",
                share_code=sc,
                exc_info=True,
            )
            continue
    out.extend(misc)
    return out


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

    def _extract_href_links(html: str) -> list[str]:
        import html as _html

        try:
            hrefs = re.findall(r"(?is)href\s*=\s*[\"']([^\"']+)[\"']", html or "") or []
            out2: list[str] = []
            for h in hrefs:
                hs = _html.unescape(str(h or "").strip())
                if hs:
                    out2.append(hs)
            return out2
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]提取 href 链接失败：无法从 HTML 中提取超链接。"
                "可能原因：HTML 格式异常、正则表达式错误、或 HTML 反转义失败。"
                "影响：部分链接可能无法被识别,返回空列表",
                exc_info=True,
            )
            return []

    def _html_to_text(html: str) -> str:
        import html as _html

        s = str(html or "")
        try:
            s = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", s)
            s = re.sub(r"(?i)</\s*p\s*>", "\n", s)
            s = re.sub(r"(?i)<\s*wbr\s*/?\s*>", "", s)
            s = re.sub(r"(?is)<[^>]{1,500}>", " ", s)
            s = _html.unescape(s)
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]HTML 转文本失败：无法将 HTML 内容转换为纯文本。"
                "可能原因：正则表达式错误、HTML 反转义失败、或文本编码异常。"
                "影响：使用原始 HTML 内容继续处理,可能包含 HTML 标签",
                exc_info=True,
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
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]获取 HTTP 客户端失败：无法创建或获取 HTTP 客户端实例。"
                "可能原因：HTTP 客户端初始化失败、网络配置错误、或资源不足。"
                "影响：无法访问该 Telegraph 页面,跳过处理",
                exc_info=True,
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
        except Exception as e:
            is_timeout = isinstance(e, (TimeoutError, asyncio.TimeoutError))
            stats["timeout" if is_timeout else "error"] += 1
            return

        try:
            code = int(getattr(resp, "status_code", 0) or 0)
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]获取响应状态码失败：无法从 HTTP 响应中提取状态码。"
                "可能原因：响应对象结构异常、属性访问失败、或数据类型转换错误。"
                "影响：将状态码视为 0,该页面会被跳过",
                exc_info=True,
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
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]获取响应文本失败：无法从 HTTP 响应中提取文本内容。"
                "可能原因：响应对象结构异常、文本编码错误、或属性访问失败。"
                "影响：使用空字符串继续处理,无法提取任何链接",
                exc_info=True,
            )
            html = ""

        # Normalize into plain text (also removes <wbr> etc), so extraction works even
        # when URLs are split by HTML tags or formatted in code blocks.
        txt_plain = _html_to_text(html)

        # HDHive extractor: scan both hrefs and plain text.
        # This enables "telegra -> HDHive" routing.
        try:
            for u3, _ctx in list(_extract_http_urls_with_context(txt_plain) or []):
                ex = extract_hdhive_url(u3)
                if ex and ex not in out_hdhive:
                    out_hdhive.append(ex)
            for u3, _ctx in list(_extract_http_urls_with_context(html) or []):
                ex = extract_hdhive_url(u3)
                if ex and ex not in out_hdhive:
                    out_hdhive.append(ex)
        except Exception:
            biz.warn(
                "⚠️ [URL解析]提取 HDHive 链接失败：无法从 telegra 页面内容中识别 HDHive 链接。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "可能原因：HTML/文本格式异常、URL 提取器失败、或 HDHive 匹配规则错误。"
                "影响：该页面中的 HDHive 链接可能无法被识别",
                stage="telegra_parse",
                exc_info=True,
            )

        share_urls: list[str] = []
        try:
            share_urls = list(_extract_valid_share_urls(html) or [])
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]从 HTML 提取分享 URL 失败：无法从 HTML 内容中提取分享链接。"
                "可能原因：HTML 格式异常、提取器逻辑错误、或正则表达式匹配失败。"
                "影响：该页面的分享链接无法被识别,返回空列表",
                exc_info=True,
            )
            share_urls = []
        # Fallback: extract from plain text as well (covers <wbr>-split URLs and non-href text)
        try:
            for u2 in list(_extract_valid_share_urls(txt_plain) or []):
                if u2 and u2 not in share_urls:
                    share_urls.append(u2)
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]从纯文本提取分享 URL 失败：无法从纯文本内容中提取分享链接。"
                "可能原因：文本格式异常、提取器逻辑错误、或正则表达式匹配失败。"
                "影响：部分被 HTML 标签拆分的链接无法被识别",
                exc_info=True,
            )
            pass
        if not share_urls:
            # try href links
            for href in _extract_href_links(html):
                if "115" in href and "s/" in href:
                    share_urls.append(href)

        # Try to infer a receive_code/password from the page text (common pattern: link + "提取码: xxxx")
        try:
            pwd_hint = ""
            m = re.search(r"(?i)[?&](?:password|pwd|receive_code)=([A-Za-z0-9]{3,16})", txt_plain or "")
            if not m:
                m = re.search(r"(?i)(?:提取码|密码|password|pwd)\s*[:：= ]\s*([A-Za-z0-9]{3,16})", txt_plain or "")
            if m:
                pwd_hint = str(m.group(1) or "").strip()
            if pwd_hint and len(share_urls) == 1:
                try:
                    from integrations.share115 import build_share_url, parse_share_url, pick_share_host_from_url

                    sc, rc = parse_share_url(share_urls[0])
                    if sc and not rc:
                        host = None
                        try:
                            host = pick_share_host_from_url(share_urls[0])
                        except Exception:
                            biz.detail(
                                "ℹ️ [URL解析]获取分享主机失败：无法从分享链接中提取主机名。"
                                "可能原因：URL 格式异常、解析函数逻辑错误、或主机名缺失。"
                                "影响：使用默认主机名构建分享链接",
                                exc_info=True,
                            )
                            host = None
                        share_urls[0] = build_share_url(sc, pwd_hint, host) or share_urls[0]
                except Exception:
                    biz.detail(
                        "ℹ️ [URL解析]构建带密码的分享 URL 失败：无法将提取码添加到分享链接中。"
                        "可能原因：share_code 格式异常、密码包含非法字符、或 URL 构建函数逻辑错误。"
                        "影响：使用原始链接继续处理,可能缺少提取码",
                        exc_info=True,
                    )
                    pass
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]解析密码提示失败：无法从页面文本中提取分享链接的提取码。"
                "可能原因：正则表达式匹配失败、文本格式不符合预期、或提取码格式异常。"
                "影响：分享链接可能缺少提取码,用户需要手动输入密码",
                exc_info=True,
            )
            pass

        # Offline extractor: allow both href links and plain text
        offline_urls: list[str] = []
        try:
            offline_urls = list(extract_cloud115_offline_urls(txt_plain) or [])
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]提取离线 URL 失败：无法从页面文本中提取离线下载链接。"
                "可能原因：文本格式异常、正则表达式匹配失败、或链接被 HTML 标签拆分。"
                "影响：离线下载链接无法被识别,用户需要手动复制链接",
                exc_info=True,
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
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(_r).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                错误=str(_r),
            )
    err_n = 0
    for r in res or []:
        if isinstance(r, Exception):
            err_n += 1
            biz.detail(
                "ℹ️ [URL解析]并行处理 telegra 页面失败：子任务返回异常。可能原因：网络错误/超时/解析异常。影响：该页面可能无法解析出分享/离线链接",
                reason=type(r).__name__,
                exc_info=r,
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
    if telegra_urls:
        resolved, resolved_offline, resolved_hdhive, stats = await _resolve_telegra_share_urls(list(telegra_urls))
        share_urls = _dedup_share_urls_prefer_password(list(share_urls or []) + list(resolved or []))
        for u in resolved_offline or []:
            if u and u not in offline_urls:
                offline_urls.append(u)
        for u in resolved_hdhive or []:
            if u and u not in hdhive_urls:
                hdhive_urls.append(u)

        fail_total = 0
        try:
            fail_total = int(stats.get("total", 0) or 0) - int(stats.get("ok", 0) or 0)
        except Exception:
            biz.detail(
                "ℹ️ [URL解析]计算失败数量失败：无法统计 Telegraph 页面解析失败的数量。"
                "可能原因：统计数据结构异常、数值类型转换错误、或字典键缺失。"
                "影响：失败提示信息可能不准确,但不影响链接解析结果",
                exc_info=True,
            )
            fail_total = 0
        if fail_total:
            tip = format_telegra_failure_tip(
                stats,
                int(stats.get("total", len(telegra_urls)) or len(telegra_urls)),
                int(stats.get("ok", 0) or 0),
            )

    share_urls = _dedup_share_urls_prefer_password(list(share_urls or []))
    return share_urls, offline_urls, hdhive_urls, tip
