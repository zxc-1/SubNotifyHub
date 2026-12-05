from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass, field
from typing import Any

import pytest

from forward_bridge.models import ForwardSubscribePayload


def _load_workflow_module():
    spec = importlib.util.find_spec("forward_bridge.subscription_workflow")
    assert spec is not None, "缺少 forward_bridge.subscription_workflow，Task 4 Step 3 尚未落地"
    return importlib.import_module("forward_bridge.subscription_workflow")


def _payload(*, tmdbid: str = "101", name: str = "Demo Show", media_type: str = "tv", season: int | None = 2) -> ForwardSubscribePayload:
    return ForwardSubscribePayload(
        tmdbid=tmdbid,
        name=name,
        type=media_type,
        year="2024",
        season=season,
        source_tag="测试来源",
        source_label="用例",
        source_value="workflow-matrix",
    )


@dataclass(slots=True)
class _CaseSpec:
    name: str
    payload: ForwardSubscribePayload
    entry: dict[str, Any] | None
    season_filter_enabled: bool = True
    update_result: tuple[bool, str] = (True, "updated seasons")
    execute_result: tuple[bool, str] = (True, "executed")
    create_result: tuple[str, str, dict[str, Any]] | None = None
    expected_result: tuple[bool, str] = (True, "")
    expected_success_event: str = ""
    expected_success_fields: dict[str, Any] = field(default_factory=dict)
    expected_update_seasons: list[int] | None = None
    expected_create_selected_seasons: list[int] | None = None
    expected_execute_uuid: str | None = None
    refreshed_entry: dict[str, Any] | None = None
    refresh_error: Exception | None = None
    expected_refresh_calls: list[int] = field(default_factory=list)


class _FakePayloadNormalizer:
    def __init__(self) -> None:
        self.calls: list[ForwardSubscribePayload] = []

    def normalize(self, payload: ForwardSubscribePayload) -> ForwardSubscribePayload:
        self.calls.append(payload)
        return payload


class _FakeCatalogResolver:
    def __init__(self) -> None:
        self.calls: list[ForwardSubscribePayload] = []

    async def enrich_payload(self, payload: ForwardSubscribePayload) -> ForwardSubscribePayload:
        self.calls.append(payload)
        return payload


class _FakeSubscriptionStateRepo:
    def __init__(
        self,
        entry: dict[str, Any] | None,
        refreshed_entry: dict[str, Any] | None = None,
        refresh_error: Exception | None = None,
    ) -> None:
        self.entry = entry
        self.refreshed_entry = refreshed_entry
        self.refresh_error = refresh_error
        self.calls: list[int] = []
        self.refresh_calls: list[int] = []

    async def get_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        self.calls.append(tmdb_id)
        return self.entry

    async def refresh_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        self.refresh_calls.append(tmdb_id)
        if len(self.refresh_calls) == 1:
            entry = self.entry
        else:
            if self.refresh_error is not None:
                raise self.refresh_error
            entry = self.refreshed_entry
        if entry:
            return {**entry, "tmdb_id": tmdb_id, "media_type": media_type}
        return None


class _FakeGateway:
    def __init__(
        self,
        *,
        update_result: tuple[bool, str],
        create_result: tuple[str, str, dict[str, Any]] | None,
        execute_result: tuple[bool, str] = (True, "executed"),
    ) -> None:
        self.update_result = update_result
        self.execute_result = execute_result
        self.create_result = create_result
        self.update_calls: list[dict[str, Any]] = []
        self.create_calls: list[dict[str, Any]] = []
        self.execute_calls: list[str] = []

    async def update_seasons(
        self,
        tmdb_id: int,
        seasons: list[int],
        *,
        ctx_notify: dict[str, Any],
        media_type: str = "",
        entry: dict[str, Any] | None = None,
        execute_pending: bool = False,
    ) -> tuple[bool, str]:
        if self.update_result[0] and execute_pending:
            from forward_bridge.subscription_receipts import confirm_subscription

            confirm_subscription(media_type, tmdb_id, entry["uuid"], seasons, execute_pending=True)
        self.update_calls.append(
            {
                "tmdb_id": tmdb_id,
                "seasons": list(seasons),
                "ctx_notify": dict(ctx_notify),
            }
        )
        return self.update_result

    async def create_subscription(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        selected_seasons: list[int],
        ctx_notify: dict[str, Any],
    ) -> tuple[str, str, dict[str, Any]]:
        self.create_calls.append(
            {
                "payload": payload,
                "tmdb_id": tmdb_id,
                "media_type": media_type,
                "selected_seasons": list(selected_seasons),
                "ctx_notify": dict(ctx_notify),
            }
        )
        assert self.create_result is not None
        state, detail, fields = self.create_result
        return state, detail, ({**fields, "uuid": "created-uuid"} if state == "created" else fields)

    async def execute_subscription(self, uuid: str) -> tuple[bool, str]:
        self.execute_calls.append(uuid)
        return self.execute_result


