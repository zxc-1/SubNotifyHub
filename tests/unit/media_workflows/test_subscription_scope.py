import pytest

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import MediaActor
from tests.integration.media_workflows.test_subscription_api import make_commands, tv
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


@pytest.mark.asyncio
async def test_scoped_actors_share_media_but_variants_remain_distinct(strm_db):
    commands = await make_commands(strm_db)
    first = MediaActor("admin:one", True, frozenset({LIBRARY_OWNER}))
    second = MediaActor("tg:two", False, frozenset({LIBRARY_OWNER}))
    stranger = MediaActor("admin:one", True, frozenset())
    a = (await commands.create(first, tv(), "first"))["subscription"]
    merged = await commands.ensure(second, {**tv(), "selection": {"mode": "explicit", "seasons": [0]}}, "merge")
    assert merged["changed"] and not merged["created"]
    assert merged["subscription"]["selection"]["seasons"] == [0, 1]
    assert merged["subscription"]["created_by"] == first.key
    b = (await commands.create(second, {**tv(), "variant": "2160p"}, "variant"))["subscription"]
    assert b["subscription_id"] != a["subscription_id"]
    with pytest.raises(MediaWorkflowError) as denied:
        await commands.get(stranger, a["subscription_id"])
    assert denied.value.code == "NOT_FOUND"
    with pytest.raises(MediaWorkflowError) as fake_owner:
        await commands.create(second, {**tv(), "owner_key": "library:another"}, "forged")
    assert fake_owner.value.code == "VALIDATION_ERROR"
