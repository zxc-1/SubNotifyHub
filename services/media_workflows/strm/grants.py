"""Issue, recover, and revoke opaque playback capabilities."""

import hashlib
import secrets
from collections.abc import Callable
from hmac import compare_digest
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore

_PURPOSE = "playback_grant"


class GrantService:
    def __init__(self, db: Db, secrets_store: SecretsStore, *, clock: Callable[[], int] = wall_time_ms):
        self.db = db
        self.secrets = secrets_store
        self.clock = clock

    async def issue(self, artifact_id: str, *, tx: SqlTransaction | None = None, url_query: dict | None = None) -> tuple[str, str]:
        if tx is None:
            async with self.db.transaction() as transaction:
                return await self.issue(artifact_id, tx=transaction, url_query=url_query)
        now = self.clock()
        row = await tx.fetchone(
            """SELECT grant_id,secret_ref FROM mw_playback_grants
               WHERE artifact_id=? AND revoked_at_ms IS NULL AND (expires_at_ms IS NULL OR expires_at_ms>?)
               ORDER BY created_at_ms DESC,grant_id DESC LIMIT 1""",
            (artifact_id, now),
        )
        if row:
            data = await self.secrets.get(row["secret_ref"], purpose=_PURPOSE, owner_ref=artifact_id, now_ms=now, tx=tx)
            token = data.get("token")
            if not isinstance(token, str):
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "stored playback grant is invalid")
            return row["grant_id"], token
        artifact = await tx.fetchone("SELECT state FROM mw_artifacts WHERE artifact_id=?", (artifact_id,))
        if not artifact or artifact["state"] == "revoked":
            raise MediaWorkflowError("NOT_FOUND", "STRM artifact is unavailable")
        grant_id, token = f"grant_{uuid4().hex}", secrets.token_urlsafe(32)
        secret_ref = await self.secrets.put({"token": token, "url_query": url_query or {}}, purpose=_PURPOSE, owner_ref=artifact_id, created_at_ms=now, tx=tx)
        await tx.execute(
            """INSERT INTO mw_playback_grants(grant_id,artifact_id,token_hash,secret_ref,created_at_ms)
               VALUES (?,?,?,?,?)""",
            (grant_id, artifact_id, hashlib.sha256(token.encode()).hexdigest(), secret_ref, now),
        )
        return grant_id, token

    async def url_query(self, artifact_id, grant_id, *, tx):
        row = await tx.fetchone("SELECT secret_ref FROM mw_playback_grants WHERE artifact_id=? AND grant_id=?", (artifact_id, grant_id))
        data = await self.secrets.get(row["secret_ref"], purpose=_PURPOSE, owner_ref=artifact_id, now_ms=self.clock(), tx=tx)
        return data.get("url_query", {})

    async def validate(self, artifact_id: str, grant_id: str, token: str) -> None:
        row = await self.db.fetchone(
            """SELECT token_hash FROM mw_playback_grants
               WHERE grant_id=? AND artifact_id=? AND revoked_at_ms IS NULL
               AND (expires_at_ms IS NULL OR expires_at_ms>?)""",
            (grant_id, artifact_id, self.clock()),
        )
        try:
            encoded = token.encode("ascii")
        except UnicodeEncodeError:
            encoded = b""
        digest = hashlib.sha256(encoded).hexdigest()
        matched = compare_digest(digest, row["token_hash"] if row else "0" * 64)
        if row is None or not matched:
            raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "playback grant is invalid")

    async def revoke(self, artifact_id: str, *, tx: SqlTransaction | None = None) -> None:
        if tx is None:
            async with self.db.transaction() as transaction:
                await self.revoke(artifact_id, tx=transaction)
                return
        now = self.clock()
        grants = await tx.fetchall("SELECT secret_ref FROM mw_playback_grants WHERE artifact_id=? AND revoked_at_ms IS NULL", (artifact_id,))
        await tx.execute("UPDATE mw_playback_grants SET revoked_at_ms=? WHERE artifact_id=? AND revoked_at_ms IS NULL", (now, artifact_id))
        for grant in grants:
            await self.secrets.revoke(grant["secret_ref"], purpose=_PURPOSE, owner_ref=artifact_id, now_ms=now, tx=tx)
