from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from inspect import Parameter, signature
from typing import Any, AsyncIterator, Literal

from httpx import HTTPError

from integrations.netdisk_connections.store_errors import TaskSecretMismatchError
from integrations.netdisk_connections.task_secret_record import EncryptedTaskSecretRecord
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.provider_registry import connection_provider_id


@dataclass(frozen=True, slots=True)
class ShareAccessSecret:
    password: str | None = field(default=None, repr=False)
    scope_root_ref: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        scope = self.scope_root_ref
        if scope is not None and (not isinstance(scope, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", scope) or scope.casefold() in {"root", "0"}):
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "invalid share directory scope")


@dataclass(frozen=True, slots=True)
class TaskSecretReplacement:
    """Encrypted rollback state for one prepared task-secret replacement."""

    record: EncryptedTaskSecretRecord = field(repr=False)
    previous: EncryptedTaskSecretRecord | None = field(repr=False)

    @property
    def secret_ref(self) -> str:
        return self.record.secret_ref


@dataclass(frozen=True, slots=True)
class TaskSecretCleanupReport:
    """Bounded, non-sensitive result of one task-secret cleanup pass."""

    scanned: int = 0
    active: int = 0
    orphan: int = 0
    expired: int = 0
    pending: int = 0
    unknown: int = 0
    deleted: int = 0
    owner_check_errors: int = 0

    @property
    def cleanup_pending(self) -> int:
        return max(0, self.scanned - self.deleted)

    @property
    def active_count(self) -> int:
        return self.active

    @property
    def orphan_count(self) -> int:
        return self.orphan

    @property
    def expired_count(self) -> int:
        return self.expired

    @property
    def pending_count(self) -> int:
        return self.pending

    @property
    def unknown_count(self) -> int:
        return self.unknown

    @property
    def deleted_count(self) -> int:
        return self.deleted

    @property
    def state_counts(self) -> dict[str, int]:
        return {
            "active": self.active,
            "orphan": self.orphan,
            "expired": self.expired,
            "pending": self.pending,
            "unknown": self.unknown,
        }


# Rapid task and batch stores use these values today. Keep the sets local to
# the secret boundary so a cleaner does not import the Rapid persistence layer.
_ACTIVE_OWNER_STATES = {
    "pending",
    "detecting",
    "probing_native",
    "receiving",
    "resolving_openlist",
    "preflighting",
    "hashing",
    "rapiding",
    "uploading",
    "moving",
    "cancel_requested",
    "awaiting_confirmation",
    "cleaning",
    "running",
}
_TERMINAL_OWNER_STATES = {
    "success",
    "cleaned",
    "failed",
    "skipped",
    "cancelled",
    "canceled",
    "partial_success",
}
_MISSING_OWNER_STATES = {"missing", "not_found", "not-found", "orphan", "deleted"}


@dataclass(frozen=True, slots=True)
class _OwnerDecision:
    kind: Literal["active", "orphan", "terminal", "unknown"]
    status: str | None = None
    retention_until: datetime | None = None


class TaskSecretService:
    """Encrypted task/batch secret boundary for share passwords and similar one-shot materials."""

    def __init__(
        self,
        *,
        store: Any,
        clock: Any | None = None,
        newborn_protection_seconds: int = 600,
    ) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))
        self.newborn_protection_seconds = max(0, int(newborn_protection_seconds))

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _cipher(self) -> Any:
        cipher = getattr(self.store, "task_cipher", None)
        if cipher is None:
            raise RuntimeError("task secret cipher is unavailable")
        return cipher

    async def _initialize_cipher(self) -> None:
        initialize = getattr(self.store, "initialize", None)
        if callable(initialize):
            await initialize()

    def _secret_ref(self) -> str:
        return f"netdisk-task-secret-{uuid.uuid4().hex}"

    def _payload(self, secret: ShareAccessSecret) -> dict[str, object]:
        payload: dict[str, object] = {"share_password": secret.password}
        if secret.scope_root_ref is not None:
            payload["scope_root_ref"] = secret.scope_root_ref
        return payload

    async def put(
        self,
        *,
        owner_type: Literal["task", "batch"],
        owner_id: str,
        provider_id: str,
        secret: ShareAccessSecret,
        expires_at: datetime,
    ) -> str:
        await self._initialize_cipher()
        record = self._record_for(
            secret_ref=self._secret_ref(),
            owner_type=owner_type,
            owner_id=owner_id,
            provider_id=provider_id,
            secret=secret,
            expires_at=expires_at,
        )
        return await self._store_record(record)

    @asynccontextmanager
    async def lease(
        self,
        *,
        secret_ref: str,
        owner_type: Literal["task", "batch"],
        owner_id: str,
        provider_id: str,
    ) -> AsyncIterator[ShareAccessSecret]:
        record = await self._load_secret(secret_ref, owner_type=owner_type, owner_id=owner_id, provider_id=provider_id)
        now = self._now()
        if record.expires_at <= now:
            raise NetdiskRapidError("TASK_SECRET_EXPIRED", "task secret lease has expired")
        payload = await self._decrypt(record)
        yield ShareAccessSecret(password=self._normalize_password(payload.get("share_password")), scope_root_ref=payload.get("scope_root_ref"))

    async def renew(
        self,
        *,
        secret_ref: str,
        owner_type: Literal["task", "batch"],
        owner_id: str,
        provider_id: str,
        expires_at: datetime,
    ) -> None:
        record = await self._load_secret(secret_ref, owner_type=owner_type, owner_id=owner_id, provider_id=provider_id)
        if record.expires_at <= self._now():
            raise NetdiskRapidError("TASK_SECRET_EXPIRED", "task secret lease has expired")
        updater = getattr(self.store, "update_task_secret_expiry", None)
        if not callable(updater):
            raise RuntimeError("task secret store renewal is unavailable")
        updated = await updater(
            secret_ref,
            owner_type=owner_type,
            owner_id=owner_id,
            provider_id=provider_id,
            expires_at=expires_at,
        )
        if updated is None:
            raise NetdiskRapidError("TASK_SECRET_NOT_FOUND", "task secret is unavailable")

    async def clone_for_task(
        self,
        *,
        source_ref: str,
        source_owner_type: Literal["task", "batch"],
        source_owner_id: str,
        task_id: str,
        provider_id: str,
        expires_at: datetime,
    ) -> str:
        async with self.lease(
            secret_ref=source_ref,
            owner_type=source_owner_type,
            owner_id=source_owner_id,
            provider_id=provider_id,
        ) as secret:
            return await self.put(
                owner_type="task",
                owner_id=task_id,
                provider_id=provider_id,
                secret=secret,
                expires_at=expires_at,
            )

    async def replace_for_task(
        self,
        *,
        task_id: str,
        provider_id: str,
        secret: ShareAccessSecret,
        expires_at: datetime,
    ) -> str:
        await self._initialize_cipher()
        record = self._record_for(
            secret_ref=self._secret_ref(),
            owner_type="task",
            owner_id=task_id,
            provider_id=provider_id,
            secret=secret,
            expires_at=expires_at,
        )
        return await self._store_replace(record)

    async def prepare_replacement_for_task(
        self,
        *,
        task_id: str,
        provider_id: str,
        secret: ShareAccessSecret,
        expires_at: datetime,
    ) -> TaskSecretReplacement:
        await self._initialize_cipher()
        previous = await self.store.get_task_secret_by_owner(owner_type="task", owner_id=str(task_id).strip(), provider_id=str(provider_id).strip())
        if previous is not None and provider_id == "aliyun" and secret.scope_root_ref is None:
            current_scope = (await self._decrypt(previous)).get("scope_root_ref")
            if current_scope is not None:
                secret = replace(secret, scope_root_ref=current_scope)
        record = self._record_for(
            secret_ref=self._secret_ref(),
            owner_type="task",
            owner_id=task_id,
            provider_id=provider_id,
            secret=secret,
            expires_at=expires_at,
        )
        return TaskSecretReplacement(record=record, previous=previous)

    async def apply_replacement(self, replacement: TaskSecretReplacement) -> str:
        return await self.store.replace_task_secret(replacement.record, expected=replacement.previous)

    async def commit_replacement(self, replacement: TaskSecretReplacement, *, task: Any, patch: Any) -> Any:
        return await self.store.commit_task_secret_replacement(replacement.record, replacement.previous, task, patch)

    async def rollback_replacement(self, replacement: TaskSecretReplacement) -> None:
        await self.store.restore_task_secret(replacement.record, replacement.previous)

    async def finalize_replacement(self, replacement: TaskSecretReplacement) -> None:
        finalize = getattr(self.store, "finalize_task_secret_replacement", None)
        if callable(finalize):
            await finalize(replacement.record, replacement.previous)

    async def delete(self, secret_ref: str) -> None:
        deleter = getattr(self.store, "delete_task_secret", None)
        if not callable(deleter):
            raise RuntimeError("task secret store delete is unavailable")
        await deleter(secret_ref)

    async def release_for_task(self, task: Any) -> bool:
        release = getattr(self.store, "release_task_secret", None)
        if not callable(release):
            raise RuntimeError("task secret atomic release is unavailable")
        return await release(task)

    async def cleanup_expired(
        self,
        *,
        before: datetime,
        limit: int,
        is_active_owner: Any | None = None,
    ) -> int:
        # Keep the historical integer-returning API, but route it through the
        # owner-aware classifier.  Without an owner checker the result is
        # deliberately fail-closed: expired ciphertext is retained as
        # ``unknown`` until the Rapid owner index is available.
        report = await self.cleanup_report(
            before=before,
            limit=limit,
            is_active_owner=is_active_owner,
        )
        return report.deleted

    async def inspect_cleanup(
        self,
        *,
        before: datetime | None = None,
        limit: int = 100,
        owner_state: Any | None = None,
        is_active_owner: Any | None = None,
        terminal_retention_seconds: int = 0,
        metrics: Any | None = None,
    ) -> TaskSecretCleanupReport:
        """Classify candidates without deleting them.

        ``owner_state`` is an injected Rapid task/batch lookup. It may return a
        status string, a mapping/object with ``status``/``exists`` fields, or a
        boolean for compatibility with the original ``is_active_owner`` hook.
        Missing or failed lookups remain ``unknown`` and are never deleted.
        """

        return await self.cleanup_report(
            before=before,
            limit=limit,
            owner_state=owner_state,
            is_active_owner=is_active_owner,
            terminal_retention_seconds=terminal_retention_seconds,
            metrics=metrics,
            dry_run=True,
        )

    async def cleanup_report(
        self,
        *,
        before: datetime | None = None,
        limit: int = 100,
        owner_state: Any | None = None,
        is_active_owner: Any | None = None,
        terminal_retention_seconds: int = 0,
        metrics: Any | None = None,
        dry_run: bool = False,
    ) -> TaskSecretCleanupReport:
        """Cross-check owners and clean only safe task-secret rows.

        Rows newer than ``newborn_protection_seconds`` are always ``pending``.
        Older rows with a missing owner are ``orphan`` and can be removed even
        when their hard expiry is in the future. A terminal owner is removable
        when its terminal retention has elapsed; successful/cleaned owners are
        eligible immediately, while retryable terminal states still honor the
        secret expiry and optional retention timestamp. Any unavailable owner
        check is ``unknown`` and fails closed.
        """

        if owner_state is not None and is_active_owner is not None:
            raise ValueError("provide owner_state or is_active_owner, not both")
        if limit <= 0:
            report = TaskSecretCleanupReport()
            self._emit_cleanup_metrics(metrics, report, {})
            return report

        cutoff = self._normalize_datetime(before or self._now())
        rows = await self._list_cleanup_candidates(before=cutoff, limit=int(limit))
        checker = owner_state if owner_state is not None else is_active_owner
        retention_seconds = max(0, int(terminal_retention_seconds))
        threshold = cutoff - timedelta(seconds=self.newborn_protection_seconds)

        counts = {
            "scanned": 0,
            "active": 0,
            "orphan": 0,
            "expired": 0,
            "pending": 0,
            "unknown": 0,
            "deleted": 0,
            "owner_check_errors": 0,
        }
        provider_states: dict[tuple[str, str], int] = {}

        for secret in rows:
            counts["scanned"] += 1
            provider_id = str(getattr(secret, "provider_id", "unknown"))
            metric_provider_id = _metric_provider_id(provider_id)
            created_at = self._optional_datetime(getattr(secret, "created_at", None))
            if created_at is None or created_at > threshold:
                state = "pending"
            else:
                decision, had_error = await self._owner_decision(
                    checker,
                    owner_type=str(secret.owner_type),
                    owner_id=str(secret.owner_id),
                    provider_id=provider_id,
                )
                if had_error:
                    counts["owner_check_errors"] += 1
                state = self._cleanup_state(
                    decision,
                    expires_at=self._normalize_datetime(secret.expires_at),
                    before=cutoff,
                    created_at=created_at,
                    terminal_retention_seconds=retention_seconds,
                )

            counts[state] += 1
            provider_states[(metric_provider_id, state)] = provider_states.get((metric_provider_id, state), 0) + 1
            if state not in {"orphan", "expired"} or dry_run:
                continue
            deleter = getattr(self.store, "delete_task_secret", None)
            if not callable(deleter):
                raise RuntimeError("task secret cleanup is unavailable")
            await deleter(secret.secret_ref)
            counts["deleted"] += 1

        report = TaskSecretCleanupReport(**counts)
        self._emit_cleanup_metrics(metrics, report, provider_states)
        return report

    async def cleanup_orphans(
        self,
        *,
        before: datetime | None = None,
        limit: int = 100,
        owner_state: Any | None = None,
        is_active_owner: Any | None = None,
        terminal_retention_seconds: int = 0,
        metrics: Any | None = None,
    ) -> int:
        """Compatibility helper returning only the number of deleted rows."""

        report = await self.cleanup_report(
            before=before,
            limit=limit,
            owner_state=owner_state,
            is_active_owner=is_active_owner,
            terminal_retention_seconds=terminal_retention_seconds,
            metrics=metrics,
        )
        return report.deleted

    async def _list_cleanup_candidates(self, *, before: datetime, limit: int) -> tuple[Any, ...]:
        """Read all bounded candidates without requiring a store migration."""

        lister = getattr(self.store, "list_task_secrets", None)
        if callable(lister):
            result = await _call_list_method(lister, before=before, limit=limit)
            return tuple(result)

        # The current store exposes only ``list_expired_task_secrets``. Asking
        # for the representable maximum timestamp makes it an all-rows query;
        # the bound and deterministic ordering still come from the store.
        lister = getattr(self.store, "list_expired_task_secrets", None)
        if not callable(lister):
            raise RuntimeError("task secret cleanup is unavailable")
        result = await _call_list_method(
            lister,
            before=datetime.max.replace(tzinfo=UTC),
            limit=limit,
        )
        return tuple(result)

    async def _owner_decision(
        self,
        checker: Any | None,
        *,
        owner_type: str,
        owner_id: str,
        provider_id: str,
    ) -> tuple[_OwnerDecision, bool]:
        if not callable(checker):
            return _OwnerDecision("unknown"), False
        try:
            value = await _maybe_await(checker(owner_type, owner_id, provider_id))
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
            # Do not expose callback text (which could contain a secret). The
            # report carries a bounded error count and the row stays intact.
            return _OwnerDecision("unknown"), True
        return self._parse_owner_decision(value), False

    @classmethod
    def _parse_owner_decision(cls, value: Any) -> _OwnerDecision:
        if isinstance(value, bool):
            return _OwnerDecision("active" if value else "orphan")
        if value is None:
            return _OwnerDecision("orphan")

        exists = cls._read_owner_field(value, "exists")
        if exists is False:
            return _OwnerDecision("orphan")
        if cls._read_owner_field(value, "active") is True:
            return _OwnerDecision("active")

        status = cls._read_owner_field(value, "status")
        if status is None and isinstance(value, (str, Enum)):
            status = value
        normalized = cls._normalize_status(status)
        if normalized in _MISSING_OWNER_STATES:
            return _OwnerDecision("orphan", status=normalized)
        if normalized in _ACTIVE_OWNER_STATES:
            return _OwnerDecision("active", status=normalized)

        terminal = cls._read_owner_field(value, "terminal")
        if terminal is True or normalized in _TERMINAL_OWNER_STATES:
            return _OwnerDecision(
                "terminal",
                status=normalized,
                retention_until=cls._optional_datetime(
                    cls._read_owner_field(value, "retention_until")
                    or cls._read_owner_field(value, "retry_until")
                    or cls._read_owner_field(value, "terminal_at")
                ),
            )
        return _OwnerDecision("unknown", status=normalized or None)

    @staticmethod
    def _read_owner_field(value: Any, name: str) -> Any:
        if isinstance(value, Mapping):
            return value.get(name)
        return getattr(value, name, None)

    @classmethod
    def _cleanup_state(
        cls,
        decision: _OwnerDecision,
        *,
        expires_at: datetime,
        before: datetime,
        created_at: datetime | None,
        terminal_retention_seconds: int,
    ) -> Literal["active", "orphan", "expired", "pending", "unknown"]:
        if decision.kind == "active":
            return "active"
        if decision.kind == "orphan":
            return "orphan"
        if decision.kind == "unknown":
            return "unknown"

        if created_at is None:
            return "pending"
        retention_at = decision.retention_until
        if retention_at is None and terminal_retention_seconds:
            retention_at = created_at + timedelta(seconds=terminal_retention_seconds)
        if retention_at is not None and retention_at > before:
            return "pending"
        if decision.status in {"success", "cleaned"}:
            return "expired"
        return "expired" if expires_at <= before else "pending"

    @staticmethod
    def _normalize_status(value: Any) -> str:
        if isinstance(value, Enum):
            value = value.value
        return str(value or "").strip().lower().replace(" ", "_")

    @staticmethod
    def _normalize_datetime(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @classmethod
    def _optional_datetime(cls, value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return cls._normalize_datetime(value)
        if isinstance(value, str):
            try:
                return cls._normalize_datetime(datetime.fromisoformat(value))
            except ValueError:
                return None
        return None

    @staticmethod
    def _emit_cleanup_metrics(
        metrics: Any | None,
        report: TaskSecretCleanupReport,
        provider_states: Mapping[tuple[str, str], int],
    ) -> None:
        if metrics is None:
            return
        for (provider_id, state), amount in provider_states.items():
            labels = {"provider": provider_id, "state": state}
            _metric_inc(metrics, "netdisk_task_secrets_total", amount, labels)
        pending_by_provider: dict[str, int] = {}
        for (provider_id, state), amount in provider_states.items():
            if state in {"active", "pending", "unknown"}:
                pending_by_provider[provider_id] = pending_by_provider.get(provider_id, 0) + amount
        for provider_id, amount in pending_by_provider.items():
            _metric_set_or_inc(
                metrics,
                "netdisk_cleanup_pending_total",
                amount,
                {"provider": provider_id, "type": "task_secret"},
            )

    async def _load_secret(
        self,
        secret_ref: str,
        *,
        owner_type: Literal["task", "batch"],
        owner_id: str,
        provider_id: str,
    ) -> EncryptedTaskSecretRecord:
        getter = getattr(self.store, "get_task_secret", None)
        if not callable(getter):
            raise RuntimeError("task secret store is unavailable")
        try:
            record = await getter(secret_ref, owner_type=owner_type, owner_id=owner_id, provider_id=provider_id)
        except TaskSecretMismatchError:
            raise NetdiskRapidError("TASK_SECRET_OWNER_MISMATCH", "task secret owner does not match") from None
        if record is None:
            raise NetdiskRapidError("TASK_SECRET_NOT_FOUND", "task secret is unavailable")
        return record

    async def _decrypt(self, secret: EncryptedTaskSecretRecord) -> dict[str, object]:
        decryptor = getattr(self.store, "decrypt_task_secret", None)
        if not callable(decryptor):
            raise RuntimeError("task secret decryptor is unavailable")
        return await decryptor(secret)

    async def _store_record(self, record: EncryptedTaskSecretRecord) -> str:
        putter = getattr(self.store, "put_task_secret", None)
        if not callable(putter):
            raise RuntimeError("task secret store is unavailable")
        return await putter(record)

    async def _store_replace(self, record: EncryptedTaskSecretRecord) -> str:
        replacer = getattr(self.store, "replace_task_secret", None)
        if callable(replacer):
            return await replacer(record)
        await self.delete_by_owner(record.owner_type, record.owner_id, record.provider_id)
        return await self._store_record(record)

    async def delete_by_owner(self, owner_type: Literal["task", "batch"], owner_id: str, provider_id: str) -> None:
        getter = getattr(self.store, "get_task_secret_by_owner", None)
        deleter = getattr(self.store, "delete_task_secret", None)
        if not callable(getter) or not callable(deleter):
            raise RuntimeError("task secret store is unavailable")
        current = await getter(owner_type=owner_type, owner_id=owner_id, provider_id=provider_id)
        if current is not None:
            await deleter(current.secret_ref)

    def _record_for(
        self,
        *,
        secret_ref: str,
        owner_type: Literal["task", "batch"],
        owner_id: str,
        provider_id: str,
        secret: ShareAccessSecret,
        expires_at: datetime,
        existing: EncryptedTaskSecretRecord | None = None,
    ) -> EncryptedTaskSecretRecord:
        blob = self._cipher().encrypt(
            self._payload(secret),
            owner_id=owner_id,
            provider_id=provider_id,
            owner_type=owner_type,
        )
        now = self._now()
        return EncryptedTaskSecretRecord(
            secret_ref=secret_ref,
            owner_type=owner_type,
            owner_id=str(owner_id).strip(),
            provider_id=str(provider_id).strip(),
            envelope_version=blob.envelope_version,
            key_id=blob.key_id,
            nonce=blob.nonce,
            ciphertext=blob.ciphertext,
            tag=blob.tag,
            expires_at=expires_at,
            created_at=(existing.created_at if existing is not None else now),
            updated_at=now,
        )

    @staticmethod
    def _normalize_password(value: object) -> str | None:
        if value is None:
            return None
        text = str(value)
        return text if text else None


async def _maybe_await(value: Any) -> Any:
    if hasattr(value, "__await__"):
        return await value
    return value


def _metric_provider_id(value: object) -> str:
    try:
        return connection_provider_id(str(value or ""))
    except NetdiskRapidError:
        return "unknown"


async def _call_list_method(method: Any, *, before: datetime, limit: int) -> Any:
    """Call store list methods across the old and new lightweight fakes."""

    try:
        parameters = signature(method).parameters
    except (TypeError, ValueError):
        parameters = {}
    accepts_kwargs = any(parameter.kind is Parameter.VAR_KEYWORD for parameter in parameters.values())
    kwargs: dict[str, Any] = {}
    if accepts_kwargs or "before" in parameters:
        kwargs["before"] = before
    if accepts_kwargs or "limit" in parameters:
        kwargs["limit"] = limit
    result = method(**kwargs)
    result = await _maybe_await(result)
    if hasattr(result, "__aiter__"):
        return [item async for item in result]
    return result or ()


def _metric_inc(metrics: Any, name: str, value: int, labels: Mapping[str, str]) -> None:
    if value <= 0:
        return
    if isinstance(metrics, Mapping):
        key = (name, tuple(sorted(labels.items())))
        # Mutable mappings are accepted for small test/runtime adapters. A
        # read-only mapping simply has no mutation API and is left untouched.
        try:
            metrics[key] = int(metrics.get(key, 0)) + value  # type: ignore[index]
        except (AttributeError, TypeError):
            return
        return
    increment = getattr(metrics, "inc", None) or getattr(metrics, "increment", None)
    if callable(increment):
        try:
            increment(name, value, labels=labels)
        except TypeError:
            increment(name, labels=labels, value=value)
        return
    if callable(metrics):
        metrics(name, value=value, labels=dict(labels))


def _metric_set_or_inc(metrics: Any, name: str, value: int, labels: Mapping[str, str]) -> None:
    setter = getattr(metrics, "set_gauge", None) or getattr(metrics, "set", None)
    if callable(setter):
        try:
            setter(name, value, labels=labels)
        except TypeError:
            setter(name, labels=labels, value=value)
        return
    _metric_inc(metrics, name, value, labels)
