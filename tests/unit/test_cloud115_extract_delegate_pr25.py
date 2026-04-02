from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
EXTRACT_PATH = ROOT / "tg_bot/features/cloud115/extract.py"


def _load_feature_extract_with_fake_impl(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_cloud115_pkg = ModuleType("integrations.cloud115")
    integrations_cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    impl = ModuleType("integrations.cloud115.extract")
    impl.extract_cloud115_offline_urls = object()
    impl._extract_cloud115_offline_urls = object()
    impl._decode_wrapped_link = object()

    feature_extract = ModuleType("tg_bot.features.cloud115.extract")
    feature_extract.__file__ = str(EXTRACT_PATH)
    feature_extract.__package__ = "tg_bot.features.cloud115"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(__import__("sys").modules, "integrations", integrations_pkg)
    monkeypatch.setitem(__import__("sys").modules, "integrations.cloud115", integrations_cloud115_pkg)
    monkeypatch.setitem(__import__("sys").modules, "integrations.cloud115.extract", impl)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115.extract", feature_extract)

    source = EXTRACT_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(EXTRACT_PATH), "exec"), feature_extract.__dict__)
    return feature_extract, impl


def test_cloud115_feature_extract_exports_follow_live_impl(monkeypatch) -> None:
    feature_extract, impl = _load_feature_extract_with_fake_impl(monkeypatch)
    source = EXTRACT_PATH.read_text(encoding="utf-8")

    new_public = object()
    new_private = object()
    new_decode = object()

    impl.extract_cloud115_offline_urls = new_public
    impl._extract_cloud115_offline_urls = new_private
    impl._decode_wrapped_link = new_decode

    assert "globals()[_name] = getattr(_impl, _name)" not in source
    assert feature_extract.extract_cloud115_offline_urls is new_public
    assert feature_extract._extract_cloud115_offline_urls is new_private
    assert feature_extract._decode_wrapped_link is new_decode
    assert "extract_cloud115_offline_urls" in feature_extract.__all__
    assert "_extract_cloud115_offline_urls" in feature_extract.__all__
    assert "_decode_wrapped_link" in feature_extract.__all__
