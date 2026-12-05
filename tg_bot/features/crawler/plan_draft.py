from __future__ import annotations

import asyncio
import time
from importlib import import_module
from typing import Any, Dict

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from crawler.config import load_crawler_config
from crawler.plugins.source_metadata import build_sources_meta_from_config, clamp_page_limit_for_sources
from tg_bot.common.bg_tasks import spawn_bg_task
from tg_bot.common.callback_codec import pack
from tg_bot.common.session_manager import SESSION_MANAGER

biz = get_biz_logger(__name__)

_DRAFT_SCOPE = "crawler_plan_draft"
_DRAFT_TTL_SEC = 30 * 60
_FREQ_OPTIONS = ("manual", "hourly", "daily", "weekly")
# 正在后台跑的计划和发起它的消息：plan_id -> (chat_id, message_id)。部署是单进程，进程内记录就够
_PLAN_RUNS_IN_FLIGHT: dict[str, tuple[int, int]] = {}
# 刚保存掉的草稿是在哪条消息上点的保存：草稿 token -> message_id。保存会清掉草稿，连点的第二下只认这条消息
_SAVED_DRAFT_MESSAGES: dict[str, int] = {}
# 正在保存的草稿 token（写库期间草稿还在，并发的第二下要靠它挡住）
_SAVING_DRAFTS: set[str] = set()
_PLAN_RUN_INTERRUPTED_TEXT = "⚠️ 执行途中服务停止：这一轮可能只跑了一部分。到计划详情看结果，需要的话再执行一次。"
# 等后台跑完时进度消息最多多久改一次
_PLAN_RUN_PROGRESS_EVERY_S = 60.0


def _handlers():
    return import_module("tg_bot.features.crawler.handlers")


def _draft_token(chat_id: int, user_id: int) -> str:
    return f"{int(chat_id or 0)}:{int(user_id or 0)}"


def _source_metadata() -> dict[str, Any]:
    return build_sources_meta_from_config(load_crawler_config())


def _source_options() -> tuple[str, ...]:
    meta = _source_metadata()
    sources = [str(item.get("id") or "").strip() for item in meta.get("sources", []) if isinstance(item, dict)]
    return tuple(source for source in sources if source) or ("sehuatang", "t66y", "x1080x")


def _sections_for_source(source: str) -> list[str]:
    meta = _source_metadata()
    sections_by_source = meta.get("sections_by_source") if isinstance(meta.get("sections_by_source"), dict) else {}
    values = sections_by_source.get(str(source or "").strip(), []) if isinstance(sections_by_source, dict) else []
    out: list[str] = []
    seen: set[str] = set()
    for item in values or []:
        section = str(item or "").strip()
        if section and section not in seen:
            seen.add(section)
            out.append(section)
    return out


def _coerce_page_limit(value: Any, *, default: int, sources: Any = None) -> int:
    try:
        v = int(str(value).strip())
    except (TypeError, ValueError):
        v = int(default)
    selected_sources = [str(x).strip() for x in (sources or []) if str(x).strip()]
    if not selected_sources:
        return max(1, int(v))
    return clamp_page_limit_for_sources(v, selected_sources, _source_metadata())


def _page_limit_notice(requested: Any, stored: int) -> str:
    try:
        requested_int = int(str(requested).strip())
    except (TypeError, ValueError):
        return ""
    if int(stored) != requested_int:
        return f"已按当前来源限制将页数调整为 {int(stored)}。"
    return ""


def _default_plan_draft() -> dict[str, Any]:
    return {
        "mode": "create",
        "plan_id": "",
        "awaiting": None,
        "data": {
            "name": "未命名计划",
            "enabled": True,
            "sources": ["sehuatang"],
            "sections": {},
            "keywords": [],
            "page_limit": 9,
            "freq": "manual",
        },
    }


def _copy_draft(draft: dict[str, Any]) -> dict[str, Any]:
    data = dict(draft.get("data") or {})
    sections = data.get("sections")
    if not isinstance(sections, dict):
        sections = {}
    data["sections"] = {str(k): list(v or []) for k, v in sections.items()}
    data["sources"] = [str(x).strip() for x in (data.get("sources") or []) if str(x).strip()] or ["sehuatang"]
    data["keywords"] = [str(x).strip() for x in (data.get("keywords") or []) if str(x).strip()]
    data["enabled"] = parse_bool_flag(data.get("enabled", True), default=True)
    data["page_limit"] = _coerce_page_limit(data.get("page_limit"), default=9, sources=data["sources"])
    data["freq"] = str(data.get("freq") or "manual").strip() or "manual"
    return {
        "mode": str(draft.get("mode") or "create"),
        "plan_id": str(draft.get("plan_id") or ""),
        "awaiting": draft.get("awaiting"),
        "data": data,
    }


