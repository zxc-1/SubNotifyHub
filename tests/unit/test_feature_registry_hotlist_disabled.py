from __future__ import annotations

from types import SimpleNamespace

from tg_bot.app import feature_registry, url_handler_registry


def _settings(*, hotlist_enabled: bool) -> SimpleNamespace:
    return SimpleNamespace(
        TG_BOT_FEATURES=[
            "tg_bot.features.cloud115",
            "tg_bot.features.hotlist",
        ],
        TG_BOT_FEATURES_EXTRA=[
            "tg_bot.features.hotlist",
            "tg_bot.features.crawler",
        ],
        TG_BOT_FEATURES_DISABLED=[],
        HOTLIST_ENABLED=hotlist_enabled,
    )


def test_feature_registry_excludes_hotlist_module_when_hotlist_disabled() -> None:
    names = feature_registry._get_feature_module_names(_settings(hotlist_enabled=False))

    assert "tg_bot.features.hotlist" not in names
    assert names == ("tg_bot.features.cloud115", "tg_bot.features.crawler")


def test_url_handler_registry_excludes_hotlist_module_when_hotlist_disabled() -> None:
    names = url_handler_registry._get_feature_module_names(_settings(hotlist_enabled=False))

    assert "tg_bot.features.hotlist" not in names
    assert names == ("tg_bot.features.cloud115", "tg_bot.features.crawler")


def test_feature_registries_keep_hotlist_module_when_hotlist_enabled() -> None:
    assert "tg_bot.features.hotlist" in feature_registry._get_feature_module_names(_settings(hotlist_enabled=True))
    assert "tg_bot.features.hotlist" in url_handler_registry._get_feature_module_names(_settings(hotlist_enabled=True))
