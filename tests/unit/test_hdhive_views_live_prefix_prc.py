from __future__ import annotations

from types import SimpleNamespace

from tg_bot.features.hdhive import views


def test_hdhive_views_use_live_callback_prefix(monkeypatch) -> None:
    prefixes = SimpleNamespace(CBPrefix=SimpleNamespace(HDHIVE="hdhive-live:"))
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.callbacks.prefixes", prefixes)

    group_data = {"115": [{"slug": "s1", "unlock_points": 0}]}
    media_info = {"name": "Demo", "year": "2026"}

    _text, main_kb = views.build_main_menu("tok", group_data, media_info)
    _text, pan_kb = views.build_pan_menu("tok", "115", group_data["115"], media_info)
    _text, result_kb = views.build_result_message("tok", "https://example.test", "115", {})
    _text, unlock_kb = views.build_unlock_confirm("tok", {"slug": "s1", "unlock_points": 1}, "115")

    callbacks = [
        main_kb["inline_keyboard"][0][0]["callback_data"],
        pan_kb["inline_keyboard"][0][0]["callback_data"],
        pan_kb["inline_keyboard"][-1][0]["callback_data"],
        result_kb["inline_keyboard"][0][0]["callback_data"],
        unlock_kb["inline_keyboard"][0][0]["callback_data"],
        unlock_kb["inline_keyboard"][1][0]["callback_data"],
    ]

    assert callbacks
    assert all(cb.startswith("hdhive-live:") for cb in callbacks)
