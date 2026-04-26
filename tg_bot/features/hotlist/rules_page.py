from __future__ import annotations

import html
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Dict


@dataclass(slots=True)
class HotlistRulesPageState:
    list_title: str
    list_key: str
    cur_rating: float | None
    block_unrated: bool
    cur_atop: int | None
    y_min: Any
    y_max: Any
    kw_w: list[str]
    kw_b: list[str]
    tg_w: list[str]
    tg_b: list[str]
    strict: bool
    rules_one: str
    now_ts: str


def render_rules_panel_page(
    state: HotlistRulesPageState,
    *,
    token: str,
    page: str,
) -> tuple[str, list[list[dict[str, Any]]]]:
    page0 = _normalize_page(page)
    if page0 == "main":
        return _render_main_rules_page(state, token=token)
    if page0 == "rating":
        return _render_rating_page(state, token=token)
    if page0 == "year":
        return _render_year_page(state, token=token)
    if page0 == "kw":
        return _render_keywords_page(state, token=token)
    if page0 == "tag":
        return _render_tags_page(state, token=token)
    if page0 == "top":
        return _render_top_page(state, token=token)
    return _render_meta_page(state, token=token)


def _normalize_page(page: str) -> str:
    page0 = str(page or "main").strip().lower()
    if page0 not in {"main", "rating", "year", "kw", "tag", "top", "meta"}:
        return "main"
    return page0


def _hotlist_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HOTLIST)


def _mk(token: str, text: str, action: str, value: str = "") -> Dict[str, str]:
    prefix = _hotlist_cb_prefix()
    if value:
        return {"text": text, "callback_data": f"{prefix}{action}:{token}:{value}"}
    return {"text": text, "callback_data": f"{prefix}{action}:{token}"}


def _line(key: str, value: str) -> str:
    return f"- {key}：{value}"


def _year_text(state: HotlistRulesPageState) -> str:
    if state.y_min is None and state.y_max is None:
        return "不限"
    if state.y_min is not None and state.y_max is not None:
        return f"{int(state.y_min)}-{int(state.y_max)}"
    if state.y_min is not None:
        return f"≥{int(state.y_min)}"
    return f"≤{int(state.y_max)}"


def _render_main_rules_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    lines = [
        f"🧹 订阅规则｜{html.escape(state.list_title, quote=False)}",
        html.escape(state.list_key, quote=False),
        "",
        f"当前：{html.escape(state.rules_one or '无', quote=False)}",
        "（用于筛选哪些条目会自动建订阅任务）",
        "",
        _line("评分", "不限" if state.cur_rating is None else f"≥{state.cur_rating:.1f}（无评分{'拦截' if state.block_unrated else '放行'}）"),
        _line("年份", _year_text(state)),
        _line("关键词白", ("，".join(state.kw_w[:8]) + ("…" if len(state.kw_w) > 8 else "")) if state.kw_w else "无"),
        _line("关键词黑", ("，".join(state.kw_b[:8]) + ("…" if len(state.kw_b) > 8 else "")) if state.kw_b else "无"),
        _line("类型白", ("，".join(state.tg_w[:8]) + ("…" if len(state.tg_w) > 8 else "")) if state.tg_w else "无"),
        _line("类型黑", ("，".join(state.tg_b[:8]) + ("…" if len(state.tg_b) > 8 else "")) if state.tg_b else "无"),
        _line("Top", "不限" if not state.cur_atop else f"仅前 {int(state.cur_atop)} 名"),
        _line("缺元数据", "拦截" if state.strict else "放行"),
        "",
        f"🕒 {state.now_ts}",
    ]
    keyboard = [
        [_mk(token, "⭐ 评分", "rpage", "rating"), _mk(token, "📅 年份", "rpage", "year"), _mk(token, "🔤 关键词", "rpage", "kw")],
        [_mk(token, "🏷️ 类型", "rpage", "tag"), _mk(token, "🔝 Top", "rpage", "top"), _mk(token, "⚠️ 元数据", "rpage", "meta")],
        [_mk(token, "🧹 清空规则", "ruleclear"), _mk(token, "⬅️ 返回面板", "main")],
    ]
    return "\n".join(lines), keyboard


def _render_rating_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    current = "不限" if state.cur_rating is None else f"≥{state.cur_rating:.1f}"
    block = "拦截" if state.block_unrated else "放行"
    text = "\n".join(
        [
            f"⭐ 评分规则｜{html.escape(state.list_title, quote=False)}",
            "",
            f"当前：{html.escape(current, quote=False)}；无评分：{html.escape(block, quote=False)}",
            "",
            "点击按钮设置：",
        ]
    )

    def _rating_button(value: float | None) -> Dict[str, str]:
        if value is None:
            mark = " ✅" if state.cur_rating is None else ""
            return _mk(token, f"不限{mark}", "rset", "min_rating=")
        mark = " ✅" if state.cur_rating is not None and abs(state.cur_rating - value) < 1e-6 else ""
        return _mk(token, f"≥{value:.1f}{mark}", "rset", f"min_rating={value:.1f}")

    keyboard = [
        [_rating_button(None), _rating_button(6.0), _rating_button(7.0)],
        [_rating_button(8.0), _rating_button(8.5), _rating_button(9.0)],
        [_mk(token, f"无评分：{'拦截 ✅' if state.block_unrated else '放行 ✅'}", "rtoggle", "block_unrated")],
        [_mk(token, "⬅️ 返回", "rpage", "main")],
    ]
    return text, keyboard


