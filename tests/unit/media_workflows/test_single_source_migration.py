"""Migration 018 keeps native settings while removing native copies of Emby and cloud credentials."""

import json
import sqlite3
from contextlib import closing

import pytest

from services.media_workflows import migrations

_POLICY = json.dumps(
    {"notifications": True, "events": ["library.new"], "aggregate_seconds": 15, "delete_strm": True, "delete_cloud": False, "proxy_port": None}
)


def _seed(connection):
    for ref, purpose in (
        ("emby-a", "emby_api_key"),
        ("emby-b", "emby_api_key"),
        ("cloud-own115", "cloud_credential"),
        ("cloud-quark", "cloud_credential"),
        ("search", "search_credential"),
    ):
        connection.execute("INSERT INTO mw_secrets VALUES(?,?,'{}','key','owner',0,NULL)", (ref, purpose))
    for server, secret, default in (("a", "emby-a", 1), ("b", "emby-b", 0)):
        connection.execute(
            "INSERT INTO mw_emby_servers(server_id,name,url,secret_ref,enabled,is_default,policy_json) VALUES(?,?,?,?,1,?,?)",
            (server, server.upper(), "http://" + server, secret, default, _POLICY),
        )
    bindings = (
        ("integration115", "pan115", "settings:CLOUD115_COOKIE:abc", None),
        ("own115", "pan115", "account:own115:def", "cloud-own115"),
        ("quark", "quark", "account:quark:123", "cloud-quark"),
    )
    for binding, provider, reference, secret in bindings:
        connection.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) VALUES(?,?,?,?,'verified',0)",
            (binding, provider, "principal:" + binding, reference),
        )
        if secret:
            connection.execute(
                "INSERT INTO mw_cloud_accounts(binding_id,name,secret_ref,default_root_id,created_at_ms,updated_at_ms) VALUES(?,?,?,'7',0,0)",
                (binding, binding.title(), secret),
            )
    connection.execute("INSERT INTO mw_cloud_defaults VALUES('quark','quark')")
    connection.commit()


@pytest.mark.asyncio
async def test_single_source_migration_keeps_settings_and_drops_native_credentials(tmp_path, monkeypatch):
    path = tmp_path / "media.db"
    with monkeypatch.context() as previous:
        previous.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:17])
        await migrations.apply_migrations(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        _seed(connection)

    # 018 和之后登记的迁移依次执行
    assert (await migrations.apply_migrations(path)).applied == tuple(range(18, len(migrations.SCRIPTS) + 1))
    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        assert [row[0] for row in connection.execute("SELECT purpose FROM mw_secrets")] == ["search_credential"]
        emby_columns = {row[1] for row in connection.execute("PRAGMA table_info(mw_emby_servers)")}
        assert not emby_columns & {"url", "secret_ref", "is_default"}
        servers = connection.execute("SELECT server_id,enabled,retired,policy_json FROM mw_emby_servers ORDER BY server_id").fetchall()
        assert [(row["server_id"], row["enabled"], row["retired"]) for row in servers] == [("a", 1, 0), ("b", 0, 1)]
        assert json.loads(servers[0]["policy_json"]) == json.loads(_POLICY)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE mw_emby_servers SET retired=0 WHERE server_id='b'")

        account_columns = {row[1] for row in connection.execute("PRAGMA table_info(mw_cloud_accounts)")}
        assert "secret_ref" not in account_columns and "credential_source" in account_columns
        accounts = connection.execute(
            "SELECT a.binding_id,a.credential_source,a.default_root_id,b.state,b.credential_ref FROM mw_cloud_accounts a JOIN mw_bindings b USING(binding_id)"
            " ORDER BY binding_id"
        ).fetchall()
        assert [tuple(row) for row in accounts] == [
            ("own115", "settings:CLOUD115_COOKIE", "7", "unavailable", "account:own115:def"),
            ("quark", "netdisk:quark", "7", "unavailable", "netdisk:quark"),
        ]
        assert connection.execute("SELECT state FROM mw_bindings WHERE binding_id='integration115'").fetchone()[0] == "verified"
        assert [tuple(row) for row in connection.execute("SELECT binding_id FROM mw_cloud_defaults")] == [("quark",)]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO mw_secrets VALUES('again','cloud_credential','{}','key','owner',0,NULL)")
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
    assert (await migrations.apply_migrations(path)).applied == ()
