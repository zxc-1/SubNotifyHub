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


def _parser_urls_module():
    return import_module("tg_bot.common.parser_urls")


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
    """Normalize hint text for TMDB matching without losing key tokens."""
    h = (h or "").strip()
    if not h:
        return ""
    # Drop common wrappers/brackets; keep numbers/letters/Chinese.
    h = re.sub(r"[\[\]【】()（）<>《》{}]", " ", h)
    h = re.sub(r"\s+", " ", h).strip()
    return h


def _clean_hint_text_raw(h: str) -> str:
    """Normalize hint text for TMDB matching **while preserving line breaks**.

    This is used for clean-title extraction on forwarded cards, where the first
    line often contains the real title/year and later lines are noisy metadata.

    Rules:
      - Remove common wrappers/brackets (EN + CJK)
      - Collapse spaces/tabs within each line (DO NOT remove '\n')
      - Strip each line and drop empty lines
    """
    h = (h or "").strip()
    if not h:
        return ""
    try:
        # Normalize newlines first
        h = h.replace("\r\n", "\n").replace("\r", "\n")
        # Drop common wrappers/brackets; keep numbers/letters/Chinese.
        h = re.sub(r"[\[\]【】()（）<>《》{}]", " ", h)
        lines: list[str] = []
        for ln in h.split("\n"):
            ln2 = re.sub(r"[ \t]+", " ", str(ln or "")).strip()
            if ln2:
                lines.append(ln2)
        return "\n".join(lines)
    except Exception:
        # Best-effort only: never break share parsing
        biz.detail(
            "ℹ️ 提示文本(raw)清洗失败：无法在保留换行的情况下规范化提示文本。可能原因：正则处理异常或文本编码异常。影响：清洗标题/年份提取可能降级",
            exc_info=True,
        )
        return (h or "").strip()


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