def _plan_to_draft(plan: dict[str, Any]) -> dict[str, Any]:
    h = _handlers()
    sections = plan.get("sections")
    if not isinstance(sections, dict):
        sections = plan.get("sections_by_source") if isinstance(plan.get("sections_by_source"), dict) else {}
    data = {
        "name": str(plan.get("name") or "未命名计划"),
        "enabled": parse_bool_flag(plan.get("enabled", True), default=True),
        "sources": [str(x).strip() for x in (plan.get("sources") or []) if str(x).strip()] or ["sehuatang"],
        "sections": {str(k): list(v or []) for k, v in (sections or {}).items()},
        "keywords": [str(x).strip() for x in (plan.get("keywords") or []) if str(x).strip()],
        "page_limit": _coerce_page_limit(plan.get("page_limit"), default=9, sources=plan.get("sources")),
        "freq": h._plan_freq(plan),
    }
    return {"mode": "edit", "plan_id": str(plan.get("id") or ""), "awaiting": None, "data": data}


def _create_or_replace_plan_draft(*, chat_id: int, user_id: int, message_id: int, draft: dict[str, Any]) -> str:
    token = _draft_token(chat_id, user_id)
    # 开了新草稿，上一份的保存记录就不算数了（SESSION_MANAGER.create 同样会清掉「已处理」标记）
    _SAVED_DRAFT_MESSAGES.pop(token, None)
    return SESSION_MANAGER.create(
        _DRAFT_SCOPE,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        data=_copy_draft(draft),
        ttl_sec=_DRAFT_TTL_SEC,
        token=token,
        sliding=True,
    )


def _get_active_plan_draft_item(chat_id: int, user_id: int):
    return SESSION_MANAGER.find_active_by_owner(_DRAFT_SCOPE, chat_id=chat_id, user_id=user_id)


def _get_active_plan_draft_for_tg(chat_id: int, user_id: int) -> dict[str, Any] | None:
    item = _get_active_plan_draft_item(chat_id, user_id)
    if not item:
        return None
    return _copy_draft(item.data)


def _set_plan_draft_data(token: str, draft: dict[str, Any]) -> None:
    SESSION_MANAGER.set_data(_DRAFT_SCOPE, token, _copy_draft(draft))


def _clear_plan_draft(chat_id: int, user_id: int) -> None:
    SESSION_MANAGER.pop(_DRAFT_SCOPE, _draft_token(chat_id, user_id))


def _is_repeat_save_tap(ctx: dict[str, Any]) -> bool:
    """草稿刚在这条消息上保存掉（30 分钟内），这一下是连点或晚到的重复点击。"""
    token = _draft_token(ctx["chat_id"], ctx["user_id"])
    return SESSION_MANAGER.was_handled(_DRAFT_SCOPE, token) and _SAVED_DRAFT_MESSAGES.get(token) == int(ctx["message_id"])


def _format_draft_mode(mode: Any) -> str:
    return "编辑" if str(mode or "") == "edit" else "新建"


def _build_plan_form_text(draft: dict[str, Any], *, notice: str = "") -> str:
    h = _handlers()
    d = _copy_draft(draft)
    data = d["data"]
    enabled = parse_bool_flag(data.get("enabled", True), default=True)
    lines: list[str] = []
    if notice:
        lines.extend([notice, ""])
    lines.extend(
        [
            "📝 采集计划表单",
            "",
            f"模式：{_format_draft_mode(d.get('mode'))}",
            f"名称：{str(data.get('name') or '未命名计划')}",
            f"状态：{'✅启用' if enabled else '⏸️暂停'}",
            f"来源：{h._join_values(data.get('sources'))}",
            "板块：",
        ]
    )
    lines.extend(h._sections_lines({"sources": data.get("sources"), "sections": data.get("sections")}) or ["- 默认"])
    lines.extend(
        [
            f"关键词：{h._join_values(data.get('keywords'))}",
            f"页数：{int(data.get('page_limit') or 9)}",
            f"频率：{str(data.get('freq') or 'manual')}",
            "",
            "点下面按钮修改字段，完成后可保存或保存并执行。",
        ]
    )
    return "\n".join(lines)


def _build_section_rows(data: dict[str, Any]) -> list[list[dict[str, Any]]]:
    sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    rows: list[list[dict[str, Any]]] = []
    for source in [str(x).strip() for x in (data.get("sources") or []) if str(x).strip()]:
        options = _sections_for_source(source)
        if not options:
            continue
        current = {str(x).strip() for x in (sections.get(source) or []) if str(x).strip()}
        rows.append(
            [
                {"text": f"📂 {source} 全选", "callback_data": pack("tgc:", "plan_toggle_section", {"source": source, "action": "all"})},
                {"text": f"🧹 {source} 清空", "callback_data": pack("tgc:", "plan_toggle_section", {"source": source, "action": "clear"})},
            ]
        )
        for i in range(0, len(options), 2):
            chunk = options[i : i + 2]
            rows.append(
                [
                    {
                        "text": f"{'✅' if section in current else '⬜'} {section}",
                        "callback_data": pack("tgc:", "plan_toggle_section", {"source": source, "section": section}),
                    }
                    for section in chunk
                ]
            )
    return rows


