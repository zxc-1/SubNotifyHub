"""Share-link parsing helpers (115 /s/<code> ...).

Pure helpers used by tg_bot.common.parser.
"""

from __future__ import annotations

import html
import re
from importlib import import_module
from urllib.parse import parse_qs, unquote, urlparse

from core.logging import get_biz_logger
from settings.urls import get_115_share_url

biz = get_biz_logger(__name__)


_SHARE115_TOKEN_RE = re.compile(r"(?i)(?:^|[^0-9A-Za-z])/?(sw[0-9A-Za-z]{6,32})-([0-9A-Za-z]{3,16})/?(?:$|[^0-9A-Za-z])")

# Bare share_code without URL/token wrapper, e.g. "sw60op83nuc".
_SHARE115_CODE_ONLY_RE = re.compile(r"(?i)(?:^|[^0-9A-Za-z])/?(sw[0-9A-Za-z]{6,32})/?(?:$|[^0-9A-Za-z])")
_PASSWORD_HINT_RE = re.compile(
    r"(?i)(?:提取码|提取碼|取码|访问码|接收码|密码|password|pwd|receive[\s_-]*code|access[\s_-]*code)\s*[:：=\-]?\s*([0-9A-Za-z]{3,16})"
)


def _parser_urls_module():
    return import_module("tg_bot.common.parser_urls")


def _message_normalizer_module():
    return import_module("tg_bot.common.message_normalizer")


def _patterns_module():
    return import_module("tg_bot.common.patterns")


def _url_trail_chars():
    return _parser_urls_module()._URL_TRAIL_CHARS


def _share_re():
    return _patterns_module().SHARE_RE


def __getattr__(name: str):
    if name == "_URL_TRAIL_CHARS":
        return _url_trail_chars()
    if name == "SHARE_RE":
        return _share_re()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"_URL_TRAIL_CHARS", "SHARE_RE"})


def _norm_token_only_text(t: str) -> str:
    """Normalize token-only 115 share token text.

    Many clients/posts wrap the token in punctuation/symbols, e.g.:
      ￥swxxxxxx-8888￥
      /swxxxxxx-8888/
      【swxxxxxx-8888】

    This helper is intentionally conservative (only trims wrappers) so we
    don't turn arbitrary text into a token.
    """
    s = str(t or "").strip()
    if not s:
        return ""
    # Trim common wrappers on both ends (EN + CJK)
    s = s.strip(" \t\r\n/￥$#[](){}<>《》【】（）\"'“”‘’")
    return s.strip().lower()


def _unwrap_115_login_redirect(u: str) -> str:  # noqa: C901  # modularity: ignore
    """Unwrap 115 login/authToken redirect URLs into the real share URL.

    Some clients paste links like:
      https://hnpassportapi.115.com/app/1.0/web/1.0/login/authToken?goto=...

    The real share URL is embedded in the (often multi-encoded) goto param.
    This is a pure decode helper (no network).
    """
    s = str(u or "").strip()
    if not s:
        return ""
    # Unwrap up to a few layers to avoid infinite loops on malformed inputs.
    for _ in range(5):
        try:
            p = urlparse(s)
        except Exception:
            biz.detail(
                "ℹ️ URL 解析失败：无法解析 115 登录重定向 URL。可能原因：URL 格式不正确。影响：将使用原始 URL",
                exc_info=True,
            )
            break
        host = (p.netloc or "").lower().strip()
        path = (p.path or "").lower().strip()
        if host.endswith("hnpassportapi.115.com") and "authtoken" in path:
            try:
                q = parse_qs(p.query or "")
                goto = (q.get("goto") or [""])[0]
            except Exception:
                biz.detail(
                    "ℹ️ 解析 goto 参数失败：无法从 URL 查询字符串中提取重定向目标。可能原因：查询字符串格式异常。影响：将停止解包",
                    exc_info=True,
                )
                goto = ""
            if not goto:
                break
            # Multi-level percent-encoding is common; decode until stable.
            g = str(goto)
            for _j in range(5):
                g2 = unquote(g)
                if g2 == g:
                    break
                g = g2
            s = g.strip()
            continue
        # Also unwrap nested ?goto=... patterns (sometimes the decoded URL is another redirect).
        try:
            q = parse_qs(p.query or "")
            goto2 = (q.get("goto") or [""])[0]
        except Exception:
            biz.detail(
                "ℹ️ 解析嵌套 goto 参数失败：无法从 URL 查询字符串中提取重定向目标。可能原因：查询字符串格式异常。影响：将停止解包",
                exc_info=True,
            )
            goto2 = ""
        if goto2 and ("115cdn.com" in goto2 or "115.com" in goto2):
            g = str(goto2)
            for _j in range(5):
                g2 = unquote(g)
                if g2 == g:
                    break
                g = g2
            s = g.strip()
            continue
        break
    return s


