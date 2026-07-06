from __future__ import annotations

import datetime as _dt
from typing import Any, Dict, List, Optional, Tuple

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message, tg_send_message_ret
from tg_bot.common.callback_codec import pack, unpack
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.outmsg import user_error_text

biz = get_biz_logger(__name__)


_PAGE_SIZE = 5


def build_crawler_panel_trace() -> dict[str, object]:
    return {
        "route": "crawler_panel",
        # workflow trace 锁定高层语义，不暴露 run 完成后返回面板的具体 callback op。
        "steps": ["panel", "search", "deliver", "run", "callback"],
    }


def _kb(rows: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
    return {"inline_keyboard": rows}


def _short(s: str, n: int) -> str:
    ss = str(s or "")
    return (ss[: max(0, n - 1)] + "…") if len(ss) > n else ss


def _fmt_ts(v: Any) -> str:
    if not v:
        return "-"
    # DB adapter may return datetime
    if isinstance(v, _dt.datetime):
        try:
            return v.astimezone().strftime("%Y-%m-%d %H:%M")
        except Exception:
            return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, _dt.date):
        return v.strftime("%Y-%m-%d")
    return str(v)


async def _get_pool():
    """Try reuse FastAPI app_state pool if available, otherwise use global pool."""
    try:
        from crawler.runtime import ensure_pool

        try:
            # In the typical deployment, TG bot runs inside the same FastAPI process.
            from app import app as fastapi_app  # type: ignore

            return await ensure_pool(getattr(fastapi_app, "state", None))
        except Exception:
            return await ensure_pool(None)
    except Exception as e:
        raise RuntimeError(f"无法初始化 NSFW 数据库连接：{e}") from e


def _enabled_targets_from_cfg(cfg: Any) -> Tuple[bool, bool]:
    e115 = parse_bool_flag(getattr(cfg, "deliver_115_enabled", False), default=False)
    ecd2 = parse_bool_flag(getattr(cfg, "deliver_cd2_enabled", False), default=False)
    return e115, ecd2


def _default_paths_from_cfg(cfg: Any) -> Tuple[str, str]:
    p115 = str(getattr(cfg, "deliver_115_save_path", "") or "").strip()
    pcd2 = str(getattr(cfg, "deliver_cd2_save_path", "") or "").strip()
    return p115, pcd2


async def _search_items(pool, q: str, *, page: int = 0, recent_hours: int | None = None) -> List[Dict[str, Any]]:
    qq = str(q or "").strip()
    page = max(0, int(page or 0))
    offset = page * _PAGE_SIZE

    article_id = None
    if qq.isdigit():
        try:
            article_id = int(qq)
        except Exception:
            article_id = None

    time_filter_sql = ""
    args: List[Any] = []
    if recent_hours is not None and recent_hours > 0:
        time_filter_sql = "AND a.created_at >= now() - ($1::int * interval '1 hour')"
        args.append(int(recent_hours))

    # Where clause
    if article_id is not None:
        where = "a.id = $2::bigint" if args else "a.id = $1::bigint"
        args.append(article_id)
    elif qq:
        where = "a.title ILIKE $2" if args else "a.title ILIKE $1"
        args.append(f"%{qq}%")
    else:
        where = "TRUE"

    # pagination args
    if args:
        limit_idx = len(args) + 1
        offset_idx = len(args) + 2
    else:
        limit_idx = 1
        offset_idx = 2

    args.extend([_PAGE_SIZE, offset])

    sql = f"""
    SELECT
      a.id::text AS item_id,
      a.id AS article_id,
      a.tid,
      a.title,
      a.source AS source,
      a.section,
      a.category,
      a.created_at AS created_at,
      a.size AS file_size,
      a.detail_url
    FROM public.article a
    WHERE {where}
      {time_filter_sql}
    ORDER BY a.created_at DESC NULLS LAST, a.id DESC
    LIMIT ${limit_idx} OFFSET ${offset_idx}
    """.strip()

    return await pool.fetchall(sql, *args)


async def _get_item(pool, item_id: str) -> Optional[Dict[str, Any]]:
    try:
        article_id = int(str(item_id or "").strip())
    except Exception:
        return None

    sql = """
    SELECT
      a.id::text AS item_id,
      a.id AS article_id,
      a.tid,
      a.title,
      a.source AS source,
      a.section,
      a.category,
      a.created_at AS created_at,
      a.size AS file_size,
      a.detail_url,
      a.magnet
    FROM public.article a
    WHERE a.id = $1::bigint
    """.strip()
    return await pool.fetchone_optional(sql, article_id)


