"""Durable, actor-bound HDHive OAuth with one-use codes and token refresh."""

import asyncio
import hmac
import json
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from integrations.hdhive.openapi import HDHiveApplication, HDHiveOpenAPI, OAuthToken
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import Re0Config
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.secrets import SecretsStore

_PURPOSE = "search_credential"
_SLOT = "re0:account"
_CONFIG_OWNER = "search:re0"
_TTL = 600_000
_REFRESH_SKEW_MS = 30_000


@dataclass(slots=True)
class _Account:
    account_revision: int = 1
    account_generation: int = 0
    token_revision: int = 0
    state: str = "disconnected"
    active_challenge: str | None = None
    app_fingerprint: str | None = None
    account_key: str | None = None
    masked_identity: str | None = None
    reason: str | None = None
    scopes: tuple[str, ...] = ()
    expires_at_ms: int | None = None
    access_token: str | None = field(default=None, repr=False)
    refresh_token: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Re0Credentials:
    app: HDHiveApplication
    account_key: str
    generation: int
    scopes: tuple[str, ...]
    access_token: str = field(repr=False)


def _revision(current: int, expected: int) -> None:
    if current != expected:
        raise MediaWorkflowError("REVISION_CONFLICT", "HDHive OAuth revision changed", details={"current_revision": current})


def _challenge_ref(challenge_id: str) -> str:
    return f"re0:challenge:{challenge_id}"