def _build_plan_form_kb(draft: dict[str, Any]) -> Dict[str, Any]:
    h = _handlers()
    data = _copy_draft(draft)["data"]
    sources = set(data.get("sources") or [])
    freq = str(data.get("freq") or "manual")
    rows: list[list[dict[str, Any]]] = [
        [
            {"text": "✏️ 名称", "callback_data": pack("tgc:", "plan_field", {"field": "name"})},
            {"text": "🔎 关键词", "callback_data": pack("tgc:", "plan_field", {"field": "keywords"})},
        ],
        [
            {"text": "状态：✅" if data.get("enabled") else "状态：⏸️", "callback_data": pack("tgc:", "plan_toggle_enabled", {})},
            {"text": "📄 自定义页数", "callback_data": pack("tgc:", "plan_field", {"field": "page_limit"})},
        ],
        [
            {
                "text": f"{'✅' if src in sources else '⬜'} {src}",
                "callback_data": pack("tgc:", "plan_toggle_source", {"source": src}),
            }
            for src in _source_options()
        ],
        [
            {"text": "1页", "callback_data": pack("tgc:", "plan_set_page_limit", {"value": "1"})},
            {"text": "3页", "callback_data": pack("tgc:", "plan_set_page_limit", {"value": "3"})},
            {"text": "5页", "callback_data": pack("tgc:", "plan_set_page_limit", {"value": "5"})},
            {"text": "9页", "callback_data": pack("tgc:", "plan_set_page_limit", {"value": "9"})},
        ],
        [{"text": f"{'✅' if f == freq else '⬜'} {f}", "callback_data": pack("tgc:", "plan_set_freq", {"value": f})} for f in _FREQ_OPTIONS],
    ]
    rows.extend(_build_section_rows(data))
    rows.extend(
        [
            [
                {"text": "💾 保存", "callback_data": pack("tgc:", "plan_save", {})},
                {"text": "💾▶️ 保存并执行", "callback_data": pack("tgc:", "plan_save_run", {})},
            ],
            [
                {"text": "❌ 取消", "callback_data": pack("tgc:", "plan_cancel", {})},
                {"text": "⬅️ 返回列表", "callback_data": pack("tgc:", "plans", {})},
            ],
        ],
    )
    return h._kb(rows)


async def _render_plan_form(*, chat_id: int, message_id: int, draft: dict[str, Any], notice: str = "") -> None:
    h = _handlers()
    await h.tg_edit_message_kb(chat_id, message_id, _build_plan_form_text(draft, notice=notice), reply_markup=_build_plan_form_kb(draft))


def _keyword_values(text: str) -> list[str]:
    raw = str(text or "").replace("\n", " ").strip()
    if raw == "-":
        return []
    out: list[str] = []
    for part in raw.split():
        value = part.strip()
        if value and value not in out:
            out.append(value)
    return out


async def _prompt_plan_field(ctx: dict[str, Any], field: str) -> None:
    h = _handlers()
    item = _get_active_plan_draft_item(ctx["chat_id"], ctx["user_id"])
    if not item:
        await h.tg_edit_message_kb(
            ctx["chat_id"],
            ctx["message_id"],
            "⚠️ 当前没有正在编辑的采集计划，请重新新建或编辑。",
            reply_markup=h._kb([[{"text": "➕ 新建计划", "callback_data": pack("tgc:", "plan_new", {})}]]),
        )
        return
    draft = _copy_draft(item.data)
    data = draft["data"]
    if field not in {"name", "keywords", "page_limit"}:
        await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)
        return
    draft["awaiting"] = field
    _set_plan_draft_data(item.token, draft)
    if field == "name":
        text = f"请输入计划名称：\n当前：{str(data.get('name') or '未命名计划')}\n\n直接发送新名称。\n发送 /cancel 取消本次输入。"
    elif field == "keywords":
        text = f"当前关键词：\n{h._join_values(data.get('keywords'))}\n\n请发送新的关键词，空格或换行分隔。\n发送 - 可清空。\n发送 /cancel 取消本次输入。"
    else:
        text = (
            f"请选择或发送采集页数：\n当前：{int(data.get('page_limit') or 9)}\n\n请发送正整数；保存时会按当前来源能力自动调整。\n发送 /cancel 取消本次输入。"
        )
    await h.tg_edit_message_kb(ctx["chat_id"], ctx["message_id"], text, reply_markup=_build_plan_form_kb(draft))


def _cron_from_freq(freq: Any) -> tuple[bool, str]:
    value = str(freq or "manual").strip().lower() or "manual"
    if value == "hourly":
        return True, "0 * * * *"
    if value == "daily":
        return True, "0 3 * * *"
    if value == "weekly":
        return True, "0 3 * * 0"
    return False, "0 3 * * *"