async def _get_delivery_tasks(pool, item_id: str) -> List[Dict[str, Any]]:
    sql = """
    SELECT
      status,
      deliver_to,
      save_path,
      updated_at,
      last_error
    FROM crawler.crawler_delivery_tasks
    WHERE article_id = $1
    ORDER BY updated_at DESC NULLS LAST, created_at DESC NULLS LAST
    LIMIT 5
    """.strip()
    try:
        return await pool.fetchall(sql, int(str(item_id)))
    except Exception:
        return []


def _fmt_tasks_brief(tasks: List[Dict[str, Any]]) -> str:
    if not tasks:
        return "未投递"
    # Prefer latest
    t0 = tasks[0]
    st = str(t0.get("status") or "-")
    to = str(t0.get("deliver_to") or "-")
    path = str(t0.get("save_path") or "-")
    when = _fmt_ts(t0.get("updated_at"))
    s = f"{st} · {to} · {path} · {when}"
    return s


async def _enqueue_delivery(pool, *, item: Dict[str, Any], deliver_to: str) -> Tuple[bool, str]:
    from crawler.config import load_crawler_config
    from services.crawler.delivery_enqueue import enqueue_ranked_delivery

    cfg = load_crawler_config()
    e115, ecd2 = _enabled_targets_from_cfg(cfg)
    deliver_to = (deliver_to or "").strip().lower() or "auto"

    if deliver_to in ("auto", ""):
        deliver_to = "115" if e115 else ("cd2" if ecd2 else "")

    if deliver_to not in ("115", "cd2"):
        return False, "未启用任何投递目标（请先在管理页配置开启 115 或 CD2）"

    if deliver_to == "115" and not e115:
        return False, "115 投递未启用（请在管理页开启 CRAWLER_DELIVER_115_ENABLED）"
    if deliver_to == "cd2" and not ecd2:
        return False, "CD2 投递未启用（请在管理页开启 CRAWLER_DELIVER_CD2_ENABLED）"

    p115, pcd2 = _default_paths_from_cfg(cfg)
    save_path = p115 if deliver_to == "115" else pcd2
    if not str(save_path or "").strip():
        return False, f"未配置保存路径：{deliver_to} 的 save_path 为空（请在管理页设置默认路径）"

    notify_enabled = parse_bool_flag(getattr(cfg, "deliver_notify_enabled", True), default=True)
    result = await enqueue_ranked_delivery(
        pool,
        str(item.get("article_id") or item.get("item_id") or ""),
        deliver_to=deliver_to,
        save_path=str(save_path),
        notify_enabled=notify_enabled,
    )
    if result.error_code:
        if result.error_code == "NO_DELIVERABLE_CANDIDATE":
            return False, "该条目及同番号候选均没有可投递磁力链接"
        return False, "投递任务入队失败：deliver_enqueue_failed"
    if result.already and result.requeued:
        return True, f"已重新排队投递任务：{deliver_to} · {save_path}"
    if result.already and result.queued:
        return True, f"投递任务已在队列中：{deliver_to} · {save_path}"
    if result.already and not result.queued:
        return True, f"投递任务已完成或已存在：{deliver_to} · {save_path}"
    return True, f"已创建投递任务：{deliver_to} · {save_path}"


def _build_search_text(q: str, items: List[Dict[str, Any]], *, page: int, recent_hours: int | None = None) -> str:
    title = "🆕 最近入库" if recent_hours else "🔎 搜索结果"
    q_show = q.strip() if q and not recent_hours else (f"最近 {recent_hours} 小时" if recent_hours else "全部")
    lines: List[str] = []
    lines.append(f"{title}：{q_show}")
    lines.append(f"第 {page + 1} 页（每页 {_PAGE_SIZE} 条）")
    lines.append("")

    if not items:
        lines.append("（没有找到结果）")
        lines.append("")
        lines.append("提示：可以试试 /csearch 关键词，或输入数字 tid 直接定位。")
        return "\n".join(lines)

    for i, it in enumerate(items, start=1):
        iid = str(it.get("item_id") or "")
        src = str(it.get("source") or "-")
        sec = str(it.get("section") or "-")
        ctime = _fmt_ts(it.get("created_at"))
        t = str(it.get("title") or "-")
        lines.append(f"{i}. [{src}/{sec}] {t}")
        legacy_tid = str(it.get("tid") or "").strip()
        tid_note = f" · tid={legacy_tid}" if legacy_tid else ""
        lines.append(f"   id={iid}{tid_note} · {ctime}")

    lines.append("")
    lines.append("说明：点【详情】查看磁力/投递按钮；或直接 /cdeliver tid 115|cd2")
    return "\n".join(lines)


