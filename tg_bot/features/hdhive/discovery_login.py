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
    extract_manifest_chunk_paths,
    extract_named_action_ids,
    extract_static_js_urls,
    extract_strong_action_ids,
    fallback_hex_candidates,
    iter_candidates_from_js,
    order_chunks_by_frequency,
)
from .discovery_scoring import score_login_context

biz = get_biz_logger(__name__)

HTML_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def build_router_state_tree_login_auth_safe() -> str:
    tree = [
        "",
        {
            "children": [
                "(auth)",
                {
                    "children": [
                        "login",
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
        True,
    ]
    raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False)
    return quote(raw, safe="()")


def probe_login_action_exists(*, action_id: str, redirect: str = "/user/dashboard") -> tuple[bool, dict]:
    url = f"{HDHIVE_BASE_URL}/login"
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.3 Mobile/15E148 Safari/604.1",
        "Accept": "text/x-component",
        "Content-Type": "text/plain;charset=UTF-8",
        "Origin": HDHIVE_BASE_URL,
        "Referer": f"{HDHIVE_BASE_URL}/login?redirect={redirect}",
        "Next-Action": action_id,
        "Next-Router-State-Tree": build_router_state_tree_login_auth_safe(),
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Accept-Language": "zh-CN,zh-Hans;q=0.9",
    }
    start = time.time()

    try:
        with httpx.Client(headers=headers, timeout=20.0, follow_redirects=False) as client:
            client.get(url, params={"redirect": redirect}, headers={"Accept": "text/html"})
            response = client.post(url, params={"redirect": redirect}, content='[{"username":"","password":""},"/"]')
    except Exception as exc:
        return False, {"probe_error": type(exc).__name__, "elapsed_ms": int((time.time() - start) * 1000)}

    body_head = (response.text or "")[:120]
    not_found = response.status_code == 404 and "Server action not found" in body_head
    return (not not_found), {
        "status_code": response.status_code,
        "content_type": (response.headers.get("content-type") or "")[:80],
        "set_cookie_keys": [key.split("=")[0] for key in (response.headers.get("set-cookie") or "").split(",") if key.strip()],
        "body_head": body_head,
        "elapsed_ms": int((time.time() - start) * 1000),
    }


def _fetch_login_page(url: str) -> tuple[str, str | None] | None:
    try:
        with httpx.Client(headers=HTML_HEADERS, timeout=20.0, follow_redirects=False) as client:
            response = client.get(url)
    except Exception as exc:
        biz.fail(
            "❌ 获取 HDHive 登录页失败：无法开始识别登录动作ID。建议：检查网络/站点可达性；必要时先在浏览器确认站点可访问。",
            exc_info=(type(exc), exc, exc.__traceback__),
            地址=url,
        )
        return None

    if response.status_code >= 400:
        biz.fail(
            "❌ 获取 HDHive 登录页失败：服务端返回错误状态码，无法识别登录动作ID。建议：稍后重试；如持续发生请检查站点状态/网络。",
            状态码=response.status_code,
            地址=str(response.url),
            响应片段=(response.text or "")[:200],
        )
        return None

    html = response.text or ""
    return html, extract_build_id(html)


def _load_login_chunks(*, html: str, build_id: str | None) -> set[str]:
    chunks = extract_static_js_urls(html)
    for path in extract_manifest_chunk_paths(html):
        chunks.add("/_next/" + path.lstrip("/"))
    return extend_chunks_with_manifest(
        chunks=chunks,
        build_id=build_id,
        user_agent=HTML_HEADERS["User-Agent"],
        warn_message="⚠️ 获取 build manifest 失败：将继续仅基于登录页脚本进行识别（可能降低成功率）。建议：检查网络/代理/站点可达性后重试。",
    )


def _pick_login_chunks(html: str, chunks: set[str]) -> list[str]:
    def _prio(url_value: str) -> tuple[int, int]:
        lower_url = (url_value or "").lower()
        if "login" in lower_url or "auth" in lower_url:
            return (0, len(lower_url))
        if "app/" in lower_url or "pages/" in lower_url:
            return (1, len(lower_url))
        return (2, len(lower_url))

    return sorted(order_chunks_by_frequency(html, chunks), key=_prio)[:30]


def _exact_login_action_bonus(named_actions: dict[str, set[str]], action_id: str) -> int:
    names = {name.lower() for name in named_actions.get(action_id, set())}
    return 100 if "login" in names else 0


def _collect_login_candidates(to_scan: list[str]) -> tuple[dict[str, int], dict[str, int], set[str], int]:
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
                "⚠️ 扫描登录页脚本失败：网络异常，已跳过继续（不影响其余脚本扫描）。建议：检查网络/代理/站点可达性后重试。",
                exc_info=(type(exc), exc, exc.__traceback__),
                脚本=chunk_url,
            )
            continue

        if response.status_code >= 400:
            biz.warn(
                "⚠️ 扫描登录页脚本失败：服务端返回错误状态码，已跳过继续（不影响其余脚本扫描）。建议：检查站点状态/网络后重试。",
                脚本=chunk_url,
                状态码=response.status_code,
            )
            continue

        scanned += 1
        js = response.text or ""
        named_actions = extract_named_action_ids(js)
        exact_login_ids = {action_id for action_id in named_actions if _exact_login_action_bonus(named_actions, action_id)}
        strong.update(exact_login_ids)

        generic_strong_ids = extract_strong_action_ids(js)
        if generic_strong_ids:
            strong_ids = generic_strong_ids | exact_login_ids
            strong.update(strong_ids)
            for action_id in strong_ids:
                freq[action_id] = freq.get(action_id, 0) + 1
                idx = js.find(action_id)
                score = 10 + _exact_login_action_bonus(named_actions, action_id)
                if idx >= 0:
                    score += score_login_context(js[max(0, idx - 800) : min(len(js), idx + 800)])
                best[action_id] = max(best.get(action_id, 0), score)
            continue

        ids = iter_candidates_from_js(js) or fallback_hex_candidates(js, limit=200)
        if len(ids) > 400:
            ids = set(list(ids)[:400])

        for action_id in ids:
            freq[action_id] = freq.get(action_id, 0) + 1
            idx = js.find(action_id)
            score = _exact_login_action_bonus(named_actions, action_id)
            if idx >= 0:
                score += score_login_context(js[max(0, idx - 800) : min(len(js), idx + 800)])
            if score > best.get(action_id, -1):
                best[action_id] = score

    return best, freq, strong, scanned


def _rank_login_candidates(best: dict[str, int], freq: dict[str, int], strong: set[str]) -> list[tuple[str, int]]:
    def _rank_key(item: tuple[str, int]) -> tuple[int, int, int, str]:
        action_id, score = item
        return (1 if action_id in strong else 0, int(score), int(freq.get(action_id, 0)), action_id)

    return sorted(best.items(), key=_rank_key, reverse=True)


def discover_login_action_id() -> ActionDiscoveryResult | None:
    start = time.time()
    url = f"{HDHIVE_BASE_URL}/login"

    with biz.entry(domain="HDHive", action="识别登录动作ID"):
        page = _fetch_login_page(url)
        if page is None:
            return None

        html, build_id = page
        chunks = _load_login_chunks(html=html, build_id=build_id)
        if not chunks:
            biz.warn(
                "⚠️ 未在登录页 HTML 中发现 _next chunk 脚本：无法识别登录动作ID，将回退到内置常量。建议：若频繁出现请更新识别逻辑或使用覆盖配置。",
                构建ID=build_id,
            )
            return None

        to_scan = _pick_login_chunks(html, chunks)
        biz.step("开始扫描登录页脚本以识别登录动作ID。", 构建ID=build_id, 脚本数=len(to_scan))

        best, freq, strong, scanned = _collect_login_candidates(to_scan)
        candidates_seen = len(best)
        if not best:
            biz.warn(
                "⚠️ 未能从登录脚本中提取到候选动作ID：将回退到内置常量。建议：可在后台配置 HDHIVE_LOGIN_ACTION_ID_OVERRIDE，或更新识别规则以适配站点变更。",
                构建ID=build_id,
                扫描脚本=scanned,
                用时毫秒=int((time.time() - start) * 1000),
            )
            return None

        ranked = _rank_login_candidates(best, freq, strong)
        verified = 0
        for action_id, score in ranked[:30]:
            ok, meta = probe_login_action_exists(action_id=action_id)
            verified += 1
            if not ok:
                continue

            biz.ok(
                "✅ 已识别到登录动作ID：已通过服务端验证，后续登录将使用该ID（并缓存）。",
                构建ID=build_id,
                评分=score,
                扫描脚本=scanned,
                候选数=candidates_seen,
                已验证=verified,
                用时毫秒=int((time.time() - start) * 1000),
                动作ID=action_id[:10] + "…",
                probe_status=meta.get("status_code"),
                probe_content_type=meta.get("content_type"),
            )
            return ActionDiscoveryResult(
                action_id=action_id,
                build_id=build_id,
                score=int(score),
                chunks_scanned=int(scanned),
                candidates_seen=int(candidates_seen),
                ts=int(time.time()),
            )

        biz.warn(
            "⚠️ 未能识别到有效的登录动作ID：候选均被服务端拒绝（Server action not found）。建议：站点可能已更新；请稍后重试，或在后台配置 "
            "HDHIVE_LOGIN_ACTION_ID_OVERRIDE 以救急。",
            构建ID=build_id,
            扫描脚本=scanned,
            候选数=candidates_seen,
            已验证=verified,
            用时毫秒=int((time.time() - start) * 1000),
            top_scores=[score for _action_id, score in ranked[:5]],
        )
        return None