async def _create_plan_for_tg(payload: dict[str, Any]) -> str:
    from crawler.plans.store import create_plan

    h = _handlers()
    cron_enabled, cron_expr = _cron_from_freq(payload.get("freq"))
    pool = await h._get_pool()
    return await create_plan(
        pool,
        name=str(payload.get("name") or "未命名计划"),
        enabled=parse_bool_flag(payload.get("enabled", True), default=True),
        sources=[str(x).strip() for x in (payload.get("sources") or []) if str(x).strip()] or ["sehuatang"],
        sections=payload.get("sections") if isinstance(payload.get("sections"), dict) else {},
        discover_mode=str(payload.get("discover_mode") or "stop_tid"),
        page_limit=int(payload.get("page_limit") or 9),
        cron_enabled=cron_enabled,
        cron_expr=cron_expr,
        keywords=[str(x).strip() for x in (payload.get("keywords") or []) if str(x).strip()],
    )


async def _update_plan_for_tg(plan_id: str, payload: dict[str, Any]) -> str:
    from crawler.plans.store import update_plan

    h = _handlers()
    cron_enabled, cron_expr = _cron_from_freq(payload.get("freq"))
    pool = await h._get_pool()
    await update_plan(
        pool,
        plan_id,
        {
            "name": str(payload.get("name") or "未命名计划"),
            "enabled": parse_bool_flag(payload.get("enabled", True), default=True),
            "sources": [str(x).strip() for x in (payload.get("sources") or []) if str(x).strip()] or ["sehuatang"],
            "sections": payload.get("sections") if isinstance(payload.get("sections"), dict) else {},
            "keywords": [str(x).strip() for x in (payload.get("keywords") or []) if str(x).strip()],
            "discover_mode": str(payload.get("discover_mode") or "stop_tid"),
            "page_limit": int(payload.get("page_limit") or 9),
            "cron_enabled": cron_enabled,
            "cron_expr": cron_expr,
        },
    )
    return str(plan_id)


def _app_state_for_tg() -> Any:
    try:
        from app import app as fastapi_app  # type: ignore

        return getattr(fastapi_app, "state", None)
    except (ImportError, AttributeError, RuntimeError):
        return None


async def _run_plan_once_for_tg(plan_id: str) -> dict[str, Any]:
    from crawler.runtime import run_plan_once

    return await run_plan_once(_app_state_for_tg(), plan_id=str(plan_id))


async def _wait_run_end_for_tg(run_id: str, *, on_progress: Any) -> dict[str, Any]:
    from crawler.runtime import wait_for_run_end

    return await wait_for_run_end(_app_state_for_tg(), run_id=str(run_id), on_progress=on_progress)


def _format_run_summary_for_tg(summary: dict[str, Any], plan: dict[str, Any] | None) -> dict[str, Any]:
    from crawler.notify import build_crawl_report

    return build_crawl_report(summary, plan)


async def _crawler_plan_new(ctx: dict[str, Any]) -> None:
    draft = _default_plan_draft()
    _create_or_replace_plan_draft(chat_id=ctx["chat_id"], user_id=ctx["user_id"], message_id=ctx["message_id"], draft=draft)
    await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)


async def _crawler_plan_edit(ctx: dict[str, Any], plan_id: str) -> None:
    h = _handlers()
    plan = await h._get_plan_for_tg(plan_id)
    if not plan:
        await h._crawler_plan_detail(ctx, plan_id)
        return
    draft = _plan_to_draft(plan)
    _create_or_replace_plan_draft(chat_id=ctx["chat_id"], user_id=ctx["user_id"], message_id=ctx["message_id"], draft=draft)
    await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)


async def _with_active_draft(ctx: dict[str, Any]) -> tuple[Any, dict[str, Any]] | None:
    h = _handlers()
    item = _get_active_plan_draft_item(ctx["chat_id"], ctx["user_id"])
    if not item:
        await h.tg_edit_message_kb(
            ctx["chat_id"],
            ctx["message_id"],
            "⚠️ 当前没有正在编辑的采集计划，请重新新建或编辑。",
            reply_markup=h._kb([[{"text": "➕ 新建计划", "callback_data": pack("tgc:", "plan_new", {})}]]),
        )
        return None
    return item, _copy_draft(item.data)


async def _crawler_plan_toggle_enabled(ctx: dict[str, Any]) -> None:
    active = await _with_active_draft(ctx)
    if not active:
        return
    item, draft = active
    draft["data"]["enabled"] = not parse_bool_flag(draft["data"].get("enabled", True), default=True)
    draft["awaiting"] = None
    _set_plan_draft_data(item.token, draft)
    await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)


