import sqlite3
from contextlib import closing

import pytest

from services.media_workflows import migrations


@pytest.mark.asyncio
async def test_cloud_account_migration_preserves_existing_binding_and_secret_references(tmp_path, monkeypatch):
    path = tmp_path / "accounts.db"
    with monkeypatch.context() as previous:
        previous.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:5])
        await migrations.apply_migrations(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES('existing','pan115','principal','settings:CLOUD115_COOKIE:original','verified',0)"
        )
        connection.execute("INSERT INTO mw_secrets VALUES('old-secret','search_credential','{}','key','owner',0,NULL)")
        connection.execute("INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size) VALUES('existing','1','0','movie.mkv',0,100)")
        connection.execute(
            "INSERT INTO mw_strm_profiles(profile_id,name,binding_id,cloud_root_id,output_root,mode,options_json,created_at_ms,updated_at_ms) "
            "VALUES('profile','old','existing','0','/fixture','raw','{}',0,0)"
        )
        connection.execute(
            "INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,binding_id,"
            "target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms) "
            "VALUES('sub','library:default','admin','admin_api','movie',1,'Movie','existing','0','{}','{}','active','unknown',0,0)"
        )
        connection.commit()
    assert (await migrations.apply_migrations(path)).applied == tuple(range(6, len(migrations.SCRIPTS) + 1))
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        assert connection.execute("SELECT binding_id FROM mw_strm_profiles").fetchall() == [("existing",)]
        assert connection.execute("SELECT binding_id,file_id FROM mw_cloud_files").fetchall() == [("existing", "1")]
        assert connection.execute("SELECT purpose FROM mw_secrets").fetchall() == [("search_credential",)]
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        for provider in ("quark", "uc", "cloud189"):
            connection.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) VALUES(?,?,?,'vault','verified',0)",
                (provider, provider, provider),
            )
        connection.execute(
            "INSERT INTO mw_cloud_accounts(binding_id,name,credential_source,created_at_ms,updated_at_ms) VALUES('quark','fixture','netdisk:quark',0,0)"
        )
        connection.commit()
    assert (await migrations.apply_migrations(path)).applied == ()


@pytest.mark.asyncio
async def test_referenced_table_migration_rolls_back_failed_foreign_key_validation(tmp_path, monkeypatch):
    import shutil

    path = tmp_path / "rollback.db"
    with monkeypatch.context() as previous:
        previous.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:5])
        await migrations.apply_migrations(path)
    scripts = tmp_path / "sql"
    shutil.copytree(migrations.SQL_DIR, scripts)
    sixth = scripts / "006_cloud_accounts.sql"
    assert sixth.exists(), "cloud account migration must be present"
    sixth.write_text(
        sixth.read_text() + "\nINSERT INTO mw_cloud_accounts(binding_id,name,secret_ref,created_at_ms,updated_at_ms) VALUES('missing','bad','missing',0,0);\n"
    )
    monkeypatch.setattr(migrations, "SQL_DIR", scripts)
    from domain.media_workflows.errors import MediaWorkflowError

    with pytest.raises(MediaWorkflowError) as error:
        await migrations.apply_migrations(path)
    assert error.value.code == "MEDIA_SCHEMA_MISMATCH"
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT MAX(version) FROM mw_schema_versions").fetchone() == (5,)
        assert not connection.execute("SELECT 1 FROM sqlite_schema WHERE name='mw_cloud_accounts'").fetchall()
