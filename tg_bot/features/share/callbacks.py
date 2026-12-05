"""Share-link callback/command handlers (split from tg_bot/share_flow.py)."""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, TypeVar

from core.logging import get_biz_logger
from core.suppress import suppress
from tg_bot.common.bg_tasks import spawn_bg_task
from tg_bot.common.progress import TgProgressMessage

from ...common.callback_guard import CALLBACK_GUARD
from ...common.pick_ui import build_pick_keyboard, format_candidate_line
from . import callback_commit_stages
from .callback_action_flow import run_cancel_action, run_commit_action, run_correction_action
from .callback_deps import build_share_callback_deps
from .callback_flow import route_pick_callback, run_share_pick_commit_pipeline
from .callback_response import render_correction_choices, respond_invalid_callback_data

biz = get_biz_logger(__name__)
T = TypeVar("T")
_DEPS = None
_PENDING_CHOICE_TTL_SEC = 30 * 60

# 提交 / 取消删掉待选记录后记 30 分钟「已处理」（进程内），和待选记录的清理时长一致（cleanup_pending 默认 1800 秒）。
# 之后晚到的点击（连点，轮询模式排在后面的那下）只回一句，不再把进度消息或「❌ 已取消」改成「已过期」。
_HANDLED_TTL_SECONDS = 1800.0
_HANDLED: Dict[str, float] = {}
_HANDLED_ANSWER = "已处理过，无需再点"
_monotonic = time.monotonic


def _mark_handled(token: str) -> None:
    now = _monotonic()
    for stale in [t for t, at in _HANDLED.items() if now - at > _HANDLED_TTL_SECONDS]:
        _HANDLED.pop(stale, None)
    _HANDLED[token] = now


def _was_handled(token: str) -> bool:
    at = _HANDLED.get(token)
    return at is not None and _monotonic() - at <= _HANDLED_TTL_SECONDS


def reset_handled_choices() -> None:
    """清空「已处理」记录（测试隔离用）。"""
    _HANDLED.clear()


def _deps():
    global _DEPS
    if _DEPS is None:
        _DEPS = build_share_callback_deps()
    return _DEPS


def build_share_entry_trace(tmdb_id: int | None) -> dict[str, Any]:
    return _deps().build_share_entry_trace(tmdb_id)


@dataclass(slots=True)
class SharePickCallbackContext:
    callback_id: str
    raw_data: str
    token: str
    action: str
    chat_id: int
    user_id: int
    message_id: int


@dataclass(slots=True)
class SharePickCommitContext:
    pm: TgProgressMessage
    chat_id: int
    message_id: int
    user_id: int
    item_snapshot: Dict[str, Any]
    candidate: Dict[str, Any]
    tmdb_id: int
    share_url: str
    share_code: str
    receive_code: str
    season: Any
    job_id: str
    share_code_hash: str


@dataclass(slots=True)
class SharePickJobState:
    started_at: float = field(default_factory=time.perf_counter)
    stage_ms: dict[str, int] = field(default_factory=dict)
    settings: Any = None
    budget_total: float = 20.0
    budget_fast: float = 5.0
    budget_deep: float = 10.0
    budget_tmdb_detail: float = 3.0
    file_sig: str | None = None
    det_zh: Dict[str, Any] | None = None
    det_en: Dict[str, Any] | None = None
    season_i: int | None = None
    evidence_media_type: str = "movie"
    heartbeat_task: Any = None
    heartbeat_stop: asyncio.Event | None = None
    budget_notice_task: Any = None


def _hash10(s: str) -> str:
    try:
        return hashlib.sha1(str(s or "").encode("utf-8")).hexdigest()[:10]
    except Exception:
        return ""


def _new_job_id() -> str:
    return uuid.uuid4().hex[:12]


async def _await_best_effort(awaitable: Awaitable[Any], *, site: str) -> bool:
    try:
        await awaitable
        return True
    except Exception as exc:
        suppress(site=site, exc=exc, logger=biz, fallback=None)
        return False


async def _await_best_effort_response(awaitable: Awaitable[Any]) -> bool:
    return await _await_best_effort(awaitable, site="tg_bot/share_callbacks:response")


async def _best_effort_answer_callback(callback_id: str, text: str) -> None:
    await _await_best_effort_response(_deps().tg_answer_callback(callback_id, text))


