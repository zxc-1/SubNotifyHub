from __future__ import annotations

import asyncio
from types import SimpleNamespace


def test_cloud115_exact_name_modules_are_importable() -> None:
    from tg_bot.features.cloud115 import callback_flows, offline_dedup_flow

    assert getattr(offline_dedup_flow, "apply_dedup", None) is not None
    assert getattr(callback_flows, "_process_115dup_callback", None) is not None
    assert getattr(callback_flows, "_process_115offdir_callback", None) is not None
    assert getattr(callback_flows, "_process_115qr_callback", None) is not None


def test_offline_submit_dedup_delegates_to_exact_name_flow(monkeypatch) -> None:
    from tg_bot.features.cloud115 import offline_dedup_flow, offline_submit_dedup

    calls: list[list[str]] = []

    async def fake_apply_dedup(**kwargs):  # type: ignore[no-untyped-def]
        calls.append(list(kwargs["urls"]))
        return "delegated"

    monkeypatch.setattr(offline_dedup_flow, "apply_dedup", fake_apply_dedup)

    result = asyncio.run(
        offline_submit_dedup.apply_dedup(
            urls=["magnet:?xt=urn:btih:demo"],
            chat_id=1,
            user_id=2,
            label="默认目录",
            dup_persistent=False,
            dup_window_min=0,
            dup_cb_prefix="115dup:",
            wp_path_id_override=None,
        )
    )

    assert result == "delegated"
    assert calls == [["magnet:?xt=urn:btih:demo"]]


def test_offline_submit_private_impl_delegates_to_exact_name_flow(monkeypatch) -> None:
    from tg_bot.features.cloud115 import offline_dedup_flow, offline_submit_dedup

    called = {}

    async def fake_apply_dedup(**kwargs):  # type: ignore[no-untyped-def]
        called["kwargs"] = kwargs
        return "delegated-private"

    monkeypatch.setattr(offline_dedup_flow, "apply_dedup", fake_apply_dedup)

    result = asyncio.run(
        offline_submit_dedup._apply_dedup_impl(
            urls=["magnet:?xt=urn:btih:private"],
            chat_id=10,
            user_id=20,
            label="默认目录",
            dup_persistent=False,
            dup_window_min=15,
            dup_cb_prefix="115dup:",
            wp_path_id_override=99,
        )
    )

    assert result == "delegated-private"
    assert called["kwargs"] == {
        "urls": ["magnet:?xt=urn:btih:private"],
        "chat_id": 10,
        "user_id": 20,
        "label": "默认目录",
        "dup_persistent": False,
        "dup_window_min": 15,
        "dup_cb_prefix": "115dup:",
        "wp_path_id_override": 99,
    }


def test_handle_cloud115_offline_runs_exact_name_stage_chain(monkeypatch) -> None:
    from integrations.cloud115 import client as cloud115_client_module
    from tg_bot.features.cloud115 import offline_submit_usecase
    from tg_bot.features.cloud115.flow_types import Cloud115OfflineState

    calls: list[str] = []
    state = Cloud115OfflineState(label="默认目录", cookie="cookie")

    async def fake_prepare(command):  # type: ignore[no-untyped-def]
        calls.append("prepare")
        return state, None

    async def fake_apply_dedup(**kwargs):  # type: ignore[no-untyped-def]
        del kwargs
        calls.append("dedup")
        return SimpleNamespace(early_msgs=None)

    async def fake_resolve(client, *, command, state):  # type: ignore[no-untyped-def]
        del client, command, state
        calls.append("resolve")

    async def fake_submit(client, *, command, state):  # type: ignore[no-untyped-def]
        del client, command, state
        calls.append("submit")

    async def fake_poll(client, *, state):  # type: ignore[no-untyped-def]
        del client, state
        calls.append("poll")

    def fake_receipts(command, state):  # type: ignore[no-untyped-def]
        del command, state
        calls.append("receipts")
        return ["ok"]

    class DummyClient:
        def __init__(self, cookie):  # type: ignore[no-untyped-def]
            calls.append(f"client:{cookie}")

        async def close(self):  # type: ignore[no-untyped-def]
            calls.append("close")

    monkeypatch.setattr(offline_submit_usecase, "prepare_offline_command", fake_prepare)
    monkeypatch.setattr(offline_submit_usecase.offline_dedup_flow, "apply_dedup", fake_apply_dedup)
    monkeypatch.setattr(offline_submit_usecase, "resolve_target_directory", fake_resolve)
    monkeypatch.setattr(offline_submit_usecase, "submit_filtered_urls", fake_submit)
    monkeypatch.setattr(offline_submit_usecase, "maybe_poll_submit_confirmation", fake_poll)
    monkeypatch.setattr(offline_submit_usecase, "build_offline_receipts", fake_receipts)
    monkeypatch.setattr(cloud115_client_module, "Cloud115Client", DummyClient)

    result = asyncio.run(
        offline_submit_usecase.handle_cloud115_offline(
            1,
            ["magnet:?xt=urn:btih:demo"],
            user_id=2,
        )
    )

    assert result == ["ok"]
    assert calls == ["prepare", "dedup", "client:cookie", "resolve", "submit", "poll", "receipts", "close"]


def test_callbacks_module_delegates_to_callback_flows(monkeypatch) -> None:
    from tg_bot.features.cloud115 import callback_flows, callbacks

    calls: list[str] = []

    async def fake_dup(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    monkeypatch.setattr(callback_flows, "_process_115dup_callback", fake_dup)

    asyncio.run(callbacks._process_115dup_callback({"data": "115dup:skip:token"}))

    assert calls == ["115dup:skip:token"]


def test_callback_flows_route_exact_name_callbacks(monkeypatch) -> None:
    from tg_bot.features.cloud115 import callback_flows, dedup, offdir_picker, qr_login, service

    calls: list[str] = []

    async def fake_dup_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def fake_offdir_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def fake_qr_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def fake_qrsel_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    monkeypatch.setattr(dedup, "_process_115dup_callback_impl", fake_dup_impl)
    monkeypatch.setattr(offdir_picker, "_process_115offdir_callback_impl", fake_offdir_impl)
    monkeypatch.setattr(qr_login, "_process_115qr_callback_impl", fake_qr_impl)
    monkeypatch.setattr(qr_login, "_process_115qrsel_callback_impl", fake_qrsel_impl)

    asyncio.run(callback_flows._process_115dup_callback({"data": f"{service._DUP_CB_PREFIX}skip:1"}))
    asyncio.run(callback_flows._process_115offdir_callback({"data": f"{service._OFFDIR_CB_PREFIX}pick:1"}))
    asyncio.run(callback_flows._process_115qr_callback({"data": f"{service._QR_CB_PREFIX}poll:1"}))
    asyncio.run(callback_flows._process_115qrsel_callback({"data": f"{service._QRSEL_CB_PREFIX}pick:1:ios"}))

    assert calls == [
        f"{service._DUP_CB_PREFIX}skip:1",
        f"{service._OFFDIR_CB_PREFIX}pick:1",
        f"{service._QR_CB_PREFIX}poll:1",
        f"{service._QRSEL_CB_PREFIX}pick:1:ios",
    ]
