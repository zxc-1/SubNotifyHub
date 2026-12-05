"""Share links of the account-bound clouds (Quark, UC, Cloud189) read into receive credentials."""

import re
from urllib.parse import parse_qs, urlsplit

from .errors import MediaWorkflowError

_HOSTS = {"pan.quark.cn": "quark", "drive.uc.cn": "uc"}


def cloud189_share_credential(url, password=None):
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"https", "http"} or parsed.hostname != "cloud.189.cn" or parsed.username is not None or parsed.port not in (None, 443, 80):
            raise ValueError
        query = parse_qs(parsed.query)
        match = re.fullmatch(r"/t/([A-Za-z0-9]{8,32})/?", parsed.path)
        code = match[1] if match else (query.get("code") or [""])[0] if parsed.path == "/web/share" else ""
        if not re.fullmatch(r"[A-Za-z0-9]{8,32}", code):
            raise ValueError
        access = password or (query.get("accessCode") or [""])[0]
        if access and not re.fullmatch(r"[A-Za-z0-9]{1,32}", access):
            raise ValueError
        return {"provider": "cloud189", "share_code": code, "password": access}
    except ValueError:
        raise MediaWorkflowError("VALIDATION_ERROR", "天翼云分享链接或访问码无效") from None


def account_share_credential(url, password):
    """Return None for links of other clouds, so callers can fall back to the 115 parser."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if host not in {*_HOSTS, "cloud.189.cn"}:
            return None
        if parsed.scheme not in {"https", "http"} or parsed.username is not None or parsed.port not in {None, 80, 443}:
            raise ValueError
        if host == "cloud.189.cn":
            return cloud189_share_credential(url, password)
        matched = re.fullmatch(r"/s/([a-zA-Z0-9_-]{1,128})/?", parsed.path)
        embedded = parse_qs(parsed.query).get("pwd", [])
        if matched is None or len(embedded) > 1 or password is not None and embedded and password != embedded[0]:
            raise ValueError
        return {"provider": _HOSTS[host], "share_code": matched[1], "password": password or (embedded[0] if embedded else "")}
    except ValueError:
        raise MediaWorkflowError("VALIDATION_ERROR", "网盘分享地址或访问码无效") from None
