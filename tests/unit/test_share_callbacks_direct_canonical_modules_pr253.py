from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/share/callback_compat.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_packages() -> dict[str, ModuleType]:
    return {
        name: _make_package(name)
        for name in (
            "tg_bot",
            "tg_bot.common",
            "tg_bot.features",
            "tg_bot.features.share",
            "tg_bot.storage",
            "tg_bot.storage.tables",
            "core",
            "ports",
            "domain",
            "domain.tmdb_match",
            "integrations",
            "integrations.share115",
            "integrations.tmdb_match",
            "forward_bridge",
        )
    }


def _make_callback_compat_module() -> ModuleType:
    module = ModuleType("tg_bot.features.share.callback_compat")
    module.__file__ = str(MODULE_PATH)
    module.__package__ = "tg_bot.features.share"
    return module


def _make_stale_service_module() -> ModuleType:
    stale_service = ModuleType("tg_bot.features.share.service")

    async def _stale_async(*_args, **_kwargs):
        raise AssertionError("不应再命中 share.service facade")

    def _stale_sync(*_args, **_kwargs):
        raise AssertionError("不应再命中 share.service facade")

    class _StaleShare115Client:
        def __init__(self, *_args, **_kwargs) -> None:
            raise AssertionError("不应再命中 share.service.Share115Client")

    stale_service.CB_PREFIX = "sharepick:stale:"
    stale_service.Share115Client = _StaleShare115Client
    for name, value in {
        "_to_int": _stale_sync,
        "compute_share_file_sig": _stale_sync,
        "delete_pending_choice": _stale_sync,
        "fetch_tmdb_detail": _stale_async,
        "get_pending_choice": _stale_sync,
        "get_settings": _stale_sync,
        "handle_share_link": _stale_async,
        "have_token": _stale_sync,
        "init_db": _stale_sync,
        "make_series_fingerprints": _stale_sync,
        "make_title_fingerprint": _stale_sync,
        "resolve_best_video_for_share": _stale_async,
        "tg_answer_callback": _stale_async,
        "tg_clear_keyboard": _stale_async,
        "tg_edit_message_kb": _stale_async,
        "tg_send_message": _stale_async,
        "build_subscribe_payload": _stale_async,
        "create_mediahelp_sub_task": _stale_async,
        "upsert_mapping": _stale_sync,
        "upsert_series_mapping": _stale_sync,
        "upsert_title_mapping": _stale_sync,
    }.items():
        setattr(stale_service, name, value)
    return stale_service


def _make_core_modules() -> dict[str, ModuleType]:
    core_logging = ModuleType("core.logging")

    class _Biz:
        def detail(self, *_args, **_kwargs) -> None:
            return None

        def warn(self, *_args, **_kwargs) -> None:
            return None

        def warn_once(self, *_args, **_kwargs) -> None:
            return None

        def info(self, *_args, **_kwargs) -> None:
            return None

        def ok(self, *_args, **_kwargs) -> None:
            return None

        def fail(self, *_args, **_kwargs) -> None:
            return None

    core_logging.get_biz_logger = lambda _name: _Biz()

    core_suppress = ModuleType("core.suppress")
    core_suppress.suppress = lambda **_kwargs: None

    return {
        "core.logging": core_logging,
        "core.suppress": core_suppress,
    }


def _make_pick_ui_module(seen: list[str]) -> ModuleType:
    pick_ui_module = ModuleType("tg_bot.common.pick_ui")
    pick_ui_module.CB_PREFIX = "tgp:live:"
    pick_ui_module.build_pick_keyboard = (
        lambda token, candidates: seen.append(f"live-kb:{token}:{len(candidates)}")
        or {"inline_keyboard": [[{"text": "pick", "callback_data": f"tgp:live:{token}:0"}]]}
    )
    pick_ui_module.format_candidate_line = (
        lambda idx, candidate: seen.append(f"live-line:{idx}:{candidate.get('title')}")
        or f"{idx}:{candidate.get('title')}"
    )
    return pick_ui_module


def _make_bg_tasks_module(seen: list[str]) -> ModuleType:
    bg_tasks_module = ModuleType("tg_bot.common.bg_tasks")

    async def _spawn_bg_task(*args, **kwargs):  # type: ignore[no-untyped-def]
        del args
        seen.append(f"live-spawn:{kwargs.get('name')}")
        return None

    bg_tasks_module.spawn_bg_task = _spawn_bg_task
    return bg_tasks_module


