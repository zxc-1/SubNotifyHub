from types import SimpleNamespace

import pytest

from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
from application.usecases.subscription_entrypoints import library_actor


@pytest.mark.asyncio
async def test_compatibility_defaults_and_requests_normalize_sources_identically():
    preferred = {"search_keywords": "first,second,first", "search_sources": ["pansou", "nullbr", "tg", "hdhive", "future"], "generate_strm": False}
    saved = {}

    class Commands:
        async def defaults(self, actor):
            return {"revision": 1, "policy": preferred}

        async def ensure(self, actor, payload, key, *, context, prepare, previous_inputs, merge_existing_selection):
            body, warnings = await prepare(payload)
            saved.update(body)
            return {"subscription": {"subscription_id": "local"}, "created": True, "changed": True, "initial_job": None, "compatibility_warnings": warnings}

    async def capabilities():
        return {"search_sources": {"tg_public": {"available": True}, "tg_private": {"available": False}}}

    runtime = SimpleNamespace(
        require_ready=lambda: None,
        backend_instance_id="native:fixture",
        subscription_commands=Commands(),
        capabilities=capabilities,
    )
    backend = NativeSubscriptionBackend(runtime)
    actor = library_actor("forward", "fixture")
    defaults = await backend.defaults(actor)
    receipt = await backend.ensure(actor, {"target": {"binding_id": "b", "root_id": "0"}, "policy": preferred}, "fixture")
    assert (
        defaults["policy"]
        == saved["policy"]
        == {"search_keywords": ["first", "second"], "search_sources": ["pansou", "tg_public", "re0"], "generate_strm": False}
    )
    assert defaults["warnings"] == receipt["warnings"]
    assert [item["code"] for item in receipt["warnings"]] == ["SOURCE_REMOVED", "SEARCH_CHANNEL_UNAVAILABLE", "SEARCH_SOURCE_UNSUPPORTED"]
    assert "enable_rapid" not in saved["policy"]