def _clean_share_url(u: str) -> str:
    """Clean a potentially-polluted share URL.

    - Trim whitespace
    - Drop trailing punctuation/brackets (both EN/CJK)
    - Add https:// for bare 115.com/... URLs
    """
    u = (u or "").strip()
    if not u:
        return ""
    # Unescape common HTML entities (e.g. "&amp;") so query parsing works.
    try:
        u = html.unescape(u)
    except Exception:
        biz.detail(
            "ℹ️ HTML 实体解码失败：无法解码分享链接中的 HTML 实体。可能原因：字符串包含无效的 HTML 实体。影响：链接可能包含未解码的实体",
            exc_info=True,
        )
        pass
    # Unwrap hnpassportapi.115.com authToken redirects into a real share URL.
    try:
        u = _unwrap_115_login_redirect(u)
    except Exception:
        biz.detail(
            "ℹ️ 解包 115 登录重定向失败：无法从登录 URL 中提取真实分享链接。可能原因：URL 格式不符合预期。影响：将使用原始 URL",
            exc_info=True,
        )
        pass
    # Trim common wrappers on both ends, e.g. "<https://...>", "《...》".
    try:
        u = u.strip(" \t\r\n￥$[](){}<>《》【】（）\"'“”‘’")
    except Exception:
        biz.detail(
            "ℹ️ 分享链接包装符清理失败：无法移除链接两端的包装符号。可能原因：字符串操作异常。影响：链接可能包含多余的符号",
            exc_info=True,
        )
        pass
    try:
        while u and u[-1] in _url_trail_chars():
            u = u[:-1]
    except Exception:
        biz.detail(
            "ℹ️ 分享链接尾部清理失败：无法移除链接末尾的标点符号。可能原因：字符串操作异常。影响：链接可能包含多余的标点",
            exc_info=True,
        )
        pass
    u = u.strip()
    low = u.lower()
    # Protocol-relative form: //115.com/s/...
    if low.startswith("//"):
        u = "https:" + u
        low = u.lower()
    # Add scheme for bare-domain forms, including subdomains (e.g. m.115.com/s/..).
    # We only do this when the string *starts* with a 115 host, to avoid turning
    # random text into a URL.
    if re.match(r"(?i)^(?:[a-z0-9-]+\.)*(?:115\.com|115cdn\.com|anxia\.com)/", low):
        u = "https://" + u
    return u


def _clean_hint_text(h: str) -> str:
    return _message_normalizer_module().clean_hint_text(h)


def _clean_hint_text_raw(h: str) -> str:
    return _message_normalizer_module().clean_hint_text_raw(h)


def _resolve_share_urls(*, raw_text: str | None, normalized_text: str) -> list[str]:
    share_urls = _extract_valid_share_urls(normalized_text)
    return _finalize_share_urls(
        raw_text=raw_text,
        normalized_text=normalized_text,
        share_urls=share_urls,
    )


def _merge_multiline_share_passwords(*, raw_text: str | None, share_urls: list[str]) -> list[str]:
    try:
        if ("\n" not in (raw_text or "")) or not share_urls:
            return share_urls

        from integrations.share115 import build_share_url as _bsu
        from integrations.share115 import parse_share_url as _psu

        best_by_sc: dict[str, str] = {}
        order_sc: list[str] = []
        pending_sc: str | None = None

        for line in str(raw_text or "").splitlines():
            pending_sc = _scan_share_password_line(
                line=line,
                pending_sc=pending_sc,
                best_by_sc=best_by_sc,
                order_sc=order_sc,
                build_share_url=_bsu,
                parse_share_url=_psu,
            )

        if not best_by_sc:
            return share_urls

        return _merge_scanned_share_urls(share_urls, best_by_sc, order_sc, _psu)
    except Exception:
        biz.detail(
            "ℹ️ 解析分享链接密码时出错：无法从多行文本中匹配分享链接和密码。可能原因：文本格式不符合预期或正则匹配失败。影响：密码可能未能自动附加到分享链接",
        )
        return share_urls


