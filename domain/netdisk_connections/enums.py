from __future__ import annotations

from enum import StrEnum


class AccountStatus(StrEnum):
    CONNECTED = "connected"
    DEGRADED = "degraded"
    EXPIRED = "expired"
    REVOKED = "revoked"
    DISABLED = "disabled"


class AuthSessionStatus(StrEnum):
    PENDING = "pending"
    AWAITING_USER = "awaiting_user"
    AUTHORIZED = "authorized"
    FAILED = "failed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class AuthMethod(StrEnum):
    OAUTH_PKCE = "oauth_pkce"
    QR = "qr"
    COOKIE = "cookie"
    REFRESH_TOKEN = "refresh_token"
    MANUAL_TOKEN = "manual_token"
    API_CREDENTIAL = "api_credential"
    DEVICE_CODE = "device_code"


class RouteMode(StrEnum):
    OPENLIST_LEGACY = "openlist_legacy"
    NATIVE_SHADOW = "native_shadow"
    NATIVE_PREFERRED = "native_preferred"
    NATIVE_ONLY = "native_only"