class _FakeEvents:
    def __init__(self) -> None:
        self.successes: list[dict[str, Any]] = []
        self.failures: list[dict[str, Any]] = []

    async def emit_success(self, event: str, payload: ForwardSubscribePayload, **kwargs: Any) -> None:
        self.successes.append(
            {
                "event": event,
                "payload": payload,
                "kwargs": kwargs,
            }
        )

    async def emit_failure(self, event: str, payload: ForwardSubscribePayload, **kwargs: Any) -> None:
        self.failures.append(
            {
                "event": event,
                "payload": payload,
                "kwargs": kwargs,
            }
        )


def _patch_settings(module, *, season_filter_enabled: bool) -> None:
    module.get_enable_season_filter = lambda: season_filter_enabled


def _build_workflow(module, case: _CaseSpec):
    normalizer = _FakePayloadNormalizer()
    resolver = _FakeCatalogResolver()
    repo = _FakeSubscriptionStateRepo(case.entry, refreshed_entry=case.refreshed_entry, refresh_error=case.refresh_error)
    gateway = _FakeGateway(update_result=case.update_result, execute_result=case.execute_result, create_result=case.create_result)
    events = _FakeEvents()
    _patch_settings(module, season_filter_enabled=case.season_filter_enabled)
    workflow = module.SubscriptionWorkflow(
        payload_normalizer=normalizer,
        catalog_resolver=resolver,
        state_repo=repo,
        gateway=gateway,
        events=events,
    )
    return workflow, normalizer, resolver, repo, gateway, events


