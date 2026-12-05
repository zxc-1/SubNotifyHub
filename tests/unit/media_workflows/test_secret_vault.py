from __future__ import annotations

import hmac
import json
import os
import sqlite3
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.netdisk_connections.crypto import Keyring
from services.media_workflows.stores.secrets import SecretsStore


def _run_cli(command: str, path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "tools.media_workflows_secrets", command, "--db", str(path)],
        check=False,
        capture_output=True,
        text=True,
    )


def _write_ciphertext_key(path: Path, key_id: str) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS mw_secrets (key_id TEXT NOT NULL)")
        connection.execute("INSERT INTO mw_secrets (key_id) VALUES (?)", (key_id,))


def test_open_missing_key_only_reads(tmp_path: Path) -> None:
    path = tmp_path / "untouched" / "runtime.db"
    with pytest.raises(MediaWorkflowError, match="media key is missing") as caught:
        MediaSecretVault.open(path)
    assert caught.value.code == "MEDIA_KEY_MISSING"
    assert not path.parent.exists()


def test_cli_initializes_private_keyring_and_checks_without_replacing_it(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    rapid_key = tmp_path / ".netdisk_credentials_key"
    rapid_key.write_bytes(b"untouched")
    keyring = tmp_path / "keyring.json"

    missing = _run_cli("check", path)
    assert missing.returncode != 0
    assert "MEDIA_KEY_MISSING" in missing.stderr
    assert str(tmp_path) not in missing.stderr
    assert not keyring.exists()

    initialized = _run_cli("init", path)
    assert initialized.returncode == 0, initialized.stderr
    assert json.loads(initialized.stdout) == {"configured": True}
    assert stat.S_IMODE(keyring.stat().st_mode) == 0o600
    original = keyring.read_bytes()
    identity = keyring.stat().st_ino

    os.chmod(keyring, 0o400)
    for command in ("check", "init"):
        inspected = _run_cli(command, path)
        assert inspected.returncode == 0, inspected.stderr
        assert json.loads(inspected.stdout) == {"configured": True}
        assert keyring.stat().st_ino == identity
        assert keyring.read_bytes() == original
        assert stat.S_IMODE(keyring.stat().st_mode) == 0o400
    assert rapid_key.read_bytes() == b"untouched"
    assert not path.exists()


def test_init_refuses_missing_key_when_ciphertext_exists(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    _write_ciphertext_key(path, "missing-key")
    with pytest.raises(MediaWorkflowError) as caught:
        MediaSecretVault.initialize(path)
    assert caught.value.code == "MEDIA_KEY_MISSING"
    assert sorted(item.name for item in tmp_path.iterdir()) == ["runtime.db"]


def test_init_checks_the_committed_wal_for_ciphertext(tmp_path: Path) -> None:
    path = tmp_path / "native #media.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("CREATE TABLE mw_secrets (key_id TEXT NOT NULL)")
        connection.execute("INSERT INTO mw_secrets (key_id) VALUES ('fixture')")
        connection.commit()

        with pytest.raises(MediaWorkflowError) as caught:
            MediaSecretVault.initialize(path)
        assert caught.value.code == "MEDIA_KEY_MISSING"
        assert not path.with_name("keyring.json").exists()


def test_open_rejects_existing_keyring_that_lacks_a_ciphertext_key(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    MediaSecretVault.initialize(path)
    keyring = tmp_path / "keyring.json"
    original = keyring.read_bytes()
    _write_ciphertext_key(path, "unknown-key")
    with pytest.raises(MediaWorkflowError) as caught:
        MediaSecretVault.initialize(path)
    assert caught.value.code == "MEDIA_KEY_MISSING"
    assert keyring.read_bytes() == original
    assert _run_cli("check", path).returncode != 0


@pytest.mark.parametrize("kind", ["overexposed", "malformed", "oversized", "symlink"])
def test_init_rejects_invalid_keyring_in_place(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "runtime.db"
    MediaSecretVault.initialize(path)
    keyring = tmp_path / "keyring.json"
    if kind == "overexposed":
        os.chmod(keyring, 0o640)
    elif kind == "malformed":
        keyring.write_text("malformed", encoding="utf-8")
    elif kind == "oversized":
        keyring.write_bytes(keyring.read_bytes() + b" " * 4097 + b"invalid suffix")
    else:
        outside = tmp_path / "original"
        keyring.rename(outside)
        keyring.symlink_to(outside)
    original = keyring.lstat()
    with pytest.raises(MediaWorkflowError) as caught:
        MediaSecretVault.initialize(path)
    assert caught.value.code == "MEDIA_KEY_INVALID"
    checked = keyring.lstat()
    assert (checked.st_ino, checked.st_mode, checked.st_size, checked.st_mtime_ns) == (
        original.st_ino,
        original.st_mode,
        original.st_size,
        original.st_mtime_ns,
    )


def test_parallel_initializers_use_the_same_key(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    with ThreadPoolExecutor(max_workers=8) as executor:
        vaults = list(executor.map(MediaSecretVault.initialize, [path] * 16))
    assert len({vault.request_hmac(b"same request") for vault in vaults}) == 1
    assert sorted(item.name for item in tmp_path.iterdir()) == ["keyring.json"]


@pytest.mark.asyncio
async def test_database_file_aliases_share_one_keyring(tmp_path: Path) -> None:
    import asyncio

    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations

    path = tmp_path / "original" / "media.db"
    await apply_migrations(path)
    alias = tmp_path / "alias" / "media.db"
    alias.parent.mkdir()
    alias.symlink_to(path)
    original, linked = await asyncio.gather(*(asyncio.to_thread(MediaSecretVault.initialize, p) for p in (path, alias)))
    assert original.request_hmac(b"shared") == linked.request_hmac(b"shared")
    assert not alias.with_name("keyring.json").exists()
    db = await Db.open(alias)
    scope = {"purpose": "search_credential", "owner_ref": "source"}
    try:
        refs = [await SecretsStore(db, vault).put({"index": i}, created_at_ms=1, **scope) for i, vault in enumerate((original, linked))]
        for p in (path, alias):
            store = SecretsStore(db, MediaSecretVault.open(p))
            for i, ref in enumerate(refs):
                assert await store.get(ref, now_ms=2, **scope) == {"index": i}
    finally:
        await db.close()


def test_vault_binds_ciphertext_to_purpose_owner_and_reference(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    vault = MediaSecretVault.initialize(path)
    scope = {"purpose": "legacy_strm_backup", "owner_ref": "artifact", "secret_ref": "secret"}
    plaintext = {"bytes_b64": "AP/+", "note": "原始内容"}
    blob = vault.encrypt(plaintext, **scope)
    assert vault.encrypt(plaintext, **scope) != blob
    reopened = MediaSecretVault.open(path)
    assert reopened.decrypt(blob, **scope) == plaintext

    for change in ({"purpose": "playback_grant"}, {"owner_ref": "other-artifact"}, {"secret_ref": "other-secret"}):
        with pytest.raises(MediaWorkflowError) as caught:
            reopened.decrypt(blob, **(scope | change))
        assert caught.value.code == "CREDENTIAL_UNAVAILABLE"
    with pytest.raises(MediaWorkflowError):
        reopened.decrypt(replace(blob, ciphertext=bytes(len(blob.ciphertext))), **scope)
    with pytest.raises(MediaWorkflowError):
        reopened.encrypt(plaintext, **(scope | {"purpose": "request_hmac"}))


def test_request_hmac_has_a_separate_key_and_persists_across_open(tmp_path: Path) -> None:
    path = tmp_path / "first" / "runtime.db"
    vault = MediaSecretVault.initialize(path)
    other = MediaSecretVault.initialize(tmp_path / "second" / "runtime.db")
    payload = b"canonical request including sensitive values"
    digest = vault.request_hmac(payload)
    assert len(bytes.fromhex(digest)) == 32
    assert digest == MediaSecretVault.open(path).request_hmac(payload)
    master_key = Keyring(path.with_name("keyring.json"), create=False).active_key()
    assert digest != hmac.digest(master_key, payload, "sha256").hex()
    assert digest != vault.request_hmac(payload + b"!")
    assert digest != other.request_hmac(payload)


@pytest.mark.asyncio
async def test_store_scopes_secrets_and_revokes_in_place(tmp_path: Path) -> None:
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    try:
        store = SecretsStore(db, vault)
        scope = {"purpose": "playback_grant", "owner_ref": "grant_1"}
        value = {"token": "fixture-playback-token-007"}
        original = await store.put(value, **scope, created_at_ms=100, expires_at_ms=500)
        replacement = await store.put({"token": "replacement"}, **scope, created_at_ms=150)
        assert original != replacement

        row = await db.fetchone("SELECT * FROM mw_secrets WHERE secret_ref = ?", (original,))
        assert row is not None
        assert value["token"] not in row["ciphertext_json"]
        assert row["key_id"] and row["owner_ref"] == scope["owner_ref"]
        assert await store.get(original, **scope, now_ms=200) == value

        for change in ({"purpose": "share_access"}, {"owner_ref": "grant_other"}):
            with pytest.raises(MediaWorkflowError) as caught:
                await store.get(original, **(scope | change), now_ms=200)
            assert caught.value.code == "CREDENTIAL_UNAVAILABLE"
            assert not await store.revoke(original, **(scope | change), now_ms=200)
        with pytest.raises(MediaWorkflowError):
            await store.get(original, **scope, now_ms=500)

        assert await store.revoke(original, **scope, now_ms=300)
        assert not await store.revoke(original, **scope, now_ms=400)
        with pytest.raises(MediaWorkflowError) as caught:
            await store.get(original, **scope, now_ms=300)
        assert caught.value.code == "CREDENTIAL_UNAVAILABLE"
        assert await store.get(replacement, **scope, now_ms=500) == {"token": "replacement"}
        updated = await db.fetchone("SELECT expires_at_ms FROM mw_secrets WHERE secret_ref = ?", (original,))
        assert updated is not None and updated["expires_at_ms"] == 300
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_secret_write_joins_the_callers_transaction(tmp_path: Path) -> None:
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        store = SecretsStore(db, MediaSecretVault.initialize(path))
        scope = {"purpose": "search_credential", "owner_ref": "source"}
        with pytest.raises(RuntimeError, match="cancel fixture transaction"):
            async with db.transaction() as tx:
                ref = await store.put({"api_key": "fixture"}, **scope, created_at_ms=100, tx=tx)
                assert await store.get(ref, **scope, now_ms=100, tx=tx) == {"api_key": "fixture"}
                raise RuntimeError("cancel fixture transaction")
        assert await db.fetchone("SELECT secret_ref FROM mw_secrets") is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_open_clean_wal_db_without_creating_sidecars(tmp_path: Path) -> None:
    from services.media_workflows.migrations import apply_migrations

    path = tmp_path / "runtime.db"
    vault = MediaSecretVault.initialize(path)
    await apply_migrations(path)
    assert sorted(item.name for item in tmp_path.iterdir()) == ["keyring.json", "runtime.db"]
    reopened = MediaSecretVault.open(path)
    assert reopened.request_hmac(b"request") == vault.request_hmac(b"request")
    assert sorted(item.name for item in tmp_path.iterdir()) == ["keyring.json", "runtime.db"]
