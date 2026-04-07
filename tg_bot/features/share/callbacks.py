"""Share-link callback/command handlers (split from tg_bot/share_flow.py)."""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from dataclasses import dataclass, field
from importlib import import_module
from types import ModuleType
from typing import Any, Awaitable, Callable, Dict, TypeVar

from core.logging import get_biz_logger
from core.suppress import suppress
from tg_bot.common.bg_tasks import spawn_bg_task
from tg_bot.common.progress import TgProgressMessage

from ...common.callback_guard import CALLBACK_GUARD
from ...common.pick_ui import build_pick_keyboard, format_candidate_line
from .callback_action_flow import run_cancel_action, run_commit_action, run_correction_action
from .callback_flow import route_pick_callback, run_share_pick_commit_pipeline
from .callback_response import render_correction_choices, respond_invalid_callback_data

biz = get_biz_logger(__name__)
T = TypeVar("T")


def _share_submit_workflow_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_submit_workflow")


def build_share_entry_trace(tmdb_id: int | None) -> dict[str, Any]:
    return _share_submit_workflow_module().build_share_entry_trace(tmdb_id)


def _pick_ui_module() -> ModuleType:
    return import_module("tg_bot.common.pick_ui")


def _share_format_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_format")


def _share_signatures_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_signatures")


def _pending_choice_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.pending_choice")


def _tmdb_client_module() -> ModuleType:
    return import_module("integrations.tmdb_match.client")


def _settings_provider_module() -> ModuleType:
    return import_module("ports.settings_provider")


def _share_usecase_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_usecase")


def _forward_auth_module() -> ModuleType:
    return import_module("forward_bridge.auth")


def _storage_schema_module() -> ModuleType:
    return import_module("tg_bot.storage.schema")


def _tmdb_fingerprint_module() -> ModuleType:
    return import_module("domain.tmdb_match.fingerprint")


def _share115_client_module() -> ModuleType:
    return import_module("integrations.share115.share115_client")


def _share115_resolve_module() -> ModuleType:
    return import_module("integrations.share115.share115_resolve")


def _tg_bot_api_module() -> ModuleType:
    return import_module("ports.tg_bot_api")


def _subscriptions_module() -> ModuleType:
    return import_module("forward_bridge.subscriptions")


def _subscriptions_tasks_module() -> ModuleType:
    return import_module("forward_bridge.subscriptions_tasks")


def _share_map_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.share_map")


def _title_series_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.title_series")


def _command_flow_module() -> ModuleType:
    return import_module("tg_bot.features.share.command_flow")


def _cb_prefix() -> str:
    return _pick_ui_module().CB_PREFIX


def _to_int(*args, **kwargs):
    return _share_format_module()._to_int(*args, **kwargs)


def compute_share_file_sig(*args, **kwargs):
    return _share_signatures_module().compute_share_file_sig_v2(*args, **kwargs)


def delete_pending_choice(*args, **kwargs):
    return _pending_choice_module().delete_pending_choice(*args, **kwargs)


async def fetch_tmdb_detail(*args, **kwargs):
    return await _tmdb_client_module().fetch_tmdb_detail(*args, **kwargs)


def get_pending_choice(*args, **kwargs):
    return _pending_choice_module().get_pending_choice(*args, **kwargs)


def get_settings(*args, **kwargs):
    return _settings_provider_module().get_settings(*args, **kwargs)


async def handle_share_link(*args, **kwargs):
    return await _share_usecase_module().handle_share_link(*args, **kwargs)


def have_token(*args, **kwargs):
    return _forward_auth_module().have_token(*args, **kwargs)


def init_db(*args, **kwargs):
    return _storage_schema_module().init_db(*args, **kwargs)


def make_series_fingerprints(*args, **kwargs):
    return _tmdb_fingerprint_module().make_series_fingerprints(*args, **kwargs)


def make_title_fingerprint(*args, **kwargs):
    return _tmdb_fingerprint_module().make_title_fingerprint(*args, **kwargs)


async def resolve_best_video_for_share(*args, **kwargs):
    return await _share115_resolve_module().resolve_best_video_for_share(*args, **kwargs)


async def tg_answer_callback(*args, **kwargs):
    return await _tg_bot_api_module().tg_answer_callback(*args, **kwargs)


async def tg_clear_keyboard(*args, **kwargs):
    return await _tg_bot_api_module().tg_clear_keyboard(*args, **kwargs)


async def tg_edit_message_kb(*args, **kwargs):
    return await _tg_bot_api_module().tg_edit_message_kb(*args, **kwargs)