class Re0AccountService:
    def __init__(
        self,
        db: Db,
        vault: MediaSecretVault,
        config: Callable[[], Awaitable[Re0Config]],
        api: HDHiveOpenAPI,
        *,
        clock=wall_time_ms,
    ) -> None:
        self.db, self.config, self.api, self.clock = db, config, api, clock
        self.vault = vault
        self.secrets = SecretsStore(db, vault)
        self.requests = IdempotencyStore(db, vault)
        self._lock = asyncio.Lock()

    async def _load(self, owner: str, tx: SqlTransaction) -> dict | None:
        row = await tx.fetchone(
            "SELECT secret_ref FROM mw_secrets WHERE owner_ref=? AND purpose=? AND (expires_at_ms IS NULL OR expires_at_ms>?)",
            (owner, _PURPOSE, self.clock()),
        )
        if row is None:
            return None
        return await self.secrets.get(row["secret_ref"], purpose=_PURPOSE, owner_ref=owner, now_ms=self.clock(), tx=tx)

    async def _delete(self, owner: str, tx: SqlTransaction) -> None:
        await tx.execute("DELETE FROM mw_secrets WHERE owner_ref=? AND purpose=?", (owner, _PURPOSE))

    async def _account(self, tx: SqlTransaction) -> _Account:
        return _Account(**(await self._load(_SLOT, tx) or {}))

    async def _save(self, account: _Account, tx: SqlTransaction) -> None:
        await self._delete(_SLOT, tx)
        await self.secrets.put(asdict(account), purpose=_PURPOSE, owner_ref=_SLOT, created_at_ms=self.clock(), tx=tx)

    async def _app(self, config: Re0Config, tx: SqlTransaction | None = None) -> tuple[HDHiveApplication, str]:
        if not config.credential_ref or not config.client_id or not config.redirect_uri:
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive application credentials are not configured")
        if not self.api.verified(config.base_url):
            raise MediaWorkflowError("SEARCH_PROTOCOL_UNVERIFIED", "HDHive OpenAPI is unverified for this host")
        payload = await self.secrets.get(
            config.credential_ref,
            purpose=_PURPOSE,
            owner_ref=_CONFIG_OWNER,
            now_ms=self.clock(),
            tx=tx,
        )
        secret = payload.get("app_secret")
        if not isinstance(secret, str) or not secret:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "HDHive application credential is unavailable")
        material = json.dumps([config.base_url.rstrip("/"), config.client_id, config.redirect_uri, config.credential_ref]).encode()
        return HDHiveApplication(config.base_url, config.client_id, secret, config.redirect_uri), self.vault.request_hmac(material)

    @staticmethod
    def _project(account: _Account, *, state: str | None = None, reason: str | None = None) -> dict:
        return {
            "state": state or account.state,
            "account_revision": account.account_revision,
            "account_generation": account.account_generation,
            "masked_identity": account.masked_identity,
            "scopes": list(account.scopes),
            "expires_at_ms": account.expires_at_ms,
            "reason": reason or account.reason,
        }

    async def status(self) -> dict:
        config = await self.config()
        async with self.db.transaction() as tx:
            return await self.status_in(tx, config)

    async def status_in(self, tx: SqlTransaction, config: Re0Config) -> dict:
        account = await self._account(tx)
        try:
            _, fingerprint = await self._app(config, tx)
        except MediaWorkflowError as exc:
            return self._project(
                account,
                state="unconfigured" if exc.code == "SEARCH_AUTH_REQUIRED" else "error",
                reason=exc.code,
            )
        if account.app_fingerprint and account.app_fingerprint != fingerprint:
            return self._project(account, state="reauth_required", reason="RE0_APPLICATION_CHANGED")
        if account.active_challenge and await self._load(_challenge_ref(account.active_challenge), tx):
            return self._project(account, state="authorizing")
        if account.state == "ready" and (account.expires_at_ms or 0) <= self.clock() and not account.refresh_token:
            return self._project(account, state="reauth_required", reason="SEARCH_AUTH_REQUIRED")
        return self._project(account)

    async def authorize(self, actor: str, key: str, revision: int) -> dict:
        async with self._lock:
            config = await self.config()
            app, fingerprint = await self._app(config)

            async def command(tx):
                account = await self._account(tx)
                _revision(account.account_revision, revision)
                if account.active_challenge:
                    previous = await self._load(_challenge_ref(account.active_challenge), tx)
                    if previous and previous["actor"] != actor:
                        raise MediaWorkflowError("RE0_CHALLENGE_BUSY", "Another administrator is authorizing HDHive")
                    await self._delete(_challenge_ref(account.active_challenge), tx)
                cid = f"re0ch_{uuid4().hex}"
                expires = self.clock() + _TTL
                await self.secrets.put(
                    {
                        "actor": actor,
                        "generation": account.account_generation,
                        "revision": 1,
                        "app": fingerprint,
                        "state": token_urlsafe(32),
                        "expires_at_ms": expires,
                    },
                    purpose=_PURPOSE,
                    owner_ref=_challenge_ref(cid),
                    created_at_ms=self.clock(),
                    expires_at_ms=expires,
                    tx=tx,
                )
                account.active_challenge = cid
                account.account_revision += 1
                await self._save(account, tx)
                return 202, {"challenge_id": cid}

            _, receipt = await self.requests.execute(actor, "re0.authorize", key, {"expected_revision": revision}, command)
            cid = receipt["challenge_id"]
            async with self.db.transaction() as tx:
                challenge = await self._load(_challenge_ref(cid), tx)
            if challenge is None or challenge["actor"] != actor or challenge["app"] != fingerprint:
                raise MediaWorkflowError("RE0_CHALLENGE_EXPIRED", "HDHive OAuth challenge has expired")
            return {
                "challenge_id": cid,
                "challenge_revision": challenge["revision"],
                "expires_at_ms": challenge["expires_at_ms"],
                "authorization_url": self.api.authorization_url(app, challenge["state"]),
            }

    async def confirm(self, actor: str, key: str, cid: str, revision: int, code: str, state: str) -> dict:
        async with self._lock:
            config = await self.config()
            app, fingerprint = await self._app(config)
            dispatch = False

            async def reserve(tx):
                nonlocal dispatch
                account = await self._account(tx)
                challenge = await self._load(_challenge_ref(cid), tx)
                if challenge is None or challenge["actor"] != actor:
                    raise MediaWorkflowError("NOT_FOUND", "HDHive OAuth challenge was not found")
                _revision(challenge["revision"], revision)
                if account.active_challenge != cid or challenge["generation"] != account.account_generation or fingerprint != challenge["app"]:
                    raise MediaWorkflowError("RE0_CHALLENGE_EXPIRED", "HDHive OAuth challenge is no longer current")
                if not hmac.compare_digest(state.encode(), challenge["state"].encode()):
                    raise MediaWorkflowError("VALIDATION_ERROR", "HDHive OAuth state did not match")
                await self._delete(_challenge_ref(cid), tx)
                account.active_challenge = None
                account.state = "reauth_required"
                account.reason = "RE0_EXCHANGE_OUTCOME_UNKNOWN"
                account.account_revision += 1
                account.access_token = account.refresh_token = None
                account.expires_at_ms = None
                await self._save(account, tx)
                dispatch = True
                return 200, {"challenge_id": cid}

            await self.requests.execute(
                actor,
                "re0.confirm",
                key,
                {"challenge_id": cid, "expected_revision": revision, "code": code, "state": state},
                reserve,
            )
            if not dispatch:
                return await self.status()
            try:
                token = await self.api.exchange(app, code)
                identity = await self.api.identity(app, token.access_token)
            except (MediaWorkflowError, TimeoutError, OSError):
                return await self.status()
            replacement = await self.config()
            async with self.db.transaction() as tx:
                account = await self._account(tx)
                try:
                    _, current = await self._app(replacement, tx)
                except MediaWorkflowError:
                    current = None
                if current != fingerprint:
                    return self._project(account, state="reauth_required", reason="RE0_APPLICATION_CHANGED")
                account.state = "ready"
                account.reason = None
                account.app_fingerprint = fingerprint
                account.account_generation += 1
                account.account_revision += 1
                account.account_key = "re0:" + sha256(identity.account_id.encode()).hexdigest()
                account.masked_identity = "••••" + identity.account_id[-3:].rjust(3, "•")
                self._set_token(account, token)
                await self._save(account, tx)
                return self._project(account)

    def _set_token(self, account: _Account, token: OAuthToken, old_refresh: str | None = None) -> None:
        account.access_token = token.access_token
        account.refresh_token = token.refresh_token or old_refresh
        account.scopes = token.scopes or account.scopes
        account.expires_at_ms = self.clock() + token.expires_in * 1000
        account.token_revision += 1

    async def disconnect(self, actor: str, key: str, revision: int) -> dict:
        async with self._lock:

            async def command(tx):
                account = await self._account(tx)
                _revision(account.account_revision, revision)
                if account.active_challenge:
                    await self._delete(_challenge_ref(account.active_challenge), tx)
                updated = _Account(account_revision=revision + 1, account_generation=account.account_generation + 1)
                await self._save(updated, tx)
                return 200, self._project(updated) | {"remote_revocation": "not_requested"}

            _, result = await self.requests.execute(actor, "re0.disconnect", key, {"expected_revision": revision}, command)
            return result

    async def generation(self) -> int:
        async with self.db.transaction() as tx:
            return (await self._account(tx)).account_generation

    async def credentials(self, *, generation: int | None = None, config: Re0Config | None = None) -> Re0Credentials:
        async with self._lock:
            config = config or await self.config()
            async with self.db.transaction() as tx:
                account = await self._account(tx)
                if generation is not None and account.account_generation != generation:
                    raise MediaWorkflowError("SESSION_IDENTITY_CHANGED", "HDHive user authorization changed")
                app, fingerprint = await self._app(config, tx)
                if account.state != "ready" or not account.account_key or account.app_fingerprint != fingerprint or not account.access_token:
                    raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive user authorization is required")
                if (account.expires_at_ms or 0) > self.clock() + _REFRESH_SKEW_MS or (
                    not account.refresh_token and (account.expires_at_ms or 0) > self.clock()
                ):
                    return Re0Credentials(app, account.account_key, account.account_generation, tuple(account.scopes), account.access_token)
                if not account.refresh_token:
                    raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive user authorization expired")
                original = account.refresh_token
                # A crash or lost response may have consumed the old refresh
                # token. Preserve the uncertainty durably before dispatch.
                account.state = "reauth_required"
                account.reason = "RE0_REFRESH_OUTCOME_UNKNOWN"
                account.refresh_token = None
                await self._save(account, tx)

            try:
                token = await self.api.refresh(app, original)
            except (MediaWorkflowError, TimeoutError, OSError):
                raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive user authorization must be renewed") from None

            current = await self.config()
            async with self.db.transaction() as tx:
                retained = await self._account(tx)
                if retained.account_generation != account.account_generation or retained.token_revision != account.token_revision:
                    raise MediaWorkflowError("SESSION_IDENTITY_CHANGED", "HDHive user authorization changed")
                _, now_fingerprint = await self._app(current, tx)
                if now_fingerprint != fingerprint:
                    raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive application configuration changed")
                account.state = "ready"
                account.reason = None
                self._set_token(account, token, original)
                await self._save(account, tx)
            return Re0Credentials(app, account.account_key, account.account_generation, tuple(account.scopes), token.access_token)

    async def reauthentication_required(self, generation: int) -> None:
        async with self._lock, self.db.transaction() as tx:
            account = await self._account(tx)
            if account.account_generation == generation and account.state == "ready":
                account.state = "reauth_required"
                account.reason = "SEARCH_AUTH_REQUIRED"
                account.access_token = account.refresh_token = None
                await self._save(account, tx)