async def _best_effort_edit_message(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    await _await_best_effort_response(_deps().tg_edit_message_kb(chat_id, message_id, text, reply_markup))


async def _best_effort_send_message(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    await _await_best_effort_response(_deps().tg_send_message(chat_id, text, reply_markup=reply_markup))


def _safe_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except Exception:
        return None


def _normalize_year(value: Any) -> int:
    try:
        return int(value) if value is not None else 0
    except Exception:
        return 0


def _mark_stage(state: SharePickJobState, stage: str, started_at: float) -> None:
    callback_commit_stages.mark_stage(state, stage, started_at)


def _top_slow_stages(state: SharePickJobState, n: int = 5) -> list[tuple[str, int]]:
    return callback_commit_stages.top_slow_stages(state, n)


def _sig_eq(left: str, right: str) -> bool:
    left0 = str(left or "").strip()
    right0 = str(right or "").strip()
    if not left0 or not right0:
        return False
    if left0.startswith("v2:") and right0.startswith("v2:"):
        try:
            return left0.split(":", 2)[1] == right0.split(":", 2)[1]
        except Exception:
            return left0 == right0
    return left0 == right0


async def parse_and_authorize_callback(cb: Dict[str, Any]) -> SharePickCallbackContext | None:
    """Parse callback payload; the tap is answered after the pending choice is checked (see _with_pending_choice)."""

    data = str(cb.get("data") or "").strip()
    callback_id = str(cb.get("id") or "").strip()
    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    chat_id = int((chat or {}).get("id") or 0)
    user_id = int((frm or {}).get("id") or 0)
    message_id = int((msg or {}).get("message_id") or 0)
    prefix = _deps().cb_prefix()

    if not data.startswith(prefix):
        # L1: 上游 dispatcher 已按前缀路由到本 handler，非本前缀不可达；
        # 且非匹配回调的 ACK 由 dispatcher 统一负责，owner 不再重复 ACK。
        return None

    try:
        rest = data[len(prefix) :]
        token, action = rest.split(":", 1)
        ctx = SharePickCallbackContext(
            callback_id=callback_id,
            raw_data=data,
            token=str(token or "").strip(),
            action=str(action or "").strip(),
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
        )
    except Exception as exc:
        biz.detail(
            "ℹ️ [选择项]回调参数解析失败：无法从回调数据中提取 token 和索引。"
            "可能原因：回调数据格式不符合预期、分隔符缺失、或数据被截断。"
            "影响：按钮点击不会生效，需要重新触发识别。",
            chat_id=chat_id,
            message_id=message_id,
            data=data,
            error=type(exc).__name__,
        )
        await respond_invalid_callback_data(
            callback_id=callback_id,
            chat_id=chat_id,
            message_id=message_id,
            data=data,
            answer_callback=_best_effort_answer_callback,
            edit_message=_best_effort_edit_message,
        )
        return None

    # 应答放到查过待选记录以后（_with_pending_choice / 索引无效）：Telegram 每次点击只认第一次应答，
    # 先回了「处理中」就没法再告诉别人「无权限」、告诉晚到的点击「已处理过」。
    return ctx


def _ack_text(ctx: SharePickCallbackContext) -> str:
    # M2: cancel(x)/correction(e) 是瞬时操作，随后消息即被编辑成结果，应答只需停 spinner（空文案不弹 toast）；
    # commit 是长耗时后台任务，保留“已收到，处理中…”提示。
    return "已收到，处理中…" if ctx.action not in ("x", "e") else ""


async def _answer_tap(ctx: SharePickCallbackContext, text: str, *, show_alert: bool = False) -> None:
    deps = _deps()
    pending = deps.tg_answer_callback(ctx.callback_id, text, True) if show_alert else deps.tg_answer_callback(ctx.callback_id, text)
    if not await _await_best_effort(pending, site="tg_bot/share_callbacks:answer"):
        biz.detail(
            "ℹ️ [选择项]ACK 失败：无法响应 Telegram 回调（按钮可能转圈）。可能原因：TG 出站网络异常/429/Token 无效。影响：不影响后台任务执行，但用户体验变差。",
            chat_id=ctx.chat_id,
            message_id=ctx.message_id,
        )


async def _with_pending_choice(
    ctx: SharePickCallbackContext,
    *,
    action_name: str,
    guard_ttl_sec: float | None,
    worker: Callable[[Dict[str, Any]], Awaitable[T | None]],
) -> T | None:
    action_label = {
        "cancel": "取消",
        "correction": "纠错入口",
        "commit": "提交",
    }.get(action_name, action_name)

    async def _load_and_run() -> T | None:
        await asyncio.to_thread(_deps().init_db)
        item = await asyncio.to_thread(_deps().get_pending_choice, ctx.token)
        if not item or ("created_at" in item and item["created_at"] < int(time.time()) - _PENDING_CHOICE_TTL_SEC):
            if not item and _was_handled(ctx.token):
                # 这条选择刚提交 / 取消过：只回一句，不动消息（上面是进度或「❌ 已取消」）
                await _answer_tap(ctx, _HANDLED_ANSWER)
                return None
            biz.info(
                f"ℹ️ [选择项]{action_label}：pending 不存在（可能已过期/已处理）",
                chat_id=ctx.chat_id,
                message_id=ctx.message_id,
                token_hash=_hash10(ctx.token),
            )
            await _answer_tap(ctx, "该选择已过期或已处理")
            # H8: 过期/已处理时给用户可见反馈，而非静默清键盘（点了没反应的死路）。
            await _await_best_effort(
                _deps().tg_edit_message_kb(
                    ctx.chat_id,
                    ctx.message_id,
                    "⏱️ 该选择已过期或已处理，请重新发送分享链接再识别后选择。",
                    reply_markup={"inline_keyboard": []},
                ),
                site=f"tg_bot/share_callbacks:{action_name}_missing_pending:edit",
            )
            return None

        if int(item.get("chat_id") or 0) != ctx.chat_id or int(item.get("user_id") or 0) != ctx.user_id:
            # 别人点的：只弹窗，不碰发起人的候选消息（以前改成「❌ 无权限」并清掉按钮，发起人就没法再选了）
            await _answer_tap(ctx, "无权限：只有发起人能选择", show_alert=True)
            return None

        await _answer_tap(ctx, _ack_text(ctx))
        return await worker(dict(item))

    if guard_ttl_sec is None:
        return await _load_and_run()

    # 取消和提交共用一把锁：同一条候选消息只能先执行一个（以前各拿各的锁，webhook 并发时取消了照样订阅）
    guard_key = f"sharepick:{ctx.chat_id}:{ctx.message_id}:{ctx.token}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=guard_ttl_sec) as ok:
        if not ok:
            await _answer_tap(ctx, "处理中，请勿重复点击")
            return None
        return await _load_and_run()


def _build_correction_text(candidates: list[Any]) -> str:
    header = "✏️ 纠错：请选择正确条目（会更新绑定，并用于下次自动识别）"
    lines: list[str] = []
    for index, candidate in enumerate(candidates[:8]):
        if not isinstance(candidate, dict):
            continue
        try:
            lines.append(format_candidate_line(index, candidate))
        except Exception as exc:
            biz.detail(
                "ℹ️ [选择项]格式化候选项失败：该候选项将不显示在纠错列表中。",
                index=index,
                error=type(exc).__name__,
            )
    return "\n".join([header] + (lines or []))


async def handle_cancel_action(ctx: SharePickCallbackContext) -> None:
    async def _delete_pending(token: str) -> None:
        await asyncio.to_thread(_deps().delete_pending_choice, token)
        _mark_handled(token)

    async def _edit_message(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None) -> None:
        await _await_best_effort(
            _deps().tg_edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup),
            site="tg_bot/share_callbacks:cancel_done:edit",
        )

    await run_cancel_action(
        ctx,
        with_pending_choice=_with_pending_choice,
        delete_pending_choice=_delete_pending,
        edit_message=_edit_message,
    )


async def handle_correction_action(ctx: SharePickCallbackContext) -> None:
    await run_correction_action(
        ctx,
        with_pending_choice=_with_pending_choice,
        render_correction_choices=render_correction_choices,
        build_text=_build_correction_text,
        build_keyboard=build_pick_keyboard,
        edit_message=_best_effort_edit_message,
        send_message=_best_effort_send_message,
    )


async def prepare_commit_context(ctx: SharePickCallbackContext, index: int, item: Dict[str, Any]) -> SharePickCommitContext | None:
    candidates = item.get("candidates") or []
    if not isinstance(candidates, list) or index < 0 or index >= len(candidates):
        await _await_best_effort(
            _deps().tg_edit_message_kb(
                ctx.chat_id,
                ctx.message_id,
                "⚠️ 选项不存在：请重新发送分享链接并选择（已记录日志）",
                reply_markup={"inline_keyboard": []},
            ),
            site="tg_bot/share_callbacks:commit_missing_candidate:edit",
        )
        return None

    candidate = dict(candidates[index]) if isinstance(candidates[index], dict) else {}
    try:
        tmdb_id = int(candidate.get("tmdb_id"))
    except Exception as exc:
        biz.warn(
            "⚠️ [选择项]TMDB ID 无效：该候选项无法提交。建议：重新触发识别或使用纠错入口选择其他候选。",
            candidate=str(candidate)[:400],
            error=type(exc).__name__,
            chat_id=ctx.chat_id,
            message_id=ctx.message_id,
        )
        await _await_best_effort(
            _deps().tg_edit_message_kb(
                ctx.chat_id,
                ctx.message_id,
                "❌ 选项无效：TMDB ID 不可用（已记录日志）",
                reply_markup={"inline_keyboard": []},
            ),
            site="tg_bot/share_callbacks:commit_invalid_tmdb:edit",
        )
        return None

    await asyncio.to_thread(_deps().delete_pending_choice, ctx.token)
    _mark_handled(ctx.token)
    item_snapshot = dict(item)
    if "season" in candidate:
        item_snapshot["season"] = candidate["season"]
        item_snapshot["evidence_media_type"] = candidate.get("media_type")
    share_code = str(item_snapshot.get("share_code") or "").strip()
    job_id = _new_job_id()
    return SharePickCommitContext(
        pm=await _ensure_commit_progress(ctx, candidate, tmdb_id, job_id),
        chat_id=ctx.chat_id,
        message_id=ctx.message_id,
        user_id=ctx.user_id,
        item_snapshot=item_snapshot,
        candidate=candidate,
        tmdb_id=tmdb_id,
        share_url=str(item_snapshot.get("share_url") or "").strip(),
        share_code=share_code,
        receive_code=str(item_snapshot.get("receive_code") or "").strip(),
        season=item_snapshot.get("season"),
        job_id=job_id,
        share_code_hash=_hash10(share_code) if share_code else "",
    )


async def _ensure_commit_progress(
    ctx: SharePickCallbackContext,
    candidate: Dict[str, Any],
    tmdb_id: int,
    job_id: str,
) -> TgProgressMessage:
    title0 = str(candidate.get("title") or "").strip()
    initial = f"已收到你的选择：{title0 or tmdb_id}。\n\n正在后台处理（不阻塞 Telegram update）。"
    pm = await TgProgressMessage.ensure(
        chat_id=ctx.chat_id,
        message_id=(int(ctx.message_id) if ctx.message_id else None),
        job_id=job_id,
        title="⏳ 处理中",
        initial=initial,
    )
    # L2: ensure() 刚编辑过消息，默认 throttle(900ms) 会吞掉这一步，
    # 用户将看不到「第1/5步」。首步以 throttle_ms=0 强制渲染，保证 1→5 连续可见。
    await pm.step(1, 5, "已收到选择，开始处理", ok=True, throttle_ms=0)
    return pm


async def handle_commit_action(ctx: SharePickCallbackContext) -> None:
    async def _handle_invalid_index(route_ctx: SharePickCallbackContext, action: str, exc: Exception) -> None:
        biz.detail(
            "ℹ️ [选择项]索引解析失败：无法将回调索引转换为整数。影响：无法提交选择。",
            value=action,
            error=type(exc).__name__,
            chat_id=route_ctx.chat_id,
            message_id=route_ctx.message_id,
        )
        await _answer_tap(route_ctx, "参数错误")
        await _await_best_effort(
            _deps().tg_edit_message_kb(
                route_ctx.chat_id,
                route_ctx.message_id,
                "❌ 参数错误：回调索引无效（已记录日志）",
                reply_markup={"inline_keyboard": []},
            ),
            site="tg_bot/share_callbacks:invalid_index:edit",
        )

    async def _spawn_commit_job(commit_ctx: SharePickCommitContext) -> None:
        job_coro = _share_pick_commit_job(
            pm=commit_ctx.pm,
            chat_id=commit_ctx.chat_id,
            message_id=commit_ctx.message_id,
            user_id=commit_ctx.user_id,
            item_snapshot=commit_ctx.item_snapshot,
            candidate=commit_ctx.candidate,
            tmdb_id=commit_ctx.tmdb_id,
            share_url=commit_ctx.share_url,
            share_code=commit_ctx.share_code,
            receive_code=commit_ctx.receive_code,
            season=commit_ctx.season,
            job_id=commit_ctx.job_id,
            share_code_hash=commit_ctx.share_code_hash,
        )
        try:
            await spawn_bg_task(
                job_coro,
                name=f"tg_share_pick_commit:{commit_ctx.job_id}",
                domain="TG分享",
                action="pick_commit",
                job_id=commit_ctx.job_id,
                chat_id=commit_ctx.chat_id,
                user_id=commit_ctx.user_id,
                share_code_hash=commit_ctx.share_code_hash,
                tmdb_id=commit_ctx.tmdb_id,
            )
        except Exception as exc:
            job_coro.close()
            biz.fail(
                "❌ 分享选择后台任务启动失败：无法调度后台任务。影响：本次选择不会继续处理。建议：检查事件循环/TaskRegistry 状态后重试。",
                job_id=commit_ctx.job_id,
                chat_id=commit_ctx.chat_id,
                user_id=commit_ctx.user_id,
                tmdb_id=commit_ctx.tmdb_id,
                exc_info=True,
            )
            reason = str(exc).strip() or type(exc).__name__
            if len(reason) > 180:
                reason = reason[:178] + "…"
            await commit_ctx.pm.done_fail(f"后台任务启动失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员。")

    await run_commit_action(
        ctx,
        with_pending_choice=_with_pending_choice,
        prepare_commit_context=prepare_commit_context,
        spawn_commit_job=_spawn_commit_job,
        handle_invalid_index=_handle_invalid_index,
    )


async def process_pick_callback(cb: Dict[str, Any]) -> None:
    """Handle callback queries whose data starts with CB_PREFIX."""
    ctx = await parse_and_authorize_callback(cb)
    if ctx is None:
        return
    await route_pick_callback(
        ctx,
        cancel_action=handle_cancel_action,
        correction_action=handle_correction_action,
        commit_action=handle_commit_action,
    )


async def _share_pick_commit_job(
    *,
    pm: TgProgressMessage,
    chat_id: int,
    message_id: int,
    user_id: int,
    item_snapshot: Dict[str, Any],
    candidate: Dict[str, Any],
    tmdb_id: int,
    share_url: str,
    share_code: str,
    receive_code: str,
    season: Any,
    job_id: str,
    share_code_hash: str,
) -> None:
    ctx = SharePickCommitContext(
        pm=pm,
        chat_id=chat_id,
        message_id=message_id,
        user_id=user_id,
        item_snapshot=item_snapshot,
        candidate=candidate,
        tmdb_id=tmdb_id,
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        season=season,
        job_id=job_id,
        share_code_hash=share_code_hash,
    )
    state = SharePickJobState()
    prepare_progress_runtime(ctx, state)

    try:
        await run_share_pick_commit_pipeline(
            ctx,
            state,
            scan_share_and_compute_signature=scan_share_and_compute_signature,
            fetch_tmdb_detail_stage=fetch_tmdb_detail_stage,
            persist_mapping_stage=persist_mapping_stage,
            subscribe_and_finalize_stage=subscribe_and_finalize_stage,
        )
    except Exception as exc:
        biz.fail(
            "❌ 分享选择后台任务失败：处理过程中发生未捕获异常。建议：使用 job_id/share_code_hash/tmdb_id 等字段定位日志与 traceback 后重试。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            tmdb_id=int(ctx.tmdb_id) if ctx.tmdb_id else None,
            exc_info=True,
        )
        reason = str(exc).strip() or type(exc).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
        await ctx.pm.done_fail(f"处理失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。")
    finally:
        cleanup_share_pick_runtime(state)


def prepare_progress_runtime(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    state.settings = _deps().get_settings()
    state.budget_total = float(getattr(state.settings, "TG_BUDGET_TOTAL_SEC", 20.0) or 20.0)
    state.budget_fast = float(getattr(state.settings, "TG_BUDGET_SHARE115_FAST_SEC", 5.0) or 5.0)
    state.budget_deep = float(getattr(state.settings, "TG_BUDGET_SHARE115_DEEP_SEC", 10.0) or 10.0)
    state.budget_tmdb_detail = float(getattr(state.settings, "TG_BUDGET_TMDB_DETAIL_SEC", 3.0) or 3.0)
    state.season_i = _safe_int(ctx.season)
    state.evidence_media_type = str((ctx.item_snapshot.get("evidence_media_type") or ctx.candidate.get("media_type") or "movie")).strip().lower() or "movie"
    state.heartbeat_task, state.heartbeat_stop = ctx.pm.start_heartbeat(hint="仍在处理中（后台执行中）…")
    if not state.budget_total or state.budget_total <= 0:
        return

    async def _budget_notice() -> None:
        try:
            await asyncio.sleep(max(0.0, state.budget_total))
            await ctx.pm.info("已超过体验预算，将继续在后台处理并在此消息更新结果…")
        except asyncio.CancelledError:
            return
        except Exception:
            biz.warn_once(
                "⚠️ 预算提示任务失败：已忽略（不影响主流程）。",
                key=f"share_pick:budget_notice:{ctx.job_id}",
                exc_info=True,
            )

    state.budget_notice_task = asyncio.create_task(_budget_notice(), name=f"share_pick_budget_notice:{ctx.job_id}")


async def _scan_share_with_budget(
    client: Any,
    *,
    ctx: SharePickCommitContext,
    timeout_s: float,
    max_depth: int,
    max_dir_scans: int,
    timeout_message: str,
) -> Dict[str, Any] | None:
    return await callback_commit_stages.scan_share_with_budget(
        client,
        ctx=ctx,
        state=SharePickJobState(),
        deps=_deps(),
        timeout_s=timeout_s,
        max_depth=max_depth,
        max_dir_scans=max_dir_scans,
        timeout_message=timeout_message,
    )


async def _scan_share_best_candidate(ctx: SharePickCommitContext, state: SharePickJobState) -> Dict[str, Any] | None:
    return await callback_commit_stages.scan_share_best_candidate(ctx, state, deps=_deps())


def _compute_file_signature(ctx: SharePickCommitContext, best: Dict[str, Any] | None) -> str | None:
    return callback_commit_stages.compute_file_signature(ctx, best, deps=_deps())


async def scan_share_and_compute_signature(ctx: SharePickCommitContext, state: SharePickJobState) -> bool:
    return await callback_commit_stages.scan_share_and_compute_signature(
        ctx,
        state,
        deps=_deps(),
        sig_eq=_sig_eq,
    )


async def _fetch_tmdb_detail_variant(
    ctx: SharePickCommitContext,
    state: SharePickJobState,
    *,
    language: str | None = None,
    region: str | None = None,
) -> Dict[str, Any] | None:
    return await callback_commit_stages.fetch_tmdb_detail_variant(
        ctx,
        state,
        deps=_deps(),
        language=language,
        region=region,
    )


async def fetch_tmdb_detail_stage(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.fetch_tmdb_detail_stage(ctx, state, deps=_deps())


async def _persist_share_mapping(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.persist_share_mapping(
        ctx,
        state,
        deps=_deps(),
        normalize_year=_normalize_year,
    )


async def _persist_title_mapping(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.persist_title_mapping(
        ctx,
        state,
        deps=_deps(),
        normalize_year=_normalize_year,
    )


def _preferred_series_year(ctx: SharePickCommitContext, state: SharePickJobState) -> int | None:
    return callback_commit_stages.preferred_series_year(
        ctx,
        state,
        safe_int=_safe_int,
        normalize_year=_normalize_year,
    )


def _series_titles(ctx: SharePickCommitContext, state: SharePickJobState) -> list[str]:
    return callback_commit_stages.series_titles(ctx, state)


async def _persist_series_mapping(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.persist_series_mapping(
        ctx,
        state,
        deps=_deps(),
        safe_int=_safe_int,
        normalize_year=_normalize_year,
    )


async def persist_mapping_stage(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.persist_mapping_stage(
        ctx,
        state,
        deps=_deps(),
        normalize_year=_normalize_year,
        safe_int=_safe_int,
    )


async def _finalize_quick_subscribe(ctx: SharePickCommitContext, state: SharePickJobState) -> bool | None:
    return await callback_commit_stages.finalize_quick_subscribe(ctx, state, deps=_deps())


async def _finalize_regular_subscription(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.finalize_regular_subscription(ctx, state, deps=_deps())


async def subscribe_and_finalize_stage(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    await callback_commit_stages.subscribe_and_finalize_stage(ctx, state, deps=_deps())


def cleanup_share_pick_runtime(state: SharePickJobState) -> None:
    callback_commit_stages.cleanup_share_pick_runtime(state)


async def handle_cmd_map(chat_id: int, args: Any) -> None:
    """Show mapping from 115 share_code -> tmdb (v1.7.19 output)."""
    await _deps().run_map_command(chat_id, args, logger=biz)


async def handle_cmd_unbind(chat_id: int, args: Any) -> None:
    """Remove mapping by share_code (v1.7.19 output)."""
    await _deps().run_unbind_command(chat_id, args, logger=biz)
