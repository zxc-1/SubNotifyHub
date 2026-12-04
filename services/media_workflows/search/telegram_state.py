"""Encrypted Telegram account and challenge records with HMAC replay keys."""

import json
from dataclasses import asdict, dataclass, field

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.secrets import SecretsStore

_PURPOSE = "telegram_user_session"
_SLOT = "telegram:account"
TERMINAL_STATES = frozenset({"expired", "succeeded", "cancelled", "failed"})


@dataclass(slots=True)
class TelegramAccount:
    session_revision: int = 1
    generation: int = 0
    state: str = "disconnected"
    masked_identity: str | None = None
    retry_at_ms: int | None = None
    reason: str | None = None
    active_challenge: str | None = None
    auth_session: str = field(default="", repr=False)
    api_id: int | None = None


@dataclass(slots=True)
class TelegramChallenge:
    challenge_id: str
    actor: str
    method: str
    generation: int
    epoch: str
    credential_ref: str
    state: str = "preparing"
    revision: int = 1
    expires_at_ms: int = 0
    reason: str | None = None
    retry_at_ms: int | None = None
    attempts: int = 0
    material: dict = field(default_factory=dict, repr=False)

    def project(self, *, qr: bool = False) -> dict:
        result = {key: getattr(self, key) for key in ("challenge_id", "method", "state", "revision", "expires_at_ms", "reason", "retry_at_ms")}
        if qr and self.state == "pending_scan" and self.material.get("qr_uri"):
            result["qr_uri"] = self.material["qr_uri"]
        return result

    def finish(self, state: str, reason: str | None = None) -> None:
        self.revision += 1
        self.state = state
        self.reason = reason
        self.retry_at_ms = None
        self.material.clear()


class TelegramState:
    def __init__(self, db: Db, vault: MediaSecretVault, clock) -> None:
        self.db = db
        self.vault = vault
        self.secrets = SecretsStore(db, vault)
        self.clock = clock

    async def _read(self, ref: str, tx: SqlTransaction) -> dict | None:
        now = self.clock()
        row = await tx.fetchone(
            "SELECT secret_ref FROM mw_secrets WHERE purpose=? AND owner_ref=? AND (expires_at_ms IS NULL OR expires_at_ms>?)",
            (_PURPOSE, ref, now),
        )
        if row is not None:
            return await self.secrets.get(row["secret_ref"], purpose=_PURPOSE, owner_ref=ref, now_ms=now, tx=tx)
        return None

    async def _replace(self, ref: str, value: dict, tx: SqlTransaction, *, expires: int | None = None) -> None:
        await self._delete(ref, tx)
        await self.secrets.put(
            value,
            purpose=_PURPOSE,
            owner_ref=ref,
            created_at_ms=self.clock(),
            expires_at_ms=expires,
            tx=tx,
        )

    async def _delete(self, ref: str, tx: SqlTransaction) -> None:
        await tx.execute("DELETE FROM mw_secrets WHERE purpose=? AND owner_ref=?", (_PURPOSE, ref))

    async def account(self, tx: SqlTransaction) -> TelegramAccount:
        return TelegramAccount(**(await self._read(_SLOT, tx) or {}))

    async def save_account(self, account: TelegramAccount, tx: SqlTransaction) -> None:
        await self._replace(_SLOT, asdict(account), tx)

    async def challenge(self, cid: str, tx: SqlTransaction) -> TelegramChallenge | None:
        record = await self._read(f"telegram:challenge:{cid}", tx)
        if record is None:
            return None
        material = await self._read(f"telegram:login:{cid}", tx)
        return TelegramChallenge(**record, material=material or {})

    async def save_challenge(self, challenge: TelegramChallenge, tx: SqlTransaction) -> None:
        record = asdict(challenge)
        material = record.pop("material")
        await self._replace(f"telegram:challenge:{challenge.challenge_id}", record, tx)
        ref = f"telegram:login:{challenge.challenge_id}"
        if challenge.state not in TERMINAL_STATES and material:
            await self._replace(ref, material, tx, expires=challenge.expires_at_ms)
        else:
            await self._delete(ref, tx)

    async def remember_logout(self, generation: int, material: dict, tx: SqlTransaction) -> None:
        await self._replace(f"telegram:logout:{generation}", material, tx)

    async def forget_logout(self, generation: int, tx: SqlTransaction) -> None:
        await self._delete(f"telegram:logout:{generation}", tx)

    async def recent_starts(self, actor: str, from_ms: int, limit: int, tx: SqlTransaction) -> list[int]:
        rows = await tx.fetchall(
            """
            SELECT created_at_ms FROM mw_idempotency
            WHERE actor_key=? AND operation IN ('telegram.start.phone', 'telegram.start.qr') AND created_at_ms>?
            ORDER BY created_at_ms LIMIT ?
            """,
            (actor, from_ms, limit),
        )
        return [row["created_at_ms"] for row in rows]

    def digest(self, operation: str, payload: dict) -> str:
        return self.vault.request_hmac(json.dumps([operation, payload], sort_keys=True, separators=(",", ":")).encode())

    async def replay(self, actor: str, operation: str, key: str, digest: str, tx: SqlTransaction) -> dict | None:
        row = await tx.fetchone(
            "SELECT request_digest,response_json FROM mw_idempotency WHERE actor_key=? AND operation=? AND request_key=?",
            (actor, operation, key),
        )
        if row is None:
            return None
        if row["request_digest"] != digest:
            raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "Telegram request key is already in use")
        return json.loads(row["response_json"])

    async def receipt(self, actor: str, operation: str, key: str, digest: str, result: dict, tx: SqlTransaction) -> None:
        await tx.execute(
            """
            INSERT INTO mw_idempotency(actor_key, operation, request_key, request_digest, state, response_json, created_at_ms)
            VALUES (?, ?, ?, ?, 'completed', ?, ?) ON CONFLICT(actor_key, operation, request_key)
            DO UPDATE SET response_json=excluded.response_json
            """,
            (actor, operation, key, digest, json.dumps(result, separators=(",", ":")), self.clock()),
        )
