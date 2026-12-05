from __future__ import annotations

import datetime as _dt
from importlib import import_module
from typing import Any, Dict, List, Optional, Tuple

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message, tg_send_message_ret
from tg_bot.common.callback_codec import pack, unpack
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.outmsg import user_error_text
from tg_bot.features.crawler import plan_draft as _plan_draft

biz = get_biz_logger(__name__)


_PAGE_SIZE = 5

_get_active_plan_draft_for_tg = _plan_draft._get_active_plan_draft_for_tg
_create_plan_for_tg = _plan_draft._create_plan_for_tg
_update_plan_for_tg = _plan_draft._update_plan_for_tg
_run_plan_once_for_tg = _plan_draft._run_plan_once_for_tg
_wait_run_end_for_tg = _plan_draft._wait_run_end_for_tg
_format_run_summary_for_tg = _plan_draft._format_run_summary_for_tg
handle_plan_draft_text = _plan_draft.handle_plan_draft_text


def build_crawler_panel_trace() -> dict[str, object]:
    return {
        "route": "crawler_panel",
        "steps": ["panel", "plans", "recent", "search", "deliver", "config", "callback"],
    }


def _kb(rows: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
    return {"inline_keyboard": rows}


def _menu_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.MENU)


def _status(v: Any, *, default: bool = False) -> str:
    return "✅启用" if parse_bool_flag(v, default=default) else "❌未启用"


def _back_panel_kb() -> Dict[str, Any]:
    return _kb([[{"text": "⬅️ 返回面板", "callback_data": pack("tgc:", "panel", {})}]])


def _join_values(values: Any, *, empty: str = "-") -> str:
    out = [str(x).strip() for x in (values or []) if str(x).strip()]
    return ", ".join(out) if out else empty


def _plan_freq(plan: Dict[str, Any]) -> str:
    explicit = str(plan.get("freq") or "").strip()
    if explicit:
        return explicit
    if not parse_bool_flag(plan.get("cron_enabled", False), default=False):
        return "manual"
    expr = str(plan.get("cron_expr") or "").strip()
    return {
        "0 * * * *": "hourly",
        "0 3 * * *": "daily",
        "0 3 * * 0": "weekly",
    }.get(expr, expr or "manual")


def _sections_lines(plan: Dict[str, Any]) -> list[str]:
    sections = plan.get("sections")
    if not isinstance(sections, dict):
        sections = plan.get("sections_by_source") if isinstance(plan.get("sections_by_source"), dict) else {}
    sources = [str(x).strip() for x in (plan.get("sources") or []) if str(x).strip()]
    lines: list[str] = []
    for source in sources:
        values = sections.get(source) if isinstance(sections, dict) else None
        lines.append(f"- {source}：{_join_values(values, empty='默认')}")
    return lines


async def _list_plans_for_tg() -> list[dict[str, Any]]:
    from crawler.plans.store import list_plans

    pool = await _get_pool()
    return await list_plans(pool)


async def _get_plan_for_tg(plan_id: str) -> Optional[dict[str, Any]]:
    from crawler.plans.store import get_plan

    pool = await _get_pool()
    return await get_plan(pool, plan_id)


async def _set_plan_enabled_for_tg(plan_id: str, enabled: bool) -> None:
    from crawler.plans.store import update_plan

    pool = await _get_pool()
    await update_plan(pool, plan_id, {"enabled": bool(enabled)})


async def _delete_plan_for_tg(plan_id: str) -> None:
    from crawler.plans.store import delete_plan

    pool = await _get_pool()
    await delete_plan(pool, plan_id)


def _short(s: str, n: int) -> str:
    ss = str(s or "")
    return (ss[: max(0, n - 1)] + "…") if len(ss) > n else ss


def _fmt_ts(v: Any) -> str:
    if not v:
        return "-"
    if isinstance(v, str):
        # 计划的 last_run_at 经 isoformat 成了字符串；解析不了的原样显示
        s = v.strip()
        if not s:
            return "-"
        try:
            v = _dt.datetime.fromisoformat(s) if len(s) > 10 else _dt.date.fromisoformat(s)
        except ValueError:
            return s
    # DB adapter may return datetime
    if isinstance(v, _dt.datetime):
        # 爬虫库里不带时区的时间是 UTC（CURRENT_TIMESTAMP / now() 写入）；直接 astimezone() 会把它当本地时间，差一个时区
        aware = v if v.tzinfo is not None else v.replace(tzinfo=_dt.timezone.utc)
        try:
            return aware.astimezone().strftime("%Y-%m-%d %H:%M")
        except (OverflowError, ValueError, OSError):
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


