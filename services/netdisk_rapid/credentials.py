from __future__ import annotations

import asyncio
import base64
import copy
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from domain.netdisk_connections.models import CredentialPayload
from integrations.netdisk_connections.crypto import CredentialFileLock, CredentialVault, EncryptedBlob, Keyring, TaskSecretCipher
from integrations.netdisk_connections.store_errors import TaskSecretConflictError, TaskSecretMismatchError
from integrations.netdisk_connections.task_secret_record import EncryptedTaskSecretRecord
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch
from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS, connection_provider_id

SOURCE_FIELDS: dict[str, tuple[str, ...]] = {
    "aliyun": ("refresh_token", "access_token", "user_id", "drive_id", "temp_dir_id"),
    "baidu": ("cookie", "access_token", "refresh_token", "client_id", "client_secret", "temp_dir_id", "temp_dir_path"),
    "quark": ("cookie", "temp_dir_id"),
    "uc": ("cookie", "temp_dir_id"),
    "pan123": ("access_token", "auth_protocol"),
    "pikpak": (
        "access_token",
        "refresh_token",
        "client_id",
        "client_secret",
        "device_id",
        "captcha_token",
        "captcha_sign",
        "captcha_timestamp",
        "client_version",
        "package_name",
        "user_agent",
    ),
    "cloud189": ("cookie", "session_key", "session_secret", "temp_dir_id"),
    "thunder": (
        "access_token",
        "refresh_token",
        "client_id",
        "client_secret",
        "device_id",
        "user_id",
        "captcha_token",
        "captcha_sign",
        "captcha_timestamp",
        "client_version",
        "package_name",
        "user_agent",
        "temp_dir_id",
    ),
    "guangya": ("access_token", "refresh_token", "client_id", "device_id", "user_id", "temp_dir_id"),
}
_UNSET_SECRET = object()


