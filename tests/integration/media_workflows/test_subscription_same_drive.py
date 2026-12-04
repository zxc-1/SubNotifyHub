from dataclasses import replace

import pytest

from integrations.media_workflows.search_expansion import SearchShareExpander
from integrations.media_workflows.share_sources import ShareSources
from tests.integration.media_workflows.test_subscription_api import operator, tv
from tests.integration.media_workflows.test_subscription_pipeline import _finish_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture

strm_db = _strm_fixture


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "url"),
    [("quark", "https://pan.quark.cn/s/abcdef12"), ("uc", "https://drive.uc.cn/s/abcdef12"), ("cloud189", "https://cloud.189.cn/t/abcdef12")],
)
async def test_same_provider_subscription_runs_native_without_rapid_or_115(strm_db, provider, url):
    db, secrets, _ = strm_db
    await db.execute("UPDATE mw_bindings SET provider_id=? WHERE binding_id='binding'", (provider,))
    name = "Show.S01E01.2024.2160p.mkv"
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"77": (name, (1,))}, (-1,))
    pipeline = runner._registry.handler("subscription.run").__self__
    pipeline.search.expand_share = SearchShareExpander(secrets, ShareSources(account_drive=drive)).expand
    calls = []

    async def page(binding, credential, parent, cursor):
        assert credential["provider"] == provider and credential["binding_id"] == binding == "binding" and parent == "0" and cursor is None
        return [{"id": "77", "name": name, "size": 5, "is_dir": False, "sha1": None}], None, True

    async def receive(binding, credential, source_id, source_parent, stage):
        assert credential["provider"] == provider and credential["share_code"] == "abcdef12" and source_parent == "0" and source_id == "77"
        calls.append((binding, stage))
        drive.add(replace(drive.sources[source_id], parent_id=stage, sha1=None))

    drive.automation_share_page = page
    drive.automation_receive = receive
    actor = operator()
    item = (await commands.create(actor, {**tv(), "lifecycle": "paused", "policy": {"search_sources": ["manual"], "enable_rapid": False}}, "new"))[
        "subscription"
    ]
    sid = item["subscription_id"]
    result = await commands.add_source(actor, sid, 1, url, None, "source")
    assert result["run_exclusion"] is None, result
    await commands.resume(actor, sid, 2, "activate")
    receipt = await commands.run(actor, sid, 3, "go")
    finished = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    assert finished["state"] == "succeeded" and len(calls) == 1, finished
    assert (await drive.stat("binding", "received-77")).parent_id == "root"
    saved = await db.fetchone("SELECT file_id FROM mw_episode_files WHERE binding_id='binding' AND tmdb_id=99 AND season=1 AND episode=1")
    assert saved[0] == "received-77"
    from domain.media_workflows.models import CommandContext

    context = CommandContext("admin:fixture", "admin_api", "search", "trace", "native:fixture")
    _, preview = await pipeline.search.preview(context, "preview", sid, 3)
    runner._registry.register("subscription.search", pipeline.search.job_handler)
    search = await _finish_subscription(runner, commands.jobs, preview["job_id"], now)
    assert search["state"] == "succeeded"
    import json

    raw = await db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (preview["job_id"],))
    assert json.loads(raw[0])["target_snapshot"] == {"binding_id": "binding", "provider_id": provider}


def test_non_115_unlock_policy_requires_same_provider_and_filters_magnets():
    from types import SimpleNamespace

    from domain.media_workflows.errors import MediaWorkflowError
    from services.media_workflows.search.resource_access import _permitted

    _permitted(SimpleNamespace(resource_kind="share", provider_id="uc"), False, ["uc"], "uc")
    with pytest.raises(MediaWorkflowError):
        _permitted(SimpleNamespace(resource_kind="magnet", provider_id=None), False, ["uc"], "uc")
