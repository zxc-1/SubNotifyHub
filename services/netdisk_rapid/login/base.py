from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx

LoginStatus = Literal["pending", "scanned", "authorized", "expired", "failed", "cancelled"]


@dataclass(frozen=True, slots=True)
class LoginChallenge:
    """One QR login attempt as returned by a provider adapter.

    ``qr_content`` is encoded server-side into an SVG; ``qr_png`` is used when the
    provider hands out its own QR image. ``state`` stays on the server only.
    """

    qr_content: str | None = None
    qr_png: bytes | None = None
    state: dict[str, Any] = field(default_factory=dict)
    ttl_seconds: int = 120


@dataclass(frozen=True, slots=True)
class LoginPollResult:
    status: LoginStatus
    message: str | None = None
    values: dict[str, str] = field(default_factory=dict)


class LoginAdapter(Protocol):
    provider_id: str
    method: str
    label: str
    # Credential fields this login produces. On success every owned field is
    # written (absent ones explicitly cleared) so tokens of a previous account
    # never survive; user-entered fields such as temp_dir_id are left untouched.
    owned_fields: tuple[str, ...]

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge: ...

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult: ...


__all__ = ["LoginAdapter", "LoginChallenge", "LoginPollResult", "LoginStatus"]