async def _crawler_plan_toggle_source(ctx: dict[str, Any], source: str) -> None:
    h = _handlers()
    source = str(source or "").strip()
    if not source:
        return
    active = await _with_active_draft(ctx)
    if not active:
        return
    item, draft = active
    data = draft["data"]
    selected = [str(x).strip() for x in (data.get("sources") or []) if str(x).strip()]
    if source in selected:
        if len(selected) <= 1:
            await h.tg_answer_callback(ctx["cb_id"], "至少保留一个来源")
            await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)
            return
        selected = [x for x in selected if x != source]
    else:
        selected.append(source)
    data["sources"] = [src for src in _source_options() if src in set(selected)] or [source]
    if isinstance(data.get("sections"), dict):
        for key in list(data["sections"].keys()):
            if key not in data["sources"]:
                data["sections"].pop(key, None)
    requested_page_limit = data.get("page_limit")
    data["page_limit"] = _coerce_page_limit(requested_page_limit, default=int(requested_page_limit or 9), sources=data["sources"])
    draft["awaiting"] = None
    _set_plan_draft_data(item.token, draft)
    await _render_plan_form(
        chat_id=ctx["chat_id"],
        message_id=ctx["message_id"],
        draft=draft,
        notice=_page_limit_notice(requested_page_limit, int(data["page_limit"])),
    )


async def _crawler_plan_toggle_section(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    source = str(params.get("source") or "").strip()
    section = str(params.get("section") or "").strip()
    active = await _with_active_draft(ctx)
    if not active:
        return
    item, draft = active
    sections = draft["data"].setdefault("sections", {})
    current = [str(x).strip() for x in (sections.get(source) or []) if str(x).strip()]
    action = str(params.get("action") or "")
    if action == "all":
        current = list(_sections_for_source(source))
    elif action == "clear":
        current = []
    elif section:
        current = [x for x in current if x != section] if section in current else [*current, section]
    sections[source] = current
    draft["awaiting"] = None
    _set_plan_draft_data(item.token, draft)
    await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)


async def _crawler_plan_set_page_limit(ctx: dict[str, Any], value: Any) -> None:
    active = await _with_active_draft(ctx)
    if not active:
        return
    item, draft = active
    draft["data"]["page_limit"] = _coerce_page_limit(
        value,
        default=int(draft["data"].get("page_limit") or 9),
        sources=draft["data"].get("sources"),
    )
    draft["awaiting"] = None
    _set_plan_draft_data(item.token, draft)
    await _render_plan_form(
        chat_id=ctx["chat_id"],
        message_id=ctx["message_id"],
        draft=draft,
        notice=_page_limit_notice(value, int(draft["data"]["page_limit"])),
    )


async def _crawler_plan_set_freq(ctx: dict[str, Any], value: str) -> None:
    active = await _with_active_draft(ctx)
    if not active:
        return
    item, draft = active
    freq = str(value or "").strip()
    draft["data"]["freq"] = freq if freq in _FREQ_OPTIONS else "manual"
    draft["awaiting"] = None
    _set_plan_draft_data(item.token, draft)
    await _render_plan_form(chat_id=ctx["chat_id"], message_id=ctx["message_id"], draft=draft)


async def _crawler_plan_cancel(ctx: dict[str, Any]) -> None:
    h = _handlers()
    _clear_plan_draft(ctx["chat_id"], ctx["user_id"])
    await h.tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        "已取消编辑采集计划。",
        reply_markup=h._kb(
            [
                [{"text": "📋 返回计划列表", "callback_data": pack("tgc:", "plans", {})}],
                [{"text": "⬅️ 返回面板", "callback_data": pack("tgc:", "panel", {})}],
            ]
        ),
    )


def _draft_save_payload(draft: dict[str, Any]) -> dict[str, Any]:
    data = _copy_draft(draft)["data"]
    sources = [str(x).strip() for x in (data.get("sources") or []) if str(x).strip()] or ["sehuatang"]
    return {
        "name": str(data.get("name") or "未命名计划"),
        "enabled": parse_bool_flag(data.get("enabled", True), default=True),
        "sources": sources,
        "sections": data.get("sections") if isinstance(data.get("sections"), dict) else {},
        "keywords": [str(x).strip() for x in (data.get("keywords") or []) if str(x).strip()],
        "page_limit": _coerce_page_limit(data.get("page_limit"), default=9, sources=sources),
        "freq": str(data.get("freq") or "manual"),
    }


async def _save_active_plan_draft(ctx: dict[str, Any]) -> str | None:
    """保存当前草稿并清掉它，返回计划 ID；连点的第二下（并发或晚到）返回 None，不动消息。"""
    h = _handlers()
    token = _draft_token(ctx["chat_id"], ctx["user_id"])
    if token in _SAVING_DRAFTS:
        # webhook 模式下连点的两下可能并发：第一下还在写库、草稿还没清，这一下不能再存一份
        return None
    item = _get_active_plan_draft_item(ctx["chat_id"], ctx["user_id"])
    if not item:
        if _is_repeat_save_tap(ctx):
            # 晚到的第二下：第一下已经保存并清了草稿，再报「没有正在编辑的计划」会盖掉保存 / 执行的结果，用户以为没保存上
            return None
        await h.tg_edit_message_kb(
            ctx["chat_id"],
            ctx["message_id"],
            "⚠️ 当前没有正在编辑的采集计划，请重新新建或编辑。",
            reply_markup=h._kb([[{"text": "➕ 新建计划", "callback_data": pack("tgc:", "plan_new", {})}]]),
        )
        return None
    draft = _copy_draft(item.data)
    payload = _draft_save_payload(draft)
    _SAVING_DRAFTS.add(token)
    try:
        if str(draft.get("mode") or "") == "edit" and str(draft.get("plan_id") or "").strip():
            plan_id = await h._update_plan_for_tg(str(draft.get("plan_id") or ""), payload)
        else:
            plan_id = await h._create_plan_for_tg(payload)
        _SAVED_DRAFT_MESSAGES[token] = int(ctx["message_id"])
        _clear_plan_draft(ctx["chat_id"], ctx["user_id"])
    finally:
        _SAVING_DRAFTS.discard(token)
    return str(plan_id or "")


