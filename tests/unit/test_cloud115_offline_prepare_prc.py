from __future__ import annotations

from types import SimpleNamespace

import tg_bot.features.cloud115.offline_prepare as offline_prepare


def test_load_runtime_switches_treats_false_string_poll_on_submit_as_disabled(monkeypatch) -> None:
    monkeypatch.setattr(
        offline_prepare,
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_COOKIE="cookie",
            CLOUD115_POLL_ON_SUBMIT="false",
            CLOUD115_DUP_MODE="",
            CLOUD115_DUP_PERSISTENT=False,
            CLOUD115_DUP_WINDOW_MINUTES=0,
        ),
    )

    _cookie, state = offline_prepare.load_runtime_switches()

    assert state.poll_on_submit is False


def test_load_runtime_switches_treats_false_string_dup_persistent_as_disabled(monkeypatch) -> None:
    monkeypatch.setattr(
        offline_prepare,
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_COOKIE="cookie",
            CLOUD115_POLL_ON_SUBMIT=False,
            CLOUD115_DUP_MODE="",
            CLOUD115_DUP_PERSISTENT="false",
            CLOUD115_DUP_WINDOW_MINUTES=0,
        ),
    )

    _cookie, state = offline_prepare.load_runtime_switches()

    assert state.dup_persistent is False
