from __future__ import annotations

import json
import time

import httpx

from core.logging import get_biz_logger

from .action_discovery import ActionDiscoveryResult
from .constants import HDHIVE_BASE_URL
from .discovery_chunks import (
    extend_chunks_with_manifest,
    extract_build_id,
    extract_named_action_ids,
    extract_static_js_urls,
    iter_candidates_from_js,
    order_chunks_by_frequency,
)
from .discovery_scoring import (
    score_resource_decrypt_context,
    score_resource_encrypt_context,
    score_resource_unlock_context,
    score_resource_url_context,
)
from .router_state import build_router_state_tree_for_path

biz = get_biz_logger(__name__)

HTML_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
ACTION_HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15",
    "Accept": "text/x-component",
    "Content-Type": "text/plain;charset=UTF-8",
    "Origin": HDHIVE_BASE_URL,
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
    "Accept-Language": "zh-CN,zh-Hans;q=0.9",
}


def probe_action_exists_on_route(*, action_id: str, referer_path: str, cookies: dict[str, str], payload_arg: str) -> tuple[bool, dict]:
    url = f"{HDHIVE_BASE_URL}{referer_path}"
    headers = {
        **ACTION_HEADERS,
        "Referer": url,
        "Next-Action": action_id,
    }
    tree = build_router_state_tree_for_path(referer_path)
    if tree:
        headers["Next-Router-State-Tree"] = tree

    start = time.time()
    try:
        with httpx.Client(headers=headers, cookies=cookies, timeout=20.0, follow_redirects=False) as client:
            client.get(url, headers={"Accept": "text/html"})
            response = client.post(url, content=json.dumps([payload_arg]))
    except Exception as exc:
        return False, {"probe_error": type(exc).__name__, "elapsed_ms": int((time.time() - start) * 1000)}

    body_head = (response.text or "")[:160]
    not_found = response.status_code == 404 and "Server action not found" in body_head
    return (not not_found), {
        "status_code": response.status_code,
        "content_type": (response.headers.get("content-type") or "")[:80],
        "body_head": body_head,
        "elapsed_ms": int((time.time() - start) * 1000),
    }


def parse_flight_line1(resp_text: str):
    for line in (resp_text or "").strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("1:"):
            raw = line[2:].strip()
            try:
                return json.loads(raw)
            except Exception:
                return {"raw": raw}
    return {"raw": (resp_text or "")[:300]}


