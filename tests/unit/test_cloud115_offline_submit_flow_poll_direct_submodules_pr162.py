from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
FLOW_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_flow.py"
POLL_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_poll.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _install_base_modules(monkeypatch) -> tuple[ModuleType, ModuleType]:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    cloud115_integration_pkg = _make_package("integrations.cloud115")

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *_a, **_k: None,
        warn_once=lambda *_a, **_k: None,
        warn=lambda *_a, **_k: None,
    )

    client_mod = ModuleType("integrations.cloud115.client")
    client_mod.Cloud115Client = object

    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._extract_magnet_btih_with_reason = lambda url: ("1234567890ABCDEF1234567890ABCDEF12345678", "")
    extract._extract_task_hint_from_resp = lambda _resp: "task-hint"
    extract._offline_key = lambda url: f"key:{url}"
    extract._offline_title_and_brief = lambda url: ("fallback-title", f"brief:{url}")
    extract._decode_wrapped_link = lambda url: ""
    extract._normalize_url = lambda url: str(url or "").strip()

    flow_types = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types.Cloud115OfflineCommand = object
    flow_types.Cloud115OfflineState = object

    offline_submit_poll = ModuleType("tg_bot.features.cloud115.offline_submit_poll")
    offline_submit_poll.poll_confirm = lambda *_a, **_k: "confirm"

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._cloud115_resolve_wp_path_id = lambda _client: ("default", 0, "default")

    stale_resp = ModuleType("stale_offline_submit_resp")
    stale_resp.extract_title_from_resp = lambda _resp: "stale-title"
    stale_resp.deep_walk = lambda _resp: [[{"name": "stale-task"}]]

    live_resp = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    live_resp.extract_title_from_resp = lambda _resp: "live-title"
    live_resp.deep_walk = lambda _resp: [[{"name": "live-task"}]]

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "core": core_pkg,
        "core.logging": core_logging,
        "integrations": integrations_pkg,
        "integrations.cloud115": cloud115_integration_pkg,
        "integrations.cloud115.client": client_mod,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.flow_types": flow_types,
        "tg_bot.features.cloud115.offline_submit_poll": offline_submit_poll,
        "tg_bot.features.cloud115.offline_submit_resp": live_resp,
        "tg_bot.features.cloud115.persistence": persistence,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.offline_submit_resp = stale_resp
    return stale_resp, live_resp


def _load_flow_with_stale_package_alias(monkeypatch) -> tuple[ModuleType, ModuleType]:
    _stale_resp, live_resp = _install_base_modules(monkeypatch)
    flow = ModuleType("tg_bot.features.cloud115.offline_submit_flow")
    flow.__file__ = str(FLOW_PATH)
    flow.__package__ = "tg_bot.features.cloud115"
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115.offline_submit_flow", flow)
    exec(compile(FLOW_PATH.read_text(encoding="utf-8"), str(FLOW_PATH), "exec"), flow.__dict__)
    return flow, live_resp


def _load_poll_with_stale_package_alias(monkeypatch) -> tuple[ModuleType, ModuleType]:
    _stale_resp, live_resp = _install_base_modules(monkeypatch)
    poll = ModuleType("tg_bot.features.cloud115.offline_submit_poll")
    poll.__file__ = str(POLL_PATH)
    poll.__package__ = "tg_bot.features.cloud115"
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115.offline_submit_poll", poll)
    exec(compile(POLL_PATH.read_text(encoding="utf-8"), str(POLL_PATH), "exec"), poll.__dict__)
    return poll, live_resp


def test_offline_submit_flow_and_poll_use_direct_live_resp_submodule(monkeypatch) -> None:
    flow, flow_resp = _load_flow_with_stale_package_alias(monkeypatch)

    class _FakeClient:
        async def add_offline_url(self, submit_url: str, wp_path_id=None):  # type: ignore[no-untyped-def]
            return {"submit_url": submit_url, "wp_path_id": wp_path_id}

    state = SimpleNamespace(
        dedup_result=SimpleNamespace(filtered=["https://example.com/demo.torrent"]),
        failed=[],
        succeeded=[],
        wp_path_id=None,
    )

    asyncio.run(flow.submit_filtered_urls(_FakeClient(), command=SimpleNamespace(), state=state))

    assert state.succeeded[0]["title"] == "live-title"
    assert state.succeeded[0]["title"] != "stale-title"

    poll, poll_resp = _load_poll_with_stale_package_alias(monkeypatch)

    assert poll._best_task_title({"name": "fallback"}) == "live-title"

    class _PollClient:
        async def fetch_task_list(self, page=1):  # type: ignore[no-untyped-def]
            return {"page": page}

    tasks = asyncio.run(poll.poll_tasks(_PollClient(), tries=1, interval=0))

    assert tasks == [{"name": "live-task"}]
    assert flow_resp.extract_title_from_resp({}) == "live-title"
    assert poll_resp.deep_walk({}) == [[{"name": "live-task"}]]


def test_offline_submit_flow_and_poll_source_use_direct_submodule_helpers() -> None:
    flow_source = FLOW_PATH.read_text(encoding="utf-8")
    poll_source = POLL_PATH.read_text(encoding="utf-8")

    assert "from . import offline_submit_resp" not in flow_source
    assert "from . import offline_submit_resp" not in poll_source
    assert 'import_module("tg_bot.features.cloud115.offline_submit_resp")' in flow_source
    assert 'import_module("tg_bot.features.cloud115.offline_submit_resp")' in poll_source