def _attach_single_share_password_hint(*, normalized_text: str, share_urls: list[str]) -> list[str]:
    try:
        if len(share_urls) != 1:
            return share_urls

        from integrations.share115 import parse_share_url as _psu

        share_code, receive_code = _psu(share_urls[0])
        if not share_code or str(receive_code or "").strip():
            return share_urls

        code = _extract_password_hint(normalized_text)
        if not code:
            return share_urls
        return [get_115_share_url(share_code, code)]
    except Exception:
        biz.detail(
            "ℹ️ 自动附加提取码时出错：无法将单独的提取码附加到分享链接。可能原因：分享链接解析失败或提取码格式不正确。影响：用户可能需要手动输入提取码",
        )
        return share_urls


def _finalize_share_urls(*, raw_text: str | None, normalized_text: str, share_urls: list[str]) -> list[str]:
    share_urls = _merge_multiline_share_passwords(raw_text=raw_text, share_urls=share_urls)
    share_urls = _attach_single_share_password_hint(normalized_text=normalized_text, share_urls=share_urls)
    return normalize_share_url_set(share_urls)


def _extract_password_hint(text: str) -> str:
    match = _PASSWORD_HINT_RE.search(text or "")
    return str(match.group(1) or "").strip() if match else ""


def _record_line_scanned_share(
    *,
    best_by_sc: dict[str, str],
    order_sc: list[str],
    build_share_url,
    parse_share_url,
    share_code: str,
    pwd: str | None,
) -> None:
    if not share_code:
        return

    url = build_share_url(share_code, pwd) if pwd else build_share_url(share_code, None)
    if not url:
        return

    if share_code not in best_by_sc:
        best_by_sc[share_code] = url
        order_sc.append(share_code)
        return

    existing = best_by_sc.get(share_code) or ""
    _existing_sc, existing_pwd = parse_share_url(existing)
    existing_pwd_s = str(existing_pwd or "").strip()
    pwd_s = str(pwd or "").strip()
    if (not existing_pwd_s and pwd_s) or (existing_pwd_s and pwd_s and existing_pwd_s != pwd_s):
        best_by_sc[share_code] = url


def _find_missing_share_codes(urls_in_line: list[str], parse_share_url) -> list[str]:
    missing: list[str] = []
    for url in urls_in_line:
        share_code, receive_code = parse_share_url(url)
        if share_code and (not str(receive_code or "").strip()):
            missing.append(share_code)
    return missing


def _record_urls_in_line(
    *,
    urls_in_line: list[str],
    pending_sc: str | None,
    best_by_sc: dict[str, str],
    order_sc: list[str],
    build_share_url,
    parse_share_url,
) -> str | None:
    next_pending = pending_sc
    for url in urls_in_line:
        share_code, receive_code = parse_share_url(url)
        if not share_code:
            continue
        receive_code_s = str(receive_code or "").strip()
        _record_line_scanned_share(
            best_by_sc=best_by_sc,
            order_sc=order_sc,
            build_share_url=build_share_url,
            parse_share_url=parse_share_url,
            share_code=share_code,
            pwd=receive_code_s or None,
        )
        if receive_code_s:
            if next_pending == share_code:
                next_pending = None
        else:
            next_pending = share_code
    return next_pending