def _make_progress_module() -> ModuleType:
    progress_module = ModuleType("tg_bot.common.progress")

    class _FakeProgressMessage:
        @classmethod
        async def ensure(cls, **_kwargs):  # type: ignore[no-untyped-def]
            return cls()

        async def step(self, *_args, **_kwargs) -> None:
            return None

        async def info(self, *_args, **_kwargs) -> None:
            return None

        async def done_fail(self, *_args, **_kwargs) -> None:
            return None

        async def set_with_kb(self, *_args, **_kwargs) -> None:
            return None

        def start_heartbeat(self, **_kwargs):  # type: ignore[no-untyped-def]
            return object(), asyncio.Event()

    progress_module.TgProgressMessage = _FakeProgressMessage
    return progress_module


def _make_callback_guard_module() -> ModuleType:
    callback_guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        async def __aenter__(self) -> bool:
            return True

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            del exc_type, exc, tb
            return False

    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *_args, **_kwargs: _Guard())
    return callback_guard_module


def _make_pick_ui_related_modules(seen: list[str]) -> dict[str, ModuleType]:
    pick_ui_module = _make_pick_ui_module(seen)
    bg_tasks_module = _make_bg_tasks_module(seen)
    progress_module = _make_progress_module()
    callback_guard_module = _make_callback_guard_module()

    return {
        "tg_bot.common.pick_ui": pick_ui_module,
        "tg_bot.common.bg_tasks": bg_tasks_module,
        "tg_bot.common.progress": progress_module,
        "tg_bot.common.callback_guard": callback_guard_module,
    }


def _make_share_callback_flow_modules() -> dict[str, ModuleType]:
    callback_action_flow_module = ModuleType("tg_bot.features.share.callback_action_flow")

    async def _run_cancel_action(*_args, **_kwargs):
        return None

    async def _run_commit_action(*_args, **_kwargs):
        return None

    async def _run_correction_action(*_args, **_kwargs):
        return None

    callback_action_flow_module.run_cancel_action = _run_cancel_action
    callback_action_flow_module.run_commit_action = _run_commit_action
    callback_action_flow_module.run_correction_action = _run_correction_action

    callback_flow_module = ModuleType("tg_bot.features.share.callback_flow")

    async def _route_pick_callback(*_args, **_kwargs):
        return None

    async def _run_share_pick_commit_pipeline(*_args, **_kwargs):
        return None

    callback_flow_module.route_pick_callback = _route_pick_callback
    callback_flow_module.run_share_pick_commit_pipeline = _run_share_pick_commit_pipeline

    callback_response_module = ModuleType("tg_bot.features.share.callback_response")
    callback_response_module.render_correction_choices = lambda *args, **kwargs: ("correction", args, kwargs)

    async def _respond_invalid_callback_data(*_args, **_kwargs):
        return None

    callback_response_module.respond_invalid_callback_data = _respond_invalid_callback_data

    return {
        "tg_bot.features.share.callback_action_flow": callback_action_flow_module,
        "tg_bot.features.share.callback_flow": callback_flow_module,
        "tg_bot.features.share.callback_response": callback_response_module,
    }


def _make_callback_support_modules(seen: list[str]) -> dict[str, ModuleType]:
    return {
        **_make_pick_ui_related_modules(seen),
        **_make_share_callback_flow_modules(),
    }