_CASES = [
    _CaseSpec(
        name="already_subscribed",
        payload=_payload(),
        entry={"uuid": "sub-all", "name": "Demo Show", "selected_seasons": []},
        season_filter_enabled=False,
        expected_result=(True, "already subscribed"),
        expected_success_event="already_subscribed",
        expected_success_fields={"reason": "not_season_mode_or_not_tv"},
    ),
    _CaseSpec(
        name="append_season",
        payload=_payload(),
        entry={"uuid": "sub-append", "name": "Demo Show", "selected_seasons": [1]},
        expected_result=(True, "updated seasons"),
        expected_success_event="updated_seasons",
        expected_success_fields={"selected_seasons": [1, 2]},
        expected_update_seasons=[1, 2],
        expected_execute_uuid="sub-append",
    ),
    _CaseSpec(
        name="create_new",
        payload=_payload(),
        entry=None,
        create_result=("created", "created", {"title": "Demo Show", "selected_seasons": [2]}),
        expected_result=(True, "created"),
        expected_success_event="created",
        expected_success_fields={"title": "Demo Show", "selected_seasons": [2]},
        expected_create_selected_seasons=[2],
    ),
    _CaseSpec(
        name="mh_400_exists",
        payload=_payload(),
        entry=None,
        refreshed_entry={"uuid": "sub-exists", "name": "Demo Show", "selected_seasons": [2]},
        create_result=("exists", '{"code":400,"message":"已存在相同配置"}', {"title": "Demo Show", "selected_seasons": [2]}),
        expected_result=(True, "already subscribed this season"),
        expected_success_event="already_subscribed",
        expected_success_fields={"reason": "season_already_in_list"},
        expected_create_selected_seasons=[2],
        expected_refresh_calls=[101],
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _CASES, ids=lambda case: case.name)
async def test_subscription_workflow_cases(case: _CaseSpec) -> None:
    module = _load_workflow_module()
    workflow, normalizer, resolver, repo, gateway, events = _build_workflow(module, case)

    ok, detail = await workflow.ensure_subscription(case.payload)

    assert (ok, detail) == case.expected_result
    assert normalizer.calls == [case.payload]
    assert resolver.calls == [case.payload]
    assert repo.calls == []
    assert repo.refresh_calls == [int(case.payload.tmdbid)] + case.expected_refresh_calls
    assert events.failures == []
    assert len(events.successes) == 1
    assert events.successes[0]["event"] == case.expected_success_event

    for key, expected in case.expected_success_fields.items():
        assert events.successes[0]["kwargs"][key] == expected

    if case.expected_update_seasons is None:
        assert gateway.update_calls == []
    else:
        assert len(gateway.update_calls) == 1
        assert gateway.update_calls[0]["tmdb_id"] == int(case.payload.tmdbid)
        assert gateway.update_calls[0]["seasons"] == case.expected_update_seasons

    if case.expected_create_selected_seasons is None:
        assert gateway.create_calls == []
    else:
        assert len(gateway.create_calls) == 1
        assert gateway.create_calls[0]["tmdb_id"] == int(case.payload.tmdbid)
        assert gateway.create_calls[0]["media_type"] == "tv"
        assert gateway.create_calls[0]["selected_seasons"] == case.expected_create_selected_seasons

    if case.expected_execute_uuid is None:
        assert gateway.execute_calls == []
    else:
        assert gateway.execute_calls == [case.expected_execute_uuid]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "season, existing_seasons, expected_seasons",
    [(0, None, [0]), (0, [2, 3, 4], [0, 2, 3, 4]), (2, [0], [0, 2])],
)
async def test_subscription_workflow_preserves_special_season(season, existing_seasons, expected_seasons) -> None:
    module = _load_workflow_module()
    entry = None if existing_seasons is None else {"uuid": "sample", "selected_seasons": existing_seasons}
    case = _CaseSpec(
        name="special_season",
        payload=_payload(season=season),
        entry=entry,
        create_result=("created", "created", {}),
    )
    workflow, _, _, _, gateway, _ = _build_workflow(module, case)

    assert (await workflow.ensure_subscription(case.payload))[0] is True
    if entry is None:
        assert gateway.create_calls[0]["selected_seasons"] == expected_seasons
    else:
        assert gateway.update_calls[0]["seasons"] == expected_seasons


@pytest.mark.asyncio
async def test_subscription_workflow_reconciles_season_after_create_exists_with_stale_cache() -> None:
    module = _load_workflow_module()
    case = _CaseSpec(
        name="exists_after_stale_cache",
        payload=_payload(tmdbid="202", season=2),
        entry=None,
        refreshed_entry={"uuid": "sub-stale", "name": "Demo Show", "selected_seasons": [1]},
        create_result=("exists", '{"code":400,"message":"已存在相同配置"}', {"title": "Demo Show", "selected_seasons": [2]}),
        expected_result=(True, "updated seasons"),
        expected_success_event="updated_seasons",
        expected_success_fields={"selected_seasons": [1, 2]},
        expected_update_seasons=[1, 2],
        expected_create_selected_seasons=[2],
        expected_execute_uuid="sub-stale",
        expected_refresh_calls=[202],
    )
    workflow, normalizer, resolver, repo, gateway, events = _build_workflow(module, case)

    ok, detail = await workflow.ensure_subscription(case.payload)

    assert (ok, detail) == case.expected_result
    assert normalizer.calls == [case.payload]
    assert resolver.calls == [case.payload]
    assert repo.calls == []
    assert repo.refresh_calls == [202, 202]
    assert events.failures == []
    assert len(events.successes) == 1
    assert events.successes[0]["event"] == "updated_seasons"
    assert events.successes[0]["kwargs"]["selected_seasons"] == [1, 2]
    assert len(gateway.create_calls) == 1
    assert gateway.create_calls[0]["selected_seasons"] == [2]
    assert len(gateway.update_calls) == 1
    assert gateway.update_calls[0]["tmdb_id"] == 202
    assert gateway.update_calls[0]["seasons"] == [1, 2]
    assert gateway.execute_calls == ["sub-stale"]


