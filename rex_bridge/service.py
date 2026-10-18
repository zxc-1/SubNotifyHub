from __future__ import annotations

from collections.abc import Callable

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from forward_bridge import routes as canonical

from .auth import RexBinding, RexSessions, active_username, current_binding, session_ttl
from .models import RexSubscribePayload, parse_media_id
from .presenters import read_forward, rex_reply, subscription_item


class RexService:
    def __init__(
        self,
        sessions: RexSessions | None = None,
        *,
        binding: Callable[[], RexBinding] = current_binding,
        runtime_username: Callable[[], str] = active_username,
    ):
        self.sessions = sessions if sessions is not None else RexSessions()
        self.binding = binding
        self.runtime_username = runtime_username

    async def authenticate(self, authorization: str | None) -> RexBinding:
        parts = (authorization or "").split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise HTTPException(401, "Rex Bearer session required", headers={"WWW-Authenticate": "Bearer"})
        binding = self.binding()
        principal = await self.sessions.authenticate(parts[1], binding)
        if self.runtime_username() != binding.username:
            raise HTTPException(401, "Rex upstream account changed or requires login", headers={"WWW-Authenticate": "Bearer"})
        return principal

    async def login(self, request: Request) -> JSONResponse:
        form = await request.form()
        username, password = form.get("username"), form.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password.strip():
            raise HTTPException(422, "username and password are required")
        binding = self.binding()
        if username.strip() != binding.username:
            raise HTTPException(401, "invalid credentials")
        ttl = session_ttl()
        result = read_forward(await canonical.handle_login_access_token(request))
        if not result.ok:
            return rex_reply(result)
        if self.binding() != binding or self.runtime_username() != binding.username:
            raise HTTPException(503, "Rex upstream binding changed during login")
        token = await self.sessions.issue(binding, ttl_sec=ttl)
        return JSONResponse(
            {"access_token": token, "token_type": "bearer", "success": True, "expires_in": ttl},
            status_code=result.status_code,
        )

    async def list_subscriptions(self, principal: RexBinding, username: str, refresh: bool = False) -> JSONResponse:
        if username.strip() != principal.username:
            raise HTTPException(403, "subscription username does not match session")
        result = read_forward(await canonical.handle_forward_user_subscribe_list(principal.username, refresh=refresh))
        if not result.ok:
            return rex_reply(result)
        data = result.body.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise HTTPException(502, "invalid canonical subscription list")
        snapshot = canonical.get_subscriptions_snapshot()
        items = []
        try:
            for row in data["items"]:
                tid = row["tmdb_id"]
                fields = dict(snapshot.get(int(tid)) or {})
                fields.update(row)
                items.append(subscription_item(tid, fields))
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(502, "invalid canonical subscription item") from exc
        return rex_reply(result, data=items)

    @staticmethod
    def _media_id(mediaid: str) -> int:
        try:
            return parse_media_id(mediaid)
        except ValueError as exc:
            raise HTTPException(422, "mediaid must be tmdb:<positive integer>") from exc

    async def status(self, mediaid: str, season: int | None = None, refresh: bool = False) -> JSONResponse:
        tid = self._media_id(mediaid)
        result = read_forward(await canonical.handle_forward_subscribe_status(f"tmdb:{tid}", season=season, refresh=refresh))
        if not result.ok:
            return rex_reply(result)
        data = result.body.get("data")
        if not isinstance(data, dict) or type(data.get("subscribed")) is not bool:
            raise HTTPException(502, "invalid canonical subscription status")
        item = None
        if data["subscribed"]:
            fields = dict(canonical.get_sub_entry(tid) or {})
            fields.update({key: data[key] for key in ("name",) if data.get(key)})
            item = subscription_item(tid, fields)
        return rex_reply(result, data=item, meta={"status": data.get("status"), "season": season})

    async def subscribe(self, payload: RexSubscribePayload) -> JSONResponse:
        return rex_reply(read_forward(await canonical.handle_forward_subscribe(payload.to_forward())))

    async def unsubscribe(self, mediaid: str, season: int | None = None) -> JSONResponse:
        tid = self._media_id(mediaid)
        return rex_reply(read_forward(await canonical.handle_forward_unsubscribe_by_mediaid(f"tmdb:{tid}", season=season)))
