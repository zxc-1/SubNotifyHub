from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Files that previously interpolated a raw exception object into a user-facing
# Telegram message (❌/⚠️ 失败：{e}). M6 requires these to be redacted: users get
# a generic actionable message; the exception detail only goes to logs.
_TARGET_FILES = [
    "tg_bot/features/cloud115/queue.py",
    "tg_bot/features/cloud115/qr_login.py",
    "tg_bot/features/cloud115/dir_browser.py",
    "tg_bot/features/crawler/handlers.py",
    "tg_bot/features/mediahelp/handlers.py",
    "tg_bot/features/http_other/http_other_usecase.py",
]

# A user-facing send/answer/edit call whose text f-string directly contains a
# bare exception variable ({e} / {exc} / {e2}) right after a failure marker.
_LEAK_RE = re.compile(
    r"tg_(?:send_message|answer_callback|edit_message[a-z_]*)\([^\n]*"
    r"f\"[^\"]*(?:失败|错误)[^\"]*\{(?:e|exc|err|e2)\}"
)


def test_user_error_helper_redacts_exception() -> None:
    from tg_bot.common.outmsg import user_error_text

    e = RuntimeError("mysql://user:pass@10.0.0.1:3306 connection refused")
    msg = user_error_text("获取离线任务", e)

    assert "获取离线任务" in msg
    assert "失败" in msg
    # The raw exception string / internal detail must NOT leak to the user.
    assert "mysql://" not in msg
    assert "10.0.0.1" not in msg
    assert "connection refused" not in msg
    # Should tell the user it was logged / to retry (actionable).
    assert ("已记录日志" in msg) or ("稍后重试" in msg)


def test_no_raw_exception_in_user_messages() -> None:
    offenders: list[str] = []
    for rel in _TARGET_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for m in _LEAK_RE.finditer(text):
            line_no = text[: m.start()].count("\n") + 1
            offenders.append(f"{rel}:{line_no}")
    assert not offenders, f"user-facing messages still interpolate raw exceptions: {offenders}"
