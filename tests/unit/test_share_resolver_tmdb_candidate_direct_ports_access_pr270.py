from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
TMDB_CANDIDATE_FLOW_PATH = ROOT / "application/usecases/share_resolver/tmdb_candidate_flow.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _raiser(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"stale alias should not be used: {name}")

    return _raiser


def _load_tmdb_candidate_flow_with_stale_facade(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.build_candidate_build_context_payload = lambda **kwargs: {"payload": kwargs["q_title"], "used_mt": kwargs["force_mt"]}
    flow_types_module.candidate_build_context_from_payload = lambda payload: {"context": payload["payload"], "used_mt": payload["used_mt"]}
    flow_types_module.build_tmdb_candidate_payload = lambda **kwargs: dict(kwargs)

    live_ports_access = ModuleType("application.usecases.share_resolver.ports_access")
    live_ports_access.tmdb = lambda: "live-ports-tmdb"

    live_lookup_flow = ModuleType("application.usecases.share_resolver.tmdb_lookup_flow")
    live_lookup_flow.tmdb = None

    async def _build_candidate_sets_flow(**kwargs):  # type: ignore[no-untyped-def]
        factory = kwargs["tmdb_factory"]
        tmdb_value = factory() if callable(factory) else factory
        return {"tmdb_value": tmdb_value, "kwargs": {key: value for key, value in kwargs.items() if key != "tmdb_factory"}}

    live_lookup_flow.build_candidate_sets_flow = _build_candidate_sets_flow

    stale_lookup_flow = ModuleType("stale_tmdb_lookup_flow")
    stale_lookup_flow.tmdb = None
    stale_lookup_flow.build_candidate_sets_flow = _raise_stale("tmdb_lookup_flow.build_candidate_sets_flow")

    stale_tmdb_lookup = ModuleType("application.usecases.share_resolver.tmdb_lookup")
    stale_tmdb_lookup.tmdb = _raise_stale("tmdb_lookup.tmdb")

    module = ModuleType("application.usecases.share_resolver.tmdb_candidate_flow")
    module.__file__ = str(TMDB_CANDIDATE_FLOW_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.ports_access": live_ports_access,
        "application.usecases.share_resolver.tmdb_lookup_flow": live_lookup_flow,
        "application.usecases.share_resolver.tmdb_lookup": stale_tmdb_lookup,
        "application.usecases.share_resolver.tmdb_candidate_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.tmdb_lookup_flow = stale_lookup_flow

    exec(compile(TMDB_CANDIDATE_FLOW_PATH.read_text(encoding="utf-8"), str(TMDB_CANDIDATE_FLOW_PATH), "exec"), module.__dict__)
    return module


def test_tmdb_candidate_flow_uses_live_ports_access_provider(monkeypatch) -> None:
    module = _load_tmdb_candidate_flow_with_stale_facade(monkeypatch)

    result = asyncio.run(
        module.build_candidate_sets(
            q_title="Dune",
            q_year=2024,
            force_mt="tv",
            season_hint_eff=1,
            seed_candidates=[{"tmdb_id": 1}],
        )
    )

    assert result == {
        "tmdb_value": "live-ports-tmdb",
        "kwargs": {
            "q_title": "Dune",
            "q_year": 2024,
            "force_mt": "tv",
            "season_hint_eff": 1,
            "seed_candidates": [{"tmdb_id": 1}],
        },
        "_candidate_context": {"context": "Dune", "used_mt": "tv"},
    }


def test_tmdb_candidate_flow_source_uses_ports_access_provider() -> None:
    source = TMDB_CANDIDATE_FLOW_PATH.read_text(encoding="utf-8")

    assert "from .tmdb_lookup import tmdb" not in source
    assert 'import_module("application.usecases.share_resolver.ports_access")' in source
    assert 'tmdb_factory = kwargs.pop("tmdb_factory", None) or _ports_access_module().tmdb' in source
    assert "build_candidate_sets_flow(**kwargs, tmdb_factory=tmdb_factory)" in source


def test_tmdb_candidate_flow_keeps_per_call_tmdb_factory_under_concurrency(monkeypatch) -> None:
    module = _load_tmdb_candidate_flow_with_stale_facade(monkeypatch)
    sys_modules = __import__("sys").modules
    lookup_flow = sys_modules["application.usecases.share_resolver.tmdb_lookup_flow"]
    start = asyncio.Event()
    seen: dict[str, str] = {}

    async def _build_candidate_sets_flow(**kwargs):  # type: ignore[no-untyped-def]
        await start.wait()
        factory = kwargs["tmdb_factory"]
        tmdb_value = factory() if callable(factory) else factory
        seen[kwargs["q_title"]] = tmdb_value
        return {"tmdb_value": tmdb_value, "kwargs": kwargs}

    lookup_flow.build_candidate_sets_flow = _build_candidate_sets_flow

    async def _run_two():  # type: ignore[no-untyped-def]
        first = asyncio.create_task(module.build_candidate_sets(q_title="first", q_year=None, force_mt="movie", tmdb_factory=lambda: "tmdb-first"))
        second = asyncio.create_task(module.build_candidate_sets(q_title="second", q_year=None, force_mt="movie", tmdb_factory=lambda: "tmdb-second"))
        await asyncio.sleep(0)
        start.set()
        return await asyncio.gather(first, second)

    first_result, second_result = asyncio.run(_run_two())

    assert first_result["tmdb_value"] == "tmdb-first"
    assert second_result["tmdb_value"] == "tmdb-second"
    assert seen == {"first": "tmdb-first", "second": "tmdb-second"}
