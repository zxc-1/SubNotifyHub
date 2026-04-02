from __future__ import annotations

import re
from importlib import import_module
from typing import Any, Dict
from urllib.parse import urlparse

from core.logging import get_biz_logger
from integrations.tmdb_match import parse_title_year_from_filename
from settings.urls import get_115_share_url

biz = get_biz_logger(__name__)


def _url_patterns_module():
    return import_module("tg_bot.common.url_patterns")


def _parser_commands_module():
    return import_module("tg_bot.common.parser_commands")


def _parser_cloud115_module():
    return import_module("tg_bot.common.parser_cloud115")


def _parser_urls_module():
    return import_module("tg_bot.common.parser_urls")


def _parser_share_module():
    return import_module("tg_bot.common.parser_share")


def _patterns_module():
    return import_module("tg_bot.common.patterns")


def extract_hdhive_url(*args, **kwargs):
    return _url_patterns_module().extract_hdhive_url(*args, **kwargs)


def parse_command(*args, **kwargs):
    return _parser_commands_module().parse_command(*args, **kwargs)


def extract_cloud115_offline_urls(*args, **kwargs):
    return _parser_cloud115_module().extract_cloud115_offline_urls(*args, **kwargs)


def _extract_http_urls_with_context(*args, **kwargs):
    return _parser_urls_module()._extract_http_urls_with_context(*args, **kwargs)


def _extract_telegra_urls(*args, **kwargs):
    return _parser_urls_module()._extract_telegra_urls(*args, **kwargs)


def _normalize_for_extract(*args, **kwargs):
    return _parser_urls_module()._normalize_for_extract(*args, **kwargs)


def _clean_hint_text(*args, **kwargs):
    return _parser_share_module()._clean_hint_text(*args, **kwargs)


def _clean_hint_text_raw(*args, **kwargs):
    return _parser_share_module()._clean_hint_text_raw(*args, **kwargs)


def _extract_valid_share_url(*args, **kwargs):
    return _parser_share_module()._extract_valid_share_url(*args, **kwargs)


def _extract_valid_share_urls(*args, **kwargs):
    return _parser_share_module()._extract_valid_share_urls(*args, **kwargs)


def _url_re():
    return _patterns_module().URL_RE


def _tmdb_explicit_re():
    return _patterns_module().TMDB_EXPLICIT_RE


def _tmdb_re():
    return _patterns_module().TMDB_RE


def __getattr__(name: str):
    if name == "URL_RE":
        return _url_re()
    if name == "TMDB_EXPLICIT_RE":
        return _tmdb_explicit_re()
    if name == "TMDB_RE":
        return _tmdb_re()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"URL_RE", "TMDB_EXPLICIT_RE", "TMDB_RE"})


__all__ = [
    "parse_incoming_text",
    # The following are intentionally re-exported for backward-compatibility.
    "_extract_valid_share_urls",
    "_extract_valid_share_url",
]


