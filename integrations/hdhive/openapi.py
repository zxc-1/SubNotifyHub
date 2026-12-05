"""The observed HDHive OpenAPI contract, restricted to verified origins."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from integrations.hdhive.urls import API_HOSTS

_MAX_RESPONSE_BYTES = 1_048_576
_SLUG = re.compile(r"[A-Za-z0-9_-]{1,160}\Z")
_SCOPE = "query unlock vip meta"
_SCOPES = frozenset(_SCOPE.split())


@dataclass(frozen=True, slots=True)
class HDHiveApplication:
    base_url: str
    client_id: str
    app_secret: str = field(repr=False)
    redirect_uri: str


@dataclass(frozen=True, slots=True)
class OAuthToken:
    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    expires_in: int
    scopes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OAuthIdentity:
    account_id: str = field(repr=False)
    nickname: str = field(repr=False)


def valid_slug(slug: str) -> bool:
    return _SLUG.fullmatch(slug) is not None


def _protocol_error() -> MediaWorkflowError:
    return MediaWorkflowError("SEARCH_SCHEMA_UNSUPPORTED", "HDHive OpenAPI returned an unexpected response")


def _origin(base_url: str) -> str | None:
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if parsed.scheme != "https" or host not in API_HOSTS or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        return None
    return f"https://{host}"


def _token(data: object) -> OAuthToken:
    if not isinstance(data, dict):
        raise _protocol_error()
    access, refresh, expires = data.get("access_token"), data.get("refresh_token"), data.get("expires_in")
    if not isinstance(access, str) or not access or (refresh is not None and not isinstance(refresh, str)) or type(expires) is not int or expires <= 0:
        raise _protocol_error()
    if str(data.get("token_type", "")).casefold() != "bearer":
        raise _protocol_error()
    raw_scope = data.get("scope")
    scopes = raw_scope.split() if isinstance(raw_scope, str) else data.get("scopes") or []
    if not isinstance(scopes, list) or any(not isinstance(scope, str) for scope in scopes):
        raise _protocol_error()
    return OAuthToken(access, refresh or None, expires, tuple(scope for scope in scopes if scope in _SCOPES))


class HDHiveOpenAPI:
    def __init__(
        self,
        *,
        verified_base_urls: tuple[str, ...] = (),
        request: Callable[..., Awaitable[httpx.Response]] | None = None,
        timeout: float = 15,
    ) -> None:
        self._verified = frozenset(origin for url in verified_base_urls if (origin := _origin(url)))
        self._request = request or self._send
        self.timeout = timeout

    def verified(self, base_url: str) -> bool:
        return _origin(base_url) in self._verified

    def _base(self, app: HDHiveApplication) -> str:
        if not self.verified(app.base_url):
            raise MediaWorkflowError("SEARCH_PROTOCOL_UNVERIFIED", "HDHive OpenAPI has not been verified for this origin")
        return app.base_url.rstrip("/")

    def authorization_url(self, app: HDHiveApplication, state: str) -> str:
        return (
            self._base(app)
            + "/openapi/authorize?"
            + urlencode(
                {"client_id": app.client_id, "redirect_uri": app.redirect_uri, "scope": _SCOPE, "state": state},
            )
        )

    async def _send(self, method: str, url: str, *, headers: dict, json: dict | None = None) -> httpx.Response:
        async with httpx.AsyncClient(timeout=self.timeout, trust_env=False, follow_redirects=False) as client:
            async with client.stream(method, url, headers=headers, json=json) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > _MAX_RESPONSE_BYTES:
                        raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "HDHive OpenAPI response exceeds budget")
                return httpx.Response(response.status_code, content=bytes(body), headers=response.headers)

    async def _call(self, method: str, app: HDHiveApplication, path: str, *, token: str | None = None, body=None) -> dict:
        base = self._base(app)
        headers = {"X-API-Key": app.app_secret, "Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            async with asyncio.timeout(self.timeout):
                response = await self._request(method, base + path, headers=headers, json=body)
        except (TimeoutError, httpx.HTTPError, OSError):
            raise MediaWorkflowError("UPSTREAM_OUTCOME_UNKNOWN", "HDHive OpenAPI response is unavailable") from None
        if response.status_code in {401, 403}:
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive authorization was rejected")
        if response.status_code == 429:
            raise MediaWorkflowError("PROVIDER_RATE_LIMITED", "HDHive API rate limit was reached", retryable=True)
        if response.status_code != 200:
            raise MediaWorkflowError("UPSTREAM_ERROR", "HDHive OpenAPI returned an unsuccessful response")
        try:
            value = response.json()
        except ValueError:
            raise _protocol_error() from None
        if not isinstance(value, dict) or type(value.get("success")) is not bool:
            raise _protocol_error()
        if not value["success"]:
            if value.get("code") in {"OPENAPI_REAUTH_REQUIRED", "OPENAPI_USER_REQUIRED", "OPENAPI_REFRESH_REQUIRED"}:
                raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive authorization is unavailable")
            raise MediaWorkflowError("UPSTREAM_ERROR", "HDHive rejected the request")
        return value

    async def exchange(self, app: HDHiveApplication, code: str) -> OAuthToken:
        payload = await self._call(
            "POST",
            app,
            "/api/public/openapi/oauth/token",
            body={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": app.redirect_uri,
            },
        )
        return _token(payload.get("data"))

    async def refresh(self, app: HDHiveApplication, refresh_token: str) -> OAuthToken:
        payload = await self._call("POST", app, "/api/public/openapi/oauth/refresh", body={"refresh_token": refresh_token})
        return _token(payload.get("data"))

    async def identity(self, app: HDHiveApplication, access_token: str) -> OAuthIdentity:
        payload = (await self._call("GET", app, "/api/open/me", token=access_token)).get("data")
        if not isinstance(payload, dict):
            raise _protocol_error()
        account = payload.get("id")
        if type(account) is not int or account <= 0:
            raise _protocol_error()
        return OAuthIdentity(str(account), str(payload.get("nickname") or ""))

    async def resources(self, app: HDHiveApplication, token: str, media_type: str, tmdb_id: int) -> tuple[list[dict], bool]:
        if media_type not in {"movie", "tv"} or type(tmdb_id) is not int or tmdb_id <= 0:
            raise MediaWorkflowError("VALIDATION_ERROR", "Invalid media identity for HDHive")
        payload = await self._call("GET", app, f"/api/open/resources/{media_type}/{tmdb_id}", token=token)
        rows, meta = payload.get("data"), payload.get("meta")
        total = meta.get("total") if isinstance(meta, dict) else None
        if rows is None and total == 0:
            return [], True
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("slug"), str) or not valid_slug(row["slug"]) for row in rows):
            raise _protocol_error()
        return rows, type(total) is int and total == len(rows)

    async def detail(self, app: HDHiveApplication, token: str, slug: str) -> dict:
        if not valid_slug(slug):
            raise MediaWorkflowError("VALIDATION_ERROR", "Invalid HDHive resource identity")
        data = (await self._call("GET", app, f"/api/open/shares/{slug}", token=token)).get("data")
        if not isinstance(data, dict) or data.get("slug") != slug:
            raise _protocol_error()
        return data

    async def unlock(self, app: HDHiveApplication, token: str, slug: str) -> dict:
        if not valid_slug(slug):
            raise MediaWorkflowError("VALIDATION_ERROR", "Invalid HDHive resource identity")
        data = (await self._call("POST", app, "/api/open/resources/unlock", token=token, body={"slug": slug})).get("data")
        if not isinstance(data, dict):
            raise _protocol_error()
        if isinstance(data.get("items"), list):
            items = [item for item in data["items"] if isinstance(item, dict) and item.get("slug") == slug and item.get("success") is True]
            if len(items) != 1:
                raise _protocol_error()
            return items[0]
        if data.get("slug") != slug:
            raise _protocol_error()
        return data
