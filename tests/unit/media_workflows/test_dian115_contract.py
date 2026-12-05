import pytest

from domain.media_workflows.errors import MediaWorkflowError


def test_dian115_parses_locked_types_and_multiple_magnets_without_guessing():
    from integrations.media_workflows.dian115_search import parse_dian115_page

    rows, total = parse_dian115_page(
        {
            "items": [
                {
                    "share_id": 3,
                    "share_kind": "offline",
                    "offline_type": "magnet",
                    "is_unlocked": True,
                    "share_url": "magnet:?xt=urn:btih:" + "a" * 40 + "\nmagnet:?xt=urn:btih:" + "b" * 40,
                },
                {"share_id": 4, "share_kind": "115", "is_unlocked": False, "unlock_points": 0},
                {"share_id": 5, "share_kind": "offline", "offline_type": "unsupported", "is_unlocked": False},
            ],
            "total": 3,
        }
    )
    assert total == 3
    assert [(row.kind, row.access_state) for row in rows] == [("magnet", "ready"), ("share", "locked"), ("unknown", "unsupported")]
    assert len(rows[0].links) == 2 and rows[1].estimated_cost == 0
    with pytest.raises(MediaWorkflowError) as exc:
        parse_dian115_page({"total": 1})
    assert exc.value.code == "SEARCH_SCHEMA_UNSUPPORTED"


@pytest.mark.asyncio
async def test_approved_point115_binding_lists_once_with_special_season_and_never_unlocks(tmp_path):
    from domain.media_workflows.search import SearchQuery
    from integrations.media_workflows.dian115_search import Dian115Source
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.config import Dian115Config, SearchConfig
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.search.normalizer import ResourceNormalizer
    from services.media_workflows.stores.events import wall_time_ms
    from services.media_workflows.stores.secrets import SecretsStore

    path = tmp_path / "search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    secrets = SecretsStore(db, MediaSecretVault.initialize(path))
    ref = await secrets.put({"api_key": "fixture-user-key"}, purpose="search_credential", owner_ref="search:dian115", created_at_ms=wall_time_ms())
    calls = []
    quote = [0]

    class SDK:
        async def account_identity(self, app):
            return "stable:account"

        async def request(self, app, path, params):
            assert app.api_key == "fixture-user-key"
            calls.append((path, params))
            return {
                "total": 1,
                "items": [
                    {
                        "share_id": "s1",
                        "title": "Example S00E01",
                        "share_kind": "115",
                        "is_unlocked": False,
                        "unlock_points": quote[0],
                    }
                ],
            }

    try:
        query = SearchQuery("tv", 15, "Example", None, None, (0,), (), (), (), ("pan115",), ("share", "magnet"), False)
        config = SearchConfig(dian115=Dian115Config(credential_ref=ref, sdk_binding_ref="signed"))
        norm = ResourceNormalizer(secrets, owner_ref="library:default")
        source = Dian115Source(config, secrets, norm, {})
        unavailable = await source.discover(query, ("unneeded",), wall_time_ms() + 5_000)
        assert unavailable.error_code == "SEARCH_SDK_REQUIRED" and not calls
        source = Dian115Source(config, secrets, norm, {"signed": SDK()})
        visible = await source.discover(query, ("unneeded",), wall_time_ms() + 5_000)
        assert visible.status == "success" and visible.hits[0].access_state == "locked"
        assert visible.hits[0].source_ref["source_account_key"] == await source.account_key()
        assert calls == [("/api/portal/openapi/list-shares", {"tmdb_id": 15, "media_type": "tv", "season": 0, "size": 50, "page": 1})]
        quote[0] = 4
        with pytest.raises(MediaWorkflowError) as exc:
            await source.resolve(visible.hits[0], "budgeted", 0)
        assert exc.value.code == "UNLOCK_PRICE_CHANGED"
        assert all(path.endswith("/list-shares") for path, _ in calls)

        from dataclasses import replace

        mapped_query = replace(
            query,
            episode_mappings=(
                {
                    "resource_season": 2,
                    "resource_episodes_range": [1, 2],
                    "tmdb_season": 0,
                    "tmdb_episodes_range": [1, 2],
                },
            ),
        )
        await source.discover(mapped_query, ("unneeded",), wall_time_ms() + 5_000)
        assert calls[-1] == ("/api/portal/openapi/list-shares", {"tmdb_id": 15, "media_type": "tv", "size": 50, "page": 1})
    finally:
        await db.close()
