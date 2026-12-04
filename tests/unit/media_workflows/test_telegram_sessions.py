import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import TelegramPrivate
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.secrets import SecretsStore

pytestmark = pytest.mark.asyncio


class FakeTelegram:
    def __init__(self, clock):
        self.clock = clock
        self.qr_outcome = asyncio.Event()
        self.awaiting_qr = asyncio.Event()
        self.qr_disconnect_gate = None
        self.qr_password = False
        self.logout_fails = False
        self.sent = 0
        self.confirmations = 0
        self.closed = 0
        self.slow_search_started = asyncio.Event()
        self.end_search = asyncio.Event()

    @asynccontextmanager
    async def connect(self, credentials, session="", *, updates=False):
        assert credentials.api_id == 123
        assert credentials.api_hash == "example-hash"
        try:
            yield self
        finally:
            if updates and self.qr_disconnect_gate is not None:
                await self.qr_disconnect_gate.wait()
            self.closed += 1

    async def start_qr(self):
        from integrations.media_workflows.telegram_adapter import QrToken

        return QrToken("tg://login?token=synthetic-token", self.clock() + 80_000)

    async def wait_qr(self, timeout):
        from integrations.media_workflows.telegram_adapter import TelegramFailure

        self.awaiting_qr.set()
        await self.qr_outcome.wait()
        if self.qr_password:
            raise TelegramFailure("TELEGRAM_PASSWORD_REQUIRED")

    async def send_code(self, phone):
        self.sent += 1
        assert phone == "+10000000000"
        return "synthetic-code-hash"

    async def confirm_code(self, *, phone, code, code_hash):
        from integrations.media_workflows.telegram_adapter import TelegramFailure

        self.confirmations += 1
        assert code_hash == "synthetic-code-hash"
        if code == "12345":
            raise TelegramFailure("TELEGRAM_PASSWORD_REQUIRED")
        if code == "99999":
            raise TelegramFailure("TELEGRAM_FLOOD_WAIT", retry_seconds=60)
        raise TelegramFailure("TELEGRAM_CODE_INVALID")

    async def confirm_password(self, password):
        from integrations.media_workflows.telegram_adapter import TelegramFailure

        if password != "synthetic-password":
            raise TelegramFailure("TELEGRAM_PASSWORD_INVALID")

    def session(self):
        return "example-session-string"

    async def identity(self):
        return "••••0000"

    async def logout(self):
        if self.logout_fails:
            raise TimeoutError
        return True

    async def search_messages(self, channel_id, keyword, limit, before=0):
        self.slow_search_started.set()
        await self.end_search.wait()
        return ()


@pytest_asyncio.fixture
async def setup(tmp_path: Path):
    from services.media_workflows.search.telegram_sessions import TelegramSessionService

    now = [1_000_000]
    clock = lambda: now[0]  # noqa: E731
    path = tmp_path / "telegram.db"
    await apply_migrations(path)
    db = await Db.open(path)
    vault = MediaSecretVault.initialize(path)
    secrets = SecretsStore(db, vault)
    ref = await secrets.put(
        {"api_hash": "example-hash"},
        purpose="search_credential",
        owner_ref="search:tg_private",
        created_at_ms=clock(),
    )
    config = TelegramPrivate(api_id=123, credential_ref=ref)
    adapter = FakeTelegram(clock)

    async def config_provider():
        return config

    def service():
        return TelegramSessionService(db, vault, config_provider, adapter=adapter, clock=clock)

    sessions = service()
    try:
        yield sessions, db, adapter, now, service
    finally:
        await sessions.close()
        await db.close()


async def test_phone_2fa_is_actor_bound_replay_safe_and_encrypted(setup):
    sessions, db, adapter, now, make_service = setup
    assert (await sessions.status())["state"] == "disconnected"
    started = await sessions.start_phone("admin:a", "phone-key", 1, "+10000000000")
    assert started["state"] == "code_required"
    assert started["expires_at_ms"] == now[0] + 300_000
    cid = started["challenge_id"]
    assert await sessions.start_phone("admin:a", "phone-key", 1, "+10000000000") == started
    assert adapter.sent == 1
    with pytest.raises(MediaWorkflowError, match="not found"):
        await sessions.confirm_code("admin:b", "code-key", cid, 1, "12345")
    challenge = await sessions.confirm_code("admin:a", "code-key", cid, 1, "12345")
    assert challenge["state"] == "password_required"
    result = await sessions.confirm_password("admin:a", "pw-key", cid, challenge["revision"], "synthetic-password")
    assert result["state"] == "succeeded"
    replay = await sessions.confirm_password("admin:a", "pw-key", cid, challenge["revision"], "synthetic-password")
    assert replay == result
    with pytest.raises(MediaWorkflowError) as exc:
        await sessions.confirm_password("admin:a", "pw-key", cid, challenge["revision"], "different")
    assert exc.value.code == "IDEMPOTENCY_CONFLICT"
    assert adapter.confirmations == 1
    rows = await db.fetchall("SELECT request_digest, response_json FROM mw_idempotency")
    encrypted_rows = await db.fetchall("SELECT ciphertext_json FROM mw_secrets")
    serialized = str([*map(tuple, rows), *map(tuple, encrypted_rows)])
    for secret in ("+10000000000", '"12345"', "synthetic-password", "example-session-string", "synthetic-code-hash"):
        assert secret not in serialized
    restarted = make_service()
    try:
        assert (await restarted.status())["state"] == "ready"
        assert (await restarted.status())["masked_identity"] == "••••0000"
    finally:
        await restarted.close()


