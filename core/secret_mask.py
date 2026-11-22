from __future__ import annotations

import re
from collections.abc import Mapping, Sequence, Set
from typing import Any

# 名字本身就是密钥的参数（Emby 的 api_key / X-Emby-Token、OAuth 的 access_token 等）：查询串里和「名字=值」形式的日志字段都脱敏。
_SECRET_PARAM_RE = re.compile(r"(?i)((?:^|(?<=[?&\s]))(?:api_key|apikey|x-emby-token|access_token|api_token|password)=)[^&#\s\"'<>]+")
# token / sign 太泛（回调 token、分页 token 不是密钥），只在 URL 查询串里处理。
_SECRET_QUERY_RE = re.compile(r"(?i)([?&]token=)[^&#\s\"'<>]+")
# Telegram Bot API 地址里的 bot token：/bot<数字>:<令牌>/
_TELEGRAM_BOT_TOKEN_RE = re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+")


def mask_sensitive(value: Any, show_chars: int = 4) -> str:
    """Mask sensitive values, showing only first and last N characters.

    Examples:
      - long:  "abcd....wxyz" -> "abcd****wxyz"
      - short: length <= 8 -> "****"
      - empty -> ""
    """
    if value is None:
        return ""
    if isinstance(value, Mapping | Sequence | Set) and not isinstance(value, str | bytes | bytearray):
        return "****"
    # Trim leading/trailing whitespace so callers don't accidentally leak
    # formatting spaces in masked values. Treat whitespace-only as empty.
    s = str(value).strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    n = max(1, int(show_chars or 4))
    if len(s) <= n * 2:
        return s[:1] + "****"
    return f"{s[:n]}****{s[-n:]}"


def mask_fully(value: Any) -> str:
    """整串遮挡（账号密码用）：已设置返回 "****"，未设置或只有空白返回 ""，不透露任何字符和长度。"""
    if value is None or not str(value).strip():
        return ""
    return "****"


def redact_secrets_in_text(text: str) -> str:
    """把文字里 URL 查询串中的密钥值换成 ``***``（参数名保留），Telegram bot 地址里的 token 同样处理。"""
    if not text:
        return text
    redacted = _SECRET_QUERY_RE.sub(r"\1***", _SECRET_PARAM_RE.sub(r"\1***", text))
    return _TELEGRAM_BOT_TOKEN_RE.sub(r"\1***", redacted)
