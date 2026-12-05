from __future__ import annotations

import asyncio
import time
from typing import Any, Dict
from uuid import uuid4

from application.usecases.subscription_entrypoints import library_actor, native_selected
from core.logging import get_biz_logger
from core.suppress import suppress
from domain.media_workflows.errors import MediaWorkflowError

from .callback_runtime import stage_policy_log_fields

biz = get_biz_logger(__name__)


def mark_stage(state: Any, stage: str, started_at: float) -> None:
    try:
        state.stage_ms[str(stage)] = int((time.perf_counter() - float(started_at)) * 1000)
    except Exception:
        state.stage_ms[str(stage)] = -1


def top_slow_stages(state: Any, n: int = 5) -> list[tuple[str, int]]:
    try:
        return sorted(state.stage_ms.items(), key=lambda item: item[1] if isinstance(item[1], int) else -1, reverse=True)[:n]
    except Exception:
        return []


async def scan_share_with_budget(
    client: Any,
    *,
    ctx: Any,
    state: Any,
    deps: Any,
    timeout_s: float,
    max_depth: int,
    max_dir_scans: int,
    timeout_message: str,
) -> Dict[str, Any] | None:
    try:
        return await asyncio.wait_for(
            deps.resolve_best_video_for_share(
                client,
                share_code=ctx.share_code,
                receive_code=(ctx.receive_code or None),
                max_depth=max_depth,
                max_dir_scans=max_dir_scans,
            ),
            timeout=timeout_s,
        )
    except asyncio.TimeoutError:
        await ctx.pm.info(timeout_message)
        return None


async def scan_share_best_candidate(ctx: Any, state: Any, *, deps: Any) -> Dict[str, Any] | None:
    cookie = str(getattr(state.settings, "CLOUD115_COOKIE", "") or "").strip()
    if not ctx.share_code:
        biz.warn(
            "⚠️ 分享码为空：无法执行 115 扫描与签名校验，将继续跳过该步骤。建议：请检查 pending_choice 是否正确保存了 share_code。",
            job_id=ctx.job_id,
            **stage_policy_log_fields("share115_cookie_missing"),
        )
        return None
    if not cookie:
        biz.warn(
            "⚠️ 未配置 115 Cookie：将跳过分享目录扫描与签名校验，并继续后续订阅流程。影响：无法检测分享内容是否变化。建议：配置 CLOUD115_COOKIE 以启用校验。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            **stage_policy_log_fields("share115_cookie_missing"),
        )
        return None

    try:
        async with deps.share115_client_cls()(cookie=cookie) as client:
            best = await scan_share_with_budget(
                client,
                ctx=ctx,
                state=state,
                deps=deps,
                timeout_s=state.budget_fast,
                max_depth=2,
                max_dir_scans=6,
                timeout_message="115 快扫超时：将尝试深扫/降级继续…",
            )
            if not best:
                best = await scan_share_with_budget(
                    client,
                    ctx=ctx,
                    state=state,
                    deps=deps,
                    timeout_s=state.budget_deep,
                    max_depth=4,
                    max_dir_scans=16,
                    timeout_message="115 深扫仍超时：将跳过签名校验继续处理…",
                )
    except Exception:
        biz.warn(
            "⚠️ 115 扫描失败：将跳过签名校验并继续后续订阅流程。"
            "影响：可能无法检测分享内容变化。建议：检查 CLOUD115_COOKIE 是否有效/网络是否可达，并对照 traceback 排查。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            exc_info=True,
            **stage_policy_log_fields("share115_cookie_missing"),
        )
        return None

    return best if isinstance(best, dict) and best.get("ok") else None


def compute_file_signature(ctx: Any, best: Dict[str, Any] | None, *, deps: Any) -> str | None:
    if not isinstance(best, dict):
        return None
    try:
        return deps.compute_share_file_sig(share_code=ctx.share_code, receive_code=ctx.receive_code, best=best)
    except Exception:
        biz.warn(
            "⚠️ 计算分享内容签名失败：将跳过签名校验并继续后续订阅流程。影响：可能无法检测分享内容变化。建议：查看 115 扫描返回结构/日志并修复后重试。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            exc_info=True,
            **stage_policy_log_fields("share115_cookie_missing"),
        )
        return None


