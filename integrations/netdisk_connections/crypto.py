from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import tempfile
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from Crypto.Cipher import AES

from core.data_paths import resolve_file_with_data_fallback

_KEY_BYTES = 32
_NONCE_BYTES = 12
_TAG_BYTES = 16
_KEYRING_VERSION = 1
_DEFAULT_KEY_PATH = "/data/.netdisk_credentials_key"
_DEFAULT_KEY_FALLBACK = ".netdisk_credentials_key"


class CredentialKeyringError(RuntimeError):
    code = "CREDENTIAL_KEYRING_INVALID"


class CredentialKeyMissingError(CredentialKeyringError):
    code = "CREDENTIAL_KEY_MISSING"


class CredentialEncryptError(RuntimeError):
    code = "CREDENTIAL_ENCRYPT_FAILED"


class CredentialDecryptError(RuntimeError):
    code = "CREDENTIAL_DECRYPT_FAILED"


class CredentialLockUnavailableError(RuntimeError):
    code = "CREDENTIAL_LOCK_UNAVAILABLE"


class CredentialLockBusyError(RuntimeError):
    code = "CREDENTIAL_ROTATION_BUSY"


class CredentialFileLock(AbstractContextManager["CredentialFileLock"]):
    """Strict POSIX advisory lock used by runtimes and maintenance tooling.

    A missing locking primitive is an operational error, never a no-op.  The
    lock file contains no application data and is kept at mode ``0600``.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        shared: bool = False,
        exclusive: bool = False,
        blocking: bool = True,
        timeout_sec: float = 10.0,
    ) -> None:
        if shared == exclusive:
            raise ValueError("select exactly one lock mode")
        self.path = Path(path).expanduser()
        self.shared = bool(shared)
        self.exclusive = bool(exclusive)
        self.blocking = bool(blocking)
        self.timeout_sec = max(0.0, float(timeout_sec))
        self._file: object | None = None
        self._locked = False

    def __enter__(self) -> "CredentialFileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            import fcntl
        except (ImportError, AttributeError) as exc:
            raise CredentialLockUnavailableError("POSIX advisory locking is unavailable") from exc
        try:
            handle = open(self.path, "a+b")
            os.fchmod(handle.fileno(), 0o600)
        except OSError as exc:
            raise CredentialLockUnavailableError("credential lock cannot be opened") from exc
        operation = fcntl.LOCK_SH if self.shared else fcntl.LOCK_EX
        if not self.blocking:
            operation |= fcntl.LOCK_NB
        started = time.monotonic()
        try:
            while True:
                try:
                    fcntl.flock(handle.fileno(), operation)
                    break
                except BlockingIOError:
                    if not self.blocking:
                        raise CredentialLockBusyError("credential rotation is busy") from None
                    if self.timeout_sec and time.monotonic() - started >= self.timeout_sec:
                        raise CredentialLockBusyError("credential lock acquisition timed out") from None
                    time.sleep(0.05)
            self._file = handle
            self._locked = True
            return self
        except Exception:
            try:
                handle.close()
            except OSError:
                pass
            raise

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        handle = self._file
        self._file = None
        self._locked = False
        if handle is None:
            return None
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)  # type: ignore[union-attr]
        finally:
            handle.close()  # type: ignore[union-attr]
        return None


@dataclass(frozen=True, slots=True)
class EncryptedBlob:
    envelope_version: int
    key_id: str
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)
    tag: bytes = field(repr=False)

    def as_record(self) -> dict[str, object]:
        return {
            "envelope_version": self.envelope_version,
            "key_id": self.key_id,
            "nonce": self.nonce,
            "ciphertext": self.ciphertext,
            "tag": self.tag,
        }


def _key_id(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def _decode_key(text: object) -> bytes:
    if not isinstance(text, str):
        raise CredentialKeyringError("keyring key encoding is invalid")
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
    except (ValueError, TypeError, UnicodeError):
        raise CredentialKeyringError("keyring key encoding is invalid") from None
    if len(raw) != _KEY_BYTES:
        raise CredentialKeyringError("keyring key length is invalid")
    return raw


class Keyring:
    """Version-1 keyring with at most two validated AES-256 keys."""

    version = _KEYRING_VERSION

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        keyring_path: str | Path | None = None,
        encrypted_rows: bool = False,
        has_encrypted_rows: bool | None = None,
        db_has_ciphertext: bool | None = None,
        create: bool = True,
    ) -> None:
        if has_encrypted_rows is not None:
            encrypted_rows = bool(has_encrypted_rows)
        if db_has_ciphertext is not None:
            encrypted_rows = bool(db_has_ciphertext)
        if keyring_path is not None:
            if path is not None and Path(path) != Path(keyring_path):
                raise CredentialKeyringError("conflicting keyring paths")
            path = keyring_path
        if path is None:
            resolved, _ = resolve_file_with_data_fallback(_DEFAULT_KEY_PATH, fallback_name=_DEFAULT_KEY_FALLBACK)
            self.path = resolved
        else:
            self.path = Path(path)
        self.path = self.path.expanduser()
        self._keys: dict[str, bytes]
        self._active_key_id: str
        if self.path.exists():
            self._load()
        elif encrypted_rows:
            raise CredentialKeyMissingError("credential key is missing")
        elif create:
            self._keys = {}
            self._active_key_id = ""
            self._install_new_key()
            self.save()
        else:
            raise CredentialKeyMissingError("credential key is missing")

    @classmethod
    def from_key(cls, key: bytes) -> "Keyring":
        if not isinstance(key, (bytes, bytearray)):
            raise CredentialKeyringError("keyring key type is invalid")
        raw = bytes(key)
        if len(raw) != _KEY_BYTES:
            raise CredentialKeyringError("keyring key length is invalid")
        obj = cls.__new__(cls)
        obj.path = Path(":memory:")
        obj._keys = {_key_id(raw): raw}
        obj._active_key_id = _key_id(raw)
        return obj

    @classmethod
    def from_keys(cls, keys: Mapping[str, bytes], *, active_key_id: str, path: str | Path = ":memory:") -> "Keyring":
        if not 1 <= len(keys) <= 2 or active_key_id not in keys:
            raise CredentialKeyringError("keyring shape is invalid")
        obj = cls.__new__(cls)
        obj.path = Path(path)
        obj._keys = {}
        for key_id, raw in keys.items():
            if not isinstance(raw, (bytes, bytearray)) or len(raw) != _KEY_BYTES or _key_id(bytes(raw)) != key_id:
                raise CredentialKeyringError("keyring id does not match key")
            obj._keys[str(key_id)] = bytes(raw)
        obj._active_key_id = active_key_id
        return obj

    def clone(self, *, active_key_id: str | None = None) -> "Keyring":
        return self.from_keys(self._keys, active_key_id=active_key_id or self._active_key_id)

    @property
    def active_key_id(self) -> str:
        return self._active_key_id

    @property
    def keys(self) -> Mapping[str, bytes]:
        return MappingProxyType(dict(self._keys))

    def active_key(self) -> bytes:
        return self.key(self._active_key_id)

    def key(self, key_id: str) -> bytes:
        try:
            return self._keys[key_id]
        except KeyError:
            raise CredentialKeyMissingError("credential key is missing") from None

    def save(self) -> None:
        if str(self.path) == ":memory:":
            return
        parent = self.path.parent
        parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": _KEYRING_VERSION,
            "active_key_id": self._active_key_id,
            "keys": {key_id: base64.b64encode(raw).decode("ascii") for key_id, raw in sorted(self._keys.items())},
        }
        encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
        fd, temporary = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=str(parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            # Persist the directory entry as well as the file contents.  This
            # is required for crash recovery after an atomic rename.
            directory_fd = os.open(str(parent), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def stage_new_key(self, raw: bytes) -> str:
        """Atomically persist ``old + new`` while keeping old active.

        Repeating the same key is intentionally idempotent so a rotate command
        can recover after a process crash at any state boundary.
        """
        if not isinstance(raw, (bytes, bytearray)) or len(raw) != _KEY_BYTES:
            raise CredentialKeyringError("keyring key length is invalid")
        material = bytes(raw)
        key_id = _key_id(material)
        existing = self._keys.get(key_id)
        if existing is not None:
            if existing != material:
                raise CredentialKeyringError("keyring key does not match id")
            return key_id
        if len(self._keys) >= 2:
            raise CredentialKeyringError("keyring already contains two keys")
        self._keys[key_id] = material
        self.save()
        return key_id

    def activate(self, key_id: str) -> None:
        if key_id not in self._keys:
            raise CredentialKeyMissingError("credential key is missing")
        self._active_key_id = key_id
        self.save()

    def prune_old(self) -> None:
        active = self.active_key()
        self._keys = {self._active_key_id: active}
        self.save()

    def rotate(self, raw: bytes | None = None) -> str:
        """Stage a second key without changing the active key."""
        return self.stage_new_key(raw if raw is not None else secrets.token_bytes(_KEY_BYTES))

    def _install_new_key(self) -> None:
        raw = secrets.token_bytes(_KEY_BYTES)
        key_id = _key_id(raw)
        self._keys[key_id] = raw
        self._active_key_id = key_id

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise CredentialKeyringError("keyring cannot be read") from None
        if not isinstance(data, dict) or data.get("version") != _KEYRING_VERSION:
            raise CredentialKeyringError("unsupported keyring version")
        keys_data = data.get("keys")
        active = data.get("active_key_id")
        if not isinstance(keys_data, dict) or not 1 <= len(keys_data) <= 2 or not isinstance(active, str):
            raise CredentialKeyringError("keyring shape is invalid")
        keys: dict[str, bytes] = {}
        for key_id, encoded in keys_data.items():
            if not isinstance(key_id, str):
                raise CredentialKeyringError("keyring id is invalid")
            raw = _decode_key(encoded)
            if _key_id(raw) != key_id:
                raise CredentialKeyringError("keyring id does not match key")
            keys[key_id] = raw
        if active not in keys:
            raise CredentialKeyringError("active key is missing")
        self._keys = keys
        self._active_key_id = active
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass


def _component(value: object, name: str) -> str:
    text = str(value)
    if not text or "\x00" in text:
        raise CredentialEncryptError(f"invalid {name}")
    return text


def _json_payload(payload: Mapping[str, object]) -> bytes:
    try:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise CredentialEncryptError("credential payload is not serializable") from None


def _aad(prefix: str, *parts: object) -> bytes:
    return ("\x00".join((prefix, *(_component(part, "aad component") for part in parts)))).encode("utf-8")


class _CipherBase:
    def __init__(
        self,
        keyring: Keyring | bytes | None = None,
        *,
        keyring_path: str | Path | None = None,
        encrypted_rows: bool = False,
        has_encrypted_rows: bool | None = None,
        key: bytes | None = None,
        master_key: bytes | None = None,
    ) -> None:
        if key is not None or master_key is not None:
            keyring = Keyring.from_key(key if key is not None else master_key)  # type: ignore[arg-type]
        if isinstance(keyring, (bytes, bytearray)):
            keyring = Keyring.from_key(bytes(keyring))
        self.keyring = keyring or Keyring(keyring_path, encrypted_rows=encrypted_rows, has_encrypted_rows=has_encrypted_rows)

    def _encrypt(self, payload: Mapping[str, object], aad: bytes) -> EncryptedBlob:
        return self._encrypt_with_key(payload, aad, self.keyring.active_key_id)

    def _encrypt_with_key(self, payload: Mapping[str, object], aad: bytes, key_id: str) -> EncryptedBlob:
        try:
            plaintext = _json_payload(payload)
            nonce = secrets.token_bytes(_NONCE_BYTES)
            cipher = AES.new(self.keyring.key(key_id), AES.MODE_GCM, nonce=nonce, mac_len=_TAG_BYTES)
            cipher.update(aad)
            ciphertext, tag = cipher.encrypt_and_digest(plaintext)
            return EncryptedBlob(_KEYRING_VERSION, key_id, nonce, ciphertext, tag)
        except (CredentialEncryptError, CredentialKeyMissingError):
            raise
        except (TypeError, ValueError, OSError):
            raise CredentialEncryptError("credential encryption failed") from None

    def _reencrypt(self, blob: EncryptedBlob, aad: bytes, key_id: str) -> EncryptedBlob:
        payload = self._decrypt(blob, aad)
        result = self._encrypt_with_key(payload, aad, key_id)
        # Verify the newly produced envelope before it reaches the DB.
        self._decrypt(result, aad)
        return result

    def _decrypt(self, blob: EncryptedBlob, aad: bytes) -> dict[str, object]:
        try:
            if blob.envelope_version != _KEYRING_VERSION or len(blob.nonce) != _NONCE_BYTES or len(blob.tag) != _TAG_BYTES:
                raise ValueError
            cipher = AES.new(self.keyring.key(blob.key_id), AES.MODE_GCM, nonce=blob.nonce, mac_len=_TAG_BYTES)
            cipher.update(aad)
            plaintext = cipher.decrypt_and_verify(blob.ciphertext, blob.tag)
            decoded = json.loads(plaintext.decode("utf-8"))
            if not isinstance(decoded, dict):
                raise ValueError
            return decoded
        except CredentialKeyMissingError:
            # An existing keyring with no matching row key means corruption or
            # a wrong key, while an empty keyring is the startup fail-closed case.
            if self.keyring.keys:
                raise CredentialDecryptError("credential decryption failed") from None
            raise
        except (TypeError, ValueError, UnicodeError, json.JSONDecodeError):
            raise CredentialDecryptError("credential decryption failed") from None


class CredentialVault(_CipherBase):
    def encrypt(self, payload: Mapping[str, object], *, provider_id: str, account_id: str, schema_version: int) -> EncryptedBlob:
        return self._encrypt(payload, _aad("netdisk-credential-v1", provider_id, account_id, schema_version))

    def decrypt(self, blob: EncryptedBlob, *, provider_id: str, account_id: str, schema_version: int) -> dict[str, object]:
        return self._decrypt(blob, _aad("netdisk-credential-v1", provider_id, account_id, schema_version))

    def reencrypt(self, blob: EncryptedBlob, *, provider_id: str, account_id: str, schema_version: int, key_id: str) -> EncryptedBlob:
        return self._reencrypt(blob, _aad("netdisk-credential-v1", provider_id, account_id, schema_version), key_id)


class AuthSessionCipher(_CipherBase):
    def encrypt(self, payload: Mapping[str, object], *, provider_id: str, session_id: str, auth_method: str) -> EncryptedBlob:
        return self._encrypt(payload, _aad("netdisk-auth-session-v1", provider_id, session_id, auth_method))

    def decrypt(self, blob: EncryptedBlob, *, provider_id: str, session_id: str, auth_method: str) -> dict[str, object]:
        return self._decrypt(blob, _aad("netdisk-auth-session-v1", provider_id, session_id, auth_method))

    def reencrypt(self, blob: EncryptedBlob, *, provider_id: str, session_id: str, auth_method: str, key_id: str) -> EncryptedBlob:
        return self._reencrypt(blob, _aad("netdisk-auth-session-v1", provider_id, session_id, auth_method), key_id)


class TaskSecretCipher(_CipherBase):
    _OWNER_TYPE_FIELD = "__netdisk_owner_type"

    def encrypt(
        self,
        payload: Mapping[str, object],
        *,
        owner_id: str,
        provider_id: str,
        owner_type: str | None = None,
    ) -> EncryptedBlob:
        material = dict(payload)
        if owner_type is not None:
            if owner_type not in {"task", "batch"}:
                raise CredentialEncryptError("invalid task secret owner type")
            if self._OWNER_TYPE_FIELD in material:
                raise CredentialEncryptError("reserved task secret field")
            # Keep the documented AAD stable while authenticating the owner
            # kind inside the encrypted payload as an additional boundary.
            material[self._OWNER_TYPE_FIELD] = owner_type
        return self._encrypt(material, _aad("netdisk-task-secret-v1", owner_id, provider_id))

    def decrypt(
        self,
        blob: EncryptedBlob,
        *,
        owner_id: str,
        provider_id: str,
        owner_type: str | None = None,
        allow_legacy_owner_type: bool = False,
    ) -> dict[str, object]:
        decoded = self._decrypt(blob, _aad("netdisk-task-secret-v1", owner_id, provider_id))
        if owner_type is None:
            return decoded
        if owner_type not in {"task", "batch"}:
            raise CredentialDecryptError("credential decryption failed")
        if self._OWNER_TYPE_FIELD not in decoded:
            if allow_legacy_owner_type:
                return decoded
            raise CredentialDecryptError("credential decryption failed")
        stored_owner_type = decoded.pop(self._OWNER_TYPE_FIELD)
        if stored_owner_type != owner_type:
            raise CredentialDecryptError("credential decryption failed")
        return decoded

    def reencrypt(
        self,
        blob: EncryptedBlob,
        *,
        owner_id: str,
        provider_id: str,
        owner_type: str | None = None,
        key_id: str,
        allow_legacy_owner_type: bool = False,
    ) -> EncryptedBlob:
        aad = _aad("netdisk-task-secret-v1", owner_id, provider_id)
        decoded = self._decrypt(blob, aad)
        if owner_type is not None:
            if owner_type not in {"task", "batch"}:
                raise CredentialDecryptError("credential decryption failed")
            stored = decoded.pop(self._OWNER_TYPE_FIELD, None)
            if stored is None and not allow_legacy_owner_type:
                raise CredentialDecryptError("credential decryption failed")
            if stored is not None and stored != owner_type:
                raise CredentialDecryptError("credential decryption failed")
        material = dict(decoded)
        if owner_type is not None:
            material[self._OWNER_TYPE_FIELD] = owner_type
        result = self._encrypt_with_key(material, aad, key_id)
        self.decrypt(result, owner_id=owner_id, provider_id=provider_id, owner_type=owner_type)
        return result
