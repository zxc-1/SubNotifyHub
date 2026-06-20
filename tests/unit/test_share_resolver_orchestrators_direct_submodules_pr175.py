from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
FLOW_CANDIDATES_PATH = ROOT / "application/usecases/share_resolver/flow_candidates.py"
TMDB_LOOKUP_FLOW_PATH = ROOT / "application/usecases/share_resolver/tmdb_lookup_flow.py"
TMDB_CANDIDATE_FLOW_PATH = ROOT / "application/usecases/share_resolver/tmdb_candidate_flow.py"
TMDB_LOOKUP_PATH = ROOT / "application/usecases/share_resolver/tmdb_lookup.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale orchestrator helper::{name}")

    return _boom


def _load_flow_candidates_with_stale_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    live_helpers = ModuleType("application.usecases.share_resolver.flow_candidate_helpers")

    async def _resolve_candidate_flow(command, state, **kwargs):  # type: ignore[no-untyped-def]
        return {"command": command, "state": state, "kwargs": kwargs}

    live_helpers.resolve_candidate_flow = _resolve_candidate_flow

    stale_helpers = ModuleType("stale_flow_candidate_helpers")
    stale_helpers.resolve_candidate_flow = _raise_stale("flow_candidate_helpers.resolve_candidate_flow")

    module = ModuleType("application.usecases.share_resolver.flow_candidates")
    module.__file__ = str(FLOW_CANDIDATES_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.flow_candidate_helpers": live_helpers,
        "application.usecases.share_resolver.flow_candidates": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.flow_candidate_helpers = stale_helpers

    exec(compile(FLOW_CANDIDATES_PATH.read_text(encoding="utf-8"), str(FLOW_CANDIDATES_PATH), "exec"), module.__dict__)
    return module


def _load_tmdb_lookup_flow_with_stale_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: "live-tmdb-factory"

    live_parts = ModuleType("application.usecases.share_resolver.tmdb_lookup_parts")

    async def _build_candidate_sets_flow(**kwargs):  # type: ignore[no-untyped-def]
        return {"tmdb_value": kwargs["tmdb_factory"](), "q_title": kwargs["q_title"]}

    live_parts.build_candidate_sets_flow = _build_candidate_sets_flow

    stale_parts = ModuleType("stale_tmdb_lookup_parts")
    stale_parts.build_candidate_sets_flow = _raise_stale("tmdb_lookup_parts.build_candidate_sets_flow")

    module = ModuleType("application.usecases.share_resolver.tmdb_lookup_flow")
    module.__file__ = str(TMDB_LOOKUP_FLOW_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.tmdb_lookup_parts": live_parts,
        "application.usecases.share_resolver.tmdb_lookup_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.tmdb_lookup_parts = stale_parts

    exec(compile(TMDB_LOOKUP_FLOW_PATH.read_text(encoding="utf-8"), str(TMDB_LOOKUP_FLOW_PATH), "exec"), module.__dict__)
    return module


def _load_tmdb_candidate_flow_with_stale_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.build_candidate_build_context_payload = lambda **kwargs: {"payload": kwargs["q_title"], "used_mt": kwargs["force_mt"]}
    flow_types_module.candidate_build_context_from_payload = lambda payload: {"context": payload["payload"], "used_mt": payload["used_mt"]}
    flow_types_module.build_tmdb_candidate_payload = lambda **kwargs: dict(kwargs)

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: "live-ports-tmdb"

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

    tmdb_lookup_module = ModuleType("application.usecases.share_resolver.tmdb_lookup")
    tmdb_lookup_module.tmdb = _raise_stale("tmdb_lookup.tmdb")

    module = ModuleType("application.usecases.share_resolver.tmdb_candidate_flow")
    module.__file__ = str(TMDB_CANDIDATE_FLOW_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.tmdb_lookup_flow": live_lookup_flow,
        "application.usecases.share_resolver.tmdb_lookup": tmdb_lookup_module,
        "application.usecases.share_resolver.tmdb_candidate_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.tmdb_lookup_flow = stale_lookup_flow

    exec(compile(TMDB_CANDIDATE_FLOW_PATH.read_text(encoding="utf-8"), str(TMDB_CANDIDATE_FLOW_PATH), "exec"), module.__dict__)
    return module


def _load_tmdb_lookup_with_stale_aliases(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: "live-ports-tmdb"

    live_pre_resolve = ModuleType("application.usecases.share_resolver.pre_resolve")

    async def _pre_resolve_from_names_and_caches(**kwargs):  # type: ignore[no-untyped-def]
        return {"from": "live-pre-resolve", "q_title": kwargs["q_title"]}

    live_pre_resolve.pre_resolve_from_names_and_caches = _pre_resolve_from_names_and_caches

    live_tmdb_candidate_flow = ModuleType("application.usecases.share_resolver.tmdb_candidate_flow")

    async def _build_candidate_sets(**kwargs):  # type: ignore[no-untyped-def]
        return {"from": "live-candidate-flow", "force_mt": kwargs["force_mt"]}

    live_tmdb_candidate_flow.build_candidate_sets = _build_candidate_sets

    stale_pre_resolve = ModuleType("stale_pre_resolve")
    stale_pre_resolve.pre_resolve_from_names_and_caches = _raise_stale("pre_resolve.pre_resolve_from_names_and_caches")
    stale_tmdb_candidate_flow = ModuleType("stale_tmdb_candidate_flow")
    stale_tmdb_candidate_flow.build_candidate_sets = _raise_stale("tmdb_candidate_flow.build_candidate_sets")

    module = ModuleType("application.usecases.share_resolver.tmdb_lookup")
    module.__file__ = str(TMDB_LOOKUP_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.pre_resolve": live_pre_resolve,
        "application.usecases.share_resolver.tmdb_candidate_flow": live_tmdb_candidate_flow,
        "application.usecases.share_resolver.tmdb_lookup": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.pre_resolve = stale_pre_resolve
    resolver_pkg.tmdb_candidate_flow = stale_tmdb_candidate_flow

    exec(compile(TMDB_LOOKUP_PATH.read_text(encoding="utf-8"), str(TMDB_LOOKUP_PATH), "exec"), module.__dict__)
    return module


def test_flow_candidates_uses_direct_live_helper_submodule(monkeypatch) -> None:
    module = _load_flow_candidates_with_stale_alias(monkeypatch)

    result = asyncio.run(module.resolve_candidate_flow("cmd", "state", logger="biz"))

    assert result == {"command": "cmd", "state": "state", "kwargs": {"logger": "biz"}}


def test_tmdb_lookup_flow_uses_direct_live_parts_submodule(monkeypatch) -> None:
    module = _load_tmdb_lookup_flow_with_stale_alias(monkeypatch)

    result = asyncio.run(
        module.build_candidate_sets_flow(
            hints_main=["a"],
            hints_msg=["b"],
            hints_extra=["c"],
            hints2=["d"],
            q_title="Dune",
            q_year=2024,
            force_mt="movie",
        )
    )

    assert result == {"tmdb_value": "live-tmdb-factory", "q_title": "Dune"}


def test_tmdb_candidate_flow_uses_direct_live_lookup_flow_submodule(monkeypatch) -> None:
    module = _load_tmdb_candidate_flow_with_stale_alias(monkeypatch)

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


def test_tmdb_lookup_uses_direct_live_submodules(monkeypatch) -> None:
    module = _load_tmdb_lookup_with_stale_aliases(monkeypatch)

    pre_resolve_result = asyncio.run(
        module.pre_resolve_from_names_and_caches(
            q_title="Dune",
            q_year=2024,
            season_hint_eff=None,
            tvish=False,
            vc_reliable=True,
            video_count=1,
            hints2=["Dune"],
            filename="Dune.2024.mkv",
            hint_name="Dune",
            share_title="Dune",
            dir_path=[],
        )
    )
    build_candidates_result = asyncio.run(
        module.build_candidate_sets(
            hints_main=["Dune"],
            hints_msg=[],
            hints_extra=[],
            hints2=["Dune"],
            q_title="Dune",
            q_year=2024,
            force_mt="movie",
        )
    )

    assert pre_resolve_result == {"from": "live-pre-resolve", "q_title": "Dune"}
    assert build_candidates_result == {"from": "live-candidate-flow", "force_mt": "movie"}


def test_share_resolver_orchestrator_sources_use_direct_submodule_imports() -> None:
    flow_candidates_source = FLOW_CANDIDATES_PATH.read_text(encoding="utf-8")
    tmdb_lookup_flow_source = TMDB_LOOKUP_FLOW_PATH.read_text(encoding="utf-8")
    tmdb_candidate_flow_source = TMDB_CANDIDATE_FLOW_PATH.read_text(encoding="utf-8")
    tmdb_lookup_source = TMDB_LOOKUP_PATH.read_text(encoding="utf-8")

    assert "from . import flow_candidate_helpers" not in flow_candidates_source
    assert 'import_module("application.usecases.share_resolver.flow_candidate_helpers")' in flow_candidates_source

    assert "from . import tmdb_lookup_parts" not in tmdb_lookup_flow_source
    assert 'import_module("application.usecases.share_resolver.tmdb_lookup_parts")' in tmdb_lookup_flow_source

    assert "from . import tmdb_lookup_flow as lookup_flow" not in tmdb_candidate_flow_source
    assert 'import_module("application.usecases.share_resolver.tmdb_lookup_flow")' in tmdb_candidate_flow_source
    assert "from .tmdb_lookup import tmdb" not in tmdb_candidate_flow_source
    assert 'import_module("application.usecases.share_resolver.ports_access")' in tmdb_candidate_flow_source

    assert "from . import pre_resolve" not in tmdb_lookup_source
    assert "from . import tmdb_candidate_flow" not in tmdb_lookup_source
    assert 'import_module("application.usecases.share_resolver.pre_resolve")' in tmdb_lookup_source
    assert 'import_module("application.usecases.share_resolver.tmdb_candidate_flow")' in tmdb_lookup_source