async def tg_send_message(*args, **kwargs):
    return await _tg_bot_api_module().tg_send_message(*args, **kwargs)


async def build_subscribe_payload(*args, **kwargs):
    return await _subscriptions_module().build_subscribe_payload(*args, **kwargs)


async def create_mediahelp_sub_task(*args, **kwargs):
    return await _subscriptions_tasks_module().create_mediahelp_sub_task(*args, **kwargs)


def upsert_mapping(*args, **kwargs):
    return _share_map_module().upsert_mapping(*args, **kwargs)


def upsert_series_mapping(*args, **kwargs):
    return _title_series_module().upsert_series_mapping(*args, **kwargs)


def upsert_title_mapping(*args, **kwargs):
    return _title_series_module().upsert_title_mapping(*args, **kwargs)


def __getattr__(name: str):
    if name == "CB_PREFIX":
        return _pick_ui_module().CB_PREFIX
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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
    await _await_best_effort_response(tg_answer_callback(callback_id, text))


async def _best_effort_edit_message(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    await _await_best_effort_response(tg_edit_message_kb(chat_id, message_id, text, reply_markup))


async def _best_effort_send_message(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    await _await_best_effort_response(tg_send_message(chat_id, text, reply_markup=reply_markup))


def _safe_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except Exception:
        return None


def _mark_stage(state: SharePickJobState, stage: str, started_at: float) -> None:
    try:
        state.stage_ms[str(stage)] = int((time.perf_counter() - float(started_at)) * 1000)
    except Exception:
        state.stage_ms[str(stage)] = -1


def _top_slow_stages(state: SharePickJobState, n: int = 5) -> list[tuple[str, int]]:
    try:
        return sorted(state.stage_ms.items(), key=lambda item: (item[1] if isinstance(item[1], int) else -1), reverse=True)[:n]
    except Exception:
        return []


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
    """Parse callback payload and ACK Telegram spinner as early as possible."""

    data = str(cb.get("data") or "").strip()
    callback_id = str(cb.get("id") or "").strip()
    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    chat_id = int((chat or {}).get("id") or 0)
    user_id = int((frm or {}).get("id") or 0)
    message_id = int((msg or {}).get("message_id") or 0)
    prefix = _cb_prefix()

    if not data.startswith(prefix):
        await tg_answer_callback(callback_id, "已忽略")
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

    try:
        await tg_answer_callback(ctx.callback_id, "已收到，处理中…")
    except Exception:
        biz.detail(
            "ℹ️ [选择项]ACK 失败：无法及时响应 Telegram 回调（按钮可能转圈）。"
            "可能原因：TG 出站网络异常/429/Token 无效。影响：不影响后台任务执行，但用户体验变差。",
            chat_id=ctx.chat_id,
            message_id=ctx.message_id,
            exc_info=True,
        )

    return ctx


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
        await asyncio.to_thread(init_db)
        item = await asyncio.to_thread(get_pending_choice, ctx.token)
        if not item:
            biz.info(
                f"ℹ️ [选择项]{action_label}：pending 不存在（可能已过期/已处理）",
                chat_id=ctx.chat_id,
                message_id=ctx.message_id,
                token_hash=_hash10(ctx.token),
            )
            await _await_best_effort(
                tg_clear_keyboard(ctx.chat_id, ctx.message_id),
                site=f"tg_bot/share_callbacks:{action_name}_missing_pending:clear_keyboard",
            )
            return None

        if int(item.get("chat_id") or 0) != ctx.chat_id or int(item.get("user_id") or 0) != ctx.user_id:
            await _await_best_effort(
                tg_edit_message_kb(ctx.chat_id, ctx.message_id, "❌ 无权限", reply_markup={"inline_keyboard": []}),
                site=f"tg_bot/share_callbacks:{action_name}_unauthorized:edit",
            )
            return None

        return await worker(dict(item))

    if guard_ttl_sec is None:
        return await _load_and_run()

    guard_key = f"sharepick_{action_name}:{ctx.chat_id}:{ctx.message_id}:{ctx.token}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=guard_ttl_sec) as ok:
        if not ok:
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
        await asyncio.to_thread(delete_pending_choice, token)

    async def _clear_keyboard(chat_id: int, message_id: int) -> None:
        await _await_best_effort(
            tg_clear_keyboard(chat_id, message_id),
            site="tg_bot/share_callbacks:cancel_done:clear_keyboard",
        )

    async def _edit_message(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None) -> None:
        await _await_best_effort(
            tg_edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup),
            site="tg_bot/share_callbacks:cancel_done:edit",
        )

    await run_cancel_action(
        ctx,
        with_pending_choice=_with_pending_choice,
        delete_pending_choice=_delete_pending,
        clear_keyboard=_clear_keyboard,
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
            tg_edit_message_kb(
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
            tg_edit_message_kb(
                ctx.chat_id,
                ctx.message_id,
                "❌ 选项无效：TMDB ID 不可用（已记录日志）",
                reply_markup={"inline_keyboard": []},
            ),
            site="tg_bot/share_callbacks:commit_invalid_tmdb:edit",
        )
        return None

    await asyncio.to_thread(delete_pending_choice, ctx.token)
    item_snapshot = dict(item)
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
    await pm.step(1, 5, "已收到选择，开始处理", ok=True)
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
        await _await_best_effort(
            tg_edit_message_kb(
                route_ctx.chat_id,
                route_ctx.message_id,
                "❌ 参数错误：回调索引无效（已记录日志）",
                reply_markup={"inline_keyboard": []},
            ),
            site="tg_bot/share_callbacks:invalid_index:edit",
        )

    async def _spawn_commit_job(commit_ctx: SharePickCommitContext) -> None:
        await spawn_bg_task(
            _share_pick_commit_job(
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
            ),
            name=f"tg_share_pick_commit:{commit_ctx.job_id}",
            domain="TG分享",
            action="pick_commit",
            job_id=commit_ctx.job_id,
            chat_id=commit_ctx.chat_id,
            user_id=commit_ctx.user_id,
            share_code_hash=commit_ctx.share_code_hash,
            tmdb_id=commit_ctx.tmdb_id,
        )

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
    state.settings = get_settings()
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
    try:
        return await asyncio.wait_for(
            resolve_best_video_for_share(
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


async def _scan_share_best_candidate(ctx: SharePickCommitContext, state: SharePickJobState) -> Dict[str, Any] | None:
    cookie = str(getattr(state.settings, "CLOUD115_COOKIE", "") or "").strip()
    if not ctx.share_code:
        biz.warn(
            "⚠️ 分享码为空：无法执行 115 扫描与签名校验，将继续跳过该步骤。建议：请检查 pending_choice 是否正确保存了 share_code。",
            job_id=ctx.job_id,
        )
        return None
    if not cookie:
        biz.warn(
            "⚠️ 未配置 115 Cookie：将跳过分享目录扫描与签名校验，并继续后续订阅流程。影响：无法检测分享内容是否变化。建议：配置 CLOUD115_COOKIE 以启用校验。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
        )
        return None

    try:
        async with _share115_client_module().Share115Client(cookie=cookie) as client:
            best = await _scan_share_with_budget(
                client,
                ctx=ctx,
                timeout_s=state.budget_fast,
                max_depth=2,
                max_dir_scans=6,
                timeout_message="115 快扫超时：将尝试深扫/降级继续…",
            )
            if not best:
                best = await _scan_share_with_budget(
                    client,
                    ctx=ctx,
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
        )
        return None

    return best if isinstance(best, dict) and best.get("ok") else None


def _compute_file_signature(ctx: SharePickCommitContext, best: Dict[str, Any] | None) -> str | None:
    if not isinstance(best, dict):
        return None
    try:
        return compute_share_file_sig(share_code=ctx.share_code, receive_code=ctx.receive_code, best=best)
    except Exception:
        biz.warn(
            "⚠️ 计算分享内容签名失败：将跳过签名校验并继续后续订阅流程。影响：可能无法检测分享内容变化。建议：查看 115 扫描返回结构/日志并修复后重试。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            exc_info=True,
        )
        return None


async def scan_share_and_compute_signature(ctx: SharePickCommitContext, state: SharePickJobState) -> bool:
    started_at = time.perf_counter()
    await ctx.pm.step(2, 5, "正在获取分享目录（115 快扫）")
    expected_sig = str(ctx.item_snapshot.get("file_sig") or "").strip()
    best = await _scan_share_best_candidate(ctx, state)
    state.file_sig = _compute_file_signature(ctx, best)

    if expected_sig and state.file_sig and not _sig_eq(expected_sig, state.file_sig):
        _mark_stage(state, "share115_sig_check", started_at)
        await ctx.pm.done_fail("分享内容已变化/已过期：请重新发送分享链接再识别后选择。")
        biz.warn(
            "⚠️ 分享内容变化：签名不一致，已要求用户重新识别。请重新发送分享链接再试（无需操作其它步骤）。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            expected_sig=expected_sig,
            actual_sig=state.file_sig,
        )
        return False

    _mark_stage(state, "share115_scan", started_at)
    biz.info(
        "ℹ️ [回调处理]115 扫描完成",
        job_id=ctx.job_id,
        share_code_hash=ctx.share_code_hash,
        stage="share115_scan",
        elapsed_ms=state.stage_ms.get("share115_scan"),
    )
    await ctx.pm.step(2, 5, "已获取分享目录", ok=True)
    return True


async def _fetch_tmdb_detail_variant(
    ctx: SharePickCommitContext,
    state: SharePickJobState,
    *,
    language: str | None = None,
    region: str | None = None,
) -> Dict[str, Any] | None:
    try:
        return await asyncio.wait_for(
            fetch_tmdb_detail(int(ctx.tmdb_id), prefer_media_type="tv", language=language, region=region),
            timeout=state.budget_tmdb_detail,
        )
    except asyncio.TimeoutError:
        locale = language or "zh-CN"
        biz.warn(
            f"⚠️ 获取 TMDB 详情超时：{locale} 请求超时，将降级继续。",
            job_id=ctx.job_id,
            tmdb_id=int(ctx.tmdb_id),
            stage="tmdb_detail",
        )
        return None
    except Exception:
        locale = language or "zh-CN"
        biz.warn(
            f"⚠️ 获取 TMDB 详情失败：{locale} 请求失败，将降级继续。",
            job_id=ctx.job_id,
            tmdb_id=int(ctx.tmdb_id),
            stage="tmdb_detail",
            exc_info=True,
        )
        return None


async def fetch_tmdb_detail_stage(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    started_at = time.perf_counter()
    await ctx.pm.step(3, 5, "正在补全 TMDB 信息")
    if state.evidence_media_type == "tv":
        state.det_zh = await _fetch_tmdb_detail_variant(ctx, state)
        state.det_en = await _fetch_tmdb_detail_variant(ctx, state, language="en-US", region="US")

    _mark_stage(state, "tmdb_detail", started_at)
    biz.info(
        "ℹ️ [回调处理]TMDB 补全完成",
        job_id=ctx.job_id,
        tmdb_id=int(ctx.tmdb_id),
        stage="tmdb_detail",
        elapsed_ms=state.stage_ms.get("tmdb_detail"),
    )
    await ctx.pm.step(3, 5, "TMDB 信息已就绪", ok=True)


async def _persist_share_mapping(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    try:
        await asyncio.to_thread(
            upsert_mapping,
            share_code=ctx.share_code,
            receive_code=ctx.receive_code,
            tmdb_id=int(ctx.tmdb_id),
            media_type=str(ctx.candidate.get("media_type") or "movie"),
            title=str(ctx.candidate.get("title") or ""),
            year=_to_int(ctx.candidate.get("year")),
            season=state.season_i,
            strength="strong",
            confidence=1.0,
            evidence_title=str(ctx.candidate.get("title") or "") or "",
            evidence_year=_to_int(ctx.candidate.get("year")),
            file_sig=state.file_sig,
        )
    except Exception:
        biz.fail(
            "❌ 写入 share->TMDB 绑定失败：数据库写入异常。影响：下次可能仍需重新识别。建议：检查 tg_bot.db 可写权限/锁竞争，并结合 traceback 修复后重试。",
            job_id=ctx.job_id,
            share_code_hash=ctx.share_code_hash,
            tmdb_id=int(ctx.tmdb_id),
            exc_info=True,
        )


async def _persist_title_mapping(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    try:
        evidence_title = str((ctx.item_snapshot.get("evidence_title") or ctx.candidate.get("title") or "").strip())
        evidence_year = (
            _to_int(ctx.item_snapshot.get("evidence_year")) if ctx.item_snapshot.get("evidence_year") is not None else _to_int(ctx.candidate.get("year"))
        )
        evidence_media_type = state.evidence_media_type
        if not evidence_title:
            return

        primary_fp = make_title_fingerprint(evidence_title, evidence_year, evidence_media_type, state.season_i)
        await asyncio.to_thread(
            upsert_title_mapping,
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

        fallback_fp = make_title_fingerprint(evidence_title, evidence_year, evidence_media_type, None)
        await asyncio.to_thread(
            upsert_title_mapping,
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
        )


def _preferred_series_year(ctx: SharePickCommitContext, state: SharePickJobState) -> int | None:
    for detail in (state.det_zh, state.det_en):
        if isinstance(detail, dict) and detail.get("year") is not None:
            return _safe_int(detail.get("year"))
    return _safe_int(ctx.item_snapshot.get("evidence_year"))


def _series_titles(ctx: SharePickCommitContext, state: SharePickJobState) -> list[str]:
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


async def _persist_series_mapping(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    try:
        if state.evidence_media_type != "tv":
            return
        titles = _series_titles(ctx, state)
        if not titles:
            return
        year_pref = _preferred_series_year(ctx, state)
        for title in titles:
            for series_key in make_series_fingerprints(title, year_pref):
                await asyncio.to_thread(
                    upsert_series_mapping,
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
        )


async def persist_mapping_stage(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    started_at = time.perf_counter()
    await ctx.pm.step(4, 5, "正在写入绑定与学习缓存")
    await _persist_share_mapping(ctx, state)
    await _persist_title_mapping(ctx, state)
    await _persist_series_mapping(ctx, state)
    _mark_stage(state, "persist_mapping", started_at)
    biz.info(
        "ℹ️ [回调处理]绑定/缓存写入完成",
        job_id=ctx.job_id,
        share_code_hash=ctx.share_code_hash,
        tmdb_id=int(ctx.tmdb_id),
        stage="persist_mapping",
        elapsed_ms=state.stage_ms.get("persist_mapping"),
    )


async def _finalize_quick_subscribe(ctx: SharePickCommitContext, state: SharePickJobState) -> bool | None:
    if not str(ctx.share_url or "").startswith("quick_sub:"):
        return None
    if not have_token() and not str(getattr(state.settings, "MEDIAHELP_TOKEN", "") or "").strip():
        await ctx.pm.done_fail("未配置 MediaHelp TOKEN：无法创建订阅。建议：先在 TG Bot 登录 MediaHelp 或配置 MEDIAHELP_TOKEN 后重试。")
        return False

    keyword = str(ctx.share_url[len("quick_sub:") :] or "").strip()
    payload = await build_subscribe_payload(
        tmdbid=int(ctx.tmdb_id),
        name=str(ctx.candidate.get("title") or "") or None,
        type=str(ctx.candidate.get("media_type") or "") or None,
        year=(ctx.candidate.get("year") if ctx.candidate.get("year") is not None else None),
        season=state.season_i,
        source_tag="🔍 搜索订阅",
        source_label="关键词",
        source_value=keyword,
    )
    ok, detail = await create_mediahelp_sub_task(payload)
    if not ok:
        await ctx.pm.done_fail(f"创建订阅失败：{str(detail or '')[:160]}。建议：检查 MediaHelp 服务状态/网络/鉴权后重试。")
        return False

    extra = f"\n- 季：S{int(state.season_i):02d}" if state.season_i is not None else ""
    await ctx.pm.set_with_kb(
        f"✅ 已创建订阅\n- TMDB：{ctx.tmdb_id}{extra}\n- 标题：{payload.name or ''}",
        reply_markup={"inline_keyboard": []},
        throttle_ms=0,
    )
    return True


async def _finalize_regular_subscription(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    reply = await handle_share_link(
        int(ctx.chat_id),
        int(ctx.tmdb_id),
        str(ctx.share_url or ""),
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
    await ctx.pm.set_with_kb(final_text, reply_markup=final_keyboard, throttle_ms=0)


async def subscribe_and_finalize_stage(ctx: SharePickCommitContext, state: SharePickJobState) -> None:
    started_at = time.perf_counter()
    await ctx.pm.step(5, 5, "正在创建/更新订阅并投递通知")
    quick_sub_result = await _finalize_quick_subscribe(ctx, state)
    if quick_sub_result is False:
        return
    if quick_sub_result is None:
        await _finalize_regular_subscription(ctx, state)

    _mark_stage(state, "subscribe", started_at)
    biz.ok(
        "✅ 分享选择处理完成（quick_sub）" if quick_sub_result else "✅ 分享选择处理完成",
        job_id=ctx.job_id,
        share_code_hash=ctx.share_code_hash,
        tmdb_id=int(ctx.tmdb_id),
        media_type=str(ctx.candidate.get("media_type") or ""),
        stage_ms=state.stage_ms,
        top_slow_stages=_top_slow_stages(state),
        duration_ms=int((time.perf_counter() - state.started_at) * 1000),
    )


def cleanup_share_pick_runtime(state: SharePickJobState) -> None:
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


async def handle_cmd_map(chat_id: int, args: Any) -> None:
    """Show mapping from 115 share_code -> tmdb (v1.7.19 output)."""
    await _command_flow_module().run_map_command(chat_id, args, logger=biz)


async def handle_cmd_unbind(chat_id: int, args: Any) -> None:
    """Remove mapping by share_code (v1.7.19 output)."""
    await _command_flow_module().run_unbind_command(chat_id, args, logger=biz)
