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
    "chatid",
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


def parse_command(text: str) -> Optional[Dict[str, Any]]:
    """Parse a leading slash-command. Returns a dict or None."""
    t = (text or "").strip()
    if not t.startswith("/"):
        return None
    try:
        cmd0 = (t.split()[0] if t else "").strip().split("@", 1)[0]
    except Exception:
        biz.detail(
            "ℹ️ 命令解析失败：无法从文本中提取命令名称。可能原因：文本格式异常或包含特殊字符。影响：将使用原始文本作为命令",
            exc_info=True,
        )
        cmd0 = t
    # Special: /bind <tmdb_id> <url|token>
    if t.startswith("/bind"):
        parts = t.split()
        out: Dict[str, Any] = {}
        if len(parts) >= 3:
            try:
                out["kind"] = "url_sets"
                out["tmdb_id"] = int(parts[1])
                rest = " ".join(parts[2:]).strip()
                share_urls = []
                try:
                    share_urls = _extract_valid_share_urls(rest)
                except Exception:
                    biz.detail(
                        "ℹ️ 分享链接提取失败：无法从绑定命令中解析分享链接。可能原因：链接格式不正确或包含特殊字符。影响：将使用原始文本作为链接",
                        exc_info=True,
                    )
                    share_urls = []
                if share_urls:
                    out["share_urls"] = [share_urls[0]]
                else:
                    out["share_urls"] = [_clean_share_url(parts[2])]
                out["telegra_urls"] = []
                out["offline_urls"] = []
                out["http_other_urls"] = []
            except Exception:
                biz.detail(
                    "ℹ️ 绑定命令解析失败：无法完整解析 /bind 命令参数。可能原因：TMDB ID 格式错误或参数不完整。影响：将提示用户重新输入",
                    exc_info=True,
                )
                out["kind"] = "share_need_tmdb"
        else:
            out["kind"] = "share_need_tmdb"
        return out
    # Cloud115 QR login alias
    if cmd0 in ("/115login", "/login115", "/115qr"):
        return {"kind": "cloud115_qrcode_login"}
    if not cmd0.startswith("/"):
        return None
    cmd = cmd0.lstrip("/").lower()
    if cmd not in KNOWN_COMMANDS:
        return None
    out = {"kind": "cmd", "cmd": cmd, "args": t.split()[1:]}
    # For /s, try to pre-parse season hints from the query string.
    try:
        if cmd in ("s",):
            q = t[len(cmd0) :].strip()
            _title, _year, _season = parse_title_year_from_filename(q)
            if _season is not None:
                out["season"] = int(_season)
    except Exception:
        biz.detail(
            "ℹ️ 搜索命令季数解析失败：无法从查询字符串中提取季数信息。可能原因：文件名格式不符合预期。影响：将不预设季数，用户可手动选择",
            exc_info=True,
        )
        pass
    return out