async def test_qr_projection_expires_and_late_scan_cannot_revive_cancelled_challenge(setup):
    sessions, db, adapter, now, _ = setup
    started = await sessions.start_qr("admin:a", "qr-key", 1)
    await asyncio.wait_for(adapter.awaiting_qr.wait(), 1)
    cid = started["challenge_id"]
    assert started["state"] == "pending_scan"
    assert started["expires_at_ms"] == now[0] + 80_000
    assert started["qr_uri"].startswith("tg://login?token=")
    assert "qr_uri" not in await sessions.challenge_status("admin:a", cid)
    with pytest.raises(MediaWorkflowError, match="not found"):
        await sessions.challenge_status("admin:b", cid)
    await sessions.cancel_challenge("admin:a", "cancel-key", cid, started["revision"])
    adapter.qr_outcome.set()
    assert (await sessions.challenge_status("admin:a", cid))["state"] == "cancelled"
    assert (await sessions.status())["state"] == "disconnected"
    assert "qr_uri" not in await sessions.start_qr("admin:a", "qr-key", 1)
    assert all("synthetic-token" not in str(row[0]) for row in await db.fetchall("SELECT response_json FROM mw_idempotency"))


async def test_restart_marks_pending_login_expired(setup):
    sessions, _, _, _, make_service = setup
    started = await sessions.start_phone("admin:a", "first", 1, "+10000000000")
    await sessions.close()
    restarted = make_service()
    try:
        previous = await restarted.challenge_status("admin:a", started["challenge_id"])
        assert (previous["state"], previous["reason"]) == ("expired", "restart_required")
        replay = await restarted.start_phone("admin:a", "first", 1, "+10000000000")
        assert replay["state"] == "expired"
    finally:
        await restarted.close()


async def test_flood_wait_blocks_other_challenges_and_invalid_confirmation_is_bounded(setup):
    sessions, _, adapter, now, _ = setup
    started = await sessions.start_phone("admin:a", "first", 1, "+10000000000")
    cid = started["challenge_id"]
    response = await sessions.confirm_code("admin:a", "flood", cid, 1, "99999")
    assert response["retry_at_ms"] == now[0] + 60_000
    with pytest.raises(MediaWorkflowError) as exc:
        await sessions.start_qr("admin:a", "during-flood", 1)
    assert exc.value.code == "TELEGRAM_FLOOD_WAIT"
    assert adapter.sent == 1
    now[0] += 61_000
    for attempt in range(5):
        response = await sessions.confirm_code("admin:a", str(attempt), cid, response["revision"], "11111")
    assert response["state"] == "failed"
    assert adapter.confirmations == 6
    with pytest.raises(MediaWorkflowError) as exc:
        await sessions.confirm_code("admin:a", "too-many", cid, response["revision"], "11111")
    assert exc.value.code == "TELEGRAM_CHALLENGE_INACTIVE"
    assert adapter.confirmations == 6


async def test_replacement_keeps_ready_session_until_success_and_invalidates_old_generation(setup):
    sessions, _, adapter, _, _ = setup

    async def sign_in(operation, session_rev, *, replace=False):
        started = await sessions.start_phone("admin:a", operation, session_rev, "+10000000000", replace=replace)
        cid = started["challenge_id"]
        response = await sessions.confirm_code("admin:a", operation, cid, started["revision"], "12345")
        await sessions.confirm_password("admin:a", operation, cid, response["revision"], "synthetic-password")

    await sign_in("first", 1)
    generation = await sessions.generation()
    pending = await sessions.start_qr("admin:a", "qr", 2, replace=True)
    assert (await sessions.status())["state"] == "ready"
    assert await sessions.generation() == generation
    search = asyncio.create_task(sessions.search_messages(generation, "channel", "query", 10))
    await asyncio.wait_for(adapter.slow_search_started.wait(), 1)
    adapter.qr_outcome.set()
    for _ in range(100):
        if (await sessions.challenge_status("admin:a", pending["challenge_id"]))["state"] == "succeeded":
            break
    assert await sessions.generation() == generation + 1
    with pytest.raises(MediaWorkflowError) as exc:
        await asyncio.wait_for(search, 1)
    assert exc.value.code == "SESSION_IDENTITY_CHANGED"
    with pytest.raises(MediaWorkflowError) as exc:
        await sessions.search_messages(generation, "channel", "query", 10)
    assert exc.value.code == "SESSION_IDENTITY_CHANGED"
    adapter.logout_fails = True
    response = await sessions.logout("admin:a", "logout", 3)
    assert response["state"] == "disconnected"
    assert response["remote_logout_state"] == "unknown"
    assert (await sessions.status())["state"] == "disconnected"


