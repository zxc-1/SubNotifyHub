from __future__ import annotations

import time
import uuid
from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from core.stage_timer import StageTimer
from ports.tg_bot_api import tg_send_message

biz = get_biz_logger(__name__)


def _handlers_share_module():
    return import_module("tg_bot.app.handlers_share")


def _handlers_cloud115_module():
    return import_module("tg_bot.app.handlers_cloud115")


def _share_callbacks_module():
    return import_module("tg_bot.features.share.callbacks")


def _hdhive_handlers_module():
    return import_module("tg_bot.features.hdhive.handlers")


def _type_hub_usecase_module():
    return import_module("tg_bot.features.type_hub.type_hub_usecase")


def _parse_urls_module():
    return import_module("tg_bot.app.parse_urls")


def _type_decision_module():
    return import_module("tg_bot.app.type_decision")


def _url_handler_registry_module():
    return import_module("tg_bot.app.url_handler_registry")


def _bg_tasks_module():
    return import_module("tg_bot.common.bg_tasks")


def _progress_module():
    return import_module("tg_bot.common.progress")


async def resolve_telegra_and_normalize_url_sets(*args, **kwargs):
    return await _parse_urls_module().resolve_telegra_and_normalize_url_sets(*args, **kwargs)


def summarize_action_types(*args, **kwargs):
    return _type_decision_module().summarize_action_types(*args, **kwargs)


def build_url_handlers(*args, **kwargs):
    return _url_handler_registry_module().build_url_handlers(*args, **kwargs)


async def dispatch_and_consume_urls(*args, **kwargs):
    return await _url_handler_registry_module().dispatch_and_consume_urls(*args, **kwargs)


async def spawn_bg_task(*args, **kwargs):
    return await _bg_tasks_module().spawn_bg_task(*args, **kwargs)


def _progress_message_cls():
    sentinel = object()
    override = globals().get("TgProgressMessage", sentinel)
    if override is not sentinel:
        return override
    return _progress_module().TgProgressMessage


def __getattr__(name: str):
    if name == "TgProgressMessage":
        return _progress_message_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"TgProgressMessage"})


def _new_job_id() -> str:
    return uuid.uuid4().hex[:12]


def build_share_route_trace(tmdb_id: Optional[int]) -> dict[str, Any]:
    return _share_callbacks_module().build_share_entry_trace(tmdb_id)


async def handle_plain_text(*, chat_id: int, user_id: int, text: str) -> None:
    # Plain text currently only supports the pending-password assist.
    await _handlers_share_module().handle_plain_text_pending_password(chat_id=chat_id, user_id=user_id, text=text)