async def scan_share_and_compute_signature(ctx: Any, state: Any, *, deps: Any, sig_eq: Any) -> bool:
    started_at = time.perf_counter()
    if str(ctx.share_url or "").startswith("quick_sub:"):
        state.file_sig = None
        return True
    native = native_selected(state.settings)
    await ctx.pm.step(2, 5, "正在核验完整分享目录" if native else "正在获取分享目录（115 快扫）")
    expected_sig = str(ctx.item_snapshot.get("file_sig") or "").strip()
    if native:
        from application.usecases.subscription_entrypoints import get_native_subscription_backend

        result = await get_native_subscription_backend().recognize_share(library_actor("tg", str(ctx.user_id)), ctx.share_url)
        state.file_sig = result.get("file_sig")
        if not state.file_sig:
            mark_stage(state, "share115_scan", started_at)
            await ctx.pm.done_fail("无法完整核验分享目录：请稍后重新发送分享链接再识别后选择。")
            return False
    else:
        best = await scan_share_best_candidate(ctx, state, deps=deps)
        state.file_sig = compute_file_signature(ctx, best, deps=deps)

    if expected_sig and state.file_sig and not sig_eq(expected_sig, state.file_sig):
        mark_stage(state, "share115_sig_check", started_at)
        await ctx.pm.done_fail("分享内容已变化/已过期：请重新发送分享链接再识别后选择。")
        biz.warn(
            "⚠️ 分享内容变化：签名不一致，已要求用户重新识别。请重新发送分享链接再试（无需操作其它步骤）。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            expected_sig=expected_sig,
            actual_sig=state.file_sig,
            **stage_policy_log_fields("share115_signature_mismatch"),
        )
        return False

    mark_stage(state, "share115_scan", started_at)
    biz.info(
        "ℹ️ [回调处理]115 扫描完成",
        job_id=ctx.job_id,
        share_code_hash=ctx.share_code_hash,
        stage="share115_scan",
        elapsed_ms=state.stage_ms.get("share115_scan"),
    )
    await ctx.pm.step(2, 5, "已获取分享目录", ok=True)
    return True


async def fetch_tmdb_detail_variant(
    ctx: Any,
    state: Any,
    *,
    deps: Any,
    language: str | None = None,
    region: str | None = None,
) -> Dict[str, Any] | None:
    try:
        return await asyncio.wait_for(
            deps.fetch_tmdb_detail(int(ctx.tmdb_id), prefer_media_type="tv", language=language, region=region),
            timeout=state.budget_tmdb_detail,
        )
    except asyncio.TimeoutError:
        locale = language or "zh-CN"
        biz.warn(
            f"⚠️ 获取 TMDB 详情超时：{locale} 请求超时，将降级继续。",
            job_id=ctx.job_id,
            tmdb_id=int(ctx.tmdb_id),
            **stage_policy_log_fields("tmdb_detail_timeout"),
        )
        return None
    except Exception:
        locale = language or "zh-CN"
        biz.warn(
            f"⚠️ 获取 TMDB 详情失败：{locale} 请求失败，将降级继续。",
            job_id=ctx.job_id,
            tmdb_id=int(ctx.tmdb_id),
            exc_info=True,
            **stage_policy_log_fields("tmdb_detail_timeout"),
        )
        return None


async def fetch_tmdb_detail_stage(ctx: Any, state: Any, *, deps: Any) -> None:
    started_at = time.perf_counter()
    await ctx.pm.step(3, 5, "正在补全 TMDB 信息")
    if state.evidence_media_type == "tv":
        state.det_zh = await fetch_tmdb_detail_variant(ctx, state, deps=deps)
        state.det_en = await fetch_tmdb_detail_variant(ctx, state, deps=deps, language="en-US", region="US")

    mark_stage(state, "tmdb_detail", started_at)
    biz.info(
        "ℹ️ [回调处理]TMDB 补全完成",
        job_id=ctx.job_id,
        tmdb_id=int(ctx.tmdb_id),
        stage="tmdb_detail",
        elapsed_ms=state.stage_ms.get("tmdb_detail"),
    )
    await ctx.pm.step(3, 5, "TMDB 信息已就绪", ok=True)


