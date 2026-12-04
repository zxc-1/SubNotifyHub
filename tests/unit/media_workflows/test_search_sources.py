import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import SearchQuery, SourceOutcome
from services.media_workflows.config import SearchConfig, SearchSource


def query(*, rapid=False):
    return SearchQuery("tv", 7, "作品", "Title", 2023, (1,), ("Season 1",), ("Title", "自选"), (), (), ("share", "magnet"), rapid)


@pytest.mark.asyncio
async def test_order_override_exclusions_and_partial_failures(caplog):
    from services.media_workflows.search.coordinator import SearchCoordinator

    calls = []

    class Source:
        def __init__(self, source_id):
            self.source_id = source_id

        async def discover(self, query, words, deadline_ms):
            calls.append((self.source_id, words, deadline_ms))
            if self.source_id == "tg_public":
                raise MediaWorkflowError("SOURCE_TIMEOUT", "upstream secret")
            return SourceOutcome(self.source_id, "success", (), 1, 1, False, None, None, {})

    config = SearchConfig(
        sources=[
            SearchSource(id="pansou", enabled=True),
            SearchSource(id="tg_public", enabled=True),
            SearchSource(id="crawler", enabled=False),
        ]
    )
    adapters = {name: Source(name) for name in ("pansou", "tg_public", "crawler", "dian115")}
    coordinator = SearchCoordinator(config, adapters, clock=lambda: 0)
    caplog.set_level("INFO", logger="services.media_workflows.search.coordinator")
    result = await coordinator.search(query(), source_override=("tg_public", "crawler", "dian115", "pansou"))
    assert [i[0] for i in calls] == ["tg_public", "pansou"]
    assert calls[0][1] == ("Title", "自选", "作品")
    assert calls[0][2] == 60_000 and calls[1][2] == 120_000
    assert result.status == "partial"
    assert [part.error_code for part in result.outcomes] == ["SOURCE_TIMEOUT", "SOURCE_DISABLED", "SOURCE_REMOVED", None]
    assert (await coordinator.search(query(), source_override=())).status == "not_configured"
    assert "upstream secret" not in str(result)
    events = [record for record in caplog.records if record.getMessage() == "Media search source completed"]
    assert [(event.source_id, event.status) for event in events] == [
        ("tg_public", "failed"),
        ("crawler", "skipped"),
        ("dian115", "skipped"),
        ("pansou", "success"),
    ]
    assert [(getattr(event, "resource_kind_counts", None), getattr(event, "filter_reason_counts", None)) for event in events] == [({}, {})] * 4
    assert "upstream secret" not in repr([vars(event) for event in events])


@pytest.mark.asyncio
async def test_completed_source_logs_count_kinds_and_filter_reasons_without_resource_details(caplog):
    from domain.media_workflows.library import MediaEvidence
    from domain.media_workflows.search import ResourceHit, ResourceProvenance
    from services.media_workflows.search.coordinator import SearchCoordinator

    provenance = ResourceProvenance("manual", "private-query", "private-channel", "private-message", 1, None)
    metadata = MediaEvidence("private-title", None, (), {}, 0, ())
    pairs = [("share", "quark"), ("share", "uc"), ("unknown", None), ("share", "pan115"), ("magnet", None), ("magnet", None)]
    hits = tuple(
        ResourceHit(f"private-hit-{idx}", kind, "ready", provider, {"url": "magnet:?private-marker"}, "secret_fixture", metadata, None, None, (provenance,))
        for idx, (kind, provider) in enumerate(pairs)
    )

    class Source:
        async def discover(self, query, words, deadline_ms):
            return SourceOutcome("manual", "success", hits, 1, 1, False, None, None, {})

    caplog.set_level("INFO", logger="services.media_workflows.search.coordinator")
    config = SearchConfig(sources=[SearchSource(id="manual", enabled=True)], max_hits=2)
    result = await SearchCoordinator(config, {"manual": Source()}, clock=lambda: 0).search(query())
    assert result.truncated and len(result.hits) == 2
    (record,) = [record for record in caplog.records if record.getMessage() == "Media search source completed"]
    assert getattr(record, "resource_kind_counts", None) == {"share": 3, "unknown": 1, "magnet": 2}
    assert record.filter_reason_counts == {"RAPID_DISABLED_BY_POLICY": 2, "RESOURCE_KIND_UNKNOWN": 1, "SEARCH_HIT_BUDGET_EXCEEDED": 1}
    assert all(marker not in repr(vars(record)) for marker in ("magnet:?", "private-", "secret_fixture"))


def test_alias_duplicates_are_rejected_after_canonicalization():
    from services.media_workflows.search.policy import plan_sources

    with pytest.raises(MediaWorkflowError) as exc:
        plan_sources(SearchConfig(), ("hdhive", "re0"))
    assert exc.value.code == "VALIDATION_ERROR"


def test_legacy_hdhive_alias_is_canonicalized_in_config_before_duplicates():
    from pydantic import ValidationError

    assert SearchConfig.model_validate({"sources": [{"id": "hdhive", "enabled": True}]}).sources[0].id == "re0"
    with pytest.raises(ValidationError):
        SearchConfig.model_validate({"sources": [{"id": "hdhive", "enabled": True}, {"id": "re0", "enabled": True}]})