def parse_incoming_text(text: str) -> Dict[str, Any]:
    """Parse a Telegram inbound text into a structured dict.

    v15: unified URL parsing to support **ShareSet / OfflineSet / HttpOtherSet**.

    Output kinds:
      - cmd / cloud115_qrcode_login / share_need_tmdb (legacy commands)
      - url_sets: {share_urls, telegra_urls, offline_urls, http_other_urls, wp_path_id?, hint_text?, tmdb_id?, season?}
      - text: plain text fallback
    """
    raw = text or ""
    t = _normalize_for_extract(raw).strip()
    out: Dict[str, Any] = {"kind": "unknown"}

    # 0) explicit commands
    cmd = parse_command(t)
    if cmd is not None:
        return cmd

    # 1) Parse url sets
    share_urls = _extract_valid_share_urls(t)

    # Extra robustness: users often paste multiple share URLs and then provide
    # one or more passwords on separate lines (each password intended for the
    # nearest share URL). Our global extractor de-dups by share_code but cannot
    # infer per-line pairing once newlines are collapsed.
    #
    # We re-scan the *original* text with line boundaries to opportunistically
    # attach passwords when the pairing is unambiguous.
    try:
        if ("\n" in (text or "")) and share_urls:
            from integrations.share115 import build_share_url as _bsu
            from integrations.share115 import parse_share_url as _psu

            # Build a line-scanned sequence of (share_code, url_no_pwd, maybe_pwd)
            # and then fold it back into the global share_urls list.
            pending_sc: str | None = None
            pending_url: str | None = None
            best_by_sc: dict[str, str] = {}
            order_sc: list[str] = []

            def _maybe_add(sc: str, pwd: str | None) -> None:
                nonlocal pending_sc, pending_url
                if not sc:
                    return
                u = _bsu(sc, pwd) if pwd else _bsu(sc, None)
                if not u:
                    return
                if sc not in best_by_sc:
                    best_by_sc[sc] = u
                    order_sc.append(sc)
                else:
                    # Prefer URLs that include password; treat different pwd as replacement.
                    ex = best_by_sc.get(sc) or ""
                    _ex_sc, ex_pwd = _psu(ex)
                    ex_pwd_s = str(ex_pwd or "").strip()
                    pwd_s = str(pwd or "").strip()
                    if (not ex_pwd_s) and pwd_s:
                        best_by_sc[sc] = u
                    elif ex_pwd_s and pwd_s and ex_pwd_s != pwd_s:
                        best_by_sc[sc] = u

            lines = str(text or "").splitlines()
            for ln in lines:
                ln2 = _normalize_for_extract(ln).strip()
                if not ln2:
                    continue
                urls_ln = _extract_valid_share_urls(ln2)
                mcode = re.search(
                    r"(?i)(?:提取码|提取碼|取码|密码|password|pwd|code)\s*[:：=\-]?\s*([0-9A-Za-z]{3,16})",
                    ln2,
                )
                code_ln = str(mcode.group(1) or "").strip() if mcode else ""

                if urls_ln:
                    # If the line has URLs and also a password, attach only when unambiguous.
                    if code_ln:
                        missing: list[str] = []
                        for u0 in urls_ln:
                            sc0, rc0 = _psu(u0)
                            if sc0 and (not str(rc0 or "").strip()):
                                missing.append(sc0)
                        if len(missing) == 1:
                            _maybe_add(missing[0], code_ln)
                            # clear pending if it matches
                            if pending_sc == missing[0]:
                                pending_sc, pending_url = None, None
                    # Add all URLs in this line (passwords already present are preserved)
                    for u0 in urls_ln:
                        sc0, rc0 = _psu(u0)
                        if not sc0:
                            continue
                        rc_s = str(rc0 or "").strip()
                        _maybe_add(sc0, (rc_s or None))
                        # Track pending (nearest share without password)
                        if not rc_s:
                            pending_sc = sc0
                            pending_url = u0
                        else:
                            if pending_sc == sc0:
                                pending_sc, pending_url = None, None
                    continue

                # Line has no share URLs but has a password: pair with immediately preceding pending share.
                if code_ln and pending_sc and pending_url:
                    _maybe_add(str(pending_sc), code_ln)
                    pending_sc, pending_url = None, None

            # Fold back into share_urls if we improved any entries.
            if best_by_sc:
                merged: list[str] = []
                # Keep the global order, but upgrade entries with the line-based result.
                for u0 in share_urls:
                    sc0, _rc0 = _psu(u0)
                    if sc0 and sc0 in best_by_sc:
                        u2 = best_by_sc.get(sc0) or u0
                        if u2 not in merged:
                            merged.append(u2)
                    else:
                        if u0 not in merged:
                            merged.append(u0)
                # Append any additional scs discovered by line-scan (rare)
                for sc0 in order_sc:
                    u2 = best_by_sc.get(sc0)
                    if u2 and u2 not in merged:
                        merged.append(u2)
                share_urls = merged
    except Exception:
        biz.detail(
            "ℹ️ 解析分享链接密码时出错：无法从多行文本中匹配分享链接和密码。可能原因：文本格式不符合预期或正则匹配失败。影响：密码可能未能自动附加到分享链接",
        )
        pass

    # Heuristic: if a share URL is provided *without* password in the URL itself,
    # users often paste the code separately like "提取码：abcd" or "密码 abcd".
    #
    # We only auto-attach when:
    # - Exactly one share URL is present (avoid ambiguity)
    # - parse_share_url() yields a share_code but no receive_code
    try:
        if len(share_urls) == 1:
            from integrations.share115 import parse_share_url as _psu

            sc, rc = _psu(share_urls[0])
            if sc and (not (rc or "").strip()):
                m = re.search(
                    r"(?i)(?:提取码|提取碼|取码|密码|password|pwd|code)\s*[:：=\-]?\s*([0-9A-Za-z]{3,16})",
                    t,
                )
                if m:
                    code = str(m.group(1) or "").strip()
                    if code:
                        # Preserve existing URL; just append password if missing.
                        # Use canonical query param for consistency.
                        share_urls = [get_115_share_url(sc, code)]
    except Exception:
        biz.detail(
            "ℹ️ 自动附加提取码时出错：无法将单独的提取码附加到分享链接。可能原因：分享链接解析失败或提取码格式不正确。影响：用户可能需要手动输入提取码",
        )
        pass
    telegra_urls = _extract_telegra_urls(t)

    # 115 offline: magnet/ed2k/thunder/qqdl/flashget/ftp (exclude share links)
    offline_urls = extract_cloud115_offline_urls(t)
    if not offline_urls and ("ed2k://" in t.lower() or "magnet:?" in t.lower()):
        biz.warn(
            "⚠️ 离线链接解析失败：检测到 ed2k/magnet 链接但未能提取可提交的 115 离线 URL。建议检查链接是否完整、是否被换行截断。",
            stage="115_parse",
            原因="no_115_url",
            文本片段=t[:200],
        )

    # Extract all http(s) urls for H set (also used to derive HDHive urls)
    http_ctx = _extract_http_urls_with_context(raw)
    [u for u, _ctx in http_ctx]

    # HDHive URLs are treated as an explicit actionable type (not part of http_other fallback).
    hdhive_urls: list[str] = []
    try:
        for u, _ctx in http_ctx:
            ex = extract_hdhive_url(u)
            if ex and ex not in hdhive_urls:
                hdhive_urls.append(ex)
    except Exception:
        biz.warn(
            "⚠️ 解析 HDHive 链接失败：无法从消息中的网页链接中识别 HDHive 类型。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：URL 列表结构异常或匹配规则错误。"
            "影响：HDHive 链接可能会被当作普通网页链接处理",
            stage="url_parse",
            exc_info=True,
        )
        hdhive_urls = []

    # Filter out ShareSet / telegra / offline-protocol / HDHive outputs
    share_set = set(share_urls)
    telegra_set = set(telegra_urls)
    offline_set = set(offline_urls)

    http_other_urls: list[str] = []
    http_other_ctx: dict[str, str] = {}

    for u, ctx in http_ctx:
        if u in share_set:
            continue
        if u in telegra_set:
            continue
        if u in offline_set:
            continue
        if extract_hdhive_url(u):
            continue
        # Exclude any 115 share links not caught above, but ONLY when they are truly valid.
        # Avoid substring false-positives like `https://example.com/115.com/s/abcd` and
        # boundary bugs like `https://evil115.com/s/abcd`.
        try:
            from integrations.share115 import parse_share_url as _psu

            sc, _rc = _psu(u)
            if sc:
                continue
        except (ValueError, TypeError, ImportError) as e:
            # Fallback: conservative host check
            biz.detail(f"解析分享链接失败，使用保守检查 - 地址={u[:50] if u else 'N/A'}, 原因={type(e).__name__}")
            try:
                pu = urlparse(u)
                host = str(pu.netloc or "").lower()
                if host == "telegra.ph" or host.endswith(".telegra.ph"):
                    continue
            except (ValueError, TypeError) as e2:
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：URL解析失败（已忽略） - 地址={u[:30] if u else 'N/A'}, 原因={type(e2).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
        if u not in http_other_ctx:
            http_other_urls.append(u)
            http_other_ctx[u] = ctx

    # Optional per-message directory override: dir=123456
    wp_override = None
    try:
        mdir = re.search(r"(?:^|\s)dir\s*[:=]\s*(\d{1,12})(?:\s|$)", t, re.I)
        if mdir:
            wp_override = int(mdir.group(1))
    except Exception:
        biz.detail(
            "ℹ️ 解析目录覆盖参数时出错：无法从文本中提取 dir=xxx 参数。可能原因：正则匹配失败或参数格式不正确。影响：将不使用目录覆盖",
        )
        wp_override = None

    # Extract best-effort hint_text (used by share-flow TMDB resolve)
    hint_text = ""
    hint_text_raw = ""
    try:
        # NOTE: `t` is normalized (newlines collapsed). Keep a raw variant for
        # forwarded cards where the first line contains the real title/year.
        base_norm = _url_re().sub(" ", t)
        base_norm = _tmdb_explicit_re().sub(" ", base_norm)
        base_norm = _tmdb_re().sub(" ", base_norm)

        base_raw = _url_re().sub(" ", raw)
        base_raw = _tmdb_explicit_re().sub(" ", base_raw)
        base_raw = _tmdb_re().sub(" ", base_raw)

        # Preserve line breaks for forwarded cards (clean title/year extraction).
        raw0 = re.sub(r"[ \t]+", " ", base_raw).strip()
        raw0 = _clean_hint_text_raw(raw0)
        hint_text_raw = raw0

        # Legacy one-line hint_text (kept for backward-compatibility).
        hint1 = re.sub(r"\s+", " ", base_norm).strip()
        hint1 = _clean_hint_text(hint1)
        hint_text = hint1
    except Exception:
        biz.detail(
            "ℹ️ 提取提示文本时出错：无法从消息中提取用于 TMDB 匹配的提示文本。可能原因：正则替换失败或文本格式异常。影响：TMDB 自动识别可能不准确",
            exc_info=True,
        )
        hint_text = ""
        hint_text_raw = ""
    # season hint from hint_text (or full text fallback)
    season = None
    try:
        _title, _year, _season = parse_title_year_from_filename(hint_text or t)
        if _season is not None:
            season = int(_season)
    except Exception:
        biz.detail(
            "ℹ️ 解析季数时出错：无法从文本中提取季数信息。可能原因：文件名格式不符合预期。影响：将不预设季数，用户可手动选择",
        )
        season = None

    # explicit tmdb markers
    tmdb_id = None
    tm2 = _tmdb_explicit_re().search(t)
    if tm2:
        try:
            tmdb_id = int(tm2.group(1))
        except Exception:
            biz.detail(
                "ℹ️ 解析显式 TMDB ID 时出错：无法将 TMDB 标记转换为整数。可能原因：ID 格式不正确。影响：将忽略该 TMDB 标记",
            )
            tmdb_id = None
    else:
        tm = _tmdb_re().search(t)
        if tm:
            try:
                gid = tm.group(1) or tm.group(2)
                if gid:
                    tmdb_id = int(gid)
            except Exception:
                biz.detail(
                    "ℹ️ 解析 TMDB ID 时出错：无法将 TMDB 标记转换为整数。可能原因：ID 格式不正确。影响：将忽略该 TMDB 标记",
                )
                tmdb_id = None

    if share_urls or telegra_urls or offline_urls or hdhive_urls or http_other_urls:
        out["kind"] = "url_sets"
        out["share_urls"] = share_urls
        out["telegra_urls"] = telegra_urls
        out["offline_urls"] = offline_urls
        out["hdhive_urls"] = hdhive_urls
        out["http_other_urls"] = http_other_urls
        if http_other_ctx:
            out["http_other_ctx"] = http_other_ctx
        if wp_override is not None:
            out["wp_path_id"] = wp_override
        if hint_text_raw:
            out["hint_text_raw"] = hint_text_raw
        if hint_text:
            out["hint_text"] = hint_text
        if season is not None:
            out["season"] = season
        if tmdb_id is not None:
            out["tmdb_id"] = tmdb_id
        return out

    out["kind"] = "text"
    out["text"] = t
    return out