def _build_search_kb(q: str, items: List[Dict[str, Any]], *, page: int, recent_hours: int | None = None) -> Dict[str, Any]:
    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    e115, ecd2 = _enabled_targets_from_cfg(cfg)

    rows: List[List[Dict[str, Any]]] = []
    for idx, it in enumerate(items, start=1):
        iid = str(it.get("item_id") or "")
        # button label: keep short
        btn_title = _short(str(it.get("title") or ""), 20) or iid
        base_params = {"id": iid, "q": q, "p": str(page)}
        if recent_hours:
            base_params["rh"] = str(recent_hours)
        r: List[Dict[str, Any]] = [
            {
                "text": f"📄 {idx} {btn_title}",
                "callback_data": pack("tgc:", "item", base_params),
            }
        ]
        # quick deliver buttons
        if e115:
            r.append({"text": "🚀115", "callback_data": pack("tgc:", "deliver", {**base_params, "to": "115"})})
        if ecd2:
            r.append({"text": "🚀CD2", "callback_data": pack("tgc:", "deliver", {**base_params, "to": "cd2"})})
        rows.append(r)

    nav: List[Dict[str, Any]] = []
    if page > 0:
        p2 = page - 1
        nav.append({"text": "⬅️ 上一页", "callback_data": pack("tgc:", "search", {"q": q, "p": str(p2), "rh": str(recent_hours or "")})})
    # always allow next
    nav.append({"text": "➡️ 下一页", "callback_data": pack("tgc:", "search", {"q": q, "p": str(page + 1), "rh": str(recent_hours or "")})})
    rows.append(nav)

    rows.append(
        [
            {"text": "⏱️ 立即执行", "callback_data": pack("tgc:", "run", {})},
            {"text": "❓ 用法", "callback_data": pack("tgc:", "help", {})},
        ]
    )

    return _kb(rows)


async def _show_search(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    q: str,
    page: int,
    message_id: int | None,
    recent_hours: int | None = None,
) -> Optional[int]:
    pool = await _get_pool()
    items = await _search_items(pool, q, page=page, recent_hours=recent_hours)
    text = _build_search_text(q, items, page=page, recent_hours=recent_hours)
    kb = _build_search_kb(q, items, page=page, recent_hours=recent_hours)

    if message_id:
        await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
        return message_id
    return await tg_send_message_ret(chat_id, text, reply_markup=kb)


