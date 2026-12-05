import pytest
import pytest_asyncio

from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.secrets import SecretsStore


async def seed_library(db):
    await db.execute("INSERT INTO mw_bindings VALUES ('binding','pan115','principal','credential',1,'verified',1,1)")
    await db.execute(
        "INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,verified_at_ms) "
        "VALUES ('binding','file','root','Film.mkv',0,100,1), ('binding','second','root','Film.mp4',0,100,1)"
    )


@pytest_asyncio.fixture
async def strm_db(tmp_path):
    db_path = tmp_path / "media.db"
    await apply_migrations(db_path)
    vault = MediaSecretVault.initialize(db_path)
    db = await Db.open(db_path)
    try:
        await seed_library(db)
        yield db, SecretsStore(db, vault), db_path
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_grant_is_scoped_sealed_and_revocable(strm_db, tmp_path):
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter

    db, secrets, _ = strm_db
    jobs = JobStore(db)
    store = StrmStore(db)
    profile = await store.create(
        StrmProfile(name="Movies", binding_id="binding", cloud_root_id="root", output_root=str(tmp_path), base_url="https://media.example.test")
    )
    grants = GrantService(db, secrets)
    context = CommandContext("admin:test", "admin_api", "r", "t", "native:test")
    await jobs.create(JobCommand("strm.generate", profile["profile_id"], "generate", {}, 1, "library:default", context))
    claim = await jobs.claim("worker", jobs.clock(), 60000)
    artifact = await ArtifactWriter(db, jobs, (tmp_path,)).write(claim, profile, "file", "Film.strm", b"contents")
    artifact_id = artifact["artifact_id"]
    grant_id, token = await grants.issue(artifact_id)
    assert await grants.issue(artifact_id) == (grant_id, token)
    await grants.validate(artifact_id, grant_id, token)
    row = await db.fetchone("SELECT g.token_hash,s.ciphertext_json FROM mw_playback_grants g JOIN mw_secrets s USING(secret_ref)")
    assert len(row["token_hash"]) == 64
    assert token not in row["ciphertext_json"] and token not in row["token_hash"]
    assert (await store.lookup_playback(artifact_id))["play_mode"] == "auto"
    for values in [("other", grant_id, token), (artifact_id, grant_id, "invalid")]:
        with pytest.raises(MediaWorkflowError) as error:
            await grants.validate(*values)
        assert error.value.code == "PLAYBACK_FORBIDDEN"
    await grants.revoke(artifact_id)
    with pytest.raises(MediaWorkflowError) as error:
        await grants.validate(artifact_id, grant_id, token)
    assert error.value.code == "PLAYBACK_FORBIDDEN"
