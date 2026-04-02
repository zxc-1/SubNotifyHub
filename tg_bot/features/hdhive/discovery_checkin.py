from __future__ import annotations

import json
import time
from urllib.parse import quote

import httpx

from core.logging import get_biz_logger

from .action_discovery import ActionDiscoveryResult
from .constants import HDHIVE_BASE_URL
from .discovery_chunks import (
    extend_chunks_with_manifest,
    extract_build_id,
    extract_static_js_urls,
    extract_strong_action_ids,
    fallback_hex_candidates,
    iter_candidates_from_js,
    order_chunks_by_frequency,
)
from .discovery_scoring import score_checkin_context

biz = get_biz_logger(__name__)

HTML_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def build_router_state_tree_dashboard_app_safe() -> str:
    tree = [
        "",
        {
            "children": [
                "(app)",
                {
                    "children": [
                        "user",
                        {
                            "children": [
                                "dashboard",
                                {"children": ["__PAGE__", {}, None, None]},
                                None,
                                None,
                            ]
                        },
                        None,
                        None,
                    ]
                },
                None,
                None,
            ]
        },
        None,
        None,
        True,
    ]
    raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False)
    return quote(raw, safe="()")


def probe_checkin_action_exists(*, action_id: str, cookies: dict[str, str]) -> tuple[bool, dict]:
    url = f"{HDHIVE_BASE_URL}/user/dashboard"
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.3 Mobile/15E148 Safari/604.1",
        "Accept": "text/x-component",
        "Content-Type": "text/plain;charset=UTF-8",
        "Origin": HDHIVE_BASE_URL,
        "Referer": f"{HDHIVE_BASE_URL}/user/dashboard",
        "Next-Action": action_id,
        "Next-Router-State-Tree": build_router_state_tree_dashboard_app_safe(),
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Accept-Language": "zh-CN,zh-Hans;q=0.9",
    }
    start = time.time()

    try:
        with httpx.Client(headers=headers, cookies=cookies, timeout=20.0, follow_redirects=False) as client:
            response = client.post(url, content="[false]")
    except Exception as exc:
        return False, {"probe_error": type(exc).__name__, "elapsed_ms": int((time.time() - start) * 1000)}

    body_head = (response.text or "")[:180]
    low = body_head.lower()
    not_found = response.status_code == 404 and (
        "server action not found" in body_head or "failed to find server action" in low or "action not found" in low or "unknown action" in low
    )
    return (not not_found), {
        "status_code": response.status_code,
        "content_type": (response.headers.get("content-type") or "")[:80],
        "location": (response.headers.get("location") or "")[:120],
        "not_found": not_found,
        "body_head": body_head,
        "elapsed_ms": int((time.time() - start) * 1000),
    }


def _try_get_build_id_from_login() -> str | None:
    try:
        with httpx.Client(headers=HTML_HEADERS, timeout=20.0, follow_redirects=False) as client:
            response = client.get(f"{HDHIVE_BASE_URL}/login")
    except Exception:
        return None

    if response.status_code < 400:
        return extract_build_id(response.text or "")
    return None


def _fetch_dashboard_page(url: str, cookies: dict[str, str]) -> tuple[str, str | None] | None:
    try:
        with httpx.Client(headers=HTML_HEADERS, cookies=cookies, timeout=20.0, follow_redirects=False) as client:
            response = client.get(url)
    except Exception as exc:
        biz.fail(
            "❌ 获取 HDHive Dashboard 页面失败：无法开始识别签到动作ID。建议：检查网络/账号是否可用。",
            exc_info=(type(exc), exc, exc.__traceback__),
            地址=url,
        )
        return None

    if response.status_code >= 400:
        biz.fail(
            "❌ 获取 HDHive Dashboard 页面失败：服务端返回错误状态码，无法识别签到动作ID。建议：检查登录态/网络/站点状态后重试。",
            状态码=response.status_code,
            地址=str(response.url),
            响应片段=(response.text or "")[:200],
        )
        return None

    html = response.text or ""
    build_id = extract_build_id(html) or _try_get_build_id_from_login()
    return html, build_id


def _load_dashboard_chunks(*, html: str, build_id: str | None) -> set[str]:
    return extend_chunks_with_manifest(
        chunks=extract_static_js_urls(html),
        build_id=build_id,
        user_agent=HTML_HEADERS["User-Agent"],
        warn_message="⚠️ 获取 build manifest 失败：将继续仅基于 Dashboard HTML 脚本进行识别（可能降低成功率）。建议：检查网络/代理/站点可达性后重试。",
    )


def _pick_dashboard_chunks(html: str, chunks: set[str]) -> list[str]:
    def _prio(url_value: str) -> tuple[int, int]:
        lower_url = (url_value or "").lower()
        if "dashboard" in lower_url:
            return (0, len(lower_url))
        if "/user/" in lower_url or "user" in lower_url:
            return (1, len(lower_url))
        if "app/" in lower_url or "pages/" in lower_url:
            return (2, len(lower_url))
        return (3, len(lower_url))

    return sorted(order_chunks_by_frequency(html, chunks), key=_prio)[:40]