async def _show_item(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    item_id: str,
    message_id: int,
    back_q: str = "",
    back_page: int = 0,
    recent_hours: int | None = None,
) -> None:
    pool = await _get_pool()
    it = await _get_item(pool, item_id)
    if not it:
        cb = pack(
            "tgc:",
            "search",
            {"q": back_q, "p": str(back_page), "rh": str(recent_hours or "")},
        )
        await tg_edit_message_kb(
            chat_id,
            message_id,
            f"⚠️ 未找到条目：id={item_id}",
            reply_markup=_kb([[{"text": "⬅️ 返回", "callback_data": cb}]]),
        )
        return

    tasks = await _get_delivery_tasks(pool, str(it.get("item_id") or ""))

    title = str(it.get("title") or "-")
    src = str(it.get("source") or "-")
    sec = str(it.get("section") or "-")
    cat = str(it.get("category") or "-")
    ctime = _fmt_ts(it.get("created_at"))
    size = str(it.get("file_size") or "-")
    url = str(it.get("detail_url") or "").strip()
    magnet = str(it.get("magnet") or "").strip()

    lines: List[str] = []
    legacy_tid = str(it.get("tid") or "").strip()
    title_id = f"id={it.get('item_id')}" + (f" · tid={legacy_tid}" if legacy_tid else "")
    lines.append(f"📄 条目详情 {title_id}")
    lines.append(f"{title}")
    lines.append("")
    lines.append(f"来源：{src} / {sec} / {cat}")
    lines.append(f"入库：{ctime}")
    lines.append(f"大小：{size}")
    if url:
        lines.append(f"链接：{url}")
    lines.append("")
    lines.append(f"投递：{_fmt_tasks_brief(tasks)}")
    lines.append("")

    if magnet:
        # Keep it readable. Telegram will split if needed.
        lines.append("磁力：")
        lines.append(magnet)
    else:
        lines.append("磁力：<空>")

    text = "\n".join(lines)

    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    e115, ecd2 = _enabled_targets_from_cfg(cfg)

    btns: List[List[Dict[str, Any]]] = []
    act_row: List[Dict[str, Any]] = []
    base_params = {"id": str(it.get("item_id") or ""), "q": back_q, "p": str(back_page)}
    if recent_hours:
        base_params["rh"] = str(recent_hours)

    if e115:
        act_row.append({"text": "🚀 投递到115", "callback_data": pack("tgc:", "deliver", {**base_params, "to": "115"})})
    if ecd2:
        act_row.append({"text": "🚀 投递到CD2", "callback_data": pack("tgc:", "deliver", {**base_params, "to": "cd2"})})
    if act_row:
        btns.append(act_row)

    btns.append(
        [
            {"text": "⬅️ 返回列表", "callback_data": pack("tgc:", "search", {"q": back_q, "p": str(back_page), "rh": str(recent_hours or "")})},
            {"text": "⏱️ 立即执行", "callback_data": pack("tgc:", "run", {})},
        ]
    )

    await tg_edit_message_kb(chat_id, message_id, text, reply_markup=_kb(btns))


