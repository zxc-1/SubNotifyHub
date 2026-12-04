"""Identity and revision references for the existing 115 credential channel."""

from hashlib import sha256
from hmac import compare_digest

from domain.media_workflows.errors import MediaWorkflowError
from ports.settings_provider import get_settings

CREDENTIAL_SOURCE = "settings:CLOUD115_COOKIE"


def read_cloud115_cookie() -> str:
    return str(getattr(get_settings(), "CLOUD115_COOKIE", "") or "").strip()


def credential_ref(cookie: str, *, source: str = CREDENTIAL_SOURCE) -> str:
    return f"{source}:{sha256(cookie.encode()).hexdigest()}"


def principal_digest(user_id: str) -> str:
    return sha256(f"pan115:user:{user_id}".encode()).hexdigest()


def assert_same_principal(expected: str, observed: str) -> None:
    if not compare_digest(expected, observed):
        raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "115 账号与绑定身份不一致")
