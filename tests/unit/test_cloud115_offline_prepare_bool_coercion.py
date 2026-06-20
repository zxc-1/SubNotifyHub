from __future__ import annotations

from types import SimpleNamespace

import pytest


def test_load_runtime_switches_treats_false_strings_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.cloud115 import offline_prepare

    monkeypatch.setattr(
        offline_prepare,
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_COOKIE="cookie",
            CLOUD115_POLL_ON_SUBMIT="false",
            CLOUD115_DUP_MODE="",
            CLOUD115_DUP_PERSISTENT="false",
            CLOUD115_DUP_WINDOW_MINUTES="0",
        ),
    )

    cookie, state = offline_prepare.load_runtime_switches()

    assert cookie == "cookie"
    assert state.poll_on_submit is False
    assert state.dup_persistent is False
    assert state.dup_window_min == 0


@pytest.mark.parametrize(
    ("dup_mode", "expected"),
    [
        ("count", True),
        ("window", False),
    ],
)
def test_load_runtime_switches_dup_mode_overrides_persistent_flag(
    monkeypatch: pytest.MonkeyPatch,
    dup_mode: str,
    expected: bool,
) -> None:
    from tg_bot.features.cloud115 import offline_prepare

    monkeypatch.setattr(
        offline_prepare,
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_COOKIE="cookie",
            CLOUD115_POLL_ON_SUBMIT="false",
            CLOUD115_DUP_MODE=dup_mode,
            CLOUD115_DUP_PERSISTENT="false",
            CLOUD115_DUP_WINDOW_MINUTES="0",
        ),
    )

    _, state = offline_prepare.load_runtime_switches()

    assert state.poll_on_submit is False
    assert state.dup_persistent is expected