async def handle_cmd_crawler(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    """Root entry for crawler feature."""
    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    e115, ecd2 = _enabled_targets_from_cfg(cfg)
    p115, pcd2 = _default_paths_from_cfg(cfg)

    lines: List[str] = []
    lines.append("🔞 NSFW 交互面板")
    lines.append("")
    lines.append("可用功能：")
    lines.append("- 🔎 搜索：按标题关键词 / TID")
    lines.append("- 🚀 投递：投递到 115 / CD2")
    lines.append("- ⏱️ 立即执行：立即触发一次采集任务（仅入库，不投递）")
    lines.append("")
    lines.append("当前投递配置：")
    lines.append(f"- 115：{'✅已启用' if e115 else '❌未启用'} · 默认路径={p115 or '(未设置)'}")
    lines.append(f"- CD2：{'✅已启用' if ecd2 else '❌未启用'} · 默认路径={pcd2 or '(未设置)'}")
    lines.append("")
    lines.append("命令：")
    lines.append("- /csearch <关键词|TID>")
    lines.append("- /cdeliver <TID> [115|cd2]")
    lines.append("- /crun")

    kb = _kb(
        [
            [
                {"text": "🆕 最近 24h", "callback_data": pack("tgc:", "search", {"q": "", "p": "0", "rh": "24"})},
                {"text": "🔎 搜索", "callback_data": pack("tgc:", "help", {})},
            ],
            [
                {"text": "⏱️ 立即执行", "callback_data": pack("tgc:", "run", {})},
            ],
        ]
    )
    await tg_send_message(chat_id, "\n".join(lines), reply_markup=kb)


async def handle_cmd_csearch(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    q = str(text or "").strip()
    parts = q.split(maxsplit=1)
    if parts and parts[0].split("@", 1)[0].lower() == "/csearch":
        kw = parts[1].strip() if len(parts) > 1 else ""
    else:
        kw = q
    if not kw:
        await tg_send_message(chat_id, "用法：/csearch <关键词|TID>\n例：/csearch 中文字幕\n例：/csearch 123456")
        return

    await _show_search(chat_id=chat_id, user_id=user_id, chat_type=chat_type, q=kw, page=0, message_id=None)


async def handle_cmd_crun(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    await tg_send_message(chat_id, "⏱️ 已开始执行【立即执行】…（运行中会产生详细业务日志）")
    try:
        from crawler.runtime import run_once

        summary = await run_once(None)
        msg = (
            "✅ 立即执行完成\n"
            f"- 生成任务：{summary.get('planned')}\n"
            f"- 执行任务：{summary.get('processed')}\n"
            f"- 失败：{summary.get('failed')}\n"
            f"- 耗时：{summary.get('duration_s')}s\n"
            f"- 结束原因：{summary.get('stop_reason')}\n"
        )
        await tg_send_message(chat_id, msg)
    except Exception as e:
        biz.warn("⚠️ 采集投递执行失败：运行一次投递任务时发生异常。建议检查数据库连接、任务表初始化以及网络/队列状态。", 错误=str(e), exc_info=True)
        await tg_send_message(chat_id, user_error_text("立即执行", e))


async def handle_cmd_cdeliver(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    parts = str(text or "").strip().split()
    if not parts:
        await tg_send_message(chat_id, "用法：/cdeliver <TID> [115|cd2]\n例：/cdeliver 123456 115")
        return

    tid = parts[0].strip()
    deliver_to = parts[1].strip().lower() if len(parts) > 1 else "auto"

    try:
        pool = await _get_pool()
        it = await _get_item(pool, tid)
        if not it:
            await tg_send_message(chat_id, f"⚠️ 未找到条目：id={tid}")
            return

        ok, msg = await _enqueue_delivery(pool, item=it, deliver_to=deliver_to)
        await tg_send_message(chat_id, ("✅ " if ok else "❌ ") + msg)
    except Exception as e:
        biz.warn("⚠️ 投递任务提交失败：无法创建投递任务或入队。建议检查队列、权限与投递配置。", 错误=str(e), exc_info=True)
        await tg_send_message(chat_id, user_error_text("投递", e))


def _callback_context(cb: Dict[str, Any]) -> dict[str, Any]:
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    user = cb.get("from") or {}
    return {
        "data": str(cb.get("data") or ""),
        "cb_id": str(cb.get("id") or ""),
        "chat_id": int(chat.get("id") or 0),
        "message_id": int(msg.get("message_id") or 0),
        "user_id": int(user.get("id") or 0),
        "chat_type": str(chat.get("type") or ""),
    }


def _int_param(params: Dict[str, Any], key: str, default: int = 0) -> int:
    try:
        return int(str(params.get(key) or str(default)) or default)
    except Exception:
        return default


def _recent_hours(params: Dict[str, Any]) -> int | None:
    raw = str(params.get("rh") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except Exception:
        return None


def _nav_params(params: Dict[str, Any]) -> tuple[str, int, int | None]:
    return str(params.get("q") or ""), _int_param(params, "p"), _recent_hours(params)


async def _answer_processing(cb_id: str) -> None:
    try:
        await tg_answer_callback(cb_id, "处理中…")
    except Exception:
        biz.warn_once(
            "⚠️ 回调应答失败：无法向 Telegram 确认“处理中…”，但将继续处理请求（不影响主流程）。",
            key="tgc:answer_callback:processing",
            cb_id=cb_id,
            exc_info=True,
        )


async def _crawler_help(ctx: dict[str, Any]) -> None:
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        "🔞 NSFW 用法\n\n"
        "- /csearch <关键词|TID>：搜索条目\n"
        "- /cdeliver <TID> [115|cd2]：投递条目\n"
        "- /crun：立即执行\n\n"
        "也可以使用下方按钮：查看最近入库 / 点击详情后投递",
        reply_markup=_kb(
            [
                [
                    {"text": "🆕 最近 24h", "callback_data": pack("tgc:", "search", {"q": "", "p": "0", "rh": "24"})},
                    {"text": "⏱️ 立即执行", "callback_data": pack("tgc:", "run", {})},
                ],
                [{"text": "返回面板", "callback_data": pack("tgc:", "panel", {})}],
            ]
        ),
    )


async def _crawler_search(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    q, page, recent_hours = _nav_params(params)
    await _show_search(
        chat_id=ctx["chat_id"],
        user_id=ctx["user_id"],
        chat_type=ctx["chat_type"],
        q=q,
        page=page,
        message_id=ctx["message_id"],
        recent_hours=recent_hours,
    )


async def _crawler_item(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    q, page, recent_hours = _nav_params(params)
    await _show_item(
        chat_id=ctx["chat_id"],
        user_id=ctx["user_id"],
        chat_type=ctx["chat_type"],
        item_id=str(params.get("id") or ""),
        message_id=ctx["message_id"],
        back_q=q,
        back_page=page,
        recent_hours=recent_hours,
    )


async def _crawler_deliver(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    item_id = str(params.get("id") or "")
    to = str(params.get("to") or "auto")
    q, page, recent_hours = _nav_params(params)
    # H7: 投递是写操作，连点/并发投递会产生重复投递任务。用幂等锁串行化同一条目的投递。
    guard_key = f"crawler_deliver:{ctx['chat_id']}:{ctx['message_id']}:{item_id}:{to}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=120.0) as ok_guard:
        if not ok_guard:
            await _answer_processing(ctx["cb_id"])
            return
        pool = await _get_pool()
        item = await _get_item(pool, item_id)
        if not item:
            await tg_send_message(ctx["chat_id"], f"⚠️ 未找到条目：id={item_id}")
            return
        ok, msg2 = await _enqueue_delivery(pool, item=item, deliver_to=to)
        await tg_send_message(ctx["chat_id"], ("✅ " if ok else "❌ ") + msg2)
        await _show_item(
            chat_id=ctx["chat_id"],
            user_id=ctx["user_id"],
            chat_type=ctx["chat_type"],
            item_id=item_id,
            message_id=ctx["message_id"],
            back_q=q,
            back_page=page,
            recent_hours=recent_hours,
        )


async def _crawler_run(ctx: dict[str, Any]) -> None:
    # H7: 立即执行是重活写操作，连点会重复触发采集。用幂等锁串行化同一面板的执行。
    guard_key = f"crawler_run:{ctx['chat_id']}:{ctx['message_id']}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok_guard:
        if not ok_guard:
            await _answer_processing(ctx["cb_id"])
            return
        running_kb = _kb([[{"text": "（执行中）", "callback_data": pack("tgc:", "noop", {})}]])
        await tg_edit_message_kb(ctx["chat_id"], ctx["message_id"], "⏱️ 正在执行【立即执行】…\n（运行中会产生详细业务日志）", reply_markup=running_kb)
        from crawler.runtime import run_once

        summary = await run_once(None)
        text2 = (
            "✅ 立即执行完成\n"
            f"- 生成任务：{summary.get('planned')}\n"
            f"- 执行任务：{summary.get('processed')}\n"
            f"- 失败：{summary.get('failed')}\n"
            f"- 耗时：{summary.get('duration_s')}s\n"
            f"- 结束原因：{summary.get('stop_reason')}\n\n"
            "你可以继续：查看最近入库内容 / 搜索 / 投递"
        )
        await tg_edit_message_kb(
            ctx["chat_id"],
            ctx["message_id"],
            text2,
            reply_markup=_kb(
                [
                    [{"text": "🆕 最近 24h", "callback_data": pack("tgc:", "search", {"q": "", "p": "0", "rh": "24"})}],
                    [{"text": "返回面板", "callback_data": pack("tgc:", "panel", {})}],
                ]
            ),
        )


async def _dispatch_crawler_callback(ctx: dict[str, Any], op: str, params: Dict[str, Any]) -> None:
    if op == "help":
        await _crawler_help(ctx)
    elif op == "panel":
        await handle_cmd_crawler(chat_id=ctx["chat_id"], user_id=ctx["user_id"], chat_type=ctx["chat_type"], text="")
    elif op == "search":
        await _crawler_search(ctx, params)
    elif op == "item":
        await _crawler_item(ctx, params)
    elif op == "deliver":
        await _crawler_deliver(ctx, params)
    elif op == "run":
        await _crawler_run(ctx)
    else:
        await tg_answer_callback(ctx["cb_id"], "OK")


async def process_crawler_callback(cb: Dict[str, Any]) -> None:
    ctx = _callback_context(cb)
    try:
        decoded = unpack(ctx["data"])
    except Exception:
        await tg_answer_callback(ctx["cb_id"], "⚠️ 无法解析操作")
        return
    op = str(decoded.op or "").strip()
    await _answer_processing(ctx["cb_id"])
    try:
        await _dispatch_crawler_callback(ctx, op, decoded.params or {})
    except Exception as exc:
        biz.warn("⚠️ 采集回调处理失败：处理按钮回调时发生异常，操作已中止。建议检查回调参数与服务端日志。", 操作=op, 错误=str(exc), exc_info=True)
        try:
            await tg_send_message(ctx["chat_id"], user_error_text("操作", exc))
        except Exception:
            biz.warn_once("⚠️ 向用户发送失败提示消息失败：已忽略（不影响主流程）。", key="tgc:send_fail_msg", chat_id=ctx["chat_id"], exc_info=True)