def _fetch_resource_page(
    *,
    referer_path: str,
    cookies: dict[str, str],
    action_label: str,
    log_action: str,
) -> tuple[str, str, str | None] | None:
    url = f"{HDHIVE_BASE_URL}{referer_path}"

    try:
        with httpx.Client(headers=HTML_HEADERS, cookies=cookies, timeout=20.0, follow_redirects=False) as client:
            response = client.get(url)
    except Exception as exc:
        biz.fail(
            f"❌ 获取 HDHive 资源页失败：无法开始识别{action_label}。建议：检查网络/Cloudflare/登录态是否有效。",
            地址=url,
            路由=referer_path,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return None

    if response.status_code == 404:
        biz.warn(
            f"⚠️ 资源页不存在：服务端返回 404，无法识别{action_label}（可能是路由已变更或资源被删除）。建议：确认资源页路由是否正确，或切换候选路由后重试。",
            地址=str(response.url),
            路由=referer_path,
            动作=log_action,
        )
        return None

    if response.status_code >= 400:
        biz.fail(
            f"❌ 获取 HDHive 资源页失败：服务端返回错误状态码，无法识别{action_label}。建议：检查登录态/网络/站点状态。",
            地址=str(response.url),
            路由=referer_path,
            状态码=response.status_code,
            响应片段=(response.text or "")[:200],
        )
        return None

    html = response.text or ""
    return url, html, extract_build_id(html)


def _load_resource_chunks(*, html: str, build_id: str | None) -> set[str]:
    return extend_chunks_with_manifest(
        chunks=extract_static_js_urls(html),
        build_id=build_id,
        user_agent=HTML_HEADERS["User-Agent"],
        warn_message="⚠️ 获取 build manifest 失败：将继续仅基于资源页脚本进行识别（可能降低成功率）。",
    )


def _pick_resource_chunks(html: str, chunks: set[str]) -> list[str]:
    def _prio(url_value: str) -> tuple[int, int]:
        lower_url = (url_value or "").lower()
        if "resource" in lower_url:
            return (0, len(lower_url))
        return (1, len(lower_url))

    return sorted(order_chunks_by_frequency(html, chunks), key=_prio)[:30]


def _fetch_chunk_text(chunk_url: str) -> str:
    try:
        with httpx.Client(headers={"User-Agent": HTML_HEADERS["User-Agent"]}, timeout=20.0) as client:
            response = client.get(f"{HDHIVE_BASE_URL}{chunk_url}")
    except Exception as exc:
        biz.warn(
            "⚠️ 读取 HDHive 布局脚本失败：将继续使用广泛扫描兼容链路。",
            脚本=chunk_url,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return ""
    if response.status_code >= 400:
        return ""
    return response.text or ""


def _find_named_cipher_action_id(*, kind: str, chunks: set[str]) -> tuple[str, int, dict[str, str]]:
    expected_names = {"encrypt", "encrypte"} if kind == "encrypt" else {"decrypt"}
    layout_chunks = sorted(chunk for chunk in chunks if "/app/layout-" in chunk)
    scanned = 0
    prefetched: dict[str, str] = {}
    for chunk_url in layout_chunks:
        js = _fetch_chunk_text(chunk_url)
        prefetched[chunk_url] = js
        scanned += 1
        for action_id, action_names in extract_named_action_ids(js).items():
            if expected_names.intersection(action_names):
                return action_id, scanned, prefetched
    return "", scanned, prefetched


def _scan_resource_candidates(
    *,
    to_scan: list[str],
    score_fn,
    prefetched_chunks: dict[str, str] | None = None,
) -> tuple[dict[str, int], dict[str, int], int, int]:
    scored: dict[str, int] = {}
    freq: dict[str, int] = {}
    scanned = 0
    candidates_seen = 0

    for chunk_url in to_scan:
        if prefetched_chunks is not None and chunk_url in prefetched_chunks:
            scanned += 1
            js = prefetched_chunks[chunk_url]
        else:
            js_url = f"{HDHIVE_BASE_URL}{chunk_url}"
            try:
                with httpx.Client(headers={"User-Agent": HTML_HEADERS["User-Agent"]}, timeout=20.0) as client:
                    response = client.get(js_url)
            except Exception as exc:
                biz.warn(
                    "⚠️ 扫描资源页脚本失败：网络异常，已跳过继续（不影响其余脚本扫描）。",
                    脚本=chunk_url,
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
                continue

            if response.status_code >= 400:
                biz.warn(
                    "⚠️ 扫描资源页脚本失败：服务端返回错误状态码，已跳过继续（不影响其余脚本扫描）。",
                    脚本=chunk_url,
                    状态码=response.status_code,
                )
                continue

            scanned += 1
            js = response.text or ""
        ids = iter_candidates_from_js(js)
        if not ids:
            continue

        candidates_seen += len(ids)
        for action_id in ids:
            idx = js.find(action_id)
            if idx < 0:
                continue
            score = score_fn(js[max(0, idx - 900) : min(len(js), idx + 900)])
            if score > scored.get(action_id, -(10**9)):
                scored[action_id] = score
            freq[action_id] = freq.get(action_id, 0) + 1

    return scored, freq, scanned, candidates_seen


def _rank_resource_candidates(scored: dict[str, int], freq: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(scored.items(), key=lambda item: (-item[1], -freq.get(item[0], 0)))


def _post_route_action(
    *,
    referer_path: str,
    action_id: str,
    cookies: dict[str, str],
    payload_arg: str,
) -> httpx.Response:
    url = f"{HDHIVE_BASE_URL}{referer_path}"
    headers = {**ACTION_HEADERS, "Referer": url, "Next-Action": action_id}
    tree = build_router_state_tree_for_path(referer_path)
    if tree:
        headers["Next-Router-State-Tree"] = tree

    with httpx.Client(headers=headers, cookies=cookies, timeout=20.0, follow_redirects=False) as client:
        client.get(url, headers={"Accept": "text/html"})
        return client.post(url, content=json.dumps([payload_arg]))


def _verify_unlock_candidate(
    *,
    action_id: str,
    referer_path: str,
    slug: str,
    cookies: dict[str, str],
) -> tuple[bool, str]:
    try:
        response = _post_route_action(
            referer_path=referer_path,
            action_id=action_id,
            cookies=cookies,
            payload_arg=slug,
        )
    except Exception as exc:
        biz.warn(
            "⚠️ 验证候选解锁动作失败：网络异常，将继续验证下一个候选（不影响其他候选）。建议：检查网络/代理/站点可达性。",
            动作ID=action_id[:10] + "…",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return False, ""

    payload = parse_flight_line1(response.text or "")
    if isinstance(payload, dict):
        resp_obj = payload.get("response")
        if isinstance(resp_obj, dict) and resp_obj.get("success") is True:
            result_data = resp_obj.get("data")
            if isinstance(result_data, dict) and ("full_url" in result_data or "url" in result_data):
                return True, ""
    return False, (response.text or "")[:200]


def _verify_url_candidate(
    *,
    action_id: str,
    referer_path: str,
    slug: str,
    cookies: dict[str, str],
) -> tuple[bool, str]:
    try:
        response = _post_route_action(
            referer_path=referer_path,
            action_id=action_id,
            cookies=cookies,
            payload_arg=slug,
        )
    except Exception as exc:
        biz.warn(
            "⚠️ 验证候选资源链接动作失败：网络异常，将继续验证下一个候选（不影响其他候选）。建议：检查网络/代理/站点可达性。",
            动作ID=action_id[:10] + "…",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return False, ""

    payload = parse_flight_line1(response.text or "")
    if isinstance(payload, dict):
        resp_obj = payload.get("response")
        if isinstance(resp_obj, dict) and resp_obj.get("success") is True:
            result_data = resp_obj.get("data")
            if isinstance(result_data, dict) and ("full_url" in result_data or "url" in result_data):
                return True, str(resp_obj.get("message") or "")
    return False, (response.text or "")[:200]


def _pick_verified_unlock_candidate(
    *,
    ranked: list[tuple[str, int]],
    referer_path: str,
    slug: str,
    cookies: dict[str, str],
) -> tuple[tuple[str, int] | None, int]:
    verified = 0
    for action_id, score in ranked[:12]:
        ok, meta = probe_action_exists_on_route(
            action_id=action_id,
            referer_path=referer_path,
            cookies=cookies,
            payload_arg=slug,
        )
        verified += 1
        if not ok:
            biz.detail("候选动作ID被拒绝：疑似 actionId 已过期。", 动作ID=action_id[:10] + "…", probe=meta)
            continue

        matched, response_snippet = _verify_unlock_candidate(
            action_id=action_id,
            referer_path=referer_path,
            slug=slug,
            cookies=cookies,
        )
        if matched:
            return (action_id, score), verified

        biz.detail(
            "候选动作ID存在但响应不符合解锁格式：继续验证下一个候选。",
            动作ID=action_id[:10] + "…",
            评分=score,
            响应片段=response_snippet,
        )

    return None, verified


def _pick_verified_url_candidate(
    *,
    ranked: list[tuple[str, int]],
    referer_path: str,
    slug: str,
    cookies: dict[str, str],
) -> tuple[tuple[str, int, str] | None, int]:
    verified = 0
    for action_id, score in ranked[:12]:
        ok, meta = probe_action_exists_on_route(
            action_id=action_id,
            referer_path=referer_path,
            cookies=cookies,
            payload_arg=slug,
        )
        verified += 1
        if not ok:
            biz.detail("候选动作ID被拒绝：疑似 actionId 已过期。", 动作ID=action_id[:10] + "…", probe=meta)
            continue

        matched, payload = _verify_url_candidate(
            action_id=action_id,
            referer_path=referer_path,
            slug=slug,
            cookies=cookies,
        )
        if matched:
            return (action_id, score, payload), verified

        biz.detail(
            "候选动作ID存在但响应不符合资源链接格式：继续验证下一个候选。",
            动作ID=action_id[:10] + "…",
            评分=score,
            响应片段=payload,
        )

    return None, verified


def _pick_verified_cipher_candidate(
    *,
    ranked: list[tuple[str, int]],
    referer_path: str,
    cookies: dict[str, str],
) -> tuple[tuple[str, int] | None, int]:
    verified = 0
    for action_id, score in ranked[:12]:
        ok, meta = probe_action_exists_on_route(
            action_id=action_id,
            referer_path=referer_path,
            cookies=cookies,
            payload_arg="",
        )
        verified += 1
        if ok:
            return (action_id, score), verified
        biz.detail("候选动作ID被拒绝：疑似 actionId 已过期。", 动作ID=action_id[:10] + "…", probe=meta)

    return None, verified


def discover_resource_unlock_action_id(*, referer_path: str, slug: str, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    start = time.time()

    with biz.entry(domain="HDHive", action="识别资源解锁动作ID(脚本扫描+验证)"):
        page = _fetch_resource_page(
            referer_path=referer_path,
            cookies=cookies,
            action_label="解锁动作ID",
            log_action="unlock",
        )
        if page is None:
            return None

        _url, html, build_id = page
        chunks = _load_resource_chunks(html=html, build_id=build_id)
        if not chunks:
            biz.warn("⚠️ 未在资源页 HTML 中发现 _next chunk 脚本：无法识别解锁动作ID。建议：更新识别逻辑或使用覆盖配置。", 构建ID=build_id, 路由=referer_path)
            return None

        to_scan = _pick_resource_chunks(html, chunks)
        biz.step("开始扫描资源页脚本以识别解锁动作ID。", 构建ID=build_id, 脚本数=len(to_scan), 路由=referer_path)

        scored, freq, scanned, candidates_seen = _scan_resource_candidates(
            to_scan=to_scan,
            score_fn=score_resource_unlock_context,
        )
        if not scored:
            biz.warn(
                "⚠️ 资源页脚本扫描完成：未发现任何动作ID候选，无法识别解锁动作ID。建议：更新程序/识别逻辑，或使用 "
                "HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE 救急。",
                构建ID=build_id,
                路由=referer_path,
                scanned_chunks=scanned,
            )
            return None

        ranked = _rank_resource_candidates(scored, freq)
        biz.step("候选动作ID已提取：开始逐个验证是否为解锁动作。", 候选数=len(ranked[:12]), top_scores=[score for _action_id, score in ranked[:5]])
        picked, verified = _pick_verified_unlock_candidate(
            ranked=ranked,
            referer_path=referer_path,
            slug=slug,
            cookies=cookies,
        )
        if picked is None:
            biz.warn(
                "⚠️ 未能识别到解锁动作ID：候选均未通过验证。建议：站点可能已更新；可稍后重试或使用 *_ACTION_ID_OVERRIDE 救急。",
                路由=referer_path,
                构建ID=build_id,
                扫描脚本=scanned,
                候选数=candidates_seen,
                已验证=verified,
                用时毫秒=int((time.time() - start) * 1000),
                top_scores=[score for _action_id, score in ranked[:5]],
            )
            return None

        action_id, score = picked
        biz.ok(
            "✅ 识别解锁动作ID成功：已通过真实解锁响应验证。无需操作。",
            动作ID前缀=action_id[:10] + "…",
            评分=score,
            构建ID=build_id,
            扫描脚本=scanned,
            候选数=candidates_seen,
            已验证=verified,
            用时毫秒=int((time.time() - start) * 1000),
        )
        return ActionDiscoveryResult(
            action_id=action_id,
            build_id=build_id,
            score=int(score),
            chunks_scanned=int(scanned),
            candidates_seen=int(candidates_seen),
            ts=int(time.time()),
        )


def discover_resource_url_action_id(*, referer_path: str, slug: str, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    start = time.time()

    with biz.entry(domain="HDHive", action="识别资源链接动作ID(脚本扫描+验证)"):
        page = _fetch_resource_page(
            referer_path=referer_path,
            cookies=cookies,
            action_label="资源链接动作ID",
            log_action="resource_url",
        )
        if page is None:
            return None

        _url, html, build_id = page
        chunks = _load_resource_chunks(html=html, build_id=build_id)
        if not chunks:
            biz.warn(
                "⚠️ 未在资源页 HTML 中发现 _next chunk 脚本：无法识别资源链接动作ID。建议：更新识别逻辑或使用覆盖配置。",
                构建ID=build_id,
                路由=referer_path,
            )
            return None

        to_scan = _pick_resource_chunks(html, chunks)
        biz.step("开始扫描资源页脚本以识别资源链接动作ID。", 构建ID=build_id, 脚本数=len(to_scan), 路由=referer_path)

        scored, freq, scanned, candidates_seen = _scan_resource_candidates(
            to_scan=to_scan,
            score_fn=score_resource_url_context,
        )
        if not scored:
            biz.warn(
                "⚠️ 资源页脚本扫描完成：未发现任何动作ID候选，无法识别资源链接动作ID。建议：更新程序/识别逻辑，或使用 "
                "HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE 救急。",
                构建ID=build_id,
                路由=referer_path,
                scanned_chunks=scanned,
            )
            return None

        ranked = _rank_resource_candidates(scored, freq)
        biz.step("候选动作ID已提取：开始逐个验证是否为资源链接动作。", 候选数=len(ranked[:12]), top_scores=[score for _action_id, score in ranked[:5]])
        picked, verified = _pick_verified_url_candidate(
            ranked=ranked,
            referer_path=referer_path,
            slug=slug,
            cookies=cookies,
        )
        if picked is None:
            biz.warn(
                "⚠️ 未能识别到资源链接动作ID：候选均未通过验证。建议：站点可能已更新；可稍后重试或使用 *_ACTION_ID_OVERRIDE 救急。",
                路由=referer_path,
                构建ID=build_id,
                扫描脚本=scanned,
                候选数=candidates_seen,
                已验证=verified,
                用时毫秒=int((time.time() - start) * 1000),
                top_scores=[score for _action_id, score in ranked[:5]],
            )
            return None

        action_id, score, message = picked
        biz.ok(
            "✅ 识别资源链接动作ID成功：已通过真实资源链接响应验证。无需操作。",
            动作ID前缀=action_id[:10] + "…",
            评分=score,
            构建ID=build_id,
            扫描脚本=scanned,
            候选数=candidates_seen,
            已验证=verified,
            用时毫秒=int((time.time() - start) * 1000),
            服务端提示=(message[:80] if message else None),
        )
        return ActionDiscoveryResult(
            action_id=action_id,
            build_id=build_id,
            score=int(score),
            chunks_scanned=int(scanned),
            candidates_seen=int(candidates_seen),
            ts=int(time.time()),
        )


def discover_resource_cipher_action_id(*, kind: str, referer_path: str, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    kind = (kind or "").strip().lower()
    if kind not in ("encrypt", "decrypt"):
        raise ValueError(f"invalid kind: {kind}")

    start = time.time()
    score_fn = score_resource_encrypt_context if kind == "encrypt" else score_resource_decrypt_context

    with biz.entry(domain="HDHive", action=f"识别{'加密' if kind == 'encrypt' else '解密'}动作ID(资源页)"):
        page = _fetch_resource_page(
            referer_path=referer_path,
            cookies=cookies,
            action_label="动作ID",
            log_action=kind,
        )
        if page is None:
            return None

        _url, html, build_id = page
        chunks = _load_resource_chunks(html=html, build_id=build_id)
        if not chunks:
            biz.warn(
                "⚠️ 未在资源页 HTML 中发现 _next chunk 脚本：无法识别动作ID。建议：站点可能启用了新加载方式；请更新程序或使用 override。",
                构建ID=build_id,
                路由=referer_path,
            )
            return None

        named_action_id, named_scanned, prefetched_chunks = _find_named_cipher_action_id(kind=kind, chunks=chunks)
        if named_action_id:
            exists, _meta = probe_action_exists_on_route(
                action_id=named_action_id,
                referer_path=referer_path,
                cookies=cookies,
                payload_arg="",
            )
            if exists:
                biz.ok(
                    "✅ 识别动作ID成功：已从布局脚本按动作名直接命中并通过存在性验证。",
                    动作=kind,
                    动作ID前缀=named_action_id[:10] + "…",
                    构建ID=build_id,
                    扫描脚本=named_scanned,
                )
                return ActionDiscoveryResult(
                    action_id=named_action_id,
                    build_id=build_id,
                    score=100,
                    chunks_scanned=named_scanned,
                    candidates_seen=1,
                    ts=int(time.time()),
                )

        to_scan = _pick_resource_chunks(html, chunks)
        biz.step("开始扫描资源页脚本以识别动作ID。", 构建ID=build_id, 脚本数=len(to_scan), 动作=kind, 路由=referer_path)

        scored, freq, scanned, candidates_seen = _scan_resource_candidates(
            to_scan=to_scan,
            score_fn=score_fn,
            prefetched_chunks=prefetched_chunks,
        )
        if not scored:
            biz.warn(
                "⚠️ 资源页脚本扫描完成：未发现任何动作ID候选，无法识别。建议：更新程序/识别逻辑，或使用 override 救急。",
                构建ID=build_id,
                动作=kind,
                scanned_chunks=scanned,
            )
            return None

        ranked = _rank_resource_candidates(scored, freq)
        picked, verified = _pick_verified_cipher_candidate(
            ranked=ranked,
            referer_path=referer_path,
            cookies=cookies,
        )
        if picked is None:
            biz.warn(
                "⚠️ 动作ID识别失败：候选均被服务端拒绝（Server action not found）。建议：站点可能已更新；可稍后重试或使用 override 救急。",
                动作=kind,
                路由=referer_path,
                构建ID=build_id,
                扫描脚本=scanned,
                候选数=candidates_seen,
                已验证=verified,
                用时毫秒=int((time.time() - start) * 1000),
                top_scores=[score for _action_id, score in ranked[:5]],
            )
            return None

        action_id, score = picked
        biz.ok(
            "✅ 识别动作ID成功：已通过存在性验证（非 Server action not found）。",
            动作=kind,
            动作ID前缀=action_id[:10] + "…",
            评分=score,
            构建ID=build_id,
            扫描脚本=scanned,
            候选数=candidates_seen,
            已验证=verified,
            用时毫秒=int((time.time() - start) * 1000),
        )
        return ActionDiscoveryResult(
            action_id=action_id,
            build_id=build_id,
            score=int(score),
            chunks_scanned=int(scanned),
            candidates_seen=int(candidates_seen),
            ts=int(time.time()),
        )