async def _crawler_plan_save(ctx: dict[str, Any]) -> str | None:
    h = _handlers()
    plan_id = await _save_active_plan_draft(ctx)
    if not plan_id:
        return None
    await h._crawler_plan_detail(ctx, plan_id)
    return plan_id


def _plan_run_summary_kb(plan_id: str) -> Dict[str, Any]:
    h = _handlers()
    return h._kb(
        [
            [{"text": "🆕 查看最近入库", "callback_data": pack("tgc:", "search", {"q": "", "p": "0", "rh": "24"})}],
            [{"text": "📄 返回计划详情", "callback_data": pack("tgc:", "plan", {"id": plan_id})}],
            [{"text": "📋 返回计划列表", "callback_data": pack("tgc:", "plans", {})}],
        ]
    )


async def _deliver_plan_run_receipt(ctx: dict[str, Any], text: str, *, plan_id: str) -> None:
    """一轮的最终结果写进「正在执行」那条消息。

    编辑结果说不准时改发一条、删掉原消息（deliver_receipt）：原消息可能还停在「正在执行」，用户以为没跑又点一次。
    """
    h = _handlers()
    chat_id, message_id = int(ctx["chat_id"]), int(ctx["message_id"])
    reply_markup = _plan_run_summary_kb(plan_id)

    async def _edit() -> Any:
        return await h.tg_edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup)

    await import_module("tg_bot.common.receipt").deliver_receipt(
        chat_id=chat_id,
        message_id=message_id,
        text=text,
        edit=_edit,
        scope="crawler.plan_run",
        reply_markup=reply_markup,
        send=h.tg_send_message_ret,
    )


async def _edit_plan_run_summary(ctx: dict[str, Any], *, summary: dict[str, Any], plan: dict[str, Any] | None, plan_id: str) -> None:
    from crawler.notify import format_crawl_message

    h = _handlers()
    normalized = h._format_run_summary_for_tg(summary, plan)
    await _deliver_plan_run_receipt(ctx, format_crawl_message(normalized), plan_id=plan_id)