@pytest.mark.asyncio
async def test_subscription_workflow_returns_failure_when_execute_subscription_fails_after_update() -> None:
    module = _load_workflow_module()
    case = _CaseSpec(
        name="execute_failed_after_update",
        payload=_payload(tmdbid="707", season=2),
        entry={"uuid": "sub-execute-failed", "name": "Demo Show", "selected_seasons": [1]},
        execute_result=(False, "execute failed"),
    )
    workflow, normalizer, resolver, repo, gateway, events = _build_workflow(module, case)

    ok, detail = await workflow.ensure_subscription(case.payload)

    assert (ok, detail) == (False, "execute failed")
    assert normalizer.calls == [case.payload]
    assert resolver.calls == [case.payload]
    assert repo.calls == []
    assert gateway.update_calls[0]["seasons"] == [1, 2]
    assert gateway.execute_calls == ["sub-execute-failed"]
    assert events.successes == []
    assert len(events.failures) == 1
    assert events.failures[0]["event"] == "create_failed"
    assert events.failures[0]["kwargs"]["reason"] == "execute_failed"
    assert events.failures[0]["kwargs"]["detail"] == "execute failed"
    assert events.failures[0]["kwargs"]["selected_seasons"] == [1, 2]


@pytest.mark.asyncio
async def test_subscription_workflow_treats_payload_with_season_and_missing_type_as_tv() -> None:
    module = _load_workflow_module()
    payload = ForwardSubscribePayload(
        tmdbid="808",
        name="Demo Show",
        type=None,
        year="2024",
        season=2,
    )
    case = _CaseSpec(
        name="season_implies_tv",
        payload=payload,
        entry=None,
        create_result=("created", "created", {"title": "Demo Show", "selected_seasons": [2]}),
        expected_create_selected_seasons=[2],
    )
    workflow, _normalizer, _resolver, _repo, gateway, events = _build_workflow(module, case)

    ok, detail = await workflow.ensure_subscription(payload)

    assert (ok, detail) == (True, "created")
    assert len(gateway.create_calls) == 1
    assert gateway.create_calls[0]["media_type"] == "tv"
    assert gateway.create_calls[0]["selected_seasons"] == [2]
    assert events.successes[0]["kwargs"]["media_type"] == "tv"


@pytest.mark.asyncio
async def test_subscription_workflow_create_exists_refresh_empty_returns_failure() -> None:
    module = _load_workflow_module()
    case = _CaseSpec(
        name="exists_refresh_empty",
        payload=_payload(tmdbid="303", season=2),
        entry=None,
        refreshed_entry=None,
        create_result=("exists", '{"code":400,"message":"已存在相同配置"}', {"title": "Demo Show", "selected_seasons": [2]}),
        expected_create_selected_seasons=[2],
        expected_refresh_calls=[303],
    )
    workflow, normalizer, resolver, repo, gateway, events = _build_workflow(module, case)

    ok, detail = await workflow.ensure_subscription(case.payload)

    assert ok is False
    assert '{"code":400,"message":"已存在相同配置"}' in detail
    assert normalizer.calls == [case.payload]
    assert resolver.calls == [case.payload]
    assert repo.calls == []
    assert repo.refresh_calls == [303, 303]
    assert events.successes == []
    assert len(events.failures) == 1
    assert events.failures[0]["event"] == "create_failed"
    assert events.failures[0]["kwargs"]["reason"] == "remote_exists_state_unavailable"
    assert events.failures[0]["kwargs"]["selected_seasons"] == [2]
    assert gateway.update_calls == []
    assert len(gateway.create_calls) == 1
    assert gateway.create_calls[0]["selected_seasons"] == [2]