async def persist_share_mapping(ctx: Any, state: Any, *, deps: Any, normalize_year: Any) -> None:
    try:
        await asyncio.to_thread(
            deps.upsert_mapping,
            share_code=ctx.share_code,
            receive_code=ctx.receive_code,
            tmdb_id=int(ctx.tmdb_id),
            media_type=str(ctx.candidate.get("media_type") or "movie"),
            title=str(ctx.candidate.get("title") or ""),
            year=normalize_year(ctx.candidate.get("year")),
            season=state.season_i,
            strength="strong",
            confidence=1.0,
            evidence_title=str(ctx.candidate.get("title") or "") or "",
            evidence_year=normalize_year(ctx.candidate.get("year")),
            file_sig=state.file_sig,
        )
    except Exception:
        biz.fail(
            "❌ 写入 share->TMDB 绑定失败：数据库写入异常。影响：下次可能仍需重新识别。建议：检查 tg_bot.db 可写权限/锁竞争，并结合 traceback 修复后重试。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            tmdb_id=int(ctx.tmdb_id),
            exc_info=True,
            **stage_policy_log_fields("persist_share_mapping_failed"),
        )
        raise


async def persist_title_mapping(ctx: Any, state: Any, *, deps: Any, normalize_year: Any) -> None:
    try:
        evidence_title = str((ctx.item_snapshot.get("evidence_title") or ctx.candidate.get("title") or "").strip())
        evidence_year = (
            normalize_year(ctx.item_snapshot.get("evidence_year"))
            if ctx.item_snapshot.get("evidence_year") is not None
            else normalize_year(ctx.candidate.get("year"))
        )
        evidence_media_type = state.evidence_media_type
        if not evidence_title:
            return

        primary_fp = deps.make_title_fingerprint(evidence_title, evidence_year, evidence_media_type, state.season_i)
        await asyncio.to_thread(
            deps.upsert_title_mapping,
            fp=primary_fp,
            tmdb_id=int(ctx.tmdb_id),
            media_type=evidence_media_type,
            title=str(ctx.candidate.get("title") or ""),
            year=evidence_year,
            season=state.season_i,
            confidence=1.0,
            source="manual",
        )
        if state.season_i is None:
            return

        fallback_fp = deps.make_title_fingerprint(evidence_title, evidence_year, evidence_media_type, None)
        await asyncio.to_thread(
            deps.upsert_title_mapping,
            fp=fallback_fp,
            tmdb_id=int(ctx.tmdb_id),
            media_type=evidence_media_type,
            title=str(ctx.candidate.get("title") or ""),
            year=evidence_year,
            season=None,
            confidence=1.0,
            source="manual",
        )
    except Exception:
        biz.warn(
            "⚠️ 写入标题学习缓存失败：已降级继续（不影响本次订阅）。建议：检查数据库连接/表结构与锁竞争，修复后可提升下次自动识别准确率。",
            job_id=ctx.job_id,
            tmdb_id=int(ctx.tmdb_id),
            exc_info=True,
            **stage_policy_log_fields("persist_title_mapping_failed"),
        )


def preferred_series_year(ctx: Any, state: Any, *, safe_int: Any, normalize_year: Any) -> int | None:
    for detail in (state.det_zh, state.det_en):
        if isinstance(detail, dict) and detail.get("year") is not None:
            return safe_int(detail.get("year"))
    return normalize_year(ctx.item_snapshot.get("evidence_year"))


