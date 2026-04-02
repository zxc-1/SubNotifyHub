from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
FLOW_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_flow.py"
POLL_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_poll.py"


def _install_base_cloud115_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *_a, **_k: None, warn_once=lambda *_a, **_k: None, warn=lambda *_a, **_k: None)

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_integration_pkg = ModuleType("integrations.cloud115")
    cloud115_integration_pkg.__path__ = []  # type: ignore[attr-defined]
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

    poll = ModuleType("tg_bot.features.cloud115.offline_submit_poll")
    poll.poll_confirm = lambda *_a, **_k: "confirm"

    resp = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    resp.extract_title_from_resp = lambda _resp: "stale-title"
    resp.deep_walk = lambda _resp: []

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._cloud115_resolve_wp_path_id = lambda _client: ("default", 0, "default")

    modules = {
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
        "tg_bot.features.cloud115.offline_submit_poll": poll,
        "tg_bot.features.cloud115.offline_submit_resp": resp,
        "tg_bot.features.cloud115.persistence": persistence,
    }

    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)
    return resp, modules


def _load_flow_module(monkeypatch) -> tuple[ModuleType, ModuleType]:
    resp, _modules = _install_base_cloud115_modules(monkeypatch)
    flow = ModuleType("tg_bot.features.cloud115.offline_submit_flow")
    flow.__file__ = str(FLOW_PATH)
    flow.__package__ = "tg_bot.features.cloud115"
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115.offline_submit_flow", flow)
    exec(compile(FLOW_PATH.read_text(encoding="utf-8"), str(FLOW_PATH), "exec"), flow.__dict__)
    return flow, resp


def _load_poll_module(monkeypatch) -> tuple[ModuleType, ModuleType]:
    resp, modules = _install_base_cloud115_modules(monkeypatch)
    modules.pop("tg_bot.features.cloud115.offline_submit_poll", None)
    poll = ModuleType("tg_bot.features.cloud115.offline_submit_poll")
    poll.__file__ = str(POLL_PATH)
    poll.__package__ = "tg_bot.features.cloud115"
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115.offline_submit_poll", poll)
    exec(compile(POLL_PATH.read_text(encoding="utf-8"), str(POLL_PATH), "exec"), poll.__dict__)
    return poll, resp


def test_offline_submit_flow_uses_live_resp_helper(monkeypatch) -> None:
    source = FLOW_PATH.read_text(encoding="utf-8")

    assert "from .offline_submit_resp import extract_title_from_resp as _extract_title_from_resp" not in source

    flow, resp = _load_flow_module(monkeypatch)
    resp.extract_title_from_resp = lambda _response: "fresh-title"

    class _FakeClient:
        async def add_offline_url(self, submit_url: str, wp_path_id=None):  # type: ignore[no-untyped-def]
            return {"submit_url": submit_url, "wp_path_id": wp_path_id}

    state = SimpleNamespace(
        dedup_result=SimpleNamespace(filtered=["https://example.com/demo.torrent"]),
        failed=[],
        succeeded=[],
        wp_path_id=None,
    )

    asyncio.run(
        flow.submit_filtered_urls(
            _FakeClient(),
            command=SimpleNamespace(),
            state=state,
        )
    )

    assert state.succeeded[0]["title"] == "fresh-title"


def test_offline_submit_poll_uses_live_resp_helpers(monkeypatch) -> None:
    source = POLL_PATH.read_text(encoding="utf-8")

    assert "from .offline_submit_resp import deep_walk, extract_title_from_resp" not in source

    poll, resp = _load_poll_module(monkeypatch)
    resp.extract_title_from_resp = lambda _task: "fresh-polled-title"
    resp.deep_walk = lambda _payload: [[{"name": "task-a"}]]

    assert poll._best_task_title({"name": "fallback"}) == "fresh-polled-title"

    class _FakeClient:
        async def fetch_task_list(self, page=1):  # type: ignore[no-untyped-def]
            return {"page": page}

    tasks = asyncio.run(poll.poll_tasks(_FakeClient(), tries=1, interval=0))

    assert tasks == [{"name": "task-a"}]
