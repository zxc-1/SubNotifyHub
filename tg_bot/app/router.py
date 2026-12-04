from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from core.logging import get_biz_logger
from core.stage_timer import StageTimer
from ports.tg_bot_api import tg_send_message
from tg_bot.app.handlers_cloud115 import run_cloud115_offline_submit
from tg_bot.app.handlers_misc import handle_http_other_summary
from tg_bot.app.handlers_share import handle_plain_text_pending_password, prepare_pending_password_assist, run_share_urls
from tg_bot.app.parse_urls import resolve_telegra_and_normalize_url_sets as _resolve_telegra_and_normalize_url_sets_owner
from tg_bot.app.type_decision import summarize_action_types as _summarize_action_types_owner
from tg_bot.app.url_handler_registry import build_url_handlers as _build_url_handlers_owner
from tg_bot.app.url_handler_registry import dispatch_and_consume_urls as _dispatch_and_consume_urls_owner
from tg_bot.common.bg_tasks import spawn_bg_task as _spawn_bg_task_owner
from tg_bot.common.progress import TgProgressMessage
from tg_bot.features.hdhive.handlers import HDHiveHandleStatus
from tg_bot.features.hdhive.handlers import handle_hdhive_link_result as handle_hdhive_link
from tg_bot.features.share.callbacks import build_share_entry_trace
from tg_bot.features.type_hub.type_hub_usecase import send_type_hub_summary

biz = get_biz_logger(__name__)

__all__ = [
    "build_share_route_trace",
    "build_url_handlers",
    "dispatch_and_consume_urls",
    "handle_plain_text",
    "handle_url_sets",
    "resolve_telegra_and_normalize_url_sets",
    "spawn_bg_task",
    "summarize_action_types",
]


async def resolve_telegra_and_normalize_url_sets(*args: Any, **kwargs: Any) -> Any:
    return await _resolve_telegra_and_normalize_url_sets_owner(*args, **kwargs)


def summarize_action_types(*args: Any, **kwargs: Any) -> Any:
    return _summarize_action_types_owner(*args, **kwargs)


def build_url_handlers(*args: Any, **kwargs: Any) -> Any:
    return _build_url_handlers_owner(*args, **kwargs)


async def dispatch_and_consume_urls(*args: Any, **kwargs: Any) -> Any:
    return await _dispatch_and_consume_urls_owner(*args, **kwargs)


async def spawn_bg_task(*args: Any, **kwargs: Any) -> Any:
    return await _spawn_bg_task_owner(*args, **kwargs)


def _new_job_id() -> str:
    return uuid.uuid4().hex[:12]


def build_share_route_trace(tmdb_id: Optional[int]) -> dict[str, Any]:
    return build_share_entry_trace(tmdb_id)


@dataclass
class _RouteContext:
    share_urls: list[str]
    telegra_urls: list[str]
    offline_urls: list[str]
    hdhive_urls: list[str]
    http_other_urls: list[str]
    ctx_map: dict[str, Any]
    wp_override: Any
    tmdb_id: Optional[int]
    season: Optional[int]
    hint_text: Optional[str]
    hint_text_raw: Optional[str]
    telegra_tip: Optional[str] = None