def _scan_share_password_line(
    *,
    line: str,
    pending_sc: str | None,
    best_by_sc: dict[str, str],
    order_sc: list[str],
    build_share_url,
    parse_share_url,
) -> str | None:
    line_normalized = _message_normalizer_module().normalize_message_text(line).strip()
    if not line_normalized:
        return pending_sc

    urls_in_line = _extract_valid_share_urls(line_normalized)
    code_in_line = _extract_password_hint(line_normalized)
    if urls_in_line:
        if code_in_line:
            missing = _find_missing_share_codes(urls_in_line, parse_share_url)
            if len(missing) == 1:
                _record_line_scanned_share(
                    best_by_sc=best_by_sc,
                    order_sc=order_sc,
                    build_share_url=build_share_url,
                    parse_share_url=parse_share_url,
                    share_code=missing[0],
                    pwd=code_in_line,
                )
                if pending_sc == missing[0]:
                    pending_sc = None
        return _record_urls_in_line(
            urls_in_line=urls_in_line,
            pending_sc=pending_sc,
            best_by_sc=best_by_sc,
            order_sc=order_sc,
            build_share_url=build_share_url,
            parse_share_url=parse_share_url,
        )

    if code_in_line and pending_sc:
        _record_line_scanned_share(
            best_by_sc=best_by_sc,
            order_sc=order_sc,
            build_share_url=build_share_url,
            parse_share_url=parse_share_url,
            share_code=str(pending_sc),
            pwd=code_in_line,
        )
        return None
    return pending_sc


def _merge_scanned_share_urls(share_urls: list[str], best_by_sc: dict[str, str], order_sc: list[str], parse_share_url) -> list[str]:
    merged: list[str] = []
    for url in share_urls:
        share_code, _receive_code = parse_share_url(url)
        if share_code and share_code in best_by_sc:
            upgraded = best_by_sc.get(share_code) or url
            if upgraded not in merged:
                merged.append(upgraded)
        elif url not in merged:
            merged.append(url)
    for share_code in order_sc:
        upgraded = best_by_sc.get(share_code)
        if upgraded and upgraded not in merged:
            merged.append(upgraded)
    return merged


def _share_host_rank(host: str) -> int:
    host_l = str(host or "").lower()
    if host_l.endswith("115cdn.com"):
        return 3
    if host_l.endswith("115.com"):
        return 2
    if host_l.endswith("anxia.com"):
        return 1
    return 0


