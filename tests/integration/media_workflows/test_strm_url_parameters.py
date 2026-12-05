from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from tests.integration.media_workflows.test_share_playback import ROOT, setup
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture

strm_db = _strm_fixture  # noqa: F811

pytestmark = pytest.mark.asyncio


async def test_alias_configuration_drives_share_urls_and_old_links_stay_valid(tmp_path):
    async with setup(tmp_path) as (client, runtime, _, binding, grant, old_url):
        current = (await client.get("/api/media/config")).json()["data"]
        aliases = {
            "file_id": "fid",
            "account": "acct",
            "share_code": "share",
            "password": "code",
            "file_name": "name",
            "share_id": "sid",
            "target_folder": "dest",
        }
        changed = await client.put(
            "/api/media/config-tools/strm-url-params",
            headers={"Idempotency-Key": "aliases"},
            json={"expected_revision": current["revision"], "parameters": aliases},
        )
        assert changed.status_code == 200, changed.text
        assert (await client.get("/api/media/config-tools/strm-url-params")).json()["data"]["parameters"] == aliases
        assert (await client.head(old_url)).status_code == 302
        result = await client.post(ROOT + "/grants/" + grant["source_id"] + "/reissue", headers={"Idempotency-Key": "new-url"})
        assert result.status_code == 201, result.text
        content = (tmp_path / "strm/Film.strm").read_text().strip()
        parsed = urlsplit(content)
        fields = parse_qs(parsed.query)
        assert fields["fid"] == ["101"] and fields["acct"] == [binding]
        assert fields["share"] == ["fixture"] and fields["dest"] == ["cache"]
        assert "code" not in fields and "fixture-only" not in content
        assert fields["name"] == ["Film.mkv"]
        url = parsed.path + "?" + parsed.query
        assert (await client.head(url)).status_code == 302
        assert (await client.head(url + "&code=fixture-only")).status_code == 302
        assert (await client.head(url + "&code=wrong")).status_code == 403
        forged = {key: values[0] for key, values in fields.items()}
        forged["dest"] = "other-root"
        assert (await client.head(parsed.path + "?" + urlencode(forged))).status_code == 403
        assert (await client.head(url + "&fid=other")).status_code == 403
        assert (await client.head(parsed.path + "?fid=101&acct=" + binding)).status_code == 403
        reset = await client.put(
            "/api/media/config-tools/strm-url-params",
            headers={"Idempotency-Key": "reset"},
            json={"expected_revision": changed.json()["data"]["revision"], "parameters": {}},
        )
        assert reset.status_code == 200
        assert reset.json()["data"]["parameters"] == {}
        assert (await client.head(url)).status_code == 302
        new_source = result.json()["data"]["items"][0]["source_id"]
        assert (await client.delete(ROOT + "/grants/" + new_source, headers={"Idempotency-Key": "revoke-alias"})).status_code == 200
        assert not (tmp_path / "strm/Film.strm").exists()


async def test_parameter_names_cannot_collide_with_authorization_or_another_field(media_client):
    for index, parameters in enumerate(({"file_id": "token"}, {"file_id": "account"}, {"file_id": "../bad"}, {"unknown": "x"})):
        response = await media_client.put(
            "/api/media/config-tools/strm-url-params", headers={"Idempotency-Key": str(index)}, json={"expected_revision": 1, "parameters": parameters}
        )
        assert response.status_code == 422, response.text


async def test_owned_writer_uses_frozen_config_for_url(strm_db, tmp_path):
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.stores.config import ConfigStore
    from tests.unit.media_workflows.test_strm_generator import scan, setup_library

    jobs, store, profile, _, _, generator, scanner = await setup_library(strm_db, tmp_path)
    db = strm_db[0]
    async with db.transaction() as tx:
        saved = await ConfigStore(db).update_in(tx, 1, {"strm": {"url_parameters": {"file_id": "fid"}}}, "test")
    snapshot = await scan(jobs, scanner)
    await jobs.create(
        JobCommand("strm.generate", profile["profile_id"], "aliased", {}, saved["revision"], "library:default", CommandContext("test", "system", "r", "t", "b"))
    )
    claim = await jobs.claim("writer", jobs.clock(), 60_000)
    await generator.run(claim, profile["profile_id"], "full", snapshot, [])
    file = Path((await store.list_artifacts())["items"][0]["absolute_path"])
    fields = parse_qs(urlsplit(file.read_text().strip()).query)
    assert fields["fid"] == ["file"]
    assert fields["account"] == ["binding"]
