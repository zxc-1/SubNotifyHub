from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.netdisk_connections.crypto import EncryptedBlob

if TYPE_CHECKING:
    from services.media_workflows.db import Db, SqlTransaction


def _encode_blob(blob: EncryptedBlob) -> str:
    return json.dumps(
        {
            "envelope_version": blob.envelope_version,
            "key_id": blob.key_id,
            "nonce": base64.b64encode(blob.nonce).decode("ascii"),
            "ciphertext": base64.b64encode(blob.ciphertext).decode("ascii"),
            "tag": base64.b64encode(blob.tag).decode("ascii"),
        },
        separators=(",", ":"),
    )


def _decode_blob(encoded: str, key_id: str) -> EncryptedBlob:
    try:
        record = json.loads(encoded)
        if not isinstance(record, dict) or record.get("key_id") != key_id or type(record.get("envelope_version")) is not int:
            raise ValueError
        return EncryptedBlob(
            envelope_version=record["envelope_version"],
            key_id=key_id,
            nonce=base64.b64decode(record["nonce"], validate=True),
            ciphertext=base64.b64decode(record["ciphertext"], validate=True),
            tag=base64.b64decode(record["tag"], validate=True),
        )
    except (TypeError, ValueError, KeyError):
        raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "stored media secret is invalid") from None


class SecretsStore:
    """Persist encrypted, scoped references for native media services."""

    def __init__(self, db: Db, vault: MediaSecretVault) -> None:
        self._db = db
        self._vault = vault

    async def put(
        self,
        payload: Mapping[str, object],
        *,
        purpose: str,
        owner_ref: str,
        created_at_ms: int,
        expires_at_ms: int | None = None,
        tx: SqlTransaction | None = None,
    ) -> str:
        secret_ref = f"secret_{uuid4().hex}"
        blob = self._vault.encrypt(payload, purpose=purpose, secret_ref=secret_ref, owner_ref=owner_ref)
        executor = self._db if tx is None else tx
        await executor.execute(
            """
            INSERT INTO mw_secrets (secret_ref, purpose, ciphertext_json, key_id, owner_ref, created_at_ms, expires_at_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (secret_ref, purpose, _encode_blob(blob), blob.key_id, owner_ref, created_at_ms, expires_at_ms),
        )
        return secret_ref

    async def get(
        self,
        secret_ref: str,
        *,
        purpose: str,
        owner_ref: str,
        now_ms: int,
        tx: SqlTransaction | None = None,
    ) -> dict[str, object]:
        executor = self._db if tx is None else tx
        row = await executor.fetchone(
            """
            SELECT ciphertext_json, key_id FROM mw_secrets
            WHERE secret_ref = ? AND purpose = ? AND owner_ref = ?
              AND (expires_at_ms IS NULL OR expires_at_ms > ?)
            """,
            (secret_ref, purpose, owner_ref, now_ms),
        )
        if row is None:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "media secret is unavailable")
        blob = _decode_blob(row["ciphertext_json"], row["key_id"])
        return self._vault.decrypt(blob, purpose=purpose, secret_ref=secret_ref, owner_ref=owner_ref)

    async def revoke(
        self,
        secret_ref: str,
        *,
        purpose: str,
        owner_ref: str,
        now_ms: int,
        tx: SqlTransaction | None = None,
    ) -> bool:
        executor = self._db if tx is None else tx
        # Expire the reference in place because playback grants can retain
        # foreign keys to inactive secrets.
        updated = await executor.execute(
            """
            UPDATE mw_secrets SET expires_at_ms = ?
            WHERE secret_ref = ? AND purpose = ? AND owner_ref = ?
              AND (expires_at_ms IS NULL OR expires_at_ms > ?)
            """,
            (now_ms, secret_ref, purpose, owner_ref, now_ms),
        )
        return updated == 1