def _plan_run_progress_text(name: str, progress: dict[str, Any]) -> str:
    raw = progress.get("run_summary")
    summary: dict[str, Any] = raw if isinstance(raw, dict) else {}

    def _n(key: str) -> int:
        try:
            return int(summary.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    ended = _n("jobs_done") + _n("jobs_failed")
    left = _n("jobs_pending") + _n("jobs_running")
    return f"⏳ 计划「{name}」还在后台抓取：已入库 {_n('saved')} 条，任务 {ended}/{_n('jobs_total')} 结束，还剩 {left} 个。\n\n全部跑完后这条消息会更新。"


async def _wait_plan_run_end(ctx: dict[str, Any], *, summary: dict[str, Any], plan: dict[str, Any] | None) -> dict[str, Any]:
    """立即执行返回时这一轮还没跑完（时间上限先到，或剩下的作业被后台 worker 领走）：等它跑完再出结果。

    原来直接拿立即执行这一段的数字报「采集完成」，剩下的作业还在跑，「新增」其实是作业数。等待期间把进度写进
    「正在执行」那条消息：第一次马上写，之后内容变了才写、最多一分钟一次；进度写失败不影响最终结果。
    """
    h = _handlers()
    name = str((plan or {}).get("name") or "未命名计划")
    shown: dict[str, Any] = {"text": None, "at": None}

    async def _show(progress: dict[str, Any]) -> None:
        text = _plan_run_progress_text(name, progress)
        now = time.monotonic()
        if text == shown["text"] or (shown["at"] is not None and now - shown["at"] < _PLAN_RUN_PROGRESS_EVERY_S):
            return
        shown.update(text=text, at=now)
        await h.tg_edit_message_kb(ctx["chat_id"], ctx["message_id"], text, reply_markup={"inline_keyboard": []})

    return await h._wait_run_end_for_tg(str(summary.get("run_id") or ""), on_progress=_show)


async def _run_plan_and_report(ctx: dict[str, Any], *, plan: dict[str, Any] | None, plan_id: str) -> None:
    from crawler.runtime import PlanRunBusyError

    h = _handlers()
    try:
        summary = await h._run_plan_once_for_tg(plan_id)
    except PlanRunBusyError as busy:
        name = str((plan or {}).get("name") or "未命名计划")
        text = f"⏳ 计划「{name}」：{busy.user_message().removeprefix('该计划的')}。\n\n稍后在计划详情里看这一轮的结果。"
        await _deliver_plan_run_receipt(ctx, text, plan_id=plan_id)
        return
    if str(summary.get("run_status") or "") == "running" and str(summary.get("run_id") or ""):
        summary = {**summary, **await _wait_plan_run_end(ctx, summary=summary, plan=plan)}
    await _edit_plan_run_summary(ctx, summary=summary, plan=plan, plan_id=plan_id)


async def _report_plan_run_interrupted(ctx: dict[str, Any], *, plan_id: str) -> None:
    """停服打断这一轮时改一次消息（不改发，不拖慢停机）。"""
    h = _handlers()
    try:
        await h.tg_edit_message_kb(ctx["chat_id"], ctx["message_id"], _PLAN_RUN_INTERRUPTED_TEXT, reply_markup=_plan_run_summary_kb(plan_id))
    except Exception as exc:
        biz.warn_once("⚠️ 采集计划执行途中停服，改写消息失败：消息还停在「正在执行」。建议：到计划详情看这一轮的结果。", exc=exc)


async def _plan_run_job(ctx: dict[str, Any], *, plan: dict[str, Any] | None, plan_id: str) -> None:
    """后台跑一轮。回调入口的异常兜底管不到这里：出错和停服都要把「正在执行」改掉，不然消息一直停在那。"""
    h = _handlers()
    try:
        await _run_plan_and_report(ctx, plan=plan, plan_id=plan_id)
    except asyncio.CancelledError:
        await _report_plan_run_interrupted(ctx, plan_id=plan_id)
        raise
    except Exception as exc:
        biz.warn("⚠️ 采集计划后台执行失败：这一轮中止了。建议：查看错误字段和服务端日志，处理后再执行一次。", 计划=plan_id, 错误=str(exc), exc_info=True)
        await _deliver_plan_run_receipt(ctx, h.user_error_text("执行", exc), plan_id=plan_id)
    finally:
        _PLAN_RUNS_IN_FLIGHT.pop(plan_id, None)


async def _start_plan_run(ctx: dict[str, Any], *, plan: dict[str, Any] | None, plan_id: str) -> None:
    """把这一轮交给后台，回调马上返回。

    一轮最多跑 120 秒：等它跑完的话，轮询模式逐条处理 update，这段时间机器人对谁都不回，连点也排在后面、跑完再跑一轮；
    webhook 请求挂这么久 Telegram 可能重投同一个 update。回调不等以后，连点都在这一轮跑着的时候到，这里挡掉就够。
    """
    h = _handlers()
    name = str((plan or {}).get("name") or "未命名计划")
    origin = (int(ctx["chat_id"]), int(ctx["message_id"]))
    running_at = _PLAN_RUNS_IN_FLIGHT.get(plan_id)
    if running_at == origin:
        return
    if running_at is not None:
        await h.tg_edit_message_kb(
            ctx["chat_id"], ctx["message_id"], f"⏳ 计划「{name}」已经在执行：结果会更新在发起的那条消息里。", reply_markup=_plan_run_summary_kb(plan_id)
        )
        return
    _PLAN_RUNS_IN_FLIGHT[plan_id] = origin
    try:
        await h.tg_edit_message_kb(
            ctx["chat_id"], ctx["message_id"], f"⏳ 正在执行计划「{name}」…\n\n完成后这条消息会更新。", reply_markup={"inline_keyboard": []}
        )
        await spawn_bg_task(
            _plan_run_job(ctx, plan=plan, plan_id=plan_id),
            name=f"tg_crawler_plan_run:{plan_id}",
            domain="TG采集",
            action="立即运行",
            plan_id=plan_id,
            chat_id=ctx["chat_id"],
        )
    except BaseException:
        _PLAN_RUNS_IN_FLIGHT.pop(plan_id, None)
        raise


async def _crawler_plan_save_run(ctx: dict[str, Any]) -> None:
    h = _handlers()
    # 连点的第二下（这一轮还在跑或已经跑完）由 _save_active_plan_draft 认出来，返回空、不动「正在执行」或结果
    plan_id = await _save_active_plan_draft(ctx)
    if not plan_id:
        return
    plan = await h._get_plan_for_tg(plan_id)
    await _start_plan_run(ctx, plan=plan, plan_id=plan_id)


async def _crawler_plan_run_confirm(ctx: dict[str, Any], plan_id: str) -> None:
    h = _handlers()
    plan = await h._get_plan_for_tg(plan_id)
    if not plan:
        await h._crawler_plan_detail(ctx, plan_id)
        return
    await h.tg_edit_message_kb(
        ctx["chat_id"],
        ctx["message_id"],
        f"确认执行采集计划？\n\n计划：{str(plan.get('name') or '未命名计划')}\n\n执行会立即按当前计划采集并处理本轮队列。",
        reply_markup=h._kb(
            [
                [{"text": "▶️ 确认执行", "callback_data": pack("tgc:", "plan_run", {"id": plan_id})}],
                [{"text": "⬅️ 取消", "callback_data": pack("tgc:", "plan", {"id": plan_id})}],
            ]
        ),
    )


async def _crawler_plan_run(ctx: dict[str, Any], plan_id: str) -> None:
    h = _handlers()
    plan = await h._get_plan_for_tg(plan_id)
    if not plan:
        await h._crawler_plan_detail(ctx, plan_id)
        return
    await _start_plan_run(ctx, plan=plan, plan_id=plan_id)


async def _dispatch_plan_new(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_plan_new(ctx)


async def _dispatch_plan_edit(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_edit(ctx, str(params.get("id") or ""))


async def _dispatch_plan_field(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _prompt_plan_field(ctx, str(params.get("field") or ""))


async def _dispatch_plan_toggle_enabled(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_plan_toggle_enabled(ctx)


async def _dispatch_plan_toggle_source(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_toggle_source(ctx, str(params.get("source") or ""))


async def _dispatch_plan_toggle_section(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_toggle_section(ctx, params)


async def _dispatch_plan_set_page_limit(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_set_page_limit(ctx, params.get("value"))


async def _dispatch_plan_set_freq(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_set_freq(ctx, str(params.get("value") or ""))


async def _dispatch_plan_cancel(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_plan_cancel(ctx)


async def _dispatch_plan_save(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_plan_save(ctx)


async def _dispatch_plan_save_run(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    del params
    await _crawler_plan_save_run(ctx)


async def _dispatch_plan_run_confirm(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_run_confirm(ctx, str(params.get("id") or ""))


async def _dispatch_plan_run(ctx: dict[str, Any], params: Dict[str, Any]) -> None:
    await _crawler_plan_run(ctx, str(params.get("id") or ""))


_PLAN_CALLBACKS = {
    "plan_new": _dispatch_plan_new,
    "plan_edit": _dispatch_plan_edit,
    "plan_field": _dispatch_plan_field,
    "plan_toggle_enabled": _dispatch_plan_toggle_enabled,
    "plan_toggle_source": _dispatch_plan_toggle_source,
    "plan_toggle_section": _dispatch_plan_toggle_section,
    "plan_set_page_limit": _dispatch_plan_set_page_limit,
    "plan_set_freq": _dispatch_plan_set_freq,
    "plan_cancel": _dispatch_plan_cancel,
    "plan_save": _dispatch_plan_save,
    "plan_save_run": _dispatch_plan_save_run,
    "plan_run_confirm": _dispatch_plan_run_confirm,
    "plan_run": _dispatch_plan_run,
}


async def dispatch_plan_callback(ctx: dict[str, Any], op: str, params: Dict[str, Any]) -> bool:
    handler = _PLAN_CALLBACKS.get(str(op or ""))
    if handler is None:
        return False
    await handler(ctx, params)
    return True


async def handle_plan_draft_text(*, chat_id: int, user_id: int, text: str) -> bool:
    h = _handlers()
    item = _get_active_plan_draft_item(chat_id, user_id)
    if not item:
        return False
    draft = _copy_draft(item.data)
    awaiting = str(draft.get("awaiting") or "").strip()
    if not awaiting:
        return False
    raw = str(text or "").strip()
    command = raw.split(maxsplit=1)[0].lower() if raw.startswith("/") else ""
    if command and command != "/cancel":
        return False
    message_id = int(item.message_id or 0)
    if command == "/cancel":
        draft["awaiting"] = None
        _set_plan_draft_data(item.token, draft)
        await _render_plan_form(chat_id=chat_id, message_id=message_id, draft=draft, notice="已取消当前输入。")
        return True
    if awaiting == "name":
        if not raw:
            await h.tg_edit_message_kb(
                chat_id,
                message_id,
                "计划名称不能为空，请重新发送。\n发送 /cancel 取消本次输入。",
                reply_markup=_build_plan_form_kb(draft),
            )
            return True
        draft["data"]["name"] = raw
    elif awaiting == "keywords":
        draft["data"]["keywords"] = _keyword_values(raw)
    elif awaiting == "page_limit":
        try:
            page_limit = int(raw)
        except (TypeError, ValueError):
            page_limit = 0
        if page_limit < 1:
            await h.tg_edit_message_kb(
                chat_id,
                message_id,
                "页数必须是正整数，请重新发送。\n发送 /cancel 取消本次输入。",
                reply_markup=_build_plan_form_kb(draft),
            )
            return True
        draft["data"]["page_limit"] = _coerce_page_limit(page_limit, default=page_limit, sources=draft["data"].get("sources"))
    else:
        return False
    draft["awaiting"] = None
    _set_plan_draft_data(item.token, draft)
    await _render_plan_form(
        chat_id=chat_id,
        message_id=message_id,
        draft=draft,
        notice=_page_limit_notice(page_limit, int(draft["data"]["page_limit"])) if awaiting == "page_limit" else "",
    )
    return True