@pytest.mark.asyncio
async def test_subscription_workflow_create_exists_refresh_failure_returns_failure() -> None:
    module = _load_workflow_module()
    case = _CaseSpec(
        name="exists_refresh_fails",
        payload=_payload(tmdbid="404", season=3),
        entry=None,
        refresh_error=RuntimeError("refresh unavailable"),
        create_result=("exists", '{"code":400,"message":"已存在相同配置"}', {"title": "Demo Show", "selected_seasons": [3]}),
        expected_create_selected_seasons=[3],
        expected_refresh_calls=[404],
    )
    workflow, normalizer, resolver, repo, gateway, events = _build_workflow(module, case)

    ok, detail = await workflow.ensure_subscription(case.payload)

    assert ok is False
    assert '{"code":400,"message":"已存在相同配置"}' in detail
    assert "refresh unavailable" in detail
    assert normalizer.calls == [case.payload]
    assert resolver.calls == [case.payload]
    assert repo.calls == []
    assert repo.refresh_calls == [404, 404]
    assert events.successes == []
    assert len(events.failures) == 1
    assert events.failures[0]["event"] == "create_failed"
    assert events.failures[0]["kwargs"]["reason"] == "remote_exists_state_unavailable"
    assert events.failures[0]["kwargs"]["selected_seasons"] == [3]
    assert gateway.update_calls == []
    assert len(gateway.create_calls) == 1
    assert gateway.create_calls[0]["selected_seasons"] == [3]


@pytest.mark.asyncio
async def test_subscription_workflow_defaults_season_filter_off_when_settings_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_workflow_module()
    config_module = importlib.import_module("forward_bridge.config")

    def cur_settings_raises() -> object:
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr(module, "get_enable_season_filter", config_module.get_enable_season_filter)
    monkeypatch.setattr(config_module, "_cur_settings", cur_settings_raises)
    monkeypatch.setattr(config_module, "get_mediahelp_base", lambda: "https://mediahelp.invalid")

    payload = _payload(tmdbid="505", season=2)
    normalizer = _FakePayloadNormalizer()
    resolver = _FakeCatalogResolver()
    repo = _FakeSubscriptionStateRepo(entry=None)
    gateway = _FakeGateway(update_result=(True, "updated"), create_result=("created", "created", {"title": "Demo Show"}))
    events = _FakeEvents()
    workflow = module.SubscriptionWorkflow(
        payload_normalizer=normalizer,
        catalog_resolver=resolver,
        state_repo=repo,
        gateway=gateway,
        events=events,
    )

    ok, detail = await workflow.ensure_subscription(payload)

    assert (ok, detail) == (True, "created")
    assert len(gateway.create_calls) == 1
    assert gateway.create_calls[0]["selected_seasons"] == []


@pytest.mark.asyncio
async def test_subscription_workflow_existing_entry_defaults_season_filter_off_when_settings_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_workflow_module()
    config_module = importlib.import_module("forward_bridge.config")

    def cur_settings_raises() -> object:
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr(module, "get_enable_season_filter", config_module.get_enable_season_filter)
    monkeypatch.setattr(config_module, "_cur_settings", cur_settings_raises)
    monkeypatch.setattr(config_module, "get_mediahelp_base", lambda: "https://mediahelp.invalid")

    payload = _payload(tmdbid="606", season=2)
    normalizer = _FakePayloadNormalizer()
    resolver = _FakeCatalogResolver()
    repo = _FakeSubscriptionStateRepo(entry={"uuid": "sub-existing", "name": "Demo Show", "selected_seasons": [1]})
    gateway = _FakeGateway(update_result=(True, "updated"), create_result=None)
    events = _FakeEvents()
    workflow = module.SubscriptionWorkflow(
        payload_normalizer=normalizer,
        catalog_resolver=resolver,
        state_repo=repo,
        gateway=gateway,
        events=events,
    )

    ok, detail = await workflow.ensure_subscription(payload)

    assert (ok, detail) == (True, "already subscribed")
    assert gateway.update_calls == []
    assert events.failures == []
    assert len(events.successes) == 1
    assert events.successes[0]["event"] == "already_subscribed"
    assert events.successes[0]["kwargs"]["reason"] == "not_season_mode_or_not_tv"


@pytest.fixture(autouse=True)
def isolated_coordination(monkeypatch, tmp_path):
    from forward_bridge import sub_cache, subscription_coordination, subscription_receipts

    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    sub_cache.SUB_CACHE.clear()
    yield
    sub_cache.SUB_CACHE.clear()