async def handle_url_sets(*, chat_id: int, user_id: int, chat_type: str, parsed: Dict[str, Any]) -> None:
    """Orchestrate parsed URL sets.

    `parsed` is produced by tg_bot.common.parser.parse_incoming_text.
    """
    share_urls = list(parsed.get("share_urls") or [])
    telegra_urls = list(parsed.get("telegra_urls") or [])
    offline_urls = list(parsed.get("offline_urls") or [])
    hdhive_urls = list(parsed.get("hdhive_urls") or [])
    http_other_urls = list(parsed.get("http_other_urls") or [])

    ctx_map = parsed.get("http_other_ctx") or {}
    if not isinstance(ctx_map, dict):
        ctx_map = {}

    wp_override = parsed.get("wp_path_id")

    tmdb_id: Optional[int] = None
    try:
        if parsed.get("tmdb_id") is not None:
            tmdb_id = int(parsed.get("tmdb_id"))
            if tmdb_id <= 0:
                tmdb_id = None
    except Exception:
        biz.detail(
            "ℹ️ [URL路由]解析 TMDB ID 失败：无法将 TMDB ID 参数转换为整数。"
            "可能原因：TMDB ID 格式异常、包含非数字字符、或数值超出范围。"
            "影响：TMDB ID 信息丢失,订阅将尝试自动匹配",
            exc_info=True,
        )
        tmdb_id = None

    season: Optional[int] = None
    try:
        if parsed.get("season") is not None:
            season = int(parsed.get("season"))
    except Exception:
        biz.detail(
            "ℹ️ [URL路由]解析季数失败：无法将季数参数转换为整数。"
            "可能原因：季数格式异常、包含非数字字符、或数值超出范围。"
            "影响：季数信息丢失,订阅可能无法正确关联到特定季度",
            exc_info=True,
        )
        season = None

    hint_text = parsed.get("hint_text")
    hint_text_raw = parsed.get("hint_text_raw")

    # Step 1: resolve telegra urls (container -> actionable types)
    share_urls, offline_urls, telegra_hdhive, telegra_tip = await resolve_telegra_and_normalize_url_sets(
        share_urls=list(share_urls),
        telegra_urls=list(telegra_urls),
        offline_urls=list(offline_urls),
    )
    for u in telegra_hdhive or []:
        if u and u not in hdhive_urls:
            hdhive_urls.append(u)
    # NOTE: We no longer send a standalone telegra tip message here.
    # For one-message UX, the tip will be appended into the session message when we
    # need to talk to the user (typehub card, processing status, or the http-only tip).

    # Step 2: decide routing based on actionable types
    summary = summarize_action_types(share_urls=share_urls, offline_urls=offline_urls, hdhive_urls=hdhive_urls)
    biz.info(
        "ℹ️ [URL路由]入站链接分类完成",
        stage="url_route",
        chat_id=chat_id,
        user_id=user_id,
        share_n=summary.share_n,
        offline_n=summary.offline_n,
        hdhive_n=summary.hdhive_n,
        type_count=summary.type_count,
        telegra_n=len(telegra_urls or []),
        http_other_n=len(http_other_urls or []),
    )

    # Ignore leftover http_other by default; only log domains for troubleshooting.
    if http_other_urls:
        try:
            from urllib.parse import urlparse

            doms: list[str] = []
            for u in http_other_urls[:12]:
                try:
                    h = str(urlparse(u).netloc or "").lower()
                    if h and h not in doms:
                        doms.append(h)
                except Exception:
                    continue
            biz.detail(
                "ℹ️ [URL路由]检测到普通网页链接（将忽略，不自动处理）",
                stage="url_route",
                数量=len(http_other_urls),
                域名=",".join(doms) if doms else "(无)",
            )
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：⚠️ 记录网页链接域名失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
            )

    if summary.type_count <= 0:
        # Optional: let non-action URL handlers run (e.g. hotlist). They must NOT auto-run hdhive.
        try:
            handlers = build_url_handlers()
            await dispatch_and_consume_urls(
                handlers=handlers,
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type,
                urls=http_other_urls,
                ctx_map=ctx_map,
            )
        except Exception:
            biz.detail(
                "ℹ️ [URL路由]URL 处理器执行异常：特性 URL 处理器在处理过程中发生异常。"
                "可能原因：处理器逻辑错误、网络请求失败、或数据格式异常。"
                "影响：网页链接不会被特性处理器处理，将继续按兜底提示处理",
                exc_info=True,
            )

        msg0 = "⚠️ 仅检测到网页链接，未发现 115/离线/HDhive；请粘贴真实 115 分享或 magnet/ed2k。"
        if telegra_tip:
            msg0 = f"{telegra_tip}\n\n{msg0}"
        await tg_send_message(chat_id, msg0)
        return

    if summary.type_count >= 2:
        # Multi-type: show selection card (default no-op)
        await _type_hub_usecase_module().send_type_hub_summary(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            share_urls=list(share_urls),
            offline_urls=list(offline_urls),
            hdhive_urls=list(hdhive_urls),
            wp_path_id_override=(int(wp_override) if wp_override else None),
            tmdb_id=tmdb_id,
            season=season,
            hint_text=(hint_text if isinstance(hint_text, str) else None),
            hint_text_raw=(hint_text_raw if isinstance(hint_text_raw, str) else None),
            prefix_tip=(telegra_tip if isinstance(telegra_tip, str) and telegra_tip.strip() else None),
        )
        return

    # Single-type: direct processing (keep v7-style "处理中" feel)
    if summary.has_share:
        await _handlers_share_module().prepare_pending_password_assist(
            chat_id=chat_id,
            user_id=user_id,
            share_urls=list(share_urls),
            hint_text=(hint_text if isinstance(hint_text, str) else None),
            hint_text_raw=(hint_text_raw if isinstance(hint_text_raw, str) else None),
            season=(season if isinstance(season, int) else None),
        )
        jid = _new_job_id()
        init_body = f"已识别到 115 分享 {len(share_urls)} 条：已进入后台处理队列。\n\n提示：后续识别/匹配/订阅会在后台执行，完成后会更新状态。"
        if telegra_tip:
            init_body = f"{telegra_tip}\n\n{init_body}"
        pm = await _progress_message_cls().ensure(
            chat_id=chat_id,
            message_id=None,
            job_id=jid,
            title="⏳ 115 分享处理中",
            initial=init_body,
        )
        await pm.step(1, 2, "已收到分享链接", ok=True)

        async def _job() -> None:
            st = StageTimer()
            hb_task, hb_stop = pm.start_heartbeat(hint="正在解析分享链接并匹配 TMDB/创建订阅…")
            try:
                await pm.step(2, 2, "正在后台处理（重活不阻塞 update）")
                t1 = time.perf_counter()
                await _handlers_share_module().run_share_urls(
                    chat_id=chat_id,
                    user_id=user_id,
                    share_urls=list(share_urls),
                    tmdb_id=tmdb_id,
                    season=season,
                    hint_text=(hint_text if isinstance(hint_text, str) else None),
                    hint_text_raw=(hint_text_raw if isinstance(hint_text_raw, str) else None),
                    # 不复用占位消息，避免下游编辑覆盖 job_id；占位消息用于“可见状态”。
                    edit_message_id=None,
                )
                st.mark("share_flow", t1)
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
            except Exception as e:
                biz.fail(
                    "❌ [URL路由]分享后台任务失败：后台处理分享链接时发生异常。建议：查看日志字段（share_url/user_id/job_id）与 traceback 定位失败点后重试。",
                    stage="url_route",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                    exc_info=True,
                )
                reason = str(e).strip() or type(e).__name__
                if len(reason) > 160:
                    reason = reason[:158] + "…"
                await pm.done_fail(f"后台处理失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。")
            finally:
                hb_stop.set()
                try:
                    hb_task.cancel()
                except Exception as exc:
                    biz.warn_once(
                        "⚠️ URL 路由心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务生命周期与事件循环状态。",
                        exc=exc,
                    )

        await spawn_bg_task(
            _job(),
            name=f"tg_share_urls:{jid}",
            domain="TG链接路由",
            action="share",
            job_id=jid,
            chat_id=chat_id,
            user_id=user_id,
        )
        return

    if summary.has_offline:
        jid = _new_job_id()
        init_body = f"已识别到离线链接 {len(offline_urls)} 条：已进入后台提交队列。\n\n提示：提交过程会持续更新进度。"
        if telegra_tip:
            init_body = f"{telegra_tip}\n\n{init_body}"
        pm = await _progress_message_cls().ensure(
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
            try:
                await pm.step(2, 2, "正在后台提交（重活不阻塞 update）")
                t1 = time.perf_counter()
                result = await _handlers_cloud115_module().run_cloud115_offline_submit(
                    chat_id=chat_id,
                    user_id=user_id,
                    urls=list(offline_urls),
                    wp_path_id_override=(int(wp_override) if wp_override else None),
                    edit_message_id=(int(pm.message_id) if pm.message_id else None),
                    job_id=jid,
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
                    # run_cloud115_offline_submit 会自己把消息编辑成最终结果；这里再补一条 OK 只做兜底。
                    await pm.done_ok("离线提交流程已结束（如上方显示了提交回执，则以回执为准）。")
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
            except Exception as e:
                biz.fail(
                    "❌ [URL路由]离线后台任务失败：后台提交离线任务时发生异常。建议：查看日志字段定位失败点。",
                    stage="url_route",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                    exc_info=True,
                )
                reason = str(e).strip() or type(e).__name__
                if len(reason) > 160:
                    reason = reason[:158] + "…"
                await pm.done_fail(f"后台提交失败：{reason}（已记录日志）。建议：检查 115 登录状态/网络后重试；如需排查请联系管理员并提供发生时间与截图。")
            finally:
                hb_stop.set()
                try:
                    hb_task.cancel()
                except Exception as exc:
                    biz.warn_once(
                        "⚠️ URL 路由心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务生命周期与事件循环状态。",
                        exc=exc,
                    )

        await spawn_bg_task(
            _job(),
            name=f"tg_offline_submit:{jid}",
            domain="TG链接路由",
            action="offline",
            job_id=jid,
            chat_id=chat_id,
            user_id=user_id,
        )
        return

    if summary.has_hdhive:
        # Plan-1: HDHive 解析可能触发网络/IO，不应阻塞 update handler。
        # 这里改为：前台只发占位消息 + job_id，并把重活丢到后台。
        urls0 = list(hdhive_urls or [])
        if not urls0:
            return
        jid = _new_job_id()
        init_body = "已识别到 HDHive 链接：已进入后台解析队列。\n\n提示：解析结果会通过聊天消息发送，完成后本条消息会更新状态。"
        if telegra_tip:
            init_body = f"{telegra_tip}\n\n{init_body}"
        pm = await _progress_message_cls().ensure(
            chat_id=chat_id,
            message_id=None,
            job_id=jid,
            title="⏳ HDHive 解析中",
            initial=init_body,
        )
        await pm.step(1, 2, "已收到 HDHive 链接", ok=True)

        async def _job() -> None:
            hb_task, hb_stop = pm.start_heartbeat(hint="正在解析 HDHive…")
            try:
                await pm.step(2, 2, "正在后台解析（重活不阻塞 update）")
                ok_n = 0
                fail_n = 0
                for u in urls0:
                    try:
                        await _hdhive_handlers_module().handle_hdhive_link(
                            chat_id=chat_id,
                            user_id=user_id,
                            chat_type=chat_type,
                            url=str(u or ""),
                            edit_message_id=None,
                        )
                        ok_n += 1
                    except Exception as e:
                        fail_n += 1
                        biz.fail(
                            "❌ [URL路由]Hdhive 单链接解析失败：已记录，将继续处理其余链接。建议：对照 job_id 查看堆栈定位失败原因。",
                            stage="hdhive_link",
                            job_id=jid,
                            chat_id=chat_id,
                            user_id=user_id,
                            url=str(u or ""),
                            exc_info=(type(e), e, e.__traceback__),
                        )

                if fail_n == 0:
                    await pm.done_ok(f"Hdhive 解析完成：全部成功（{ok_n}/{len(urls0)}）。")
                elif ok_n > 0:
                    # Avoid confusing "✅" when there are failures: be explicit.
                    await pm.done_ok(f"⚠️ Hdhive 解析部分完成：成功 {ok_n}，失败 {fail_n}（已记录日志，建议稍后重试失败项或联系管理员排查）。")
                else:
                    await pm.done_fail(
                        "❌ Hdhive 解析失败：全部链接均失败（已记录日志）。建议：检查登录状态/风控/网络后重试；如需排查请联系管理员并提供发生时间与截图。"
                    )
            except Exception as e:
                biz.fail(
                    "❌ [URL路由]Hdhive 后台任务失败：后台解析 HDHive 链接时发生异常。建议：查看 job_id 对应日志堆栈定位原因后重试。",
                    stage="url_route",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                    exc_info=True,
                )
                reason = str(e).strip() or type(e).__name__
                if len(reason) > 160:
                    reason = reason[:158] + "…"
                await pm.done_fail(f"后台解析失败：{reason}（已记录日志）。建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。")
            finally:
                hb_stop.set()
                try:
                    hb_task.cancel()
                except Exception as exc:
                    biz.warn_once(
                        "⚠️ URL 路由心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务生命周期与事件循环状态。",
                        exc=exc,
                    )

        await spawn_bg_task(
            _job(),
            name=f"tg_hdhive:{jid}",
            domain="TG链接路由",
            action="hdhive",
            job_id=jid,
            chat_id=chat_id,
            user_id=user_id,
        )
        return
