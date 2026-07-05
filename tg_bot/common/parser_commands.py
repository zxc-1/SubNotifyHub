"""Command parsing helpers for Telegram inbound text."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from integrations.tmdb_match import parse_title_year_from_filename

biz = get_biz_logger(__name__)


def _parser_share_module():
    return import_module("tg_bot.common.parser_share")


def _clean_share_url(*args, **kwargs):
    return _parser_share_module()._clean_share_url(*args, **kwargs)


def _extract_valid_share_urls(*args, **kwargs):
    return _parser_share_module()._extract_valid_share_urls(*args, **kwargs)


KNOWN_COMMANDS = {
    "account",
    "cdeliver",
    "chatid",
    "crawler",
    "csearch",
    "dir",
    "dirreset",
    "dirset",
    "help",
    "hotlist",
    "hotlist_add",
    "hotlist_builtin",
    "hotlist_del",
    "hotlist_ignore",
    "hotlist_ignores",
    "hotlist_rule",
    "hotlist_rules",
    "hotlist_unignore",
    "info",
    "link",
    "lixian",
    "map",
    "me",
    "menu",
    "queue",
    "rapid",
    "run",
    "s",
    "search",
    "start",
    "status",
    "sub",
    "subs",
    "unbind",
    "version",
}


def _command_token(t: str) -> str:
    try:
        return (t.split()[0] if t else "").strip().split("@", 1)[0]
    except Exception:
        biz.detail(
            "ℹ️ 命令解析失败：无法从文本中提取命令名称。可能原因：文本格式异常或包含特殊字符。影响：将使用原始文本作为命令",
            exc_info=True,
        )
        return t


def _extract_bind_share_url(rest: str, fallback: str) -> list[str]:
    try:
        share_urls = _extract_valid_share_urls(rest)
    except Exception:
        biz.detail(
            "ℹ️ 分享链接提取失败：无法从绑定命令中解析分享链接。可能原因：链接格式不正确或包含特殊字符。影响：将使用原始文本作为链接",
            exc_info=True,
        )
        share_urls = []
    if share_urls:
        return [share_urls[0]]
    return [_clean_share_url(fallback)]


def _parse_bind_command(t: str) -> Dict[str, Any]:
    parts = t.split()
    out: Dict[str, Any] = {}
    if len(parts) < 3:
        out["kind"] = "share_need_tmdb"
        return out
    try:
        out["kind"] = "url_sets"
        out["tmdb_id"] = int(parts[1])
        rest = " ".join(parts[2:]).strip()
        out["share_urls"] = _extract_bind_share_url(rest, parts[2])
        out["telegra_urls"] = []
        out["offline_urls"] = []
        out["http_other_urls"] = []
    except Exception:
        biz.detail(
            "ℹ️ 绑定命令解析失败：无法完整解析 /bind 命令参数。可能原因：TMDB ID 格式错误或参数不完整。影响：将提示用户重新输入",
            exc_info=True,
        )
        out["kind"] = "share_need_tmdb"
    return out


def _add_search_season_hint(out: Dict[str, Any], *, cmd: str, cmd0: str, text: str) -> None:
    if cmd not in ("s",):
        return
    try:
        q = text[len(cmd0) :].strip()
        _title, _year, season = parse_title_year_from_filename(q)
        if season is not None:
            out["season"] = int(season)
    except Exception:
        biz.detail(
            "ℹ️ 搜索命令季数解析失败：无法从查询字符串中提取季数信息。可能原因：文件名格式不符合预期。影响：将不预设季数，用户可手动选择",
            exc_info=True,
        )


def parse_command(text: str) -> Optional[Dict[str, Any]]:
    """Parse a leading slash-command. Returns a dict or None."""
    t = (text or "").strip()
    if not t.startswith("/"):
        return None
    cmd0 = _command_token(t)
    if cmd0.lower() == "/bind":
        return _parse_bind_command(t)
    if cmd0 in ("/115login", "/login115", "/115qr"):
        return {"kind": "cloud115_qrcode_login"}
    if not cmd0.startswith("/"):
        return None
    cmd = cmd0.lstrip("/").lower()
    if cmd not in KNOWN_COMMANDS:
        return None
    out = {"kind": "cmd", "cmd": cmd, "args": t.split()[1:]}
    _add_search_season_hint(out, cmd=cmd, cmd0=cmd0, text=t)
    return out