def _default_115_directory_cid() -> int | None:
    try:
        from services.crawler.admin_runtime_snapshot import build_ui_config

        defaults = dict((build_ui_config() or {}).get("deliver_defaults") or {})
        raw_cid = defaults.get("directory_cid_115")
        if raw_cid in (None, ""):
            return None
        cid = int(str(raw_cid).strip())
        return cid if cid >= 0 else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


async def _search_items(pool, q: str, *, page: int = 0, recent_hours: int | None = None) -> List[Dict[str, Any]]:
    from services.crawler.created_at_sql import created_within_hours

    qq = str(q or "").strip()
    page = max(0, int(page or 0))
    offset = page * _PAGE_SIZE

    article_id = None
    if qq.isdigit():
        try:
            article_id = int(qq)
        except Exception:
            article_id = None

    # Where clause
    args: List[Any] = []
    if article_id is not None:
        where = "a.id = $1::bigint"
        args.append(article_id)
    elif qq:
        where = "a.title ILIKE $1"
        args.append(f"%{qq}%")
    else:
        where = "TRUE"

    # 爬虫库是 SQLite，没有 interval；created_at 混着无后缀 UTC 和带偏移的导入写法，按真实时刻比（同网页端 24h 筛选）
    time_filter_sql = ""
    if recent_hours is not None and recent_hours > 0:
        time_filter_sql = f"AND {created_within_hours('a.created_at', int(recent_hours))}"

    # pagination args
    limit_idx = len(args) + 1
    offset_idx = len(args) + 2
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
    from services.crawler.delivery_target import DeliveryTarget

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

    _p115, pcd2 = _default_paths_from_cfg(cfg)
    if deliver_to == "115":
        target = DeliveryTarget(provider="115", directory_cid=_default_115_directory_cid())
        target_label = f"CID {target.directory_cid}" if target.directory_cid is not None else "默认离线目录"
    else:
        if not pcd2:
            return False, "CloudDrive2 未配置保存路径（请前往配置页 → CloudDrive2）"
        target = DeliveryTarget(provider="cd2", save_path=pcd2)
        target_label = pcd2

    notify_enabled = parse_bool_flag(getattr(cfg, "deliver_notify_enabled", True), default=True)
    result = await enqueue_ranked_delivery(
        pool,
        str(item.get("article_id") or item.get("item_id") or ""),
        target,
        notify_enabled=notify_enabled,
        mode="auto",
    )
    if result.error_code:
        if result.error_code == "NO_DELIVERABLE_CANDIDATE":
            return False, "该条目及同番号候选均没有可投递磁力链接"
        return False, "投递任务入队失败：deliver_enqueue_failed"
    if result.already and result.requeued:
        return True, f"已重新排队投递任务：{deliver_to} · {target_label}"
    if result.already and result.queued:
        return True, f"投递任务已在队列中：{deliver_to} · {target_label}"
    if result.already and not result.queued:
        return True, f"投递任务已完成或已存在：{deliver_to} · {target_label}"
    return True, f"已创建投递任务：{deliver_to} · {target_label}"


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
            {"text": "⬅️ 返回面板", "callback_data": pack("tgc:", "panel", {})},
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
            {"text": "⬅️ 返回面板", "callback_data": pack("tgc:", "panel", {})},
        ]
    )

    await tg_edit_message_kb(chat_id, message_id, text, reply_markup=_kb(btns))


async def handle_cmd_crawler(chat_id: int, user_id: int, chat_type: str, text: str, *, edit_message_id: Optional[int] = None) -> None:
    """Root entry for crawler feature."""
    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    e115, ecd2 = _enabled_targets_from_cfg(cfg)
    p115, pcd2 = _default_paths_from_cfg(cfg)

    lines: List[str] = []
    lines.append("🕷 采集投递")
    lines.append("")
    lines.append("这里可以管理采集计划、执行指定计划、查看入库条目，并投递到 115 / CD2。")
    lines.append("")
    lines.append("当前投递配置：")
    lines.append(f"- 115：{'✅已启用' if e115 else '❌未启用'} · 默认路径={p115 or '(未设置)'}")
    lines.append(f"- CD2：{'✅已启用' if ecd2 else '❌未启用'} · 默认路径={pcd2 or '(未设置)'}")
    lines.append("")
    lines.append("请选择：")

    kb = _kb(
        [
            [
                {"text": "📋 采集计划", "callback_data": pack("tgc:", "plans", {})},
                {"text": "🆕 最近入库", "callback_data": pack("tgc:", "search", {"q": "", "p": "0", "rh": "24"})},
            ],
            [
                {"text": "🔎 搜索条目", "callback_data": pack("tgc:", "search_help", {})},
                {"text": "🚀 投递条目", "callback_data": pack("tgc:", "deliver_help", {})},
            ],
            [{"text": "🔎 配置检查", "callback_data": pack("tgc:", "config", {})}],
            [{"text": "❓ 使用说明", "callback_data": pack("tgc:", "help", {})}],
            [{"text": "⬅️ 返回主菜单", "callback_data": f"{_menu_cb_prefix()}go:main"}],
        ]
    )
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, "\n".join(lines), reply_markup=kb)
        return
    await tg_send_message(chat_id, "\n".join(lines), reply_markup=kb)


