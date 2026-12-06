from pathlib import Path

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture
from tests.unit.media_workflows.test_strm_generator import scan, setup_library
from tests.unit.media_workflows.test_strm_writer import new_claim

strm_db = _strm_fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("label", ["影院", "../outside:folder"])
async def test_long_format_freezes_safe_account_label_and_distinguishes_extensions(strm_db, tmp_path, label):
    from services.media_workflows.stores.strm import StrmProfile

    jobs, store, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    db = strm_db[0]
    await db.execute(
        "INSERT INTO mw_cloud_accounts(binding_id,name,credential_source,created_at_ms,updated_at_ms) VALUES('binding',?,'settings:CLOUD115_COOKIE',1,1)",
        (label,),
    )
    values = {k: profile[k] for k in StrmProfile.model_fields}
    async with db.transaction() as tx:
        selected = StrmProfile.model_validate({**values, "simple_naming": False})
        profile = await store.update(profile["profile_id"], selected, profile["revision"], tx=tx)
    tag = profile["raw_account_label"]
    assert tag == "影院" if label == "影院" else tag and "/" not in tag and ":" not in tag and ".." not in tag
    await db.execute("UPDATE mw_cloud_accounts SET name='changed' WHERE binding_id='binding'")
    drive.add(CloudEntry("binding", "second", "root", "Film.mp4", False, 100, None, None, None))
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "long")
    result = await generator.run(claim, profile["profile_id"], "full", snapshot, [])
    assert result["changed"] == 2
    assert {p.name for p in Path(profile["output_root"]).rglob("*.strm")} == {f"Film.{tag}.mkv.strm", f"Film.{tag}.mp4.strm"}
    async with db.transaction() as tx:
        with pytest.raises(MediaWorkflowError) as denied:
            await store.update(profile["profile_id"], selected.model_copy(update={"simple_naming": True}), profile["revision"], tx=tx)
        assert denied.value.code == "PROFILE_REQUIRES_NEW"