def _parse_optional_int(value: Any, *, detail_message: str, positive_only: bool = False) -> Optional[int]:
    if value is None:
        return None
    try:
        parsed = int(value)
        if positive_only and parsed <= 0:
            return None
        return parsed
    except Exception as e:
        biz.warn_once(
            f"{detail_message}。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )
        return None


def _build_route_context(parsed: Dict[str, Any]) -> _RouteContext:
    ctx_map = parsed.get("http_other_ctx") or {}
    if not isinstance(ctx_map, dict):
        ctx_map = {}

    return _RouteContext(
        share_urls=list(parsed.get("share_urls") or []),
        telegra_urls=list(parsed.get("telegra_urls") or []),
        offline_urls=list(parsed.get("offline_urls") or []),
        hdhive_urls=list(parsed.get("hdhive_urls") or []),
        http_other_urls=list(parsed.get("http_other_urls") or []),
        ctx_map=ctx_map,
        wp_override=parsed.get("wp_path_id"),
        tmdb_id=_parse_optional_int(
            parsed.get("tmdb_id"),
            detail_message=(
                "ℹ️ [URL路由]解析 TMDB ID 失败：无法将 TMDB ID 参数转换为整数。"
                "可能原因：TMDB ID 格式异常、包含非数字字符、或数值超出范围。"
                "影响：TMDB ID 信息丢失,订阅将尝试自动匹配"
            ),
            positive_only=True,
        ),
        season=_parse_optional_int(
            parsed.get("season"),
            detail_message=(
                "ℹ️ [URL路由]解析季数失败：无法将季数参数转换为整数。"
                "可能原因：季数格式异常、包含非数字字符、或数值超出范围。"
                "影响：季数信息丢失,订阅可能无法正确关联到特定季度"
            ),
        ),
        hint_text=(parsed.get("hint_text") if isinstance(parsed.get("hint_text"), str) else None),
        hint_text_raw=(parsed.get("hint_text_raw") if isinstance(parsed.get("hint_text_raw"), str) else None),
    )


async def _resolve_route_context(route_ctx: _RouteContext) -> _RouteContext:
    share_urls, offline_urls, telegra_hdhive, telegra_tip = await resolve_telegra_and_normalize_url_sets(
        share_urls=list(route_ctx.share_urls),
        telegra_urls=list(route_ctx.telegra_urls),
        offline_urls=list(route_ctx.offline_urls),
    )
    route_ctx.share_urls = list(share_urls or [])
    route_ctx.offline_urls = list(offline_urls or [])
    for url in telegra_hdhive or []:
        if url and url not in route_ctx.hdhive_urls:
            route_ctx.hdhive_urls.append(url)
    route_ctx.telegra_tip = telegra_tip if isinstance(telegra_tip, str) and telegra_tip.strip() else None
    return route_ctx


def _with_telegra_tip(body: str, telegra_tip: Optional[str]) -> str:
    return f"{telegra_tip}\n\n{body}" if telegra_tip else body


def _log_http_other_domains(http_other_urls: list[str]) -> None:
    if not http_other_urls:
        return
    try:
        from urllib.parse import urlparse

        domains: list[str] = []
        for url in http_other_urls[:12]:
            try:
                host = str(urlparse(url).netloc or "").lower()
                if host and host not in domains:
                    domains.append(host)
            except Exception:
                continue
        biz.detail(
            "ℹ️ [URL路由]检测到普通网页链接（将忽略，不自动处理）",
            stage="url_route",
            数量=len(http_other_urls),
            域名=",".join(domains) if domains else "(无)",
        )
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 记录网页链接域名失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def _resolve_wp_override(route_ctx: _RouteContext) -> Optional[int]:
    return int(route_ctx.wp_override) if route_ctx.wp_override else None


def _stop_heartbeat(hb_task: Any, hb_stop: Any) -> None:
    hb_stop.set()
    try:
        hb_task.cancel()
    except Exception as exc:
        biz.warn_once(
            "⚠️ URL 路由心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务生命周期与事件循环状态。",
            exc=exc,
        )


def _brief_exception_reason(exc: Exception) -> str:
    reason = str(exc).strip() or type(exc).__name__
    if len(reason) > 160:
        return reason[:158] + "…"
    return reason


def _is_hdhive_success(result: object) -> bool:
    """Accept the status contract and the legacy boolean facade result."""

    return result is True or result is HDHiveHandleStatus.SUCCESS


async def _handle_empty_route(*, chat_id: int, user_id: int, chat_type: str, route_ctx: _RouteContext) -> None:
    had_http_other = bool(route_ctx.http_other_urls)
    try:
        handlers = build_url_handlers()
        await dispatch_and_consume_urls(
            handlers=handlers,
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            urls=route_ctx.http_other_urls,
            ctx_map=route_ctx.ctx_map,
        )
    except Exception:
        biz.detail(
            "ℹ️ [URL路由]URL 处理器执行异常：特性 URL 处理器在处理过程中发生异常。"
            "可能原因：处理器逻辑错误、网络请求失败、或数据格式异常。"
            "影响：网页链接不会被特性处理器处理，将继续按兜底提示处理",
            exc_info=True,
        )

    if had_http_other and not route_ctx.http_other_urls:
        return

    torrent_urls = []
    for url in route_ctx.http_other_urls:
        try:
            is_torrent = urlsplit(url).path.lower().endswith(".torrent")
        except ValueError:
            biz.warn_once(
                "⚠️ 网页链接格式无效：已跳过该链接，其余链接继续处理。建议：检查链接格式后重新发送。",
                key="url_route:invalid_torrent_url",
                stage="url_route",
                reason="ValueError",
            )
            continue
        if is_torrent:
            torrent_urls.append(url)
    if torrent_urls:
        await handle_http_other_summary(
            chat_id=chat_id,
            user_id=user_id,
            share_urls=[],
            http_other_urls=torrent_urls,
            http_other_ctx=route_ctx.ctx_map,
            tmdb_id=route_ctx.tmdb_id,
            season=route_ctx.season,
            hint_text=route_ctx.hint_text,
            wp_path_id=_resolve_wp_override(route_ctx),
        )
        return

    message = "⚠️ 仅检测到网页链接，未发现 115/离线/HDhive；请粘贴真实 115 分享或 magnet/ed2k。"
    await tg_send_message(chat_id, _with_telegra_tip(message, route_ctx.telegra_tip))


async def _handle_multi_type_route(*, chat_id: int, user_id: int, chat_type: str, route_ctx: _RouteContext) -> None:
    await send_type_hub_summary(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        share_urls=list(route_ctx.share_urls),
        offline_urls=list(route_ctx.offline_urls),
        hdhive_urls=list(route_ctx.hdhive_urls),
        wp_path_id_override=_resolve_wp_override(route_ctx),
        tmdb_id=route_ctx.tmdb_id,
        season=route_ctx.season,
        hint_text=route_ctx.hint_text,
        hint_text_raw=route_ctx.hint_text_raw,
        prefix_tip=route_ctx.telegra_tip,
    )


async def _handle_share_route(*, chat_id: int, user_id: int, route_ctx: _RouteContext) -> None:
    await prepare_pending_password_assist(
        chat_id=chat_id,
        user_id=user_id,
        share_urls=list(route_ctx.share_urls),
        hint_text=route_ctx.hint_text,
        hint_text_raw=route_ctx.hint_text_raw,
        season=route_ctx.season,
    )
    jid = _new_job_id()
    init_body = _with_telegra_tip(
        f"已识别到 115 分享 {len(route_ctx.share_urls)} 条：已进入后台处理队列。\n\n提示：后续识别/匹配/订阅会在后台执行，完成后会更新状态。",
        route_ctx.telegra_tip,
    )
    pm = await TgProgressMessage.ensure(
        chat_id=chat_id,
        message_id=None,
        job_id=jid,
        title="⏳ 115 分享处理中",
        initial=init_body,
    )
    await pm.step(1, 2, "已收到分享链接", ok=True)

    # H9: 单条分享时工作流复用这条进度消息（把 pm.message_id 透传下去），由工作流负责
    # 从"解析中"编辑到最终结果，router 不再新起心跳/不再 done_ok，避免出现两条进度条 +
    # 空壳"完成"。多条分享时每条各自独立发消息，router 保留心跳 + done_ok 作为队列进度。
    # 注意：用过滤空串后的 clean_urls 同时决定 single 与下传给 run_share_urls 的列表，
    # 与 handlers_share._single_share_edit_message_id 的判定口径保持一致，避免"router 判单条
    # 但工作流按多条另发消息"导致 pm 空壳残留。
    clean_urls = [u for u in (route_ctx.share_urls or []) if str(u or "").strip()]
    single = len(clean_urls) == 1
    reuse_mid = int(pm.message_id) if (single and pm.message_id) else None

    async def _job() -> None:
        st = StageTimer()
        hb_task = hb_stop = None
        anchor_handed_off = False
        if not single:
            hb_task, hb_stop = pm.start_heartbeat(hint="正在解析分享链接并匹配 TMDB/创建订阅…")
        try:
            if not single:
                await pm.step(2, 2, "正在后台处理（重活不阻塞 update）")
            t1 = time.perf_counter()
            anchor_handed_off = bool(reuse_mid)
            await run_share_urls(
                chat_id=chat_id,
                user_id=user_id,
                share_urls=list(clean_urls),
                tmdb_id=route_ctx.tmdb_id,
                season=route_ctx.season,
                hint_text=route_ctx.hint_text,
                hint_text_raw=route_ctx.hint_text_raw,
                edit_message_id=reuse_mid,
            )
            st.mark("share_flow", t1)
            # 单条：工作流已把最终态写进同一条消息，router 不再补空壳"完成"。
            if not single:
                await pm.done_ok("后台处理完成：结果已通过聊天消息发送（如有候选选择，请在新消息中操作）。")
            biz.ok(
                "✅ [URL路由]分享后台任务完成",
                stage="url_route",
                job_id=jid,
                chat_id=chat_id,
                user_id=user_id,
                elapsed_ms=st.total_ms(),
                top_slow_stages=st.top_slow(),
                stage_ms=st.stage_ms,
            )
        except Exception as exc:
            biz.fail(
                "❌ [URL路由]分享后台任务失败：后台处理分享链接时发生异常。建议：查看日志字段（share_url/user_id/job_id）与 traceback 定位失败点后重试。",
                stage="url_route",
                job_id=jid,
                chat_id=chat_id,
                user_id=user_id,
                exc_info=True,
            )
            reason = str(exc).strip() or type(exc).__name__
            if len(reason) > 160:
                reason = reason[:158] + "…"
            if not anchor_handed_off:
                await pm.done_fail(f"后台处理失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。")
        finally:
            if hb_task is not None or hb_stop is not None:
                _stop_heartbeat(hb_task, hb_stop)

    await spawn_bg_task(
        _job(),
        name=f"tg_share_urls:{jid}",
        domain="TG链接路由",
        action="share",
        job_id=jid,
        chat_id=chat_id,
        user_id=user_id,
    )


async def _handle_offline_route(*, chat_id: int, user_id: int, route_ctx: _RouteContext) -> None:
    jid = _new_job_id()
    init_body = _with_telegra_tip(
        f"已识别到离线链接 {len(route_ctx.offline_urls)} 条：已进入后台提交队列。\n\n提示：提交过程会持续更新进度。",
        route_ctx.telegra_tip,
    )
    pm = await TgProgressMessage.ensure(
        chat_id=chat_id,
        message_id=None,
        job_id=jid,
        title="📥 115 离线提交中",
        initial=init_body,
    )
    await pm.step(1, 2, "已收到离线链接", ok=True)

    async def _job() -> None:
        st = StageTimer()
        hb_task, hb_stop = pm.start_heartbeat(hint="正在提交离线任务到 115…")
        anchor_handed_off = False

        def _mark_anchor_handed_off(_owner_message_id: int) -> None:
            nonlocal anchor_handed_off
            anchor_handed_off = True

        try:
            await pm.step(2, 2, "正在后台提交（重活不阻塞 update）")
            # 底层提交流程会把目录选择和首条回执写回同一条消息。
            # 交接前停止 router 心跳，避免它竞态覆盖底层的按钮或最终回执。
            _stop_heartbeat(hb_task, hb_stop)
            t1 = time.perf_counter()
            result = await run_cloud115_offline_submit(
                chat_id=chat_id,
                user_id=user_id,
                urls=list(route_ctx.offline_urls),
                wp_path_id_override=_resolve_wp_override(route_ctx),
                edit_message_id=(int(pm.message_id) if pm.message_id else None),
                job_id=jid,
                on_anchor_handoff=_mark_anchor_handed_off,
            )
            st.mark("offline_flow", t1)
            if not bool(result.get("terminal", True)):
                biz.info(
                    "ℹ️ [URL路由]离线提交流程已转入用户后续操作：当前等待目录选择，不追加完成提示。",
                    stage="url_route",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                    terminal=False,
                    elapsed_ms=st.total_ms(),
                    top_slow_stages=st.top_slow(),
                    stage_ms=st.stage_ms,
                )
            elif not result.get("error_code"):
                biz.ok(
                    "✅ [URL路由]离线后台任务完成",
                    stage="url_route",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                    error_code=result.get("error_code"),
                    terminal=True,
                    elapsed_ms=st.total_ms(),
                    top_slow_stages=st.top_slow(),
                    stage_ms=st.stage_ms,
                )
            else:
                biz.warn(
                    "⚠️ [URL路由]离线提交流程返回非空错误码：保留底层回执，不再追加成功提示。",
                    stage="url_route",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                    error_code=result.get("error_code"),
                )
        except Exception as exc:
            biz.fail(
                "❌ [URL路由]离线后台任务失败：后台提交离线任务时发生异常。建议：查看日志字段定位失败点。",
                stage="url_route",
                job_id=jid,
                chat_id=chat_id,
                user_id=user_id,
                exc_info=True,
            )
            reason = str(exc).strip() or type(exc).__name__
            if len(reason) > 160:
                reason = reason[:158] + "…"
            if not anchor_handed_off:
                await pm.done_fail(f"后台提交失败：{reason}（已记录日志）。建议：检查 115 登录状态/网络后重试；如需排查请联系管理员并提供发生时间与截图。")
        finally:
            _stop_heartbeat(hb_task, hb_stop)

    await spawn_bg_task(
        _job(),
        name=f"tg_offline_submit:{jid}",
        domain="TG链接路由",
        action="offline",
        job_id=jid,
        chat_id=chat_id,
        user_id=user_id,
    )


async def _handle_hdhive_route(*, chat_id: int, user_id: int, chat_type: str, route_ctx: _RouteContext) -> None:
    if not route_ctx.hdhive_urls:
        return
    jid = _new_job_id()
    init_body = _with_telegra_tip(
        "已识别到 HDHive 链接：已进入后台解析队列。\n\n提示：解析结果会通过聊天消息发送，完成后本条消息会更新状态。",
        route_ctx.telegra_tip,
    )
    pm = await TgProgressMessage.ensure(
        chat_id=chat_id,
        message_id=None,
        job_id=jid,
        title="⏳ HDHive 解析中",
        initial=init_body,
    )
    await pm.step(1, 2, "已收到 HDHive 链接", ok=True)
    reuse_mid = int(pm.message_id) if pm.message_id else None

    async def _job() -> None:
        hb_task, hb_stop = pm.start_heartbeat(hint="正在解析 HDHive…")
        anchor_handed_off = False
        try:
            await pm.step(2, 2, "正在后台解析（重活不阻塞 update）")
            # 首条链接接管 router 的进度消息；后续链接各自新建卡片。
            # router 不再编辑首条卡片，否则会覆盖验证按钮或留下过期汇总。
            _stop_heartbeat(hb_task, hb_stop)
            ok_n = 0
            action_required_n = 0
            fail_n = 0
            first_mid = reuse_mid
            for url in list(route_ctx.hdhive_urls):
                current_mid = first_mid
                if current_mid:
                    anchor_handed_off = True
                try:
                    handled = await handle_hdhive_link(
                        chat_id=chat_id,
                        user_id=user_id,
                        chat_type=chat_type,
                        url=str(url or ""),
                        edit_message_id=current_mid,
                    )
                    if _is_hdhive_success(handled):
                        ok_n += 1
                    elif handled is HDHiveHandleStatus.ACTION_REQUIRED or getattr(handled, "value", None) == HDHiveHandleStatus.ACTION_REQUIRED.value:
                        action_required_n += 1
                        biz.info(
                            "ℹ️ [URL路由]Hdhive 单链接等待用户操作：已发送安全验证恢复按钮，不计为失败。",
                            stage="hdhive_link",
                            job_id=jid,
                            chat_id=chat_id,
                            user_id=user_id,
                            url=str(url or ""),
                        )
                    else:
                        fail_n += 1
                        biz.warn(
                            "⚠️ [URL路由]Hdhive 单链接解析返回失败状态：已保留底层错误提示，不计为成功，无需操作。",
                            stage="hdhive_link",
                            job_id=jid,
                            chat_id=chat_id,
                            user_id=user_id,
                            url=str(url or ""),
                        )
                except Exception as exc:
                    fail_n += 1
                    biz.fail(
                        "❌ [URL路由]Hdhive 单链接解析失败：已记录，将继续处理其余链接。建议：对照 job_id 查看堆栈定位失败原因。",
                        stage="hdhive_link",
                        job_id=jid,
                        chat_id=chat_id,
                        user_id=user_id,
                        url=str(url or ""),
                        exc_info=(type(exc), exc, exc.__traceback__),
                    )
                    if not current_mid:
                        reason = _brief_exception_reason(exc)
                        await tg_send_message(chat_id, f"❌ HDHive 链接解析失败：{reason}（已记录日志）。请稍后重试。")
                finally:
                    first_mid = None

            biz.info(
                "ℹ️ [URL路由]HDHive 链接处理结束：具体结果已由各链接卡片承载，不再追加汇总消息。",
                stage="url_route",
                job_id=jid,
                chat_id=chat_id,
                user_id=user_id,
                success_count=ok_n,
                action_required_count=action_required_n,
                failure_count=fail_n,
            )
        except Exception as exc:
            biz.fail(
                "❌ [URL路由]Hdhive 后台任务失败：后台解析 HDHive 链接时发生异常。建议：查看 job_id 对应日志堆栈定位原因后重试。",
                stage="url_route",
                job_id=jid,
                chat_id=chat_id,
                user_id=user_id,
                exc_info=True,
            )
            reason = _brief_exception_reason(exc)
            if not anchor_handed_off:
                await pm.done_fail(f"后台解析失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。")
        finally:
            _stop_heartbeat(hb_task, hb_stop)

    await spawn_bg_task(
        _job(),
        name=f"tg_hdhive:{jid}",
        domain="TG链接路由",
        action="hdhive",
        job_id=jid,
        chat_id=chat_id,
        user_id=user_id,
    )


async def handle_plain_text(*, chat_id: int, user_id: int, text: str) -> None:
    try:
        from tg_bot.features.crawler.handlers import handle_plan_draft_text

        if await handle_plan_draft_text(chat_id=chat_id, user_id=user_id, text=text):
            return
    except Exception:
        biz.warn_once(
            "⚠️ Crawler 计划草稿文本处理失败：将继续尝试其它文本处理流程。",
            key="tg_router:crawler_plan_draft_text_failed",
            chat_id=chat_id,
            user_id=user_id,
            exc_info=True,
        )

    # Plain text currently falls back to the pending-password assist.
    await handle_plain_text_pending_password(chat_id=chat_id, user_id=user_id, text=text)


async def handle_url_sets(*, chat_id: int, user_id: int, chat_type: str, parsed: Dict[str, Any]) -> None:
    """Orchestrate parsed URL sets.

    `parsed` is produced by tg_bot.common.parser.parse_incoming_text.
    """
    route_ctx = _build_route_context(parsed)
    route_ctx = await _resolve_route_context(route_ctx)
    summary = summarize_action_types(
        share_urls=route_ctx.share_urls,
        offline_urls=route_ctx.offline_urls,
        hdhive_urls=route_ctx.hdhive_urls,
    )
    biz.info(
        "ℹ️ [URL路由]入站链接分类完成",
        stage="url_route",
        chat_id=chat_id,
        user_id=user_id,
        share_n=summary.share_n,
        offline_n=summary.offline_n,
        hdhive_n=summary.hdhive_n,
        type_count=summary.type_count,
        telegra_n=len(route_ctx.telegra_urls or []),
        http_other_n=len(route_ctx.http_other_urls or []),
    )
    _log_http_other_domains(route_ctx.http_other_urls)

    if summary.type_count <= 0:
        await _handle_empty_route(chat_id=chat_id, user_id=user_id, chat_type=chat_type, route_ctx=route_ctx)
        return

    if summary.type_count >= 2:
        await _handle_multi_type_route(chat_id=chat_id, user_id=user_id, chat_type=chat_type, route_ctx=route_ctx)
        return

    if summary.has_share:
        await _handle_share_route(chat_id=chat_id, user_id=user_id, route_ctx=route_ctx)
        return

    if summary.has_offline:
        await _handle_offline_route(chat_id=chat_id, user_id=user_id, route_ctx=route_ctx)
        return

    if summary.has_hdhive:
        await _handle_hdhive_route(chat_id=chat_id, user_id=user_id, chat_type=chat_type, route_ctx=route_ctx)
        return
