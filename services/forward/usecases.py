from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from application.usecases.subscription_entrypoints import native_selected, native_status
from core.logging import get_biz_logger_adapter
from core.logging.best_effort import best_effort_log
from core.secret_mask import mask_sensitive
from ports.settings_provider import get_settings

logger = get_biz_logger_adapter("emby_notifier.services.forward")

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


def _coerce_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    try:
        text = str(value).strip().lower()
    except (AttributeError, TypeError, ValueError):
        return default
    if not text:
        return default
    if text in _TRUE_VALUES:
        return True
    if text in _FALSE_VALUES:
        return False
    return bool(value) if not isinstance(value, str) else False


@dataclass
class ForwardConfig:
    enabled: bool
    sub_cache_ttl: int
    debug: bool
    season_filter: bool
    allow_public_notify: bool
    token: str
    allow_no_token: bool
    mediahelp_base: str
    mediahelp_username: str
    mediahelp_password_masked: str


@dataclass
class ForwardStatus:
    bridge_ok: bool
    mh_connected: bool
    token_expires: Optional[Any]
    cached_subs: int
    backend: str = "mediahelp"
    backend_ready: bool | None = None
    backend_instance_id: str | None = None
    backend_reason: str | None = None


class ForwardUsecase:
    def get_config(self) -> ForwardConfig:
        s = get_settings()

        def get_str(attr: str, default: str = "") -> str:
            try:
                return str(getattr(s, attr, default) or default)
            except (AttributeError, TypeError):
                return default

        def get_int(attr: str, default: int = 0) -> int:
            try:
                raw = getattr(s, attr, default)
                if raw is None or raw == "":
                    return default
                return int(raw)
            except (AttributeError, TypeError, ValueError):
                return default

        def get_bool(attr: str, default: bool = False) -> bool:
            try:
                return _coerce_bool(getattr(s, attr, default), default=default)
            except (AttributeError, TypeError):
                return default

        pwd = get_str("MEDIAHELP_LOGIN_PASSWORD")
        return ForwardConfig(
            enabled=get_bool("FORWARD_BRIDGE_ENABLED", True),
            sub_cache_ttl=get_int("FORWARD_BRIDGE_SUB_CACHE_TTL", 600),
            debug=get_bool("FORWARD_BRIDGE_DEBUG"),
            season_filter=get_bool("ENABLE_SEASON_FILTER"),
            allow_public_notify=get_bool("FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY"),
            token=get_str("FORWARD_BRIDGE_TOKEN"),
            allow_no_token=get_bool("FORWARD_BRIDGE_ALLOW_NO_TOKEN", True),
            mediahelp_base=get_str("MEDIAHELP_BASE"),
            mediahelp_username=get_str("MEDIAHELP_LOGIN_USERNAME"),
            mediahelp_password_masked=mask_sensitive(pwd),
        )

    def get_status(self) -> ForwardStatus:  # noqa: C901  # modularity: ignore
        s = get_settings()
        if native_selected(s):
            state = native_status()
            return ForwardStatus(
                bridge_ok=_coerce_bool(getattr(s, "FORWARD_BRIDGE_ENABLED", True), default=True) and state["ready"],
                mh_connected=False,
                token_expires=None,
                cached_subs=0,
                backend="native",
                backend_ready=state["ready"],
                backend_instance_id=state["backend_instance_id"],
                backend_reason=state["reason"],
            )
        # Basic wiring status from settings
        enabled = True
        mediahelp_base = ""
        allow_no_token = True
        try:
            enabled = _coerce_bool(getattr(s, "FORWARD_BRIDGE_ENABLED", True), default=True)
            mediahelp_base = str(getattr(s, "MEDIAHELP_BASE", "") or "").strip()
            allow_no_token = _coerce_bool(getattr(s, "FORWARD_BRIDGE_ALLOW_NO_TOKEN", True), default=True)
        except (AttributeError, TypeError):
            best_effort_log(logger, "forward: bridge status check failed", component="forward")

        mh_connected = False
        token_expires = None
        try:
            from forward_bridge.http_client import have_token

            mh_connected = have_token()
            if mh_connected:
                try:
                    from forward_bridge.state import get_token_expiry

                    token_expires = get_token_expiry()
                except Exception:
                    token_expires = None
        except Exception:
            best_effort_log(logger, "forward: check mediahelp token failed", component="forward")

        cached_subs = 0
        try:
            from forward_bridge.sub_cache import get_cached_count

            cached_subs = int(get_cached_count() or 0)
        except Exception:
            best_effort_log(logger, "forward: get cached subs count failed", component="forward")

        # Derive bridge_ok for the admin status API:
        # - must be enabled and have a MediaHelp base URL
        # - if tokens are required, must be connected and (if expiry is known) not expired

        bridge_ok = bool(enabled and mediahelp_base)
        if bridge_ok:
            if not allow_no_token:
                bridge_ok = bool(mh_connected)
                # get_token_expiry 当前返回的是签发时间戳，不是真实过期时间。
                # 仅当拿到真正 datetime-like 值时，才参与 expiry 判断。
                if bridge_ok and token_expires is not None:
                    try:
                        exp = token_expires
                        if isinstance(exp, (int, float)):
                            exp = None
                        elif isinstance(exp, str):
                            exp = datetime.fromisoformat(exp)
                        if exp is not None and exp.tzinfo is None:
                            exp = exp.replace(tzinfo=timezone.utc)
                        if exp is not None:
                            bridge_ok = exp > datetime.now(timezone.utc)
                    except Exception:
                        # If parsing fails, be conservative: treat as not OK.
                        bridge_ok = False

        return ForwardStatus(
            bridge_ok=bool(bridge_ok),
            mh_connected=bool(mh_connected),
            token_expires=token_expires,
            cached_subs=int(cached_subs or 0),
        )


def get_forward_usecase() -> ForwardUsecase:
    return ForwardUsecase()
