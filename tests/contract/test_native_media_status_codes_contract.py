"""On /api/media only a missing or expired administrator session answers 401.

The frontend treats every 401 as a lost admin login and signs out, so a rejected Telegram login code, a revoked
upstream session or a stale 115/Emby credential must use another status (API spec section 8).
"""

import re
from pathlib import Path

from admin.media_workflows_http import media_status

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("admin", "api", "application", "domain", "integrations", "services")
# Error codes raised as string literals by the native media workflow and its adapters.
RAISED = re.compile(r"\b(?:MediaWorkflowError|TelegramFailure|_media_error)\(\s*\"([A-Z][A-Z0-9_]+)\"")
UPSTREAM_CREDENTIAL_CODES = {
    "TELEGRAM_LOGIN_INVALID",
    "TELEGRAM_SESSION_REVOKED",
    "TELEGRAM_CODE_INVALID",
    "TELEGRAM_PASSWORD_INVALID",
    "TELEGRAM_API_CREDENTIAL_INVALID",
    "CREDENTIAL_UNAVAILABLE",
    "SEARCH_AUTH_REQUIRED",
    "SEARCH_CREDENTIAL_INVALID",
    "ACCOUNT_IDENTITY_CHANGED",
    "EMBY_UNCONFIGURED",
    "UPSTREAM_ERROR",
}


def _raised_codes() -> set[str]:
    codes = set()
    for top in SOURCES:
        for path in (ROOT / top).rglob("*.py"):
            if "__pycache__" not in path.parts:
                codes.update(RAISED.findall(path.read_text(encoding="utf-8")))
    return codes


def test_no_media_error_code_answers_401():
    codes = _raised_codes()
    assert {"CREDENTIAL_UNAVAILABLE", "TELEGRAM_SESSION_REVOKED", "REVISION_CONFLICT"} <= codes, "the scan did not reach the media workflow sources"
    assert sorted(code for code in codes | UPSTREAM_CREDENTIAL_CODES if media_status(code) == 401) == []


def test_telegram_login_failures_answer_like_the_expired_challenge():
    # Same row of the error table: the admin starts a new login challenge in the current admin session.
    assert media_status("TELEGRAM_LOGIN_INVALID") == media_status("TELEGRAM_CHALLENGE_EXPIRED") == 409
