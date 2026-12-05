import httpx
import pytest

from domain.media_workflows.search import SearchQuery
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import MediaConfig
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
async def test_saved_patterns_change_the_next_public_search_and_keep_frozen_searches(tmp_path, monkeypatch):
    from integrations.media_workflows import search_sources

    async def page(*args, **kwargs):
        html = (
            '<div class="tgme_widget_message" data-post="sample/1"><div class="tgme_widget_message_text">Film 2024<br>'
            "https://115.com/s/first<br>https://115.com/s/second</div></div>"
        )
        return httpx.Response(200, text=html)

    monkeypatch.setattr(search_sources, "telegram_http_get", page)
    path = tmp_path / "patterns.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        revision = 1
        frozen = None
        for code in ("first", "second"):
            response = await client.patch(
                "/api/media/config",
                headers={"Idempotency-Key": code},
                json={
                    "expected_revision": revision,
                    "patch": {
                        "search": {
                            "max_pages": 1,
                            "max_keywords": 1,
                            "sources": [{"id": "tg_public", "enabled": True}],
                            "tg": {"channels": [{"channel_id": "sample"}], "cloud_patterns": {"pan115": rf"https://115\.com/s/{code}"}},
                        }
                    },
                },
            )
            assert response.status_code == 200, response.text
            config = MediaConfig.model_validate((await runtime.config.get())["values"])
            revision = (await runtime.config.get())["revision"]
            query = SearchQuery("movie", 7, "Film", None, 2024, (), (), (), ("tg_public",), ("pan115",), ("share",), False)
            result = await runtime.search.run_discovery(query, config, owner_ref="library:default")
            assert len(result.hits) == 1
            access = await runtime.secrets.get(result.hits[0].secret_ref, purpose="share_access", owner_ref="library:default", now_ms=runtime.jobs.clock())
            assert access["share_code"] == code
            if frozen is None:
                frozen = config
        result = await runtime.search.run_discovery(query, frozen, owner_ref="library:default")
        access = await runtime.secrets.get(result.hits[0].secret_ref, purpose="share_access", owner_ref="library:default", now_ms=runtime.jobs.clock())
        assert access["share_code"] == "first"