def _make_share_runtime_modules(seen: list[str]) -> dict[str, ModuleType]:
    share_format_module = ModuleType("tg_bot.features.share.share_format")
    share_format_module._to_int = (
        lambda value, default=0: seen.append(f"live-to-int:{value}") or (int(value) if value is not None else default)
    )

    share_signatures_module = ModuleType("tg_bot.features.share.share_signatures")
    share_signatures_module.compute_share_file_sig_v2 = lambda *args, **kwargs: seen.append("live-sig") or {
        "args": args,
        "kwargs": kwargs,
    }

    pending_choice_module = ModuleType("tg_bot.storage.tables.pending_choice")
    pending_choice_module.delete_pending_choice = lambda token: seen.append(f"live-delete-pending:{token}") or None
    pending_choice_module.get_pending_choice = lambda token: seen.append(f"live-get-pending:{token}") or {"token": token}

    tmdb_client_module = ModuleType("integrations.tmdb_match.client")

    async def _fetch_tmdb_detail(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-tmdb:{args[0]}")
        return {"args": args, "kwargs": kwargs}

    tmdb_client_module.fetch_tmdb_detail = _fetch_tmdb_detail

    settings_provider_module = ModuleType("ports.settings_provider")
    live_settings = SimpleNamespace(
        NAME="live-settings",
        CLOUD115_COOKIE="cookie-live",
        TG_BUDGET_TOTAL_SEC=0.0,
        TG_BUDGET_SHARE115_FAST_SEC=0.1,
        TG_BUDGET_SHARE115_DEEP_SEC=0.1,
        TG_BUDGET_TMDB_DETAIL_SEC=0.1,
        MEDIAHELP_TOKEN="token-live",
    )
    settings_provider_module.get_settings = lambda: seen.append("live-settings") or live_settings

    share_usecase_module = ModuleType("tg_bot.features.share.share_usecase")

    async def _handle_share_link(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-handle-link:{kwargs.get('season')}")
        return {"args": args, "kwargs": kwargs}

    share_usecase_module.handle_share_link = _handle_share_link

    forward_auth_module = ModuleType("forward_bridge.auth")
    forward_auth_module.have_token = lambda: seen.append("live-have-token") or True

    storage_schema_module = ModuleType("tg_bot.storage.schema")
    storage_schema_module.init_db = lambda: seen.append("live-init-db") or None

    fingerprint_module = ModuleType("domain.tmdb_match.fingerprint")
    fingerprint_module.make_series_fingerprints = (
        lambda title, year: seen.append(f"live-series-fp:{title}:{year}") or [f"series:{title}:{year}"]
    )

    def _make_title_fingerprint(title, year, media_type, season=None):  # type: ignore[no-untyped-def]
        seen.append(f"live-title-fp:{title}:{year}:{media_type}:{season}")
        return f"title:{title}:{year}:{media_type}:{season}"

    fingerprint_module.make_title_fingerprint = _make_title_fingerprint

    return {
        "tg_bot.features.share.share_format": share_format_module,
        "tg_bot.features.share.share_signatures": share_signatures_module,
        "tg_bot.storage.tables.pending_choice": pending_choice_module,
        "integrations.tmdb_match.client": tmdb_client_module,
        "ports.settings_provider": settings_provider_module,
        "tg_bot.features.share.share_usecase": share_usecase_module,
        "forward_bridge.auth": forward_auth_module,
        "tg_bot.storage.schema": storage_schema_module,
        "domain.tmdb_match.fingerprint": fingerprint_module,
    }


def _make_integration_modules(seen: list[str]) -> dict[str, ModuleType]:
    share115_client_module = ModuleType("integrations.share115.share115_client")

    class _LiveShare115Client:
        def __init__(self, *, cookie: str) -> None:
            seen.append(f"live-client-init:{cookie}")
            self.cookie = cookie

        async def __aenter__(self):
            seen.append("live-client-enter")
            return self

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            del exc_type, exc, tb
            seen.append("live-client-exit")
            return False

    share115_client_module.Share115Client = _LiveShare115Client

    share115_resolve_module = ModuleType("integrations.share115.share115_resolve")

    async def _resolve_best_video_for_share(client, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-resolve-best:{getattr(client, 'cookie', '')}:{kwargs.get('share_code')}")
        return {
            "ok": True,
            "best_file_id": "file-1",
            "best_size": 123,
            "video_count": 1,
            "fallback": False,
        }

    share115_resolve_module.resolve_best_video_for_share = _resolve_best_video_for_share

    tg_api_module = ModuleType("ports.tg_bot_api")

    async def _tg_answer_callback(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-answer:{args[0]}:{args[1]}")
        return {"args": args, "kwargs": kwargs}

    async def _tg_clear_keyboard(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-clear:{args[0]}:{args[1]}")
        return {"args": args, "kwargs": kwargs}

    async def _tg_edit_message_kb(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-edit:{args[0]}:{args[1]}")
        return {"args": args, "kwargs": kwargs}

    async def _tg_send_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-send:{args[0]}")
        return {"args": args, "kwargs": kwargs}

    tg_api_module.tg_answer_callback = _tg_answer_callback
    tg_api_module.tg_clear_keyboard = _tg_clear_keyboard
    tg_api_module.tg_edit_message_kb = _tg_edit_message_kb
    tg_api_module.tg_send_message = _tg_send_message

    subscriptions_module = ModuleType("forward_bridge.subscriptions")

    async def _build_subscribe_payload(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live-build-sub:{kwargs.get('tmdbid')}")
        return {"payload": kwargs}

    subscriptions_module.build_subscribe_payload = _build_subscribe_payload

    subscriptions_tasks_module = ModuleType("forward_bridge.subscriptions_tasks")

    async def _create_mediahelp_sub_task(payload):  # type: ignore[no-untyped-def]
        seen.append(f"live-create-sub-task:{payload['payload']['tmdbid']}")
        return True, "ok"

    subscriptions_tasks_module.create_mediahelp_sub_task = _create_mediahelp_sub_task

    share_map_module = ModuleType("tg_bot.storage.tables.share_map")
    share_map_module.upsert_mapping = lambda **kwargs: seen.append(f"live-upsert-share:{kwargs['share_code']}") or kwargs

    title_series_module = ModuleType("tg_bot.storage.tables.title_series")
    title_series_module.upsert_series_mapping = lambda **kwargs: seen.append(f"live-upsert-series:{kwargs['sk']}") or kwargs
    title_series_module.upsert_title_mapping = lambda **kwargs: seen.append(f"live-upsert-title:{kwargs['fp']}") or kwargs

    return {
        "integrations.share115.share115_client": share115_client_module,
        "integrations.share115.share115_resolve": share115_resolve_module,
        "ports.tg_bot_api": tg_api_module,
        "forward_bridge.subscriptions": subscriptions_module,
        "forward_bridge.subscriptions_tasks": subscriptions_tasks_module,
        "tg_bot.storage.tables.share_map": share_map_module,
        "tg_bot.storage.tables.title_series": title_series_module,
    }


def _install_modules(monkeypatch: pytest.MonkeyPatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, value in modules.items():
        monkeypatch.setitem(sys_modules, name, value)


def _load_callback_compat_module(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, list[str]]:
    seen: list[str] = []
    packages = _make_packages()
    module = _make_callback_compat_module()
    stale_service = _make_stale_service_module()
    modules = {
        **packages,
        **_make_core_modules(),
        **_make_callback_support_modules(seen),
        **_make_share_runtime_modules(seen),
        **_make_integration_modules(seen),
        "tg_bot.features.share.callback_compat": module,
        "tg_bot.features.share.service": stale_service,
    }
    _install_modules(monkeypatch, modules)
    packages["tg_bot.features.share"].service = stale_service
    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), module.__dict__)
    return module, seen


def _assert_direct_canonical_module_behavior(module: ModuleType, seen: list[str]) -> None:
    assert module.CB_PREFIX == "tgp:live:"
    assert module._to_int("5") == 5
    assert (
        module.compute_share_file_sig(share_code="sc", receive_code="rc", best={"best_file_id": "f1"})["kwargs"][
            "share_code"
        ]
        == "sc"
    )
    assert module.delete_pending_choice("tok") is None
    assert module.get_pending_choice("tok") == {"token": "tok"}
    assert asyncio.run(module.fetch_tmdb_detail(1001, language="zh-CN"))["args"] == (1001,)
    assert module.get_settings().NAME == "live-settings"
    assert asyncio.run(module.handle_share_link(42, 1001, "https://115.com/s/demo", season=3))["kwargs"]["season"] == 3
    assert module.have_token() is True
    assert module.init_db() is None
    assert module.make_series_fingerprints("Demo", 2024) == ["series:Demo:2024"]
    assert module.make_title_fingerprint("Demo", 2024, "tv", 1) == "title:Demo:2024:tv:1"
    assert asyncio.run(module.resolve_best_video_for_share("client", share_code="sc"))["ok"] is True
    assert asyncio.run(module.tg_answer_callback("cb-1", "收到"))["args"] == ("cb-1", "收到")
    assert asyncio.run(module.tg_clear_keyboard(1, 2))["args"] == (1, 2)
    assert asyncio.run(module.tg_edit_message_kb(1, 2, "文本", reply_markup={"inline_keyboard": []}))["args"][:3] == (
        1,
        2,
        "文本",
    )
    assert asyncio.run(module.tg_send_message(1, "文本"))["args"] == (1, "文本")
    assert asyncio.run(module.build_subscribe_payload(tmdbid=2001))["payload"]["tmdbid"] == 2001
    assert asyncio.run(module.create_mediahelp_sub_task({"payload": {"tmdbid": 2001}})) == (True, "ok")
    assert module.upsert_mapping(share_code="sc001")["share_code"] == "sc001"
    assert module.upsert_series_mapping(sk="series-key")["sk"] == "series-key"
    assert module.upsert_title_mapping(fp="title-key")["fp"] == "title-key"

    assert "stale" not in " ".join(seen)
    assert "live-handle-link:3" in seen
    assert "live-answer:cb-1:收到" in seen
    assert "live-upsert-share:sc001" in seen
    assert "live-upsert-series:series-key" in seen
    assert "live-upsert-title:title-key" in seen


def test_share_callback_compat_use_direct_canonical_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    module, seen = _load_callback_compat_module(monkeypatch)
    _assert_direct_canonical_module_behavior(module, seen)


def test_share_callback_compat_source_does_not_keep_service_facade_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("tg_bot.common.pick_ui")' in source
    assert 'import_module("tg_bot.features.share.share_signatures")' in source
    assert 'import_module("tg_bot.features.share.command_flow")' in source