def _collect_checkin_candidates(to_scan: list[str]) -> tuple[dict[str, int], dict[str, int], set[str], int]:
    best: dict[str, int] = {}
    freq: dict[str, int] = {}
    strong: set[str] = set()
    scanned = 0

    for chunk_url in to_scan:
        js_url = f"{HDHIVE_BASE_URL}{chunk_url}"
        try:
            with httpx.Client(headers={"User-Agent": HTML_HEADERS["User-Agent"]}, timeout=20.0) as client:
                response = client.get(js_url)
        except Exception as exc:
            biz.warn(
                "⚠️ 扫描 Dashboard 脚本失败：网络异常，已跳过继续（不影响其余脚本扫描）。建议：检查网络/代理/站点可达性后重试。",
                exc_info=(type(exc), exc, exc.__traceback__),
                脚本=chunk_url,
            )
            continue

        if response.status_code >= 400:
            biz.warn(
                "⚠️ 扫描 Dashboard 脚本失败：服务端返回错误状态码，已跳过继续（不影响其余脚本扫描）。建议：检查站点状态/网络后重试。",
                脚本=chunk_url,
                状态码=response.status_code,
            )
            continue

        scanned += 1
        js = response.text or ""
        strong_ids = extract_strong_action_ids(js)
        if strong_ids:
            strong.update(strong_ids)

        ids = iter_candidates_from_js(js) or fallback_hex_candidates(js, limit=250)
        if len(ids) > 500:
            ids = set(list(ids)[:500])

        for action_id in ids:
            freq[action_id] = freq.get(action_id, 0) + 1
            idx = js.find(action_id)
            score = 0
            if idx >= 0:
                score = score_checkin_context(js[max(0, idx - 800) : min(len(js), idx + 800)])
                if action_id in strong_ids:
                    score += 10
            if score > best.get(action_id, -1):
                best[action_id] = score

    return best, freq, strong, scanned


def _rank_checkin_candidates(best: dict[str, int], freq: dict[str, int], strong: set[str]) -> list[tuple[str, int]]:
    def _rank_key(item: tuple[str, int]) -> tuple[int, int, int, str]:
        action_id, score = item
        return (1 if action_id in strong else 0, int(score), int(freq.get(action_id, 0)), action_id)

    return sorted(best.items(), key=_rank_key, reverse=True)


def _pick_verified_checkin_candidate(
    ranked: list[tuple[str, int]],
    cookies: dict[str, str],
) -> tuple[tuple[str, int] | None, int]:
    verified = 0
    any_probe_error = False
    picked: tuple[str, int] | None = None

    for action_id, score in ranked[:15]:
        if score < 1:
            continue
        ok, meta = probe_checkin_action_exists(action_id=action_id, cookies=cookies)
        verified += 1
        if meta.get("probe_error"):
            any_probe_error = True
            continue
        if ok:
            picked = (action_id, score)
            break

    if picked or not ranked:
        return picked, verified

    action_id, score = ranked[0]
    if score >= 2 or any_probe_error:
        return (action_id, score), verified
    return None, verified


def discover_checkin_action_id(*, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    start = time.time()
    url = f"{HDHIVE_BASE_URL}/user/dashboard"

    with biz.entry(domain="HDHive", action="识别签到动作ID"):
        page = _fetch_dashboard_page(url, cookies)
        if page is None:
            return None

        html, build_id = page
        html_chunks = extract_static_js_urls(html)
        chunks = _load_dashboard_chunks(html=html, build_id=build_id)
        if not chunks:
            biz.warn(
                "⚠️ 未在 Dashboard HTML 中发现 _next 脚本：无法识别签到动作ID，将回退到内置常量。建议：若频繁出现请更新识别逻辑或使用覆盖配置。",
                构建ID=build_id,
            )
            return None

        to_scan = _pick_dashboard_chunks(html, chunks)
        biz.step(
            "开始扫描 Dashboard 脚本以识别签到动作ID。",
            构建ID=build_id,
            脚本数=len(to_scan),
            html发现=len(html_chunks),
            额外脚本=max(0, len(to_scan) - len(html_chunks)),
        )

        best, freq, strong, scanned = _collect_checkin_candidates(to_scan)
        candidates_seen = len(best)
        elapsed_ms = int((time.time() - start) * 1000)
        if not best:
            biz.warn(
                "⚠️ 识别签到动作ID失败：未能从脚本中提取到候选动作ID，将回退到内置常量。建议：可稍后重试，或在高级设置中手动配置 "
                "HDHIVE_CHECKIN_ACTION_ID_OVERRIDE。",
                构建ID=build_id,
                scanned_chunks=scanned,
                candidates_seen=0,
                elapsed_ms=elapsed_ms,
            )
            return None

        ranked = _rank_checkin_candidates(best, freq, strong)
        picked, verified = _pick_verified_checkin_candidate(ranked, cookies)
        if picked is None:
            biz.warn(
                "⚠️ 识别签到动作ID失败：已扫描脚本但未找到高置信候选，将回退到内置常量。建议：可稍后重试，或在高级设置中手动配置 "
                "HDHIVE_CHECKIN_ACTION_ID_OVERRIDE。",
                best_score=ranked[0][1],
                构建ID=build_id,
                scanned_chunks=scanned,
                candidates_seen=candidates_seen,
                已验证=verified,
                elapsed_ms=elapsed_ms,
            )
            return None

        action_id, score = picked
        biz.ok(
            "✅ 识别签到动作ID成功：已从脚本中推断出当前动作ID。",
            动作ID前缀=action_id[:10] + "…",
            分数=score,
            构建ID=build_id,
            scanned_chunks=scanned,
            candidates_seen=candidates_seen,
            已验证=verified,
            elapsed_ms=elapsed_ms,
        )
        return ActionDiscoveryResult(
            action_id=action_id,
            build_id=build_id,
            score=int(score),
            chunks_scanned=int(scanned),
            candidates_seen=int(candidates_seen),
            ts=int(time.time()),
        )