def _fallback_unique_share_urls(urls: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for url in urls:
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def _load_share_url_helpers():
    try:
        from integrations.share115 import build_share_url, parse_share_url, pick_share_host_from_url
    except Exception:
        biz.detail(
            "ℹ️ 导入 share115 模块失败：无法加载分享链接规范化模块。影响：回退为字符串级去重",
            exc_info=True,
        )
        return None
    return build_share_url, parse_share_url, pick_share_host_from_url


def _parse_share_url_entry(url: str, *, parse_share_url, pick_share_host_from_url):
    share_code, receive_code = parse_share_url(url)
    if not share_code:
        return None
    return (
        str(share_code).strip(),
        str(receive_code or "").strip(),
        str(pick_share_host_from_url(url) or "").strip(),
    )


def _build_share_url_entry(*, share_code: str, receive_code: str, host: str, build_share_url) -> dict[str, str]:
    return {
        "rc": receive_code,
        "host": host,
        "url": build_share_url(share_code, receive_code or None, host or None),
    }


def _merge_share_url_entry(
    *,
    share_code: str,
    current: dict[str, str],
    receive_code: str,
    host: str,
    build_share_url,
) -> dict[str, str]:
    old_rc = str(current.get("rc") or "").strip()
    old_host = str(current.get("host") or "").strip()
    if _share_host_rank(host) > _share_host_rank(old_host):
        old_host = host
    if (not old_rc and receive_code) or (old_rc and receive_code and old_rc != receive_code):
        old_rc = receive_code
    current["host"] = old_host
    current["rc"] = old_rc
    current["url"] = build_share_url(share_code, old_rc or None, old_host or None)
    return current


def _render_share_url_set(best: dict[str, dict[str, str]], order: list[str], misc: list[str]) -> list[str]:
    out: list[str] = []
    for share_code in order:
        url = str((best.get(share_code) or {}).get("url") or "").strip()
        if url:
            out.append(url)
    for url in misc:
        if url not in out:
            out.append(url)
    return out


def normalize_share_url_set(urls: list[str]) -> list[str]:
    urls = [_clean_share_url(str(u or "")) for u in (urls or [])]
    urls = [u for u in urls if u]
    if not urls:
        return []
    if len(urls) == 1:
        return list(urls)

    helpers = _load_share_url_helpers()
    if helpers is None:
        return _fallback_unique_share_urls(urls)
    build_share_url, parse_share_url, pick_share_host_from_url = helpers

    best: dict[str, dict[str, str]] = {}
    order: list[str] = []
    misc: list[str] = []
    seen_misc: set[str] = set()

    for url in urls:
        parsed = _parse_share_url_entry(
            url,
            parse_share_url=parse_share_url,
            pick_share_host_from_url=pick_share_host_from_url,
        )
        if parsed is None:
            if url not in seen_misc:
                seen_misc.add(url)
                misc.append(url)
            continue

        share_code_s, receive_code_s, host_s = parsed
        if share_code_s not in best:
            order.append(share_code_s)
            best[share_code_s] = _build_share_url_entry(
                share_code=share_code_s,
                receive_code=receive_code_s,
                host=host_s,
                build_share_url=build_share_url,
            )
            continue

        best[share_code_s] = _merge_share_url_entry(
            share_code=share_code_s,
            current=best[share_code_s],
            receive_code=receive_code_s,
            host=host_s,
            build_share_url=build_share_url,
        )

    return _render_share_url_set(best, order, misc)


def _extract_href_links(html_text: str) -> list[str]:
    try:
        hrefs = re.findall(r"(?is)href\s*=\s*[\"']([^\"']+)[\"']", html_text or "") or []
        out: list[str] = []
        for href in hrefs:
            href_s = html.unescape(str(href or "").strip())
            if href_s:
                out.append(href_s)
        return out
    except Exception:
        biz.detail(
            "ℹ️ 从页面 HTML 提取 href 失败：无法提取分享链接候选地址。影响：href 回退路径失效",
            exc_info=True,
        )
        return []


def resolve_page_share_urls(*, html: str, plain_text: str) -> list[str]:
    share_urls: list[str] = []
    try:
        share_urls = list(_extract_valid_share_urls(html) or [])
    except Exception:
        biz.detail(
            "ℹ️ 从页面 HTML 提取分享链接失败：无法识别页面中的 115 分享链接。影响：回退到纯文本路径",
            exc_info=True,
        )
        share_urls = []

    try:
        for url in list(_extract_valid_share_urls(plain_text) or []):
            if url and url not in share_urls:
                share_urls.append(url)
    except Exception:
        biz.detail(
            "ℹ️ 从页面纯文本提取分享链接失败：无法识别被标签拆分的 115 分享链接。影响：部分链接可能遗漏",
            exc_info=True,
        )

    if not share_urls:
        for href in _extract_href_links(html):
            if "115" in href and "s/" in href:
                share_urls.append(href)

    normalized_text = _message_normalizer_module().normalize_message_text(plain_text)
    return _finalize_share_urls(
        raw_text=plain_text,
        normalized_text=normalized_text,
        share_urls=share_urls,
    )


def _extract_valid_share_urls(t: str) -> list[str]:  # noqa: C901  # modularity: ignore
    """Extract *all* valid 115 share URLs from text.

    We keep SHARE_RE as a broad locator, but final acceptance is gated by
    integrations.share115.parse_share_url() producing a share_code (i.e. /s/<code>).

    De-dup rule (functional correctness):
    - De-dup primarily by share_code
    - If the same share_code appears multiple times, prefer the URL that includes
      a receive_code/password (and treat a different password as a replacement).
    """
    if not t:
        return []

    cands: list[str] = []
    try:
        cands.extend(_share_re().findall(t) or [])
    except Exception:
        biz.detail(
            "ℹ️ 正则匹配分享链接失败：无法使用正则表达式提取分享链接。可能原因：正则表达式执行异常。影响：可能遗漏部分分享链接",
            exc_info=True,
        )
        pass

    # 115 "口令分享" tokens (e.g. /swfhl4333ap-8888/) are not full URLs but are
    # widely used in social posts. Convert them into canonical share URLs.
    try:
        raw0 = str(t or "")
        for m in _SHARE115_TOKEN_RE.finditer(raw0):
            sc = str(m.group(1) or "").strip()
            rc = str(m.group(2) or "").strip()
            if not sc:
                continue
            # Context gate: accept token if it is the whole message, or if
            # surrounding text indicates 115/App share.
            s0, e0 = m.start(), m.end()
            ctx = raw0[max(0, s0 - 48) : min(len(raw0), e0 + 48)].lower()
            token_only = _norm_token_only_text(raw0) == f"{sc}-{rc}".lower()
            # Context gate: keep conservative to avoid false positives.
            # NOTE: Do NOT treat substring "app" alone as a signal (e.g. "happiness" contains "app").
            ctx_ok = False
            try:
                ctx_ok = bool(re.search(r"(?i)(?:\b115\b|115\s*网盘|115\s*盘|口令|访问码|提取码|提取碼|接收码|分享)", ctx))
            except Exception:
                biz.detail(
                    "ℹ️ 上下文关键词匹配失败：无法检测分享口令的上下文。可能原因：正则表达式执行异常。影响：将使用简单字符串匹配",
                    exc_info=True,
                )
                ctx_ok = ("115" in ctx) or ("口令" in ctx) or ("访问码" in ctx) or ("提取码" in ctx) or ("提取碼" in ctx)

            if token_only or ctx_ok:
                try:
                    from integrations.share115 import build_share_url as _bsu

                    cands.append(_bsu(sc, rc, None))
                except Exception:
                    biz.detail(
                        "ℹ️ 构建分享链接失败：无法将口令转换为标准分享 URL。可能原因：integrations.share115 模块不可用。影响：将使用默认 URL 格式",
                        exc_info=True,
                    )
                    cands.append(get_115_share_url(sc, rc))
    except Exception:
        biz.detail(
            "ℹ️ 提取口令分享失败：无法从文本中提取 115 口令分享。可能原因：正则匹配或字符串处理异常。影响：可能遗漏口令格式的分享",
            exc_info=True,
        )
        pass

    # Bare share_code (no domain), commonly pasted from some clients/posts.
    # We only accept it when it is token-only or context indicates 115 sharing.
    try:
        raw0 = str(t or "")
        for m in _SHARE115_CODE_ONLY_RE.finditer(raw0):
            sc = str(m.group(1) or "").strip()
            if not sc:
                continue
            # Ignore cases that are actually token forms (swxxxx-8888) - handled above.
            seg = raw0[m.start() : m.end()]
            if "-" in seg:
                continue
            s0, e0 = m.start(), m.end()
            ctx = raw0[max(0, s0 - 48) : min(len(raw0), e0 + 48)].lower()
            code_only = _norm_token_only_text(raw0) == sc.lower()
            ctx_ok = False
            try:
                ctx_ok = bool(re.search(r"(?i)(?:\b115\b|115\s*网盘|115\s*盘|口令|访问码|提取码|提取碼|接收码|分享|share)", ctx))
            except Exception:
                biz.detail(
                    "ℹ️ 上下文关键词匹配失败：无法检测分享码的上下文。可能原因：正则表达式执行异常。影响：将使用简单字符串匹配",
                    exc_info=True,
                )
                ctx_ok = ("115" in ctx) or ("口令" in ctx) or ("提取码" in ctx) or ("提取碼" in ctx) or ("分享" in ctx)
            if code_only or ctx_ok:
                try:
                    from integrations.share115 import build_share_url as _bsu

                    cands.append(_bsu(sc, None, None))
                except Exception:
                    biz.detail(
                        "ℹ️ 构建分享链接失败：无法将分享码转换为标准分享 URL。可能原因：integrations.share115 模块不可用。影响：将使用默认 URL 格式",
                        exc_info=True,
                    )
                    cands.append(get_115_share_url(sc))
    except Exception:
        biz.detail(
            "ℹ️ 提取裸分享码失败：无法从文本中提取 115 分享码。可能原因：正则匹配或字符串处理异常。影响：可能遗漏裸分享码格式的分享",
            exc_info=True,
        )
        pass

    # Extra strict locator for /s/<code> (handles messages that omit scheme).
    #
    # We must avoid matching .../115.com/s/<code> that appears *inside* another URL's
    # path (e.g. https://example.com/115.com/s/abcd). Those are not real 115 links and
    # would incorrectly trigger the share workflow.
    try:
        cands.extend(
            re.findall(
                # NOTE: we do NOT use \b here because protocol-relative URLs start with '//' (not a word char).
                # For scheme-less matches, ensure we're not starting from inside another URL path.
                # Treat common URL path chars (- _ % . / alnum) as disqualifying prefixes.
                r"(?i)(?<![/.%0-9A-Za-z_-])(?:https?://|//)?(?:[a-z0-9-]+\.)*(?:115\.com|115cdn\.com|anxia\.com)/s/[0-9A-Za-z]+[^\s]*",
                t,
            )
            or []
        )
    except Exception:
        biz.detail(
            "ℹ️ 严格正则匹配分享链接失败：无法使用严格正则提取分享链接。可能原因：正则表达式执行异常。影响：可能遗漏部分分享链接",
            exc_info=True,
        )
        pass

    if not cands:
        return []

    try:
        from integrations.share115 import parse_share_url as _parse_share_url
    except Exception:
        biz.detail(
            "ℹ️ 导入分享链接解析模块失败：无法加载 integrations.share115.parse_share_url。可能原因：模块不存在或依赖缺失。影响：将使用简单字符串去重",
            exc_info=True,
        )
        _parse_share_url = None

    try:
        from integrations.share115 import build_share_url as _build_share_url
        from integrations.share115 import pick_share_host_from_url as _pick_share_host
    except Exception:
        biz.detail(
            "ℹ️ 导入分享链接构建模块失败：无法加载 integrations.share115.build_share_url。可能原因：模块不存在或依赖缺失。影响：将使用原始 URL 格式",
            exc_info=True,
        )
        _build_share_url = None
        _pick_share_host = None

    # Preserve first-seen order of share_code keys.
    order_sc: list[str] = []
    best_by_sc: dict[str, tuple[str, str]] = {}  # sc -> (url, rc)

    out_misc: list[str] = []
    seen_misc: set[str] = set()

    for u in cands:
        u2 = _clean_share_url(str(u or ""))
        if not u2:
            continue

        if _parse_share_url is None:
            # Fallback: de-dup by string
            if u2 in seen_misc:
                continue
            seen_misc.add(u2)
            out_misc.append(u2)
            continue

        try:
            sc, rc = _parse_share_url(u2)
        except Exception:
            biz.detail(
                "ℹ️ 解析分享链接失败：无法从 URL 中提取分享码和接收码。可能原因：URL 格式不符合预期。影响：该链接将被跳过",
                exc_info=True,
            )
            sc, rc = None, None

        if not sc:
            # Not a valid share link under strict rules.
            continue

        rc_s = str(rc or "").strip()
        # Canonicalize to stable URL to avoid downstream parsing issues.
        try:
            if _build_share_url is not None and _pick_share_host is not None:
                u2 = _build_share_url(str(sc), (rc_s or None), _pick_share_host(str(u2))) or u2
        except Exception:
            biz.detail(
                "ℹ️ 规范化分享链接失败：无法将分享链接转换为标准格式。可能原因：构建函数执行异常。影响：将使用原始 URL",
                exc_info=True,
            )
            pass

        if sc not in best_by_sc:
            best_by_sc[sc] = (u2, rc_s)
            order_sc.append(sc)
            continue

        # Decide replacement: prefer URLs that carry receive_code/password.
        ex_u, ex_rc = best_by_sc.get(sc) or ("", "")
        ex_rc_s = str(ex_rc or "").strip()

        replace = False
        if (not ex_rc_s) and rc_s:
            replace = True
        elif ex_rc_s and rc_s and (ex_rc_s != rc_s):
            # User likely pasted a corrected password; keep the latest.
            replace = True

        if replace:
            best_by_sc[sc] = (u2, rc_s)

    out: list[str] = []
    for sc in order_sc:
        u2, _rc = best_by_sc.get(sc) or ("", "")
        if u2:
            out.append(u2)

    # Append misc entries (rare) after strict ones.
    for u2 in out_misc:
        if u2 and u2 not in out:
            out.append(u2)

    return out


def _extract_valid_share_url(t: str) -> str:
    """Compatibility wrapper: return the first valid 115 share URL."""
    urls = _extract_valid_share_urls(t)
    return urls[0] if urls else ""
