from __future__ import annotations

import base64
import hmac
import json
import os
import sqlite3
import stat
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Self

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.sqlite_readonly import read_snapshot
from integrations.netdisk_connections.crypto import (
    CredentialDecryptError,
    CredentialEncryptError,
    CredentialKeyringError,
    CredentialVault,
    EncryptedBlob,
    Keyring,
)

_KEYRING_NAME = "keyring.json"
_MAX_KEYRING_BYTES = 4096
_REQUEST_HMAC_CONTEXT = b"subnotifyhub/media-workflows/request-hmac/v1"
_PURPOSES = frozenset(
    {
        "share_access",
        "playback_grant",
        "legacy_strm_backup",
        "search_credential",
        "telegram_user_session",
        "recycle_password",
    }
)


def _db_path(path: str | Path) -> Path:
    result = Path(path).expanduser().resolve()
    if not result.name or result.name == _KEYRING_NAME:
        raise MediaWorkflowError("MEDIA_KEY_INVALID", "invalid database path for media keyring")
    return result


def keyring_path(db_path: str | Path) -> Path:
    """The keyring a media database uses: keyring.json in the database's own directory."""
    return _db_path(db_path).with_name(_KEYRING_NAME)


def _read_keyring(path: Path) -> Keyring:
    # Keyring(path) may change file permissions. Load the same format through
    # from_keys so runtime checks preserve the original file permissions.
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError:
        raise MediaWorkflowError("MEDIA_KEY_INVALID", "media keyring cannot be opened") from None

    try:
        with os.fdopen(descriptor, "rb") as handle:
            metadata = os.fstat(handle.fileno())
            if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) not in {0o400, 0o600}:
                raise ValueError
            encoded = handle.read(_MAX_KEYRING_BYTES + 1)
        if len(encoded) > _MAX_KEYRING_BYTES:
            raise ValueError
        document = json.loads(encoded.decode("utf-8"))
        if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != Keyring.version:
            raise ValueError
        keys = document["keys"]
        active_key_id = document["active_key_id"]
        if not isinstance(keys, dict) or not 1 <= len(keys) <= 2 or not isinstance(active_key_id, str):
            raise ValueError
        decoded_keys = {key_id: base64.b64decode(encoded, validate=True) for key_id, encoded in keys.items()}
        return Keyring.from_keys(decoded_keys, active_key_id=active_key_id)
    except (OSError, TypeError, ValueError, KeyError, CredentialKeyringError):
        raise MediaWorkflowError("MEDIA_KEY_INVALID", "media keyring is invalid") from None


def _database_key_ids(path: Path) -> set[str]:
    try:
        path.lstat()
    except FileNotFoundError:
        return set()
    except OSError:
        raise MediaWorkflowError("MEDIA_SCHEMA_MISMATCH", "media secret references cannot be checked") from None

    def read(connection: sqlite3.Connection) -> set[str]:
        has_secrets = connection.execute("SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'mw_secrets'").fetchone()
        if has_secrets is None:
            return set()
        return {row[0] for row in connection.execute("SELECT DISTINCT key_id FROM mw_secrets")}

    try:
        return read_snapshot(path, read)
    except (OSError, sqlite3.Error):
        raise MediaWorkflowError("MEDIA_SCHEMA_MISMATCH", "media secret references cannot be checked") from None


def _publish_keyring(path: Path) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".media-keyring-", dir=path.parent) as temporary:
            staged = Path(temporary) / path.name
            Keyring(staged)
            # Publish only a fully written keyring. A competing initializer
            # can win this link, in which case its keyring is checked below.
            try:
                os.link(staged, path)
            except FileExistsError:
                pass
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except (OSError, CredentialKeyringError):
        raise MediaWorkflowError("MEDIA_KEY_INVALID", "media keyring could not be initialized") from None


def _scope(purpose: str, owner_ref: str, secret_ref: str) -> tuple[str, str]:
    if purpose not in _PURPOSES or not owner_ref or not secret_ref:
        raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "media secret scope is invalid")
    return f"media-workflows:{purpose}", json.dumps((owner_ref, secret_ref), separators=(",", ":"))


class MediaSecretVault:
    """Encrypt media secrets and sign canonical requests with separate key material."""

    def __init__(self, keyring: Keyring) -> None:
        self._vault = CredentialVault(keyring)
        self._request_key = hmac.digest(keyring.active_key(), _REQUEST_HMAC_CONTEXT, "sha256")

    @classmethod
    def open(cls, db_path: str | Path) -> Self:
        path = _db_path(db_path)
        try:
            keyring = _read_keyring(path.with_name(_KEYRING_NAME))
        except FileNotFoundError:
            raise MediaWorkflowError("MEDIA_KEY_MISSING", "media key is missing") from None
        if not _database_key_ids(path).issubset(keyring.keys):
            raise MediaWorkflowError("MEDIA_KEY_MISSING", "media key for stored secrets is missing")
        return cls(keyring)

    @classmethod
    def initialize(cls, db_path: str | Path) -> Self:
        path = _db_path(db_path)
        keyring_path = path.with_name(_KEYRING_NAME)
        try:
            keyring_path.lstat()
        except FileNotFoundError:
            if not _database_key_ids(path):
                _publish_keyring(keyring_path)
        except OSError:
            raise MediaWorkflowError("MEDIA_KEY_INVALID", "media keyring cannot be opened") from None
        return cls.open(path)

    def encrypt(self, payload: Mapping[str, object], *, purpose: str, secret_ref: str, owner_ref: str) -> EncryptedBlob:
        provider_id, account_id = _scope(purpose, owner_ref, secret_ref)
        try:
            return self._vault.encrypt(dict(payload), provider_id=provider_id, account_id=account_id, schema_version=1)
        except CredentialEncryptError:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "media secret could not be encrypted") from None

    def decrypt(self, blob: EncryptedBlob, *, purpose: str, secret_ref: str, owner_ref: str) -> dict[str, object]:
        provider_id, account_id = _scope(purpose, owner_ref, secret_ref)
        try:
            return self._vault.decrypt(blob, provider_id=provider_id, account_id=account_id, schema_version=1)
        except CredentialDecryptError:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "media secret could not be decrypted") from None

    def request_hmac(self, payload: bytes) -> str:
        return hmac.digest(self._request_key, payload, "sha256").hex()
