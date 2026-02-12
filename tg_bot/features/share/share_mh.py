from __future__ import annotations

import asyncio
import logging
from core.logging import get_biz_logger
import re
from typing import Any, Dict, List, Optional, Tuple

from ports.settings_provider import get_settings
from settings.timeouts import TimeoutCategory, get_timeout

from forward_bridge.config import log
from forward_bridge.notify_ctx import set_notify_ctx

from forward_bridge.http_client import mh_execute_subscription, mh_request_json
from forward_bridge.subscriptions import SUB_CACHE, refresh_sub_cache, parse_selected_seasons

from integrations.share115 import build_share_url, parse_share_url, pick_share_host_from_url

biz = get_biz_logger(__name__)

async def _mh_update_subscription_and_add_link(
    tmdb_id: int,
    link: str,
    *,
    season: Optional[int] = None,
    media_type: Optional[str] = None,
    entry: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """Update (PUT) an existing subscription, merge in custom link (+ season), then execute.

    v1.7.19 behavior:
      - refresh list cache (with retry) to get uuid
      - merge params.user_custom_links
      - merge params.selected_seasons when season filter is enabled and subscription is TV
      - PUT /api/v1/subscription/{uuid}
      - POST /api/v1/subscription/{uuid}/execute (best-effort)
    """

    # Propagate notify context so that request-level system notifications
    # (e.g. MediaHelp 401 -> auto re-login) attribute correctly to "分享链接".
    try:
        set_notify_ctx({"source_tag": "分享链接"})
    except Exception:
        biz.detail(
            "ℹ️ 设置通知上下文失败：无法为当前请求设置来源标签。"
            "可能原因：上下文管理器异常。"
            "影响：系统通知可能无法正确归因到分享链接来源",
            exc_info=True,
        )
        pass

    # Fast path: caller may pass cache entry (avoids redundant SUB_CACHE refresh).
    if entry is None:
        try:
            entry = SUB_CACHE.get(int(tmdb_id))
        except Exception:
            biz.detail(
                "ℹ️ 获取订阅缓存失败：无法从本地缓存中查找订阅信息。"
                "可能原因：缓存未初始化或 TMDB ID 格式异常。"
                "影响：将尝试刷新缓存后重新获取",
                exc_info=True,
            )
            entry = None
    if not entry:
        # 1) Wait for any inflight refresh (non-force). This avoids extra refresh when
        # create_mediahelp_sub_task() has already kicked a refresh in background.
        try:
            await refresh_sub_cache(force=False)
        except Exception:
            biz.detail(
                "ℹ️ 刷新订阅缓存失败：无法从 MediaHelp 获取最新订阅列表。"
                "可能原因：MediaHelp API 不可用或网络问题。"
                "影响：将使用可能过期的缓存数据",
                exc_info=True,
            )
            pass
        entry = SUB_CACHE.get(int(tmdb_id))
    if not entry:
        # 2) Still missing -> force refresh once.
        await refresh_sub_cache(force=True)
        entry = SUB_CACHE.get(int(tmdb_id))
    if not entry:
        return False, "subscription_not_found"

    raw = entry.get("raw") or {}
    params = (raw.get("params") or {}).copy()
    uuid = entry.get("uuid") or raw.get("uuid")
    if not uuid:
        return False, "uuid_missing"

    # Log context (best-effort; avoid leaking full link).
    try:
        sc_dbg, _rc_dbg = parse_share_url(str(link or ""))
    except Exception:
        biz.detail(
            "ℹ️ 解析分享链接失败：无法从链接中提取分享码用于日志记录。"
            "可能原因：链接格式不标准。"
            "影响：日志中将不显示分享码，但不影响主流程",
            exc_info=True,
        )
        sc_dbg = None
    try:
        log(f"📩 Share 更新订阅: tmdb_id={tmdb_id} uuid={uuid} sc={sc_dbg or '-'} season={season if season is not None else '-'}")
    except Exception:
        biz.detail(
            "ℹ️ 记录日志失败：无法写入 Share 更新订阅的日志。"
            "可能原因：日志系统异常。"
            "影响：该操作将不会被记录，但不影响主流程",
            exc_info=True,
        )
        pass

    changed = False

    # 1) merge user_custom_links
    # Normalize existing 115 links to canonical form and de-dup by share_code to avoid
    # duplicates caused by polluted URLs (e.g. fragment pwd, extra query params, 115cdn variants).
    links0 = params.get("user_custom_links") or []
    if not isinstance(links0, list):
        links0 = []
    links: list[str] = []
    seen_sc: set[str] = set()
    new_sc = None
    new_rc = None
    try:
        new_sc, new_rc = parse_share_url(str(link or ""))
    except Exception:
        biz.detail(
            "ℹ️ 解析新链接失败：无法从新链接中提取分享码和接收码。"
            "可能原因：链接格式不标准或为空。"
            "影响：将使用原始链接字符串进行比较",
            exc_info=True,
        )
        new_sc, new_rc = None, None
    idx_same_sc: int | None = None

    for it in (links0 or []):
        u0 = str(it or "").strip()
        if not u0:
            continue
        try:
            sc0, rc0 = parse_share_url(u0)
        except Exception:
            biz.detail(
                "ℹ️ 解析现有链接失败：无法从现有链接中提取分享码。"
                "可能原因：链接格式不标准。"
                "影响：该链接将保留原样，不进行规范化处理",
                exc_info=True,
            )
            sc0, rc0 = None, None

        if sc0:
            # Canonicalize
            try:
                from integrations.share115 import build_share_url, pick_share_host_from_url
                u1 = build_share_url(str(sc0), (str(rc0).strip() or None), "115.com")
            except Exception:
                biz.detail(
                    "ℹ️ 构建分享链接失败：无法将分享码规范化为标准链接格式。"
                    "可能原因：分享码格式异常或模块导入失败。"
                    "影响：将使用原始链接",
                    exc_info=True,
                )
                u1 = u0
            # De-dup by share_code
            if sc0 in seen_sc:
                changed = True
                continue
            seen_sc.add(sc0)
            links.append(u1 or u0)
            if new_sc and sc0 == new_sc:
                idx_same_sc = len(links) - 1
        else:
            links.append(u0)

    # Decide how to merge the new link
    if link:
        if new_sc:
            # Same share_code already exists -> replace when it improves fidelity (e.g. adds password) or differs.
            if idx_same_sc is None:
                links.append(str(link))
                changed = True
            else:
                try:
                    ex_sc, ex_rc = parse_share_url(str(links[idx_same_sc] or ""))
                except Exception:
                    biz.detail(
                        "ℹ️ 解析现有链接失败：无法从已存在的同分享码链接中提取接收码。"
                        "可能原因：链接格式异常。"
                        "影响：将使用新链接替换旧链接",
                        exc_info=True,
                    )
                    ex_sc, ex_rc = None, None
                ex_rc = str(ex_rc or "").strip()
                new_rc2 = str(new_rc or "").strip()
                if (str(links[idx_same_sc]) != str(link)) and (new_rc2 or (not ex_rc)):
                    links[idx_same_sc] = str(link)
                    changed = True
        else:
            # Non-115 link: keep old strict string compare behavior
            if str(link) not in links:
                links.append(str(link))
                changed = True

    params["user_custom_links"] = links

    # 2) merge selected_seasons (TV only, when season filter enabled)
    sub_mt = (
        (params.get("media_type") or raw.get("media_type") or media_type or "")
        .strip()
        .lower()
    )
    if (
        season is not None
        and sub_mt == "tv"
        and bool(getattr(get_settings(), "ENABLE_SEASON_FILTER", False))
    ):
        is_all, seasons_int = parse_selected_seasons(params.get("selected_seasons"))
        # 全季订阅或无法解析：保守不改 seasons
        if (not is_all) and seasons_int:
            if int(season) not in set(int(x) for x in seasons_int):
                params["selected_seasons"] = sorted(set(seasons_int + [int(season)]))
                changed = True

    try:
        log(f"ℹ️ Share 合并参数: links={len(links0) if isinstance(links0, list) else 0}->{len(links)} changed={changed}")
    except Exception:
        biz.detail(
            "ℹ️ 记录日志失败：无法写入参数合并的日志。"
            "可能原因：日志系统异常。"
            "影响：该操作将不会被记录，但不影响主流程",
            exc_info=True,
        )
        pass

    # 3) PUT update if changed
    name = raw.get("name") or params.get("custom_name") or entry.get("name") or ""
    cron = raw.get("cron") or params.get("cron") or "0 */6 * * *"
    base = str(get_settings().MEDIAHELP_BASE or "").rstrip("/")
    url = f"{base}/api/v1/subscription/{uuid}"

    if changed:
        body = {"name": name, "cron": cron, "params": params}
        try:
            log(f"📩 Share PUT 更新订阅: tmdb_id={tmdb_id} uuid={uuid}")
        except Exception:
            biz.detail(
                "ℹ️ 记录日志失败：无法写入 PUT 更新订阅的日志。"
                "可能原因：日志系统异常。"
                "影响：该操作将不会被记录，但不影响主流程",
                exc_info=True,
            )
            pass
        status_code, data, err, _snip = await mh_request_json(
            "PUT",
            url,
            ctx="tg_bot:subscription/update",
            default={},
            json=body,
            timeout=get_timeout(TimeoutCategory.MH_API, default=30.0),
        )
        if status_code != 200:
            # If uuid is stale (e.g. subscription recreated), retry once with a forced cache refresh.
            if status_code in (404, 410):
                try:
                    log(f"⚠️ Share PUT 可能 uuid 过期: status={status_code} tmdb_id={tmdb_id} uuid={uuid} -> 强制刷新后重试一次")
                except Exception:
                    biz.detail(
                        "ℹ️ 记录日志失败：无法写入 uuid 过期重试的日志。"
                        "可能原因：日志系统异常。"
                        "影响：该操作将不会被记录，但不影响主流程",
                        exc_info=True,
                    )
                    pass
                try:
                    await refresh_sub_cache(force=True)
                    e_retry = SUB_CACHE.get(int(tmdb_id))
                    raw_retry = (e_retry or {}).get("raw") or {}
                    uuid_retry = (e_retry or {}).get("uuid") or raw_retry.get("uuid")
                    if uuid_retry and str(uuid_retry) != str(uuid):
                        uuid = uuid_retry
                        url = f"{base}/api/v1/subscription/{uuid}"
                        status_code, data, err, _snip = await mh_request_json(
                            "PUT",
                            url,
                            ctx="tg_bot:subscription/update:retry",
                            default={},
                            json=body,
                            timeout=get_timeout(TimeoutCategory.MH_API, default=30.0),
                        )
                except Exception:
                    biz.detail(
                        "ℹ️ 重试更新订阅失败：在刷新缓存后重试 PUT 请求时发生异常。"
                        "可能原因：网络问题或 MediaHelp API 不可用。"
                        "影响：订阅更新可能失败",
                        exc_info=True,
                    )
                    pass

            if status_code != 200:
                try:
                    log(f"❌ Share PUT 失败: status={status_code} tmdb_id={tmdb_id} uuid={uuid}")
                except Exception:
                    biz.detail(
                        "ℹ️ 记录日志失败：无法写入 PUT 失败的日志。"
                        "可能原因：日志系统异常。"
                        "影响：该操作将不会被记录，但不影响主流程",
                        exc_info=True,
                    )
                    pass
                # Root-fix: if we still get 404/410 after retry, the server-side subscription
                # is very likely deleted. Purge local cache so the caller can auto-recreate.
                if int(status_code or 0) in (404, 410):
                    try:
                        SUB_CACHE.pop(int(tmdb_id), None)
                    except Exception:
                        biz.detail(
                            "ℹ️ 清除缓存失败：无法从本地缓存中移除已删除的订阅条目。"
                            "可能原因：缓存操作异常。"
                            "影响：可能导致后续请求继续使用过期的 uuid",
                            exc_info=True,
                        )
                        pass
                    return False, "subscription_not_found"
                return False, f"http_{status_code}"
        if err:
            try:
                log(f"❌ Share PUT 返回非 JSON: tmdb_id={tmdb_id} uuid={uuid}")
            except Exception:
                biz.detail(
                    "ℹ️ 记录日志失败：无法写入非 JSON 响应的日志。"
                    "可能原因：日志系统异常。"
                    "影响：该操作将不会被记录，但不影响主流程",
                    exc_info=True,
                )
                pass
            return False, "non_json"
        code = (data or {}).get("code") if isinstance(data, dict) else None
        if code not in (None, 0, 200):
            try:
                log(f"❌ Share PUT code 异常: code={code} tmdb_id={tmdb_id} uuid={uuid}")
            except Exception:
                biz.detail(
                    "ℹ️ 记录日志失败：无法写入 code 异常的日志。"
                    "可能原因：日志系统异常。"
                    "影响：该操作将不会被记录，但不影响主流程",
                    exc_info=True,
                )
                pass
            return False, f"code_{code}"

        try:
            log(f"✅ Share PUT 更新成功: tmdb_id={tmdb_id} uuid={uuid}")
        except Exception:
            biz.detail(
                "ℹ️ 记录日志失败：无法写入更新成功的日志。"
                "可能原因：日志系统异常。"
                "影响：该操作将不会被记录，但不影响主流程",
                exc_info=True,
            )
            pass
        # Patch SUB_CACHE in-place so later ops can see the newest params without
        # triggering another full list refresh.
        try:
            e2 = SUB_CACHE.get(int(tmdb_id))
            if isinstance(e2, dict):
                raw2 = e2.get("raw")
                if not isinstance(raw2, dict):
                    raw2 = {}
                params2 = raw2.get("params")
                if not isinstance(params2, dict):
                    params2 = {}
                # Only patch the fields we touched.
                params2["user_custom_links"] = links
                if "selected_seasons" in params:
                    params2["selected_seasons"] = params.get("selected_seasons")
                raw2["params"] = params2
                e2["raw"] = raw2
                # Keep normalized cache field in sync
                if "selected_seasons" in params:
                    is_all2, seasons2 = parse_selected_seasons(params.get("selected_seasons"))
                    e2["selected_seasons"] = [] if is_all2 else list(seasons2 or [])
        except Exception:
            biz.detail(
                "ℹ️ 更新缓存失败：无法将最新的订阅参数同步到本地缓存。"
                "可能原因：缓存结构异常或并发访问冲突。"
                "影响：后续操作可能使用旧的参数值",
                exc_info=True,
            )
            pass

    if not changed:
        try:
            log(f"ℹ️ Share 无需 PUT（无变化）: tmdb_id={tmdb_id} uuid={uuid}")
        except Exception:
            biz.detail(
                "ℹ️ 记录日志失败：无法写入无变化的日志。"
                "可能原因：日志系统异常。"
                "影响：该操作将不会被记录，但不影响主流程",
                exc_info=True,
            )
            pass

    # 4) execute best-effort
    try:
        ok_exec, detail_exec = await mh_execute_subscription(str(uuid))
        if not ok_exec:
            try:
                log(f"⚠️ Share 立即执行失败: tmdb_id={tmdb_id} uuid={uuid} detail={(detail_exec or '')[:120]}")
            except Exception:
                biz.detail(
                    "ℹ️ 记录日志失败：无法写入立即执行失败的日志。"
                    "可能原因：日志系统异常。"
                    "影响：该操作将不会被记录，但不影响主流程",
                    exc_info=True,
                )
                pass
            prefix = "ok_updated" if changed else "ok_no_change"
            return True, f"{prefix}_but_execute_failed:{(detail_exec or '')[:120]}"
    except Exception as e:
        biz.detail(
            "ℹ️ 执行订阅失败：在调用 MediaHelp 执行订阅时发生异常。"
            "可能原因：网络问题、MediaHelp API 不可用或订阅配置异常。"
            "影响：订阅已更新但未立即执行，将在下次定时任务时执行",
            exc_info=True,
        )
        try:
            log(f"⚠️ Share 立即执行异常: tmdb_id={tmdb_id} uuid={uuid} err={str(e)[:120]}")
        except Exception:
            biz.detail(
                "ℹ️ 记录日志失败：无法写入立即执行异常的日志。"
                "可能原因：日志系统异常。"
                "影响：该操作将不会被记录，但不影响主流程",
                exc_info=True,
            )
            pass
        prefix = "ok_updated" if changed else "ok_no_change"
        return True, f"{prefix}_but_execute_exception:{str(e)[:120]}"

    return True, ("ok_updated" if changed else "ok_no_change")

