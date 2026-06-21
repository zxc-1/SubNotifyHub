from __future__ import annotations

from types import SimpleNamespace

import pytest

from crawler import loop_sleep_flow


@pytest.mark.asyncio
async def test_load_optional_cfg_parses_string_false_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        loop_sleep_flow,
        "load_crawler_config",
        lambda: SimpleNamespace(enabled="false", deliver_115_enabled=True, poll_interval_ms=2500),
    )

    cfg, poll_interval_ms, enabled = await loop_sleep_flow.load_optional_cfg(
        site="crawler/test",
        enabled_attr="deliver_115_enabled",
        poll_interval_ms=1000,
        logger=SimpleNamespace(),
        default_enabled=True,
    )

    assert cfg is not None
    assert poll_interval_ms == 2500
    assert enabled is False