class RapidCredentialStore:
    """Use the existing Rapid JSON KV table for encrypted source material."""

    def __init__(self, rapid_store: Any, *, settings: Any | None = None) -> None:
        self.rapid_store = rapid_store
        self.settings = settings
        self._keyring: Keyring | None = None
        self._task_cipher: TaskSecretCipher | None = None
        self._vault: CredentialVault | None = None
        if not hasattr(rapid_store, "_rapid_crypto_lock"):
            rapid_store._rapid_crypto_lock = asyncio.Lock()
        self._crypto_lock = rapid_store._rapid_crypto_lock
        self._locks: dict[str, asyncio.Lock] = {}
        if not hasattr(rapid_store, "_credential_memory"):
            rapid_store._credential_memory = {}

    @property
    def keyring(self) -> Keyring:
        if self._keyring is None:
            raise NetdiskRapidError("CREDENTIAL_KEY_MISSING", "credential encryption is not initialized")
        return self._keyring

    @property
    def task_cipher(self) -> TaskSecretCipher:
        if self._task_cipher is None:
            raise NetdiskRapidError("CREDENTIAL_KEY_MISSING", "credential encryption is not initialized")
        return self._task_cipher

    async def initialize(self) -> None:
        async with self._crypto_lock:
            if self._keyring is not None:
                return
            encrypted = bool(await self._list("source_credential") or await self._list("task_secret"))
            path = getattr(self.rapid_store, "_db_path", None)
            if path is not None:
                self._keyring = await asyncio.to_thread(_locked_keyring, Path(path).parent / ".rapid_credentials_key", encrypted)
            else:
                if not hasattr(self.rapid_store, "_rapid_keyring"):
                    self.rapid_store._rapid_keyring = Keyring.from_key(__import__("secrets").token_bytes(32))
                self._keyring = self.rapid_store._rapid_keyring
            self._vault = CredentialVault(self._keyring)
            self._task_cipher = TaskSecretCipher(self._keyring)

    async def _get(self, kind: str, key: str) -> dict[str, Any] | None:
        getter = getattr(self.rapid_store, "_get", None)
        if callable(getter):
            return await getter(kind, key)
        return copy.deepcopy(self.rapid_store._credential_memory.get((kind, key)))

    async def _put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        putter = getattr(self.rapid_store, "_put", None)
        if callable(putter):
            await putter(kind, key, value)
        else:
            self.rapid_store._credential_memory[(kind, key)] = copy.deepcopy(value)

    async def _delete(self, kind: str, key: str) -> None:
        deleter = getattr(self.rapid_store, "_delete", None)
        if callable(deleter):
            await deleter(kind, key)
        else:
            self.rapid_store._credential_memory.pop((kind, key), None)

    async def _list(self, kind: str) -> tuple[tuple[str, dict[str, Any]], ...]:
        lister = getattr(self.rapid_store, "_list_kind", None)
        if callable(lister):
            return await lister(kind)
        return tuple((key, copy.deepcopy(value)) for (row_kind, key), value in self.rapid_store._credential_memory.items() if row_kind == kind)

    async def _compare_and_update(self, expected, updates) -> bool:
        mutate = getattr(self.rapid_store, "_compare_and_update_kv", None)
        if callable(mutate):
            return await mutate(expected, updates)
        memory = self.rapid_store._credential_memory
        if any(memory.get(key) != value for key, value in expected.items()):
            return False
        for key, value in updates.items():
            if value is None:
                memory.pop(key, None)
            else:
                memory[key] = copy.deepcopy(value)
        return True

    async def configure_source(self, provider_id: str, values: dict[str, object]) -> dict[str, object]:
        provider_id = connection_provider_id(provider_id)
        allowed = SOURCE_FIELDS.get(provider_id)
        if allowed is None or not isinstance(values, dict) or any(key not in allowed for key in values):
            raise NetdiskRapidError("CREDENTIAL_FIELDS_INVALID", "source credential fields are invalid")
        normalized: dict[str, str] = {}
        for key, value in values.items():
            if not isinstance(value, str) or len(value) > 16384:
                raise NetdiskRapidError("CREDENTIAL_FIELDS_INVALID", "source credential values are invalid")
            if value.strip():
                normalized[key] = value.strip()
        if provider_id == "pan123":
            normalized.setdefault("auth_protocol", "pan123_web")
        await self.initialize()
        async with self._locks.setdefault(provider_id, asyncio.Lock()):
            current = await self._get("source_credential", provider_id)
            revision = int(current["revision"]) if current else 0
            principal = None
            if current is not None:
                assert self._vault is not None
                existing = self._vault.decrypt(_blob(current), provider_id=provider_id, account_id=provider_id, schema_version=1)
                material = dict(existing["values"])
                for key, value in values.items():
                    if value.strip():
                        material[key] = value.strip()
                    else:
                        material.pop(key, None)
                # 续期写入的 expires_in / token_type 等不在可配置字段里；可配置字段全清空即整体清除。
                normalized = material if any(material.get(key) for key in allowed) else {}
            await self._save_credential(provider_id, revision + 1, CredentialPayload(normalized, principal), expected=current)
        return {"provider_id": provider_id, "configured": bool(normalized), "revision": revision + 1}

    async def _save_credential(self, provider_id: str, revision: int, credential: CredentialPayload, *, expected) -> None:
        assert self._vault is not None
        blob = self._vault.encrypt(
            {"values": dict(credential.values), "principal_key": credential.principal_key}, provider_id=provider_id, account_id=provider_id, schema_version=1
        )
        if not await self._compare_and_update(
            {("source_credential", provider_id): expected},
            {("source_credential", provider_id): {**_blob_record(blob), "revision": revision, "configured": bool(credential.values)}},
        ):
            raise NetdiskRapidError("CREDENTIAL_REVISION_CONFLICT", "source credential changed during update")

    async def update_credential(self, account_id: str, expected_revision: int, credential: CredentialPayload) -> Any:
        await self.initialize()
        async with self._locks.setdefault(account_id, asyncio.Lock()):
            current = await self._get("source_credential", account_id)
            if current is None or current["revision"] != expected_revision:
                raise NetdiskRapidError("CREDENTIAL_REVISION_CONFLICT", "source credential changed during refresh")
            await self._save_credential(account_id, expected_revision + 1, credential, expected=current)
        return await self.get_account(account_id)

    async def get_account(self, account_id: str) -> Any | None:
        if account_id == "pan115":
            return SimpleNamespace(provider_id="pan115", credential_revision=1)
        row = await self._get("source_credential", account_id)
        return SimpleNamespace(provider_id=account_id, credential_revision=row["revision"]) if row else None

    async def get_provider_default(self, provider_id: str) -> str | None:
        provider_id = connection_provider_id(provider_id)
        # 清除凭据后行仍在（保留 revision 供 CAS），但不能再被当成默认账号，否则匿名可读来源会走空凭据租约。
        return provider_id if _row_configured(await self._get("source_credential", provider_id)) else None

    @asynccontextmanager
    async def lease(self, account_id: str):
        if account_id == "pan115":
            raw = getattr(self.settings, "CLOUD115_COOKIE", "")
            cookie = raw.strip() if isinstance(raw, str) else ""
            if not cookie:
                raise NetdiskRapidError("TARGET_AUTH_MISSING", "115 Cookie is not configured")
            yield CredentialPayload({"cookie": cookie})
            return
        await self.initialize()
        row = await self._get("source_credential", account_id)
        if not _row_configured(row):
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "source credentials are not configured")
        assert self._vault is not None
        material = self._vault.decrypt(_blob(row), provider_id=account_id, account_id=account_id, schema_version=1)
        yield CredentialPayload(material["values"], material.get("principal_key"))

    async def public_sources(self) -> list[dict[str, object]]:
        rows = dict(await self._list("source_credential"))
        return [
            {
                "provider": spec.name,
                "provider_id": connection_provider_id(spec.name),
                "label": spec.display_name,
                "configured": bool(rows.get(connection_provider_id(spec.name), {}).get("configured", connection_provider_id(spec.name) in rows)),
                "fields": SOURCE_FIELDS[connection_provider_id(spec.name)],
            }
            for spec in SUPPORTED_SHARE_PROVIDERS
        ]

    async def put_task_secret(self, record: EncryptedTaskSecretRecord) -> str:
        owner_key = _secret_owner_key(record)
        pointer = await self._get("task_secret_owner", owner_key)
        if not await self._compare_and_update(
            {("task_secret_owner", owner_key): pointer, ("task_secret", record.secret_ref): None},
            {("task_secret_owner", owner_key): {"secret_ref": record.secret_ref}, ("task_secret", record.secret_ref): _secret_record(record)},
        ):
            raise TaskSecretConflictError("task secret changed during creation")
        return record.secret_ref

    async def get_task_secret(self, secret_ref: str, *, owner_type: str, owner_id: str, provider_id: str) -> EncryptedTaskSecretRecord | None:
        row = await self._get("task_secret", secret_ref)
        if row is None:
            return None
        record = _secret(row)
        if (record.owner_type, record.owner_id, record.provider_id) != (owner_type, owner_id, provider_id):
            raise TaskSecretMismatchError("task secret belongs to another owner")
        return record

    async def get_task_secret_by_owner(self, *, owner_type: str, owner_id: str, provider_id: str) -> EncryptedTaskSecretRecord | None:
        pointer = await self._get("task_secret_owner", _secret_owner_key_fields(owner_type, owner_id, provider_id))
        if pointer is not None:
            return await self.get_task_secret(pointer["secret_ref"], owner_type=owner_type, owner_id=owner_id, provider_id=provider_id)
        records = []
        for _, row in await self._list("task_secret"):
            if (row["owner_type"], row["owner_id"], row["provider_id"]) == (owner_type, owner_id, provider_id):
                records.append(_secret(row))
        if len(records) > 1:
            raise TaskSecretConflictError("task secret owner has ambiguous records")
        return records[0] if records else None

    async def replace_task_secret(self, record: EncryptedTaskSecretRecord, *, expected=_UNSET_SECRET) -> str:
        current = await self.get_task_secret_by_owner(owner_type=record.owner_type, owner_id=record.owner_id, provider_id=record.provider_id)
        if expected is not _UNSET_SECRET and current != expected:
            raise TaskSecretConflictError("task secret changed during replacement")
        owner_key = _secret_owner_key(record)
        pointer = await self._get("task_secret_owner", owner_key)
        checks = {("task_secret_owner", owner_key): pointer, ("task_secret", record.secret_ref): None}
        if current is not None:
            checks[("task_secret", current.secret_ref)] = _secret_record(current)
            if pointer is not None and pointer.get("secret_ref") != current.secret_ref:
                raise TaskSecretConflictError("task secret changed during replacement")
        if not await self._compare_and_update(
            checks,
            {("task_secret", record.secret_ref): _secret_record(record), ("task_secret_owner", owner_key): {"secret_ref": record.secret_ref}},
        ):
            raise TaskSecretConflictError("task secret changed during replacement")
        return record.secret_ref

    async def restore_task_secret(self, replacement: EncryptedTaskSecretRecord, previous: EncryptedTaskSecretRecord | None) -> None:
        owner_key = _secret_owner_key(replacement)
        checks = {("task_secret_owner", owner_key): {"secret_ref": replacement.secret_ref}}
        if previous is not None:
            checks[("task_secret", previous.secret_ref)] = _secret_record(previous)
        if not await self._compare_and_update(
            checks,
            {("task_secret", replacement.secret_ref): None, ("task_secret_owner", owner_key): {"secret_ref": previous.secret_ref} if previous else None},
        ):
            raise TaskSecretConflictError("newer task secret replacement cannot be rolled back")

    async def commit_task_secret_replacement(self, replacement, previous, task, patch):
        owner_key = _secret_owner_key(replacement)
        current = await self.get_task_secret_by_owner(owner_type=replacement.owner_type, owner_id=replacement.owner_id, provider_id=replacement.provider_id)
        if current != previous:
            raise TaskSecretConflictError("task secret changed during retry")
        pointer = await self._get("task_secret_owner", owner_key)
        checks = {("task_secret_owner", owner_key): pointer, ("task_secret", replacement.secret_ref): None}
        if previous is not None:
            checks[("task_secret", previous.secret_ref)] = _secret_record(previous)
            if pointer is not None and pointer.get("secret_ref") != previous.secret_ref:
                raise TaskSecretConflictError("task secret changed during retry")
        return await self.rapid_store.compare_and_update_task(
            task,
            patch,
            kv_expected=checks,
            kv_updates={
                ("task_secret", replacement.secret_ref): _secret_record(replacement),
                ("task_secret_owner", owner_key): {"secret_ref": replacement.secret_ref},
            },
        )

    async def finalize_task_secret_replacement(self, replacement, previous) -> None:
        owner_getter = getattr(self.rapid_store, "get_task" if replacement.owner_type == "task" else "get_batch", None)
        owner = await owner_getter(replacement.owner_id) if callable(owner_getter) else None
        if owner is None or owner.source_secret_ref != replacement.secret_ref:
            raise TaskSecretConflictError("task secret replacement is not committed")
        owner_key = _secret_owner_key(replacement)
        checks = {("task_secret_owner", owner_key): {"secret_ref": replacement.secret_ref}}
        updates = {}
        # A process may stop after changing the owner pointer but before the task commit.
        # Once this replacement is committed, all older rows for this owner are unreferenced.
        for secret_ref, row in await self._list("task_secret"):
            if secret_ref != replacement.secret_ref and (row["owner_type"], row["owner_id"], row["provider_id"]) == (
                replacement.owner_type,
                replacement.owner_id,
                replacement.provider_id,
            ):
                checks[("task_secret", secret_ref)] = row
                updates[("task_secret", secret_ref)] = None
        if not await self._compare_and_update(checks, updates):
            raise TaskSecretConflictError("task secret changed during finalization")

    async def update_task_secret_expiry(
        self, secret_ref: str, *, owner_type: str, owner_id: str, provider_id: str, expires_at: datetime
    ) -> EncryptedTaskSecretRecord | None:
        record = await self.get_task_secret(secret_ref, owner_type=owner_type, owner_id=owner_id, provider_id=provider_id)
        if record is None:
            return None
        record = replace(record, expires_at=expires_at, updated_at=datetime.now(UTC))
        previous = await self._get("task_secret", secret_ref)
        if previous is None or not await self._compare_and_update(
            {("task_secret", secret_ref): previous}, {("task_secret", secret_ref): _secret_record(record)}
        ):
            raise TaskSecretConflictError("task secret changed during renewal")
        return record

    async def delete_task_secret(self, secret_ref: str) -> None:
        row = await self._get("task_secret", secret_ref)
        if row is None:
            return
        owner_key = _secret_owner_key(_secret(row))
        pointer = await self._get("task_secret_owner", owner_key)
        updates = {("task_secret", secret_ref): None}
        if pointer is not None and pointer.get("secret_ref") == secret_ref:
            updates[("task_secret_owner", owner_key)] = None
        if not await self._compare_and_update({("task_secret", secret_ref): row, ("task_secret_owner", owner_key): pointer}, updates):
            raise TaskSecretConflictError("task secret changed during deletion")

    async def release_task_secret(self, task) -> bool:
        if task.status not in {TaskStatus.CANCELLED, TaskStatus.CANCEL_REQUESTED, TaskStatus.SUCCESS, TaskStatus.SKIPPED, TaskStatus.CLEANED}:
            return False
        secret_ref = task.source_secret_ref
        if not secret_ref:
            return False
        row = await self._get("task_secret", secret_ref)
        if row is None:
            return False
        record = _secret(row)
        if (record.owner_type, record.owner_id, record.provider_id) != ("task", task.task_id, connection_provider_id(task.provider)):
            raise TaskSecretMismatchError("task secret belongs to another owner")
        owner_key = _secret_owner_key(record)
        pointer = await self._get("task_secret_owner", owner_key)
        updates = {("task_secret", secret_ref): None}
        if pointer is not None and pointer.get("secret_ref") == secret_ref:
            updates[("task_secret_owner", owner_key)] = None
        try:
            await self.rapid_store.compare_and_update_task(
                task,
                TransferTaskPatch(source_secret_ref=None),
                kv_expected={("task_secret", secret_ref): row, ("task_secret_owner", owner_key): pointer},
                kv_updates=updates,
            )
        except NetdiskRapidError as exc:
            if exc.code != "TASK_RETRY_CONFLICT":
                raise
            return False
        return True

    async def decrypt_task_secret(self, record: EncryptedTaskSecretRecord) -> dict[str, object]:
        await self.initialize()
        return self.task_cipher.decrypt(_blob(asdict(record)), owner_type=record.owner_type, owner_id=record.owner_id, provider_id=record.provider_id)

    async def list_expired_task_secrets(self, *, before: datetime, limit: int) -> tuple[EncryptedTaskSecretRecord, ...]:
        return tuple(_secret(row) for _, row in await self._list("task_secret") if datetime.fromisoformat(row["expires_at"]) <= before)[:limit]