def series_titles(ctx: Any, state: Any) -> list[str]:
    titles: list[str] = []
    for title in (
        str((ctx.item_snapshot.get("evidence_title") or ctx.candidate.get("title") or "").strip()),
        str(ctx.candidate.get("title") or "").strip(),
    ):
        if title:
            titles.append(title)
    for detail in (state.det_zh, state.det_en):
        if not isinstance(detail, dict):
            continue
        for key in ("title", "original_title"):
            value = str(detail.get(key) or "").strip()
            if value:
                titles.append(value)

    uniq_titles: list[str] = []
    seen: set[str] = set()
    for title in titles:
        if title in seen:
            continue
        seen.add(title)
        uniq_titles.append(title)
    return uniq_titles


async def persist_series_mapping(ctx: Any, state: Any, *, deps: Any, safe_int: Any, normalize_year: Any) -> None:
    try:
        if state.evidence_media_type != "tv":
            return
        titles = series_titles(ctx, state)
        if not titles:
            return
        year_pref = preferred_series_year(ctx, state, safe_int=safe_int, normalize_year=normalize_year)
        for title in titles:
            for series_key in deps.make_series_fingerprints(title, year_pref):
                await asyncio.to_thread(
                    deps.upsert_series_mapping,
                    sk=series_key,
                    tmdb_id=int(ctx.tmdb_id),
                    media_type="tv",
                    title=str(ctx.candidate.get("title") or ""),
                    year=year_pref,
                    confidence=1.0,
                    source="manual",
                )
    except Exception:
        biz.warn(
            "⚠️ 写入剧集学习缓存失败：已降级继续（不影响本次订阅）。建议：检查数据库连接/表结构与锁竞争，修复后可提升下次自动识别准确率。",
            job_id=ctx.job_id,
            tmdb_id=int(ctx.tmdb_id),
            exc_info=True,
            **stage_policy_log_fields("persist_series_mapping_failed"),
        )


async def persist_mapping_stage(ctx: Any, state: Any, *, deps: Any, normalize_year: Any, safe_int: Any) -> None:
    started_at = time.perf_counter()
    await ctx.pm.step(4, 5, "正在写入绑定与学习缓存")
    await persist_share_mapping(ctx, state, deps=deps, normalize_year=normalize_year)
    await persist_title_mapping(ctx, state, deps=deps, normalize_year=normalize_year)
    await persist_series_mapping(ctx, state, deps=deps, safe_int=safe_int, normalize_year=normalize_year)
    mark_stage(state, "persist_mapping", started_at)
    biz.info(
        "ℹ️ [回调处理]绑定/缓存写入完成",
        job_id=ctx.job_id,
        share_code_hash=ctx.share_code_hash,
        tmdb_id=int(ctx.tmdb_id),
        stage="persist_mapping",
        elapsed_ms=state.stage_ms.get("persist_mapping"),
    )


