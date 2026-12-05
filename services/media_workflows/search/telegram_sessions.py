"""Single-account Telegram authorization and generation-bound read operations."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import cast
from uuid import uuid4

from core.task_registry import TaskRegistry
from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.telegram_adapter import TelegramBotResult, TelegramCredentials, TelegramFailure, TelethonAdapter
from services.media_workflows.config import TelegramPrivate, TelegramProxy
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.search.telegram_state import (
    TERMINAL_STATES,
    TelegramAccount,
    TelegramChallenge,
    TelegramState,
)
from services.media_workflows.stores.secrets import SecretsStore

_LOG = logging.getLogger(__name__)
_CONFIRMATION_TTL_MS = 300_000
_MAX_ERRORS = 5
_START_WINDOW_MS = 60_000
_MAX_STARTS = 6
_CREDENTIAL_OWNER = "search:tg_private"


def _milliseconds() -> int:
    return time.time_ns() // 1_000_000


async def _credential_record(ref: str, secrets: SecretsStore, now_ms: int, tx: SqlTransaction | None = None) -> dict:
    return await secrets.get(ref, purpose="search_credential", owner_ref=_CREDENTIAL_OWNER, now_ms=now_ms, tx=tx)


def _proxy_auth(proxy: TelegramProxy, record: dict) -> tuple[str, str] | None:
    if not proxy.enabled or (auth := record.get("proxy_auth")) is None:
        return None
    if not isinstance(auth, dict) or not all(isinstance(auth.get(key), str) and auth[key] for key in ("username", "password")):
        raise MediaWorkflowError("TELEGRAM_PROXY_UNAVAILABLE", "Telegram proxy credential is invalid")
    return auth["username"], auth["password"]


async def load_telegram_proxy(
    config: TelegramPrivate,
    secrets: SecretsStore,
    now_ms: int,
) -> tuple[TelegramProxy, tuple[str, str] | None]:
    """Resolve the public transport without requiring a Telegram user account."""
    if not config.proxy.enabled or not config.credential_ref:
        return config.proxy, None
    record = await _credential_record(config.credential_ref, secrets, now_ms)
    return config.proxy, _proxy_auth(config.proxy, record)


async def load_telegram_credentials(
    config: TelegramPrivate,
    secrets: SecretsStore,
    now_ms: int,
    *,
    tx: SqlTransaction | None = None,
) -> TelegramCredentials:
    if config.api_id is None or not config.credential_ref:
        raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Telegram user credentials are missing")
    record = await _credential_record(config.credential_ref, secrets, now_ms, tx)
    api_hash = record.get("api_hash")
    if not isinstance(api_hash, str) or not api_hash:
        raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "Telegram API credential is unavailable")
    return TelegramCredentials(config.api_id, api_hash, config.proxy, _proxy_auth(config.proxy, record))


def _expected(current: int, supplied: int) -> None:
    if supplied != current:
        raise MediaWorkflowError("REVISION_CONFLICT", "Telegram revision changed", details={"current_revision": current})


def _identity_changed() -> MediaWorkflowError:
    return MediaWorkflowError("SESSION_IDENTITY_CHANGED", "Telegram session identity changed")


def _failure(exc: Exception) -> TelegramFailure:
    if isinstance(exc, TelegramFailure):
        return exc
    if isinstance(exc, MediaWorkflowError):
        return TelegramFailure(exc.code)
    if isinstance(exc, TimeoutError):
        return TelegramFailure("TELEGRAM_NETWORK_UNAVAILABLE")
    return TelegramFailure("TELEGRAM_UPSTREAM_ERROR")


def _upstream_error(code: str, retry_at_ms: int | None = None) -> MediaWorkflowError:
    return MediaWorkflowError(
        code,
        "Telegram request could not be completed",
        retryable=retry_at_ms is not None or code in {"TELEGRAM_PROXY_UNAVAILABLE", "TELEGRAM_NETWORK_UNAVAILABLE"},
        details={"retry_at_ms": retry_at_ms} if retry_at_ms is not None else None,
    )


class TelegramSessionService:
    def __init__(
        self,
        db: Db,
        vault: MediaSecretVault,
        config_provider: Callable[[], Awaitable[TelegramPrivate]],
        *,
        adapter: TelethonAdapter | None = None,
        tasks: TaskRegistry | None = None,
        clock: Callable[[], int] = _milliseconds,
    ) -> None:
        self._state = TelegramState(db, vault, clock)
        self._db = db
        self._clock = clock
        self._config = config_provider
        self._adapter = adapter or TelethonAdapter()
        self._tasks = tasks or TaskRegistry()
        self._owns_tasks = tasks is None
        self._epoch = uuid4().hex
        self._lock = asyncio.Lock()
        self._read_lock = asyncio.Lock()
        self._qr_task: asyncio.Task | None = None
        self._expiry_task: asyncio.Task | None = None
        self._read_task: asyncio.Task | None = None
        self._closed = False

    async def start(self) -> None:
        # Recover only already existing state. Idle/default deployment never
        # starts a Telegram network connection.
        async with self._db.transaction() as tx:
            await self._active(await self._state.account(tx), tx)

    async def close(self) -> None:
        self._closed = True
        tasks = {task for task in (self._qr_task, self._expiry_task, self._read_task) if task is not None and not task.done()}
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=6)
        if self._owns_tasks:
            await self._tasks.shutdown(timeout=6)

    def _cancel_pending_tasks(self) -> None:
        for task in (self._qr_task, self._expiry_task):
            if task is not None and task is not asyncio.current_task():
                task.cancel()

    def _cancel_reader(self) -> None:
        if self._read_task is not None and self._read_task is not asyncio.current_task():
            self._read_task.cancel()

    def _log(self, challenge: TelegramChallenge) -> None:
        _LOG.info(
            "Telegram authorization state changed",
            extra={
                "challenge_id": challenge.challenge_id,
                "actor_key": challenge.actor,
                "method": challenge.method,
                "state": challenge.state,
                "reason": challenge.reason,
            },
        )

    async def _retire(
        self,
        account: TelegramAccount,
        challenge: TelegramChallenge,
        state: str,
        reason: str | None,
        tx: SqlTransaction,
    ) -> None:
        challenge.finish(state, reason)
        await self._state.save_challenge(challenge, tx)
        if account.active_challenge == challenge.challenge_id:
            account.active_challenge = None
            await self._state.save_account(account, tx)

    async def _active(self, account: TelegramAccount, tx: SqlTransaction) -> TelegramChallenge | None:
        if account.active_challenge is None:
            return None
        challenge = await self._state.challenge(account.active_challenge, tx)
        if challenge is None or challenge.state in TERMINAL_STATES:
            return None
        reason = None
        if challenge.epoch != self._epoch:
            reason = "restart_required"
        elif challenge.expires_at_ms <= self._clock():
            reason = "expired"
        if reason:
            await self._retire(account, challenge, "expired", reason, tx)
            return None
        return challenge

    async def _lookup(self, actor: str, cid: str, tx: SqlTransaction) -> TelegramChallenge:
        challenge = await self._state.challenge(cid, tx)
        if challenge is None or challenge.actor != actor:
            raise MediaWorkflowError("NOT_FOUND", "Telegram challenge not found")
        return challenge

    async def status(self) -> dict:
        config = await self._config()
        async with self._db.transaction() as tx:
            account = await self._state.account(tx)
            await self._active(account, tx)
            return await self._status_view(account, config, tx)

    async def status_in(self, tx: SqlTransaction, config: TelegramPrivate) -> dict:
        account = await self._state.account(tx)
        return {**await self._status_view(account, config, tx), "account_generation": account.generation}

    async def _status_view(self, account: TelegramAccount, config: TelegramPrivate, tx: SqlTransaction) -> dict:
        state, reason = account.state, account.reason
        try:
            await load_telegram_credentials(config, self._state.secrets, self._clock(), tx=tx)
        except MediaWorkflowError as exc:
            state, reason = ("unconfigured" if exc.code == "SEARCH_AUTH_REQUIRED" else "error"), exc.code
        else:
            if account.api_id is not None and account.api_id != config.api_id:
                state, reason = "error", "SEARCH_AUTH_REQUIRED"
        return {
            "state": state,
            "masked_identity": account.masked_identity,
            "session_revision": account.session_revision,
            "reason": reason,
            "retry_at_ms": account.retry_at_ms if (account.retry_at_ms or 0) > self._clock() else None,
            "login_methods": ["qr", "phone"],
        }

    async def generation(self) -> int:
        async with self._db.transaction() as tx:
            return (await self._state.account(tx)).generation

    async def generation_in(self, tx: SqlTransaction) -> int:
        return (await self._state.account(tx)).generation

    def _flood_guard(self, account: TelegramAccount) -> None:
        if account.retry_at_ms is not None and account.retry_at_ms > self._clock():
            raise _upstream_error("TELEGRAM_FLOOD_WAIT", account.retry_at_ms)

    def _retry_at(self, account: TelegramAccount, exc: TelegramFailure) -> int | None:
        if exc.retry_seconds is not None:
            account.retry_at_ms = max(account.retry_at_ms or 0, self._clock() + exc.retry_seconds * 1000)
            return account.retry_at_ms
        return None

    async def start_phone(self, actor: str, key: str, revision: int, phone: str, *, replace: bool = False) -> dict:
        return await self._start(actor, key, revision, "phone", replace, phone=phone)

    async def start_qr(self, actor: str, key: str, revision: int, *, replace: bool = False) -> dict:
        return await self._start(actor, key, revision, "qr", replace)

    async def _start(
        self,
        actor: str,
        key: str,
        revision: int,
        method: str,
        replace: bool,
        *,
        phone: str = "",
    ) -> dict:
        operation = f"telegram.start.{method}"
        digest = self._state.digest(operation, {"revision": revision, "replace": replace, "phone": phone})
        async with self._lock:
            config = await self._config()
            async with self._db.transaction() as tx:
                account = await self._state.account(tx)
                active = await self._active(account, tx)
                if projection := await self._state.replay(actor, operation, key, digest, tx):
                    if projection.get("error_code"):
                        raise _upstream_error(projection["error_code"], projection.get("retry_at_ms"))
                    challenge = await self._lookup(actor, projection["challenge_id"], tx)
                    return challenge.project(qr=method == "qr")
                _expected(account.session_revision, revision)
                self._flood_guard(account)
                if account.state == "ready" and not replace:
                    raise MediaWorkflowError("TELEGRAM_REPLACE_REQUIRED", "Explicit replacement of the ready Telegram session is required")
                if active is not None and active.actor != actor:
                    raise MediaWorkflowError("TELEGRAM_CHALLENGE_BUSY", "Another administrator is authorizing Telegram")

            credentials = await load_telegram_credentials(config, self._state.secrets, self._clock())
            async with self._db.transaction() as tx:
                recent = await self._state.recent_starts(actor, self._clock() - _START_WINDOW_MS, _MAX_STARTS, tx)
                if len(recent) >= _MAX_STARTS:
                    raise _upstream_error("TELEGRAM_RATE_LIMITED", recent[0] + _START_WINDOW_MS)
                account = await self._state.account(tx)
                active = await self._active(account, tx)
                if active is not None:
                    await self._retire(account, active, "cancelled", "replaced", tx)
                challenge = TelegramChallenge(
                    challenge_id=f"tgch_{uuid4().hex}",
                    actor=actor,
                    method=method,
                    generation=account.generation,
                    epoch=self._epoch,
                    credential_ref=config.credential_ref,
                    expires_at_ms=self._clock() + _CONFIRMATION_TTL_MS,
                )
                account.active_challenge = challenge.challenge_id
                await self._state.save_account(account, tx)
                await self._state.save_challenge(challenge, tx)
                # Persist the projection before any external login send. A
                # process restart expires the intent and never re-dispatches.
                await self._state.receipt(actor, operation, key, digest, {"challenge_id": challenge.challenge_id}, tx)
            self._cancel_pending_tasks()
            stack = AsyncExitStack()
            try:
                client = await stack.enter_async_context(self._adapter.connect(credentials, updates=method == "qr"))
                if method == "qr":
                    token = await client.start_qr()
                    challenge.expires_at_ms = token.expires_at_ms
                    challenge.state = "pending_scan"
                    challenge.material = {"qr_uri": token.uri, "auth_session": client.session()}
                else:
                    code_hash = await client.send_code(phone)
                    challenge.state = "code_required"
                    challenge.material = {"phone": phone, "code_hash": code_hash, "auth_session": client.session()}

                async with self._db.transaction() as tx:
                    await self._state.save_challenge(challenge, tx)

                self._expiry_task = await self._tasks.create_task(
                    self._expire_after(challenge.challenge_id, challenge.expires_at_ms),
                    name="media-telegram-login-expiry",
                )
                if method == "qr":
                    waiting = asyncio.Event()
                    qr_stack = stack.pop_all()
                    try:
                        self._qr_task = await self._tasks.create_task(
                            self._wait_qr(challenge, credentials, client, qr_stack, waiting),
                            name="media-telegram-qr",
                        )
                    except BaseException:
                        await qr_stack.aclose()
                        raise
                    await waiting.wait()
            except asyncio.CancelledError:
                async with self._db.transaction() as tx:
                    await self._retire(account, challenge, "failed", "interrupted", tx)
                self._cancel_pending_tasks()
                raise
            except Exception as exc:
                failure = _failure(exc)
                retry_at = self._retry_at(account, failure)
                async with self._db.transaction() as tx:
                    await self._retire(account, challenge, "failed", failure.code, tx)
                    await self._state.receipt(
                        actor,
                        operation,
                        key,
                        digest,
                        {"challenge_id": challenge.challenge_id, "error_code": failure.code, "retry_at_ms": retry_at},
                        tx,
                    )
                self._cancel_pending_tasks()
                raise _upstream_error(failure.code, retry_at) from None
            finally:
                await stack.aclose()
            self._log(challenge)
            return challenge.project(qr=method == "qr")

    async def _expire_after(self, challenge_id: str, expires_at_ms: int) -> None:
        while True:
            await asyncio.sleep(max(0, expires_at_ms - self._clock()) / 1000)
            async with self._lock, self._db.transaction() as tx:
                account = await self._state.account(tx)
                if account.active_challenge != challenge_id:
                    return
                challenge = await self._active(account, tx)
                if challenge is None:
                    self._cancel_pending_tasks()
                    return
                # An accepted scan can now be waiting for its password.
                expires_at_ms = challenge.expires_at_ms

    async def _same_credentials(
        self,
        config: TelegramPrivate,
        credential_ref: str,
        credentials: TelegramCredentials,
        tx: SqlTransaction,
    ) -> bool:
        if config.credential_ref != credential_ref:
            return False
        try:
            current = await load_telegram_credentials(config, self._state.secrets, self._clock(), tx=tx)
        except MediaWorkflowError:
            return False
        return current == credentials

    async def _wait_qr(self, started, credentials, client, stack, waiting) -> None:
        async with stack:
            waiting.set()
            try:
                await client.wait_qr(max(0.001, (started.expires_at_ms - self._clock()) / 1000))
                identity, session = await client.identity(), client.session()
                failure = None
            except Exception as exc:
                failure = _failure(exc)
                identity, session = None, client.session()
            async with self._lock:
                config = await self._config()
                async with self._db.transaction() as tx:
                    account = await self._state.account(tx)
                    challenge = await self._active(account, tx)
                    if challenge is None or challenge.challenge_id != started.challenge_id:
                        return
                    if challenge.generation != account.generation:
                        await self._retire(account, challenge, "expired", "session_changed", tx)
                    elif not await self._same_credentials(config, challenge.credential_ref, credentials, tx):
                        await self._retire(account, challenge, "expired", "credentials_changed", tx)
                    elif failure is None:
                        await self._complete(account, challenge, identity, session, credentials.api_id, tx)
                    elif failure.code == "TELEGRAM_PASSWORD_REQUIRED":
                        challenge.state = "password_required"
                        challenge.revision += 1
                        challenge.expires_at_ms = self._clock() + _CONFIRMATION_TTL_MS
                        challenge.material = {"auth_session": session}
                        await self._state.save_challenge(challenge, tx)
                    else:
                        self._retry_at(account, failure)
                        state = "expired" if failure.code == "TELEGRAM_CHALLENGE_EXPIRED" else "failed"
                        await self._retire(account, challenge, state, failure.code, tx)
                if challenge.state == "succeeded":
                    self._cancel_reader()
                if challenge.state in TERMINAL_STATES:
                    self._cancel_pending_tasks()
                self._log(challenge)

    async def _complete(self, account, challenge, identity, session, api_id, tx) -> None:
        if not session or not identity:
            await self._retire(account, challenge, "failed", "TELEGRAM_SESSION_REVOKED", tx)
            return
        account.auth_session = session
        account.masked_identity = identity
        account.api_id = api_id
        account.generation += 1
        account.session_revision += 1
        account.state = "ready"
        account.reason = None
        account.retry_at_ms = None
        await self._retire(account, challenge, "succeeded", None, tx)

    async def challenge_status(self, actor: str, challenge_id: str) -> dict:
        async with self._db.transaction() as tx:
            await self._active(await self._state.account(tx), tx)
            return (await self._lookup(actor, challenge_id, tx)).project()

    async def cancel_challenge(self, actor: str, key: str, challenge_id: str, revision: int) -> dict:
        operation = "telegram.cancel"
        digest = self._state.digest(operation, {"challenge_id": challenge_id, "revision": revision})
        async with self._lock, self._db.transaction() as tx:
            account = await self._state.account(tx)
            await self._active(account, tx)
            challenge = await self._lookup(actor, challenge_id, tx)
            if await self._state.replay(actor, operation, key, digest, tx):
                return challenge.project()
            _expected(challenge.revision, revision)
            if challenge.state in TERMINAL_STATES:
                raise MediaWorkflowError("TELEGRAM_CHALLENGE_INACTIVE", "Telegram challenge is no longer active")
            await self._retire(account, challenge, "cancelled", None, tx)
            await self._state.receipt(actor, operation, key, digest, {"challenge_id": challenge_id}, tx)
            self._cancel_pending_tasks()
            self._log(challenge)
            return challenge.project()

    async def confirm_code(self, actor: str, key: str, challenge_id: str, revision: int, code: str) -> dict:
        return await self._confirm(actor, key, challenge_id, revision, "code", code)

    async def confirm_password(self, actor: str, key: str, challenge_id: str, revision: int, password: str) -> dict:
        return await self._confirm(actor, key, challenge_id, revision, "password", password)

    async def _confirm(self, actor: str, key: str, cid: str, revision: int, mode: str, value: str) -> dict:
        operation = f"telegram.confirm.{mode}"
        digest = self._state.digest(operation, {"challenge_id": cid, "revision": revision, "input": value})
        async with self._lock:
            config = await self._config()
            async with self._db.transaction() as tx:
                account = await self._state.account(tx)
                active = await self._active(account, tx)
                challenge = await self._lookup(actor, cid, tx)
                if await self._state.replay(actor, operation, key, digest, tx):
                    return challenge.project()
                _expected(challenge.revision, revision)
                if active is None or active.challenge_id != cid or challenge.generation != account.generation:
                    raise MediaWorkflowError("TELEGRAM_CHALLENGE_INACTIVE", "Telegram challenge is no longer active")
                if challenge.state != f"{mode}_required" or (mode == "code" and challenge.method != "phone"):
                    raise MediaWorkflowError("TELEGRAM_CHALLENGE_METHOD", "Telegram challenge is in a different authorization step")
                self._flood_guard(account)
                if challenge.credential_ref != config.credential_ref:
                    raise MediaWorkflowError("TELEGRAM_CREDENTIALS_CHANGED", "Telegram login configuration changed")
            credentials = await load_telegram_credentials(config, self._state.secrets, self._clock())
            async with self._db.transaction() as tx:
                await self._state.receipt(actor, operation, key, digest, {"challenge_id": cid}, tx)

            identity = None
            session = challenge.material["auth_session"]
            failure = None
            try:
                async with self._adapter.connect(credentials, session) as client:
                    try:
                        if mode == "code":
                            await client.confirm_code(phone=challenge.material["phone"], code=value, code_hash=challenge.material["code_hash"])
                        else:
                            await client.confirm_password(value)
                        identity = await client.identity()
                    except TelegramFailure as exc:
                        failure = exc
                    session = client.session()
            except asyncio.CancelledError:
                async with self._db.transaction() as tx:
                    await self._retire(account, challenge, "failed", "interrupted", tx)
                self._cancel_pending_tasks()
                raise
            except Exception as exc:
                failure = _failure(exc)

            return await self._settle_confirmation(account, challenge, credentials, identity, session, failure)

    async def _settle_confirmation(self, account, challenge, credentials, identity, session, failure) -> dict:
        """Record the confirmation result unless the challenge expired or its credentials changed meanwhile."""
        current_config = await self._config()
        async with self._db.transaction() as tx:
            if challenge.expires_at_ms <= self._clock():
                await self._retire(account, challenge, "expired", "expired", tx)
            elif not await self._same_credentials(current_config, challenge.credential_ref, credentials, tx):
                await self._retire(account, challenge, "expired", "credentials_changed", tx)
            elif failure is None:
                await self._complete(account, challenge, identity, session, credentials.api_id, tx)
            else:
                await self._confirm_failure(account, challenge, session, failure, tx)
        if challenge.state == "succeeded":
            self._cancel_reader()
        if challenge.state in TERMINAL_STATES:
            self._cancel_pending_tasks()
        self._log(challenge)
        return challenge.project()

    async def _confirm_failure(self, account, challenge, session, failure, tx) -> None:
        code = failure.code
        if code == "TELEGRAM_CHALLENGE_EXPIRED":
            await self._retire(account, challenge, "expired", code, tx)
            return
        if code in {"TELEGRAM_CODE_INVALID", "TELEGRAM_PASSWORD_INVALID"}:
            challenge.attempts += 1
            if challenge.attempts >= _MAX_ERRORS:
                await self._retire(account, challenge, "failed", "TELEGRAM_CONFIRMATION_LIMIT", tx)
                return
        challenge.revision += 1
        challenge.reason = code
        challenge.retry_at_ms = self._retry_at(account, failure)
        if code == "TELEGRAM_PASSWORD_REQUIRED":
            challenge.state = "password_required"
            challenge.reason = None
            challenge.material = {"auth_session": session}
        await self._state.save_challenge(challenge, tx)
        if challenge.retry_at_ms is not None:
            await self._state.save_account(account, tx)

    async def logout(self, actor: str, key: str, revision: int) -> dict:
        operation = "telegram.logout"
        digest = self._state.digest(operation, {"revision": revision})
        async with self._lock:
            config = await self._config()
            async with self._db.transaction() as tx:
                if projection := await self._state.replay(actor, operation, key, digest, tx):
                    return projection
                account = await self._state.account(tx)
                _expected(account.session_revision, revision)
                challenge = await self._active(account, tx)
                if challenge is not None:
                    await self._retire(account, challenge, "cancelled", "logged_out", tx)
                session, generation, api_id = account.auth_session, account.generation, account.api_id
                if session:
                    await self._state.remember_logout(
                        generation,
                        {
                            "auth_session": session,
                            "credential_ref": config.credential_ref,
                            "api_id": api_id,
                        },
                        tx,
                    )
                account.generation += 1
                account.session_revision += 1
                account.auth_session = ""
                account.masked_identity = None
                account.api_id = None
                account.state = "disconnected"
                account.reason = None
                await self._state.save_account(account, tx)
                projection = {
                    "state": account.state,
                    "session_revision": account.session_revision,
                    "remote_logout_state": "unknown" if session else "not_applicable",
                }
                await self._state.receipt(actor, operation, key, digest, projection, tx)
            self._cancel_pending_tasks()
            self._cancel_reader()

            if session and config.api_id == api_id:
                try:
                    credentials = await load_telegram_credentials(config, self._state.secrets, self._clock())
                    async with self._adapter.connect(credentials, session) as client:
                        logged_out = await client.logout()
                except Exception as exc:
                    logged_out = _failure(exc).code == "TELEGRAM_SESSION_REVOKED"
                if logged_out:
                    projection["remote_logout_state"] = "confirmed"
                    async with self._db.transaction() as tx:
                        await self._state.forget_logout(generation, tx)
                        await self._state.receipt(actor, operation, key, digest, projection, tx)
            _LOG.info("Telegram account disconnected", extra={"remote_logout_state": projection["remote_logout_state"]})
            return projection

    async def _expire_unbound_challenge(self, account: TelegramAccount, tx: SqlTransaction) -> None:
        challenge = await self._active(account, tx)
        if challenge is not None:
            await self._retire(account, challenge, "expired", "session_changed", tx)
            self._cancel_pending_tasks()

    async def _run_read(self, credentials, session: str, action: Callable, *, updates: bool) -> tuple[object, TelegramFailure | None]:
        try:
            async with self._adapter.connect(credentials, session, updates=updates) as client:
                return await action(client), None
        except Exception as exc:
            return None, _failure(exc)

    async def _read(self, action: Callable, generation: int | None = None, *, updates: bool = False) -> tuple[object, TelegramAccount]:
        async with self._read_lock:
            async with self._lock:
                if self._closed:
                    raise MediaWorkflowError("MEDIA_WORKFLOWS_DISABLED", "Telegram user session is unavailable")
                config = await self._config()
                async with self._db.transaction() as tx:
                    account = await self._state.account(tx)
                if generation is not None and generation != account.generation:
                    raise _identity_changed()
                if account.state != "ready" or config.api_id != account.api_id:
                    raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Telegram user session is unavailable")
                self._flood_guard(account)
                credentials = await load_telegram_credentials(config, self._state.secrets, self._clock())
                task = asyncio.create_task(self._run_read(credentials, account.auth_session, action, updates=updates))
                self._read_task = task
            try:
                result, error = await task
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                raise _identity_changed() from None
            finally:
                self._read_task = None

            async with self._lock, self._db.transaction() as tx:
                current = await self._state.account(tx)
                if current.generation != account.generation:
                    raise _identity_changed()
                await load_telegram_credentials(config, self._state.secrets, self._clock(), tx=tx)
                retry_at_ms = None
                if error is not None:
                    retry_at_ms = self._retry_at(current, error)
                    if error.code == "TELEGRAM_SESSION_REVOKED":
                        await self._expire_unbound_challenge(current, tx)
                        current.state = "revoked"
                        current.reason = error.code
                        current.session_revision += 1
                        current.generation += 1
                        current.auth_session = ""
                    if retry_at_ms is not None or current.state == "revoked":
                        await self._state.save_account(current, tx)
            if error is not None:
                raise _upstream_error(error.code, retry_at_ms)
            return result, account

    async def list_channels(self, cursor: str | None, limit: int) -> dict:
        channels, account = await self._read(lambda client: client.list_channels())
        items = sorted(channels, key=lambda channel: channel.channel_id)
        offset = 0
        if cursor:
            _, separator, channel_id = cursor.partition(".")
            if (
                not separator
                or not channel_id
                or cursor != self._state.digest("telegram.cursor", {"generation": account.generation, "channel": channel_id}) + "." + channel_id
            ):
                raise MediaWorkflowError("INVALID_CURSOR", "Telegram channel cursor is invalid for the current session")
            offset = next((index for index, item in enumerate(items) if item.channel_id > channel_id), len(items))
        page = items[offset : offset + limit]
        next_cursor = None
        if offset + len(page) < len(items) and page:
            channel_id = page[-1].channel_id
            next_cursor = self._state.digest("telegram.cursor", {"generation": account.generation, "channel": channel_id}) + "." + channel_id
        return {
            "items": [{"channel_id": item.channel_id, "name": item.name, "username": item.username} for item in page],
            "next_cursor": next_cursor,
            "total": len(items),
        }

    async def check_access(self, channel_id: str) -> dict:
        generation = await self.generation()
        try:
            accessible, account = await self._read(lambda client: client.check_access(channel_id), generation)
        except MediaWorkflowError as exc:
            if exc.code != "TELEGRAM_CHANNEL_ACCESS_DENIED":
                raise
            async with self._db.transaction() as tx:
                account = await self._state.account(tx)
                if account.generation != generation:
                    raise _identity_changed() from None
            return {"accessible": False, "reason": exc.code, "session_revision": account.session_revision}
        return {"accessible": accessible, "reason": None, "session_revision": account.session_revision}

    async def search_messages(self, generation: int, channel_id: str, keyword: str, limit: int, before: int = 0):
        result, _ = await self._read(lambda client: client.search_messages(channel_id, keyword, limit, before), generation)
        return result

    async def search_bot(self, generation: int, bot_username: str, term: str, limit: int) -> tuple[TelegramBotResult, ...]:
        result, _ = await self._read(lambda client: client.search_bot(bot_username, term, limit), generation, updates=True)
        return cast(tuple[TelegramBotResult, ...], result)

    async def execute_bot_command(self, generation: int, bot_username: str, command: str, timeout: int, before_send: Callable) -> dict:
        result, _ = await self._read(lambda client: client.execute_bot_command(bot_username, command, timeout, before_send), generation, updates=True)
        return cast(dict, result)
