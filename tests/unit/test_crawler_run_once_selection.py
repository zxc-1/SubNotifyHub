from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_resolve_run_once_plan_id_prefers_active_plan_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

    async def _fake_get_plan(_pool: object, *, plan_id: str):
        assert plan_id == "active-plan"
        return {"id": plan_id, "enabled": True}

    async def _fake_list_plans(_pool: object):
        raise AssertionError("命中 active_plan_id 时不该回退 list_plans")

    import crawler.plans.store as plan_store

    monkeypatch.setattr(plan_store, "get_plan", _fake_get_plan)
    monkeypatch.setattr(plan_store, "list_plans", _fake_list_plans)

    plan_id = await resolve_run_once_plan_id(pool=object(), read_overrides=lambda: {"ui": {"active_plan_id": "active-plan"}})

    assert plan_id == "active-plan"


@pytest.mark.asyncio
async def test_resolve_run_once_plan_id_keeps_disabled_active_plan_when_found(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

    async def _fake_get_plan(_pool: object, *, plan_id: str):
        assert plan_id == "disabled-plan"
        return {"id": plan_id, "enabled": False}

    async def _fake_list_plans(_pool: object):
        raise AssertionError("active_plan_id 命中存在计划时不该回退 list_plans")

    import crawler.plans.store as plan_store

    monkeypatch.setattr(plan_store, "get_plan", _fake_get_plan)
    monkeypatch.setattr(plan_store, "list_plans", _fake_list_plans)

    plan_id = await resolve_run_once_plan_id(pool=object(), read_overrides=lambda: {"ui": {"active_plan_id": "disabled-plan"}})

    assert plan_id == "disabled-plan"


@pytest.mark.asyncio
async def test_resolve_run_once_plan_id_falls_back_to_first_enabled_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

    async def _fake_get_plan(_pool: object, *, plan_id: str):
        assert plan_id == "missing-plan"
        return None

    async def _fake_list_plans(_pool: object):
        return [
            {"id": "disabled-plan", "enabled": False},
            {"id": "enabled-plan", "enabled": True},
            {"id": "enabled-plan-2", "enabled": True},
        ]

    import crawler.plans.store as plan_store

    monkeypatch.setattr(plan_store, "get_plan", _fake_get_plan)
    monkeypatch.setattr(plan_store, "list_plans", _fake_list_plans)

    plan_id = await resolve_run_once_plan_id(pool=object(), read_overrides=lambda: {"ui": {"active_plan_id": "missing-plan"}})

    assert plan_id == "enabled-plan"


@pytest.mark.asyncio
async def test_resolve_run_once_plan_id_falls_back_when_read_overrides_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

    async def _fake_get_plan(_pool: object, *, plan_id: str):
        raise AssertionError(f"read_overrides 失败时不该去查 active_plan_id: {plan_id}")

    async def _fake_list_plans(_pool: object):
        return [
            {"id": "enabled-plan", "enabled": True},
            {"id": "enabled-plan-2", "enabled": True},
        ]

    import crawler.plans.store as plan_store

    monkeypatch.setattr(plan_store, "get_plan", _fake_get_plan)
    monkeypatch.setattr(plan_store, "list_plans", _fake_list_plans)

    def _read_overrides():
        raise RuntimeError("boom")

    plan_id = await resolve_run_once_plan_id(pool=object(), read_overrides=_read_overrides)

    assert plan_id == "enabled-plan"


@pytest.mark.asyncio
async def test_resolve_run_once_plan_id_warns_and_falls_back_when_ui_config_is_malformed(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler import run_once_plan_selection
    from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

    warnings: list[object] = []

    async def _fake_get_plan(_pool: object, *, plan_id: str):
        raise AssertionError(f"ui 配置损坏时不该去查 active_plan_id: {plan_id}")

    async def _fake_list_plans(_pool: object):
        return [{"id": "enabled-plan", "enabled": True}]

    import crawler.plans.store as plan_store

    monkeypatch.setattr(plan_store, "get_plan", _fake_get_plan)
    monkeypatch.setattr(plan_store, "list_plans", _fake_list_plans)
    monkeypatch.setattr(run_once_plan_selection.biz, "warn", lambda *args, **kwargs: warnings.append((args, kwargs)))

    plan_id = await resolve_run_once_plan_id(pool=object(), read_overrides=lambda: {"ui": "broken"})

    assert plan_id == "enabled-plan"
    assert warnings, "malformed ui 配置应记录 warn 后再 fallback"


@pytest.mark.asyncio
async def test_resolve_run_once_plan_id_raises_when_no_enabled_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

    async def _fake_get_plan(_pool: object, *, plan_id: str):
        return None

    async def _fake_list_plans(_pool: object):
        return [
            {"id": "disabled-plan", "enabled": False},
            {"id": "disabled-plan-2", "enabled": 0},
        ]

    import crawler.plans.store as plan_store

    monkeypatch.setattr(plan_store, "get_plan", _fake_get_plan)
    monkeypatch.setattr(plan_store, "list_plans", _fake_list_plans)

    with pytest.raises(RuntimeError, match="no enabled plan found"):
        await resolve_run_once_plan_id(pool=object(), read_overrides=lambda: {"ui": {"active_plan_id": "missing-plan"}})