async def finalize_quick_subscribe(ctx: Any, state: Any, *, deps: Any) -> bool | None:
    if not str(ctx.share_url or "").startswith("quick_sub:"):
        return None
    native = native_selected(state.settings)
    if not native and not deps.have_token() and not str(getattr(state.settings, "MEDIAHELP_TOKEN", "") or "").strip():
        await ctx.pm.done_fail("未配置 MediaHelp TOKEN：无法创建订阅。建议：先在 TG Bot 登录 MediaHelp 或配置 MEDIAHELP_TOKEN 后重试。")
        return False

    keyword = str(ctx.share_url[len("quick_sub:") :] or "").strip()
    payload = await deps.build_subscribe_payload(
        tmdbid=int(ctx.tmdb_id),
        name=str(ctx.candidate.get("title") or "") or None,
        type=str(ctx.candidate.get("media_type") or "") or None,
        year=(ctx.candidate.get("year") if ctx.candidate.get("year") is not None else None),
        season=state.season_i,
        source_tag="🔍 搜索订阅",
        source_label="关键词",
        source_value=keyword,
    )
    if native:
        from forward_bridge.subscription_api import ensure_native_from_payload

        try:
            await ensure_native_from_payload(
                payload,
                actor=library_actor("tg", str(getattr(ctx, "user_id", None) or ctx.chat_id)),
                key=getattr(ctx, "token", None) or uuid4().hex,
            )
        except MediaWorkflowError as exc:
            await ctx.pm.done_fail(f"原生订阅未受理：{exc.code}")
            return False
        # 和下面 MediaHelp 的回执一样写成最终回执：心跳不再改它，编辑说不准时改发，不挂「⏳ 处理中」标题
        await ctx.pm.finish_with_kb(
            f"✅ 订阅已受理\n- TMDB：{ctx.tmdb_id}\n- 标题：{payload.name or ''}",
            {"inline_keyboard": []},
            keep_title=False,
        )
        return True
    ok, detail = await deps.create_mediahelp_sub_task(payload)
    if not ok:
        await ctx.pm.done_fail(f"创建订阅失败：{str(detail or '')[:160]}。建议：检查 MediaHelp 服务状态/网络/鉴权后重试。")
        return False

    extra = f"\n- 季：S{int(state.season_i):02d}" if state.season_i is not None else ""
    # 最终回执：写完以后心跳和超预算提示不再改这条消息，编辑说不准时改发；结果页不挂「⏳ 处理中」标题
    await ctx.pm.finish_with_kb(
        f"✅ 已创建订阅\n- TMDB：{ctx.tmdb_id}{extra}\n- 标题：{payload.name or ''}",
        {"inline_keyboard": []},
        keep_title=False,
    )
    return True


async def finalize_regular_subscription(ctx: Any, state: Any, *, deps: Any) -> None:
    reply = await deps.handle_share_link(
        int(ctx.chat_id),
        int(ctx.tmdb_id),
        str(ctx.share_url or ""),
        user_id=ctx.user_id,
        season=state.season_i,
        media_type=str(ctx.candidate.get("media_type") or ""),
        file_sig=state.file_sig,
        picked=(ctx.candidate if isinstance(ctx.candidate, dict) else None),
        auto_matched=False,
    )
    header = f"✅ 已选择：{str(ctx.candidate.get('title') or ctx.tmdb_id)}"
    body = (getattr(reply, "text", "") or "").strip()
    final_text = header + (("\n\n" + body) if body else "")
    final_keyboard = getattr(reply, "reply_markup", None) or {"inline_keyboard": []}
    await ctx.pm.finish_with_kb(final_text, final_keyboard, keep_title=False)


async def subscribe_and_finalize_stage(ctx: Any, state: Any, *, deps: Any) -> None:
    started_at = time.perf_counter()
    await ctx.pm.step(5, 5, "正在创建/更新订阅并投递通知")
    quick_sub_result = await finalize_quick_subscribe(ctx, state, deps=deps)
    if quick_sub_result is False:
        return
    if quick_sub_result is None:
        await finalize_regular_subscription(ctx, state, deps=deps)

    mark_stage(state, "subscribe", started_at)
    biz.ok(
        "✅ 分享选择处理完成（quick_sub）" if quick_sub_result else "✅ 分享选择处理完成",
        job_id=ctx.job_id,
        share_code_hash=ctx.share_code_hash,
        tmdb_id=int(ctx.tmdb_id),
        media_type=str(ctx.candidate.get("media_type") or ""),
        stage_ms=state.stage_ms,
        top_slow_stages=top_slow_stages(state),
        duration_ms=int((time.perf_counter() - state.started_at) * 1000),
    )


def cleanup_share_pick_runtime(state: Any) -> None:
    if state.heartbeat_stop is not None:
        state.heartbeat_stop.set()
    if state.heartbeat_task is not None:
        try:
            state.heartbeat_task.cancel()
        except Exception as exc:
            suppress(site="tg_bot/share_callbacks:share_pick_job:cancel_heartbeat", exc=exc, logger=biz, fallback=None)
    if state.budget_notice_task is not None:
        try:
            state.budget_notice_task.cancel()
        except Exception as exc:
            suppress(site="tg_bot/share_callbacks:share_pick_job:cancel_budget_notice", exc=exc, logger=biz, fallback=None)
