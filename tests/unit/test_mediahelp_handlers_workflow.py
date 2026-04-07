from __future__ import annotations

import tg_bot.features.mediahelp.handlers as handlers


def test_mediahelp_workflow_trace_exposes_detail_actions_without_forcing_fake_serial_flow() -> None:
    result = handlers.build_mediahelp_workflow_trace()

    assert result["route"] == "mediahelp_menu"
    assert result["steps"] == ["menu", "detail"]
    assert result["detail_actions"] == ["change_default_dir", "execute"]
    assert set(result) == {"route", "steps", "detail_actions"}