async def test_phone_code_dispatch_is_rate_limited_across_distinct_idempotency_keys(setup):
    sessions, _, adapter, _, _ = setup
    for count in range(6):
        await sessions.start_phone("admin:a", f"start:{count}", 1, "+10000000000")
    with pytest.raises(MediaWorkflowError) as exc:
        await sessions.start_phone("admin:a", "over-limit", 1, "+10000000000")
    assert exc.value.code == "TELEGRAM_RATE_LIMITED"
    assert adapter.sent == 6


@pytest.mark.parametrize("submit_password", [True, False], ids=["confirmed", "expired"])
async def test_scan_near_qr_expiry_has_a_separate_bounded_password_step(setup, submit_password):
    sessions, _, adapter, now, _ = setup
    adapter.qr_password = True
    started = await sessions.start_qr("admin:a", "qr-key", 1)
    cid = started["challenge_id"]
    await asyncio.wait_for(adapter.awaiting_qr.wait(), 1)
    now[0] = started["expires_at_ms"] - 2_000
    adapter.qr_disconnect_gate = asyncio.Event()
    adapter.qr_outcome.set()
    try:
        for _ in range(100):
            challenge = await sessions.challenge_status("admin:a", cid)
            if challenge["state"] == "password_required":
                break
    finally:
        adapter.qr_disconnect_gate.set()
    assert challenge["state"] == "password_required"
    password_deadline = now[0] + 300_000
    assert challenge["expires_at_ms"] == password_deadline
    assert "qr_uri" not in await sessions.start_qr("admin:a", "qr-key", 1)
    now[0] = started["expires_at_ms"] + 10_000
    retry = await sessions.confirm_password("admin:a", "attempt", cid, challenge["revision"], "wrong")
    assert (retry["state"], retry["reason"], retry["expires_at_ms"]) == ("password_required", "TELEGRAM_PASSWORD_INVALID", password_deadline)
    if submit_password:
        result = await sessions.confirm_password("admin:a", "confirm", cid, retry["revision"], "synthetic-password")
        assert result["state"] == "succeeded"
        assert (await sessions.status())["state"] == "ready"
    else:
        now[0] = password_deadline
        assert (await sessions.challenge_status("admin:a", cid))["state"] == "expired"
        with pytest.raises(MediaWorkflowError) as exc:
            await sessions.confirm_password("admin:a", "late", cid, retry["revision"] + 1, "synthetic-password")
        assert exc.value.code == "TELEGRAM_CHALLENGE_INACTIVE"
        assert (await sessions.status())["state"] == "disconnected"


async def test_unscanned_qr_expires_at_the_telegram_deadline(setup):
    sessions, _, adapter, now, _ = setup
    started = await sessions.start_qr("admin:a", "qr-key", 1)
    now[0] = started["expires_at_ms"]
    replay = await sessions.start_qr("admin:a", "qr-key", 1)
    assert (replay["state"], replay["expires_at_ms"]) == ("expired", now[0])
    assert "qr_uri" not in replay
    adapter.qr_outcome.set()
    assert (await sessions.status())["state"] == "disconnected"


async def test_revoking_telegram_credentials_invalidates_pending_qr(setup):
    sessions, db, adapter, now, _ = setup
    started = await sessions.start_qr("admin:a", "qr-key", 1)
    await asyncio.wait_for(adapter.awaiting_qr.wait(), 1)
    await db.execute("UPDATE mw_secrets SET expires_at_ms=? WHERE purpose='search_credential'", (now[0],))
    adapter.qr_outcome.set()
    for _ in range(100):
        stored = await sessions.challenge_status("admin:a", started["challenge_id"])
        if stored["state"] != "pending_scan":
            break
    assert stored["state"] == "expired"
    assert stored["reason"] == "credentials_changed"
    assert await sessions.generation() == 0
