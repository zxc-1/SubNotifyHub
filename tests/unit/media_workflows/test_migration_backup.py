"""迁移前自动备份库和密钥环，回滚时成对换回：迁移带校验和，旧代码不认新库，回滚镜像必须连库和 keyring.json 一起恢复。"""

import asyncio
import hashlib
import json
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows import migrations
from services.media_workflows.jobs.retention import runtime_maintenance_guard
from tests.media_workflows_support import add_test_migration
from tools.media_workflows_migrate import main

pytestmark = pytest.mark.asyncio
OLDER = len(migrations.SCRIPTS)
LATEST = OLDER + 1


async def _older_database(tmp_path, monkeypatch) -> Path:
    """A database one migration behind the code, with a keyring and one stored secret that uses it."""
    path = tmp_path / "media" / "runtime.db"
    await migrations.apply_migrations(path)
    MediaSecretVault.initialize(path)
    key_id = json.loads(path.with_name("keyring.json").read_text())["active_key_id"]
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO mw_secrets VALUES('secret-1','share_access','{}',?,'owner',1,NULL)", (key_id,))
        conn.commit()
    add_test_migration(monkeypatch, tmp_path)
    return path


def _cli(*argv: str) -> tuple[int, dict | None]:
    from io import StringIO
    from unittest.mock import patch

    out = StringIO()
    with patch("sys.stdout", out):
        code = main(list(argv))
    text = out.getvalue().strip()
    return code, json.loads(text) if text else None


def _versions(path: Path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT count(*) FROM mw_schema_versions").fetchone()[0]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def test_apply_backs_up_the_database_and_keyring_together_before_running_pending_migrations(tmp_path, monkeypatch):
    path = await _older_database(tmp_path, monkeypatch)
    keyring = path.with_name("keyring.json")
    keyring_bytes, keyring_mode = keyring.read_bytes(), stat.S_IMODE(keyring.stat().st_mode)
    code, report = await asyncio.to_thread(_cli, "apply", "--db", str(path))
    assert code == 0 and report["applied"] == [LATEST] and _versions(path) == LATEST
    batch = Path(report["backup"])
    assert batch.parent == path.parent / "backups" and stat.S_IMODE(batch.stat().st_mode) == 0o700
    manifest = json.loads((batch / "manifest.json").read_text())
    assert (manifest["from_version"], manifest["to_version"], manifest["database"]) == (OLDER, LATEST, "runtime.db")
    assert _versions(batch / "runtime.db") == OLDER and manifest["database_sha256"] == _sha256(batch / "runtime.db")
    assert (batch / "keyring.json").read_bytes() == keyring_bytes and stat.S_IMODE((batch / "keyring.json").stat().st_mode) == keyring_mode
    assert manifest["keyring"] == {"sha256": hashlib.sha256(keyring_bytes).hexdigest(), "mode": f"{keyring_mode:04o}"}
    MediaSecretVault.open(batch / "runtime.db")
    code, again = await asyncio.to_thread(_cli, "apply", "--db", str(path))
    assert code == 0 and again["applied"] == [] and again["backup"] is None
    assert [entry.name for entry in (path.parent / "backups").iterdir()] == [batch.name]


async def test_restore_puts_the_matched_pair_back_and_keeps_what_it_replaced(tmp_path, monkeypatch):
    path = await _older_database(tmp_path, monkeypatch)
    _, report = await asyncio.to_thread(_cli, "apply", "--db", str(path))
    batch = Path(report["backup"])
    upgraded_db, upgraded_keyring = _sha256(path), _sha256(path.with_name("keyring.json"))
    code, restored = await asyncio.to_thread(_cli, "restore", "--db", str(path), "--backup", str(batch))
    assert code == 0 and restored["version"] == OLDER and _versions(path) == OLDER
    assert _sha256(path) == _sha256(batch / "runtime.db") and _sha256(path.with_name("keyring.json")) == _sha256(batch / "keyring.json")
    assert stat.S_IMODE(path.with_name("keyring.json").stat().st_mode) in {0o400, 0o600}
    replaced = Path(restored["replaced"])
    assert _sha256(replaced / "runtime.db") == upgraded_db and _sha256(replaced / "keyring.json") == upgraded_keyring
    MediaSecretVault.open(path)
    with monkeypatch.context() as old:
        old.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:OLDER])
        assert (await migrations.check_schema(path)).current_version == OLDER


async def test_restore_refuses_a_batch_that_does_not_match_its_manifest_or_misses_a_key(tmp_path, monkeypatch):
    from services.media_workflows.migration_backup import restore_backup

    path = await _older_database(tmp_path, monkeypatch)
    _, report = await asyncio.to_thread(_cli, "apply", "--db", str(path))
    batch = Path(report["backup"])
    before = _sha256(path)
    with closing(sqlite3.connect(batch / "runtime.db")) as conn:
        conn.execute("INSERT INTO mw_secrets VALUES('secret-2','share_access','{}','missing-key','owner',1,NULL)")
        conn.commit()
    with pytest.raises(MediaWorkflowError) as error:
        restore_backup(path, batch)
    assert error.value.code == "MEDIA_SCHEMA_MISMATCH" and _sha256(path) == before
    manifest = json.loads((batch / "manifest.json").read_text())
    manifest["database_sha256"] = _sha256(batch / "runtime.db")
    (batch / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(MediaWorkflowError) as error:
        restore_backup(path, batch)
    assert error.value.code == "MEDIA_KEY_MISSING" and _sha256(path) == before
    assert not list((path.parent / "backups").glob("replaced-*"))


async def test_apply_and_restore_wait_for_the_service_to_stop(tmp_path, monkeypatch):
    path = await _older_database(tmp_path, monkeypatch)
    with runtime_maintenance_guard(path):
        code, report = await asyncio.to_thread(_cli, "apply", "--db", str(path))
        assert code != 0 and report is None
    assert _versions(path) == OLDER and not (path.parent / "backups").exists()
    _, report = await asyncio.to_thread(_cli, "apply", "--db", str(path))
    with runtime_maintenance_guard(path):
        code, _ = await asyncio.to_thread(_cli, "restore", "--db", str(path), "--backup", report["backup"])
        assert code != 0
    assert _versions(path) == LATEST


async def test_the_backup_command_accepts_a_database_at_an_older_known_version(tmp_path, monkeypatch):
    """升级前用新版本的 backup 备份落后一版的库：以前要求库已是最新版本，正是要升级的库反而备份不了。"""
    path = await _older_database(tmp_path, monkeypatch)
    output = tmp_path / "secure" / "runtime.db"
    code, report = await asyncio.to_thread(_cli, "backup", "--db", str(path), "--output", str(output))
    assert code == 0 and report == {"backup": str(output)} and _versions(output) == OLDER
    assert migrations.recorded_version(output) == OLDER
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO mw_schema_versions VALUES (999,'future',0)")
        conn.commit()
    code, _ = await asyncio.to_thread(_cli, "backup", "--db", str(path), "--output", str(tmp_path / "other.db"))
    assert code != 0 and not (tmp_path / "other.db").exists()
