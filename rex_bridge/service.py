from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from application.usecases.subscription_entrypoints import native_selected
from forward_bridge import routes as canonical
from forward_bridge.login_guard import client_key, get_login_guard, rate_limited_response
from forward_bridge.native_auth import native_bridge_auth
from forward_bridge.notify_ctx import defer_login_success_notifications, get_notify_ctx, reset_notify_ctx, set_notify_ctx

from .auth import RexBinding, RexSessions, active_username, current_binding, session_auto_renew, session_ttl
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

    async def start(self) -> None:
        await self.sessions.select_backend("native" if native_selected() else "mediahelp")

    async def _canonical_call(self, handler: Callable[..., Awaitable[Any]], *args: Any, principal: RexBinding | None = None, **kwargs: Any) -> Any:
        context = {**get_notify_ctx(), "source_tag": "Rex 客户端", "login_via": "rex"}
        if principal is not None:
            if (principal.backend == "native") != native_selected():
                raise HTTPException(401, "Rex subscription backend changed", headers={"WWW-Authenticate": "Bearer"})
            if principal.backend == "native":
                context["native_actor"] = principal.username
        marker = set_notify_ctx(context)
        try:
            return await handler(*args, **kwargs)
        finally:
            reset_notify_ctx(marker)

    async def authenticate(self, authorization: str | None) -> RexBinding:
        parts = (authorization or "").split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise HTTPException(401, "Rex Bearer session required", headers={"WWW-Authenticate": "Bearer"})
        await self.start()
        try:
            binding = self.binding()
        except HTTPException as exc:
            if native_selected() and exc.status_code == 403:
                raise HTTPException(401, "Rex administrator credentials changed", headers={"WWW-Authenticate": "Bearer"}) from None
            raise
        if binding.backend != "native" and self.runtime_username() != binding.username:
            raise HTTPException(401, "Rex upstream account changed or requires login", headers={"WWW-Authenticate": "Bearer"})
        renew_ttl = session_ttl() if session_auto_renew() else None
        return await self.sessions.authenticate(parts[1], binding, renew_ttl_sec=renew_ttl)

    async def login(self, request: Request) -> JSONResponse:
        form = await request.form()
        username, password = form.get("username"), form.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password.strip():
            raise HTTPException(422, "username and password are required")
        if native_selected():
            await self.start()
            try:
                record = await native_bridge_auth.login(username, password, source_ip=client_key(request), client_name="Rex")
            except HTTPException as exc:
                if exc.status_code != 429:
                    raise
                # 和走 MediaHelp 时同一个限流回复
                return rex_reply(read_forward(rate_limited_response(int((exc.headers or {}).get("Retry-After", "1")))))
            binding = self.binding()
            if binding.backend != "native" or (binding.username, binding.base, binding.session_version) != (
                record["username"],
                record["backend_instance_id"],
                record["session_version"],
            ):
                raise HTTPException(503, "Rex native binding changed during login")
            ttl = session_ttl()
            token = await self.sessions.issue(binding, ttl_sec=ttl)
            return JSONResponse({"access_token": token, "token_type": "bearer", "success": True, "expires_in": ttl})
        # 锁住的来源不管提交什么用户名都是 429，探不出绑定的账号。
        key = client_key(request)
        retry = get_login_guard().retry_after(key)
        if retry:
            return rex_reply(read_forward(rate_limited_response(retry)))
        binding = self.binding()
        ttl = session_ttl()
        # 用户名不对也照样请求 MediaHelp：canonical 只保存绑定账号的登录结果，用户名不对回和密码错同一个 401，
        # 状态码和耗时都跟用户名对不对无关。Cache refresh can also reauthenticate upstream before the Rex session exists.
        with defer_login_success_notifications():
            result = read_forward(
                await self._canonical_call(canonical.handle_login_access_token, request, notify_success=False, bound_username=binding.username)
            )
        if not result.ok:
            return rex_reply(result)
        if self.binding() != binding or self.runtime_username() != binding.username:
            raise HTTPException(503, "Rex upstream binding changed during login")
        await self.start()
        token = await self.sessions.issue(binding, ttl_sec=ttl)
        try:
            await self._canonical_call(canonical.notify_mediahelp, "mediahelp_login_success", {"username": binding.username})
        except Exception as exc:
            canonical.biz.warn_once("Rex 登录成功通知发送失败：请检查通知队列。", reason=type(exc).__name__)
        return JSONResponse(
            {"access_token": token, "token_type": "bearer", "success": True, "expires_in": ttl},
            status_code=result.status_code,
        )

    async def list_subscriptions(self, principal: RexBinding, username: str, refresh: bool = False) -> JSONResponse:
        if username.strip() != principal.username:
            raise HTTPException(403, "subscription username does not match session")
        result = read_forward(
            await self._canonical_call(canonical.handle_forward_user_subscribe_list, principal.username, refresh=refresh, principal=principal)
        )
        if not result.ok:
            return rex_reply(result)
        data = result.body.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise HTTPException(502, "invalid canonical subscription list")
        items = []
        try:
            for row in data["items"]:
                tid = row["tmdb_id"]
                fields = {} if principal.backend == "native" else dict(canonical.get_sub_entry(int(tid), str(row.get("media_type") or "")) or {})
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

    async def status(
        self,
        mediaid: str,
        season: int | None = None,
        refresh: bool = False,
        *,
        principal: RexBinding | None = None,
    ) -> JSONResponse:
        tid = self._media_id(mediaid)
        result = read_forward(
            await self._canonical_call(canonical.handle_forward_subscribe_status, f"tmdb:{tid}", season=season, refresh=refresh, principal=principal)
        )
        if not result.ok:
            return rex_reply(result)
        data = result.body.get("data")
        if not isinstance(data, dict) or type(data.get("subscribed")) is not bool:
            raise HTTPException(502, "invalid canonical subscription status")
        item = None
        if data["subscribed"]:
            fields = dict(data) if principal is not None and principal.backend == "native" else dict(canonical.get_sub_entry(tid) or {})
            fields.update({key: data[key] for key in ("name",) if data.get(key)})
            item = subscription_item(tid, fields)
        return rex_reply(result, data=item, meta={"status": data.get("status"), "season": season})

    async def subscribe(self, payload: RexSubscribePayload, *, principal: RexBinding | None = None) -> JSONResponse:
        return rex_reply(read_forward(await self._canonical_call(canonical.handle_forward_subscribe, payload.to_forward(), principal=principal)))

    async def unsubscribe(self, mediaid: str, season: int | None = None, *, principal: RexBinding | None = None) -> JSONResponse:
        tid = self._media_id(mediaid)
        result = await self._canonical_call(canonical.handle_forward_unsubscribe_by_mediaid, f"tmdb:{tid}", season=season, principal=principal)
        return rex_reply(read_forward(result))