async def handle_cmd_csearch(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    q = str(text or "").strip()
    parts = q.split(maxsplit=1)
    if parts and parts[0].split("@", 1)[0].lower() == "/csearch":
        kw = parts[1].strip() if len(parts) > 1 else ""
    else:
        kw = q
    if not kw:
        await tg_send_message(chat_id, "用法：/csearch <关键词|ID>\n例：/csearch 中文字幕\n例：/csearch 123456")
        return

    await _show_search(chat_id=chat_id, user_id=user_id, chat_type=chat_type, q=kw, page=0, message_id=None)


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
        "🕷 采集投递\n\n"
        "- /crawler：打开采集投递面板\n"
        "- /csearch <关键词|ID>：搜索入库条目\n"
        "- /cdeliver <ID> [115|cd2]：投递条目\n\n"
        "也可以使用下方按钮：查看最近入库 / 点击详情后投递",
        reply_markup=_kb(
            [
                [
                    {"text": "🆕 最近入库", "callback_data": pack("tgc:", "search", {"q": "", "p": "0", "rh": "24"})},
                    {"text": "🚀 投递条目", "callback_data": pack("tgc:", "deliver_help", {})},
                ],
                [{"text": "返回面板", "callback_data": pack("tgc:", "panel", {})}],
            ]
        ),
    )


def _build_plan_list_text(plans: list[dict[str, Any]], *, page: int) -> str:
    lines = ["📋 采集计划", ""]
    if not plans:
        lines.append("（暂无采集计划）")
        return "\n".join(lines)

    for idx, plan in enumerate(plans, start=page * _PAGE_SIZE + 1):
        enabled = "✅" if parse_bool_flag(plan.get("enabled", False), default=False) else "⏸️"
        lines.append(f"{idx}. {str(plan.get('name') or '未命名计划')} {enabled}")
        lines.append(f"   来源：{_join_values(plan.get('sources'))}")
        lines.append(f"   关键词：{_join_values(plan.get('keywords'))}")
        lines.append(f"   频率：{_plan_freq(plan)}")
        lines.append(f"   最近执行：{_fmt_ts(plan.get('last_run_at'))}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _build_plan_list_kb(plans: list[dict[str, Any]], *, page: int) -> Dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    for plan in plans:
        plan_id = str(plan.get("id") or "")
        if not plan_id:
            continue
        rows.append(
            [
                {
                    "text": f"📄 {_short(str(plan.get('name') or '未命名计划'), 28)}",
                    "callback_data": pack("tgc:", "plan", {"id": plan_id}),
                }
            ]
        )
    nav: list[dict[str, Any]] = []
    if page > 0:
        nav.append({"text": "⬅️ 上一页", "callback_data": pack("tgc:", "plans", {"p": str(page - 1)})})
    if len(plans) >= _PAGE_SIZE:
        nav.append({"text": "➡️ 下一页", "callback_data": pack("tgc:", "plans", {"p": str(page + 1)})})
    if nav:
        rows.append(nav)
    rows.append([{"text": "➕ 新建计划", "callback_data": pack("tgc:", "plan_new", {})}])
    rows.append([{"text": "⬅️ 返回", "callback_data": pack("tgc:", "panel", {})}])
    return _kb(rows)


async def _crawler_plans(ctx: dict[str, Any], params: Dict[str, Any] | None = None) -> None:
    page = _int_param(params or {}, "p", 0)
    all_plans = await _list_plans_for_tg()
    start = max(0, page) * _PAGE_SIZE
    plans = all_plans[start : start + _PAGE_SIZE]
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        _build_plan_list_text(plans, page=page),
        reply_markup=_build_plan_list_kb(plans, page=page),
    )


def _plan_result_line(plan: Dict[str, Any]) -> str:
    summary = plan.get("last_run_summary") if isinstance(plan.get("last_run_summary"), dict) else {}
    saved = int(summary.get("saved") or summary.get("new") or 0)
    failed = int(summary.get("jobs_failed") or summary.get("failed") or summary.get("errors") or 0)
    status = "failed" if failed else "success"
    return f"{status} · {saved} 条"


