from __future__ import annotations

import pytest


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "FALSE", "NO", "Off"])
def test_biz_detail_falsy_value_stays_disabled_even_when_phase_matches(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    from core.logging.bizlog import is_detail_enabled
    from core.logging.logctx import set_phase

    monkeypatch.setenv("BIZ_DETAIL", value)

    with set_phase(value):
        assert is_detail_enabled() is False