def _blob_record(blob: EncryptedBlob) -> dict[str, object]:
    return {
        "envelope_version": blob.envelope_version,
        "key_id": blob.key_id,
        **{name: base64.b64encode(getattr(blob, name)).decode("ascii") for name in ("nonce", "ciphertext", "tag")},
    }


def _locked_keyring(path, encrypted):
    with CredentialFileLock(path.with_suffix(".lock"), exclusive=True):
        return Keyring(path, encrypted_rows=encrypted)


def _secret_owner_key(record):
    return _secret_owner_key_fields(record.owner_type, record.owner_id, record.provider_id)


def _secret_owner_key_fields(owner_type, owner_id, provider_id):
    return __import__("json").dumps([owner_type, owner_id, provider_id], separators=(",", ":"))


def _row_configured(row: dict[str, Any] | None) -> bool:
    # 早期行没有 configured 标记：只要存在就视为已配置（与 public_sources 的回退一致）。
    return bool(row) and bool(row.get("configured", True))


def _blob(row: dict[str, Any]) -> EncryptedBlob:
    return EncryptedBlob(
        int(row["envelope_version"]),
        row["key_id"],
        *(base64.b64decode(row[name], validate=True) if isinstance(row[name], str) else row[name] for name in ("nonce", "ciphertext", "tag")),
    )


def _secret_record(record: EncryptedTaskSecretRecord) -> dict[str, Any]:
    row = asdict(record)
    row.update(_blob_record(_blob(row)))
    for name in ("expires_at", "created_at", "updated_at"):
        row[name] = row[name].isoformat() if row[name] is not None else None
    return row


def _secret(row: dict[str, Any]) -> EncryptedTaskSecretRecord:
    values = dict(row)
    for name in ("nonce", "ciphertext", "tag"):
        values[name] = base64.b64decode(values[name], validate=True)
    for name in ("expires_at", "created_at", "updated_at"):
        values[name] = datetime.fromisoformat(values[name]) if values[name] is not None else None
    return EncryptedTaskSecretRecord(**values)