def _build_plan_detail_text(plan: Dict[str, Any]) -> str:
    enabled = parse_bool_flag(plan.get("enabled", False), default=False)
    lines = [
        f"📄 {str(plan.get('name') or '未命名计划')}",
        "",
        f"状态：{'✅启用' if enabled else '⏸️暂停'}",
        f"来源：{_join_values(plan.get('sources'))}",
        "板块：",
    ]
    lines.extend(_sections_lines(plan) or ["- 默认"])
    lines.extend(
        [
            f"关键词：{_join_values(plan.get('keywords'))}",
            f"页数：{int(plan.get('page_limit') or 9)}",
            f"频率：{_plan_freq(plan)}",
            f"最近执行：{_fmt_ts(plan.get('last_run_at'))}",
            f"最近结果：{_plan_result_line(plan)}",
        ]
    )
    return "\n".join(lines)


def _build_plan_detail_kb(plan: Dict[str, Any]) -> Dict[str, Any]:
    plan_id = str(plan.get("id") or "")
    enabled = parse_bool_flag(plan.get("enabled", False), default=False)
    toggle_text = "⏸️ 暂停" if enabled else "✅ 启用"
    toggle_to = "false" if enabled else "true"
    return _kb(
        [
            [{"text": "▶️ 执行", "callback_data": pack("tgc:", "plan_run_confirm", {"id": plan_id})}],
            [{"text": "✏️ 编辑", "callback_data": pack("tgc:", "plan_edit", {"id": plan_id})}],
            [{"text": toggle_text, "callback_data": pack("tgc:", "plan_toggle", {"id": plan_id, "enabled": toggle_to})}],
            [{"text": "🗑️ 删除", "callback_data": pack("tgc:", "plan_delete_confirm", {"id": plan_id})}],
            [{"text": "⬅️ 返回列表", "callback_data": pack("tgc:", "plans", {})}],
        ]
    )


async def _crawler_plan_detail(ctx: dict[str, Any], plan_id: str) -> None:
    plan = await _get_plan_for_tg(plan_id)
    if not plan:
        await tg_edit_message_kb(
            ctx["chat_id"],
            ctx["message_id"],
            "⚠️ 计划不存在或已删除",
            reply_markup=_kb([[{"text": "📋 返回列表", "callback_data": pack("tgc:", "plans", {})}]]),
        )
        return
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        _build_plan_detail_text(plan),
        reply_markup=_build_plan_detail_kb(plan),
    )


async def _crawler_plan_toggle(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    plan_id = str(params.get("id") or "").strip()
    enabled = parse_bool_flag(params.get("enabled"), default=True)
    await _set_plan_enabled_for_tg(plan_id, enabled)
    await _crawler_plan_detail(ctx, plan_id)


async def _crawler_plan_delete_confirm(ctx: dict[str, Any], plan_id: str) -> None:
    plan = await _get_plan_for_tg(plan_id)
    if not plan:
        await _crawler_plan_detail(ctx, plan_id)
        return
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        f"确认删除采集计划？\n\n计划：{str(plan.get('name') or '未命名计划')}\n\n删除后无法从 TG 恢复。\n已有入库条目和历史运行记录不会在 TG 删除流程中清理。",
        reply_markup=_kb(
            [
                [{"text": "🗑️ 确认删除", "callback_data": pack("tgc:", "plan_delete", {"id": plan_id})}],
                [{"text": "⬅️ 取消", "callback_data": pack("tgc:", "plan", {"id": plan_id})}],
            ]
        ),
    )


async def _crawler_plan_delete(ctx: dict[str, Any], plan_id: str) -> None:
    await _delete_plan_for_tg(plan_id)
    await _crawler_plans(ctx, {})


async def _crawler_search_help(ctx: dict[str, Any]) -> None:
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        "🔎 搜索条目\n\n请发送：\n/csearch <关键词|ID>\n\n例：\n/csearch 中文字幕\n/csearch 123456",
        reply_markup=_back_panel_kb(),
    )


async def _crawler_deliver_help(ctx: dict[str, Any]) -> None:
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        "🚀 投递条目\n\n"
        "方式一：\n"
        "进入“最近入库”或“搜索条目”，打开条目详情后点击投递按钮。\n\n"
        "方式二：\n"
        "直接发送：\n"
        "/cdeliver <ID> [115|cd2]\n\n"
        "例：\n"
        "/cdeliver 123456 115\n"
        "/cdeliver 123456 cd2",
        reply_markup=_back_panel_kb(),
    )