def _render_year_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    text = "\n".join(
        [
            f"📅 年份规则｜{html.escape(state.list_title, quote=False)}",
            "",
            f"当前：{html.escape(_year_text(state), quote=False)}",
            "",
            "点击按钮设置：",
        ]
    )

    def _year_button(value: int | None, which: str) -> Dict[str, str]:
        if value is None:
            current_none = state.y_min is None if which == "min" else state.y_max is None
            mark = " ✅" if current_none else ""
            return _mk(token, f"不限{mark}", "rset", f"year_{which}=")
        current_value = state.y_min if which == "min" else state.y_max
        mark = " ✅" if current_value is not None and int(current_value) == int(value) else ""
        return _mk(token, f"{int(value)}{mark}", "rset", f"year_{which}={int(value)}")

    keyboard: list[list[dict[str, Any]]] = []
    keyboard.append([_mk(token, "清空年份", "rset", "year_min=;year_max=")])
    keyboard.append([_year_button(2000, "min"), _year_button(2010, "min"), _year_button(2015, "min")])
    keyboard.append([_year_button(2018, "min"), _year_button(2020, "min"), _year_button(2022, "min")])
    keyboard.append([_year_button(2023, "min"), _year_button(2024, "min"), _year_button(2025, "min")])
    keyboard.append([_mk(token, "⬅️ 返回", "rpage", "main")])
    return text, keyboard


def _render_keywords_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    text = "\n".join(
        [
            f"🔤 关键词规则｜{html.escape(state.list_title, quote=False)}",
            "",
            f"白：{html.escape('，'.join(state.kw_w) if state.kw_w else '无', quote=False)}",
            f"黑：{html.escape('，'.join(state.kw_b) if state.kw_b else '无', quote=False)}",
            "",
            "说明：输入文本来设置（多个请用逗号分隔，支持中文逗号/分号）。",
        ]
    )
    keyboard = [
        [_mk(token, "清空白", "rset", "kw_white="), _mk(token, "清空黑", "rset", "kw_black=")],
        [_mk(token, "追加白名单", "radd", "kw_white"), _mk(token, "追加黑名单", "radd", "kw_black")],
        [_mk(token, "⬅️ 返回", "rpage", "main")],
    ]
    return text, keyboard


def _render_tags_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    text = "\n".join(
        [
            f"🏷️ 类型规则｜{html.escape(state.list_title, quote=False)}",
            "",
            f"白：{html.escape('，'.join(state.tg_w) if state.tg_w else '无', quote=False)}",
            f"黑：{html.escape('，'.join(state.tg_b) if state.tg_b else '无', quote=False)}",
            "",
            "说明：输入文本来设置（多个请用逗号分隔，支持中文逗号/分号）。",
        ]
    )
    keyboard = [
        [_mk(token, "清空白", "rset", "tag_white="), _mk(token, "清空黑", "rset", "tag_black=")],
        [_mk(token, "追加白名单", "radd", "tag_white"), _mk(token, "追加黑名单", "radd", "tag_black")],
        [_mk(token, "⬅️ 返回", "rpage", "main")],
    ]
    return text, keyboard


def _render_top_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    current = "不限" if not state.cur_atop else f"前 {int(state.cur_atop)} 名"
    text = "\n".join(
        [
            f"🔝 Top 规则｜{html.escape(state.list_title, quote=False)}",
            "",
            f"当前：{html.escape(current, quote=False)}",
            "",
            "点击按钮设置：",
        ]
    )

    def _top_button(value: int | None) -> Dict[str, str]:
        if value is None:
            mark = " ✅" if not state.cur_atop else ""
            return _mk(token, f"不限{mark}", "rset", "auto_top_n=")
        mark = " ✅" if state.cur_atop == value else ""
        return _mk(token, f"{value}{mark}", "rset", f"auto_top_n={value}")

    keyboard = [
        [_top_button(None), _top_button(3), _top_button(5)],
        [_top_button(10), _top_button(20), _top_button(50)],
        [_mk(token, "⬅️ 返回", "rpage", "main")],
    ]
    return text, keyboard


def _render_meta_page(state: HotlistRulesPageState, *, token: str) -> tuple[str, list[list[dict[str, Any]]]]:
    strict_text = "拦截" if state.strict else "放行"
    text = "\n".join(
        [
            f"⚠️ 元数据规则｜{html.escape(state.list_title, quote=False)}",
            "",
            f"当前：缺元数据时{html.escape(strict_text, quote=False)}",
            "",
            "用于控制缺年份/评分等元数据时是否仍然允许自动建任务。",
        ]
    )
    keyboard = [
        [_mk(token, f"切换为{'放行' if state.strict else '拦截'}", "rtoggle", "strict_meta")],
        [_mk(token, "⬅️ 返回", "rpage", "main")],
    ]
    return text, keyboard