async def _crawler_config_check(ctx: dict[str, Any]) -> None:
    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    e115, ecd2 = _enabled_targets_from_cfg(cfg)
    p115, pcd2 = _default_paths_from_cfg(cfg)
    cd2_url_configured = bool(str(getattr(cfg, "deliver_cd2_base_url", "") or "").strip() or str(getattr(cfg, "deliver_cd2_url", "") or "").strip())
    sources = [str(x).strip() for x in (getattr(cfg, "sources", ()) or ()) if str(x).strip()]
    if not sources:
        sources = ["sehuatang", "t66y", "x1080x"]
    source_lines = "\n".join(f"- {src}：可用" for src in sources)
    text = (
        "🔎 Crawler 配置检查\n\n"
        f"Crawler：{_status(getattr(cfg, 'enabled', True), default=True)}\n"
        f"Planner：{_status(getattr(cfg, 'planner_enabled', False), default=False)}\n"
        f"Web Access：{_status(getattr(cfg, 'web_access_enabled', True), default=True)}\n"
        f"浏览器：{str(getattr(cfg, 'browser_engine', '') or 'chromium').strip() or 'chromium'}\n\n"
        "投递：\n"
        f"- 115：{'✅启用' if e115 else '❌未启用'} · save_path={p115 or '(未设置)'}\n"
        f"- CD2：{'✅启用' if ecd2 else '❌未启用'} · url={'已配置' if cd2_url_configured else '未配置'} · save_path={pcd2 or '(未设置)'}\n\n"
        "通知：\n"
        f"- 投递通知：{'✅' if parse_bool_flag(getattr(cfg, 'deliver_notify_enabled', True), default=True) else '❌'}\n"
        f"- 成功通知：{'✅' if parse_bool_flag(getattr(cfg, 'deliver_notify_success', True), default=True) else '❌'}\n"
        f"- 失败通知：{'✅' if parse_bool_flag(getattr(cfg, 'deliver_notify_failed', True), default=True) else '❌'}\n\n"
        "来源：\n"
        f"{source_lines}"
    )
    await tg_edit_message_kb(ctx["chat_id"], ctx["message_id"], text, reply_markup=_back_panel_kb())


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


async def _crawler_stale_run(ctx: dict[str, Any]) -> None:
    await tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        "⚠️ 操作已失效，请重新打开 /crawler",
        reply_markup=_kb([[{"text": "打开 /crawler", "callback_data": pack("tgc:", "panel", {})}]]),
    )


async def _dispatch_help(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_help(ctx)


async def _dispatch_plans(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plans(ctx, params)


async def _dispatch_plan_detail(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_detail(ctx, str(params.get("id") or ""))


async def _dispatch_plan_toggle(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_toggle(ctx, params)


async def _dispatch_plan_delete_confirm(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_delete_confirm(ctx, str(params.get("id") or ""))


async def _dispatch_plan_delete(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_delete(ctx, str(params.get("id") or ""))


async def _dispatch_panel(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await handle_cmd_crawler(
        chat_id=ctx["chat_id"],
        user_id=ctx["user_id"],
        chat_type=ctx["chat_type"],
        text="",
        edit_message_id=ctx["message_id"],
    )


async def _dispatch_search(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_search(ctx, params)


async def _dispatch_search_help(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_search_help(ctx)


async def _dispatch_item(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_item(ctx, params)


async def _dispatch_deliver_help(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_deliver_help(ctx)


async def _dispatch_deliver(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_deliver(ctx, params)


async def _dispatch_config(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_config_check(ctx)


async def _dispatch_stale_run(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_stale_run(ctx)


_CALLBACK_DISPATCHERS = {
    "help": _dispatch_help,
    "plans": _dispatch_plans,
    "plan": _dispatch_plan_detail,
    "plan_toggle": _dispatch_plan_toggle,
    "plan_delete_confirm": _dispatch_plan_delete_confirm,
    "plan_delete": _dispatch_plan_delete,
    "panel": _dispatch_panel,
    "search": _dispatch_search,
    "search_help": _dispatch_search_help,
    "item": _dispatch_item,
    "deliver_help": _dispatch_deliver_help,
    "deliver": _dispatch_deliver,
    "config": _dispatch_config,
    "run": _dispatch_stale_run,
}


async def _dispatch_crawler_callback(ctx: dict[str, Any], op: str, params: Dict[str, Any]) -> None:
    if await _plan_draft.dispatch_plan_callback(ctx, op, params):
        return
    handler = _CALLBACK_DISPATCHERS.get(op)
    if handler is None:
        await tg_answer_callback(ctx["cb_id"], "OK")
        return
    await handler(ctx, params)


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
