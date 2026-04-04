from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_PATH = ROOT / "application/usecases/share_resolver/integration.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 integration.py 旧 detection helper::{name}")

    return _boom


def _load_integration_with_live_detection_support(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]]]:
    sys_modules = __import__("sys").modules
    seen: list[tuple[str, object]] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")

    integration_support_module = ModuleType("application.usecases.share_resolver.integration_support")

    def _multi(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(("multi", dict(kwargs)))
        return {"is_multi_season": True, "seasons": [1, 2], "preferred_season": 1}

    def _mixed(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(("mixed", dict(kwargs)))
        return {"is_mixed": True, "has_movie_markers": False, "has_tv_markers": True}

    def _part(*args):  # type: ignore[no-untyped-def]
        seen.append(("part", args))
        return {"is_part_movie": True, "part_number": 2}

    integration_support_module.detect_multi_season_markers = _multi
    integration_support_module.detect_mixed_content = _mixed
    integration_support_module.detect_part_markers = _part
    integration_support_module.resolve_share_to_tmdb_optimized = _raise_stale("resolve_share_to_tmdb_optimized")

    hints_detection_module = ModuleType("application.usecases.share_resolver.hints.hints_detection")
    hints_detection_module._detect_multi_season_markers = _raise_stale("_detect_multi_season_markers")
    hints_detection_module._detect_mixed_content = _raise_stale("_detect_mixed_content")
    hints_detection_module._detect_part_markers = _raise_stale("_detect_part_markers")

    core_pkg = _make_package("core")
    core_logging_module = ModuleType("core.logging")
    core_logging_module.get_biz_logger_adapter = lambda _name: SimpleNamespace()

    module = ModuleType("application.usecases.share_resolver.integration")
    module.__file__ = str(INTEGRATION_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.integration_support": integration_support_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_detection": hints_detection_module,
        "application.usecases.share_resolver.integration": module,
        "core": core_pkg,
        "core.logging": core_logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    with pytest.warns(DeprecationWarning, match=r"integration\.py is deprecated\. Use tmdb_lookup\.py directly instead"):
        exec(compile(INTEGRATION_PATH.read_text(encoding="utf-8"), str(INTEGRATION_PATH), "exec"), module.__dict__)
    return module, seen


def test_integration_detection_wrappers_use_live_integration_support(monkeypatch) -> None:
    module, seen = _load_integration_with_live_detection_support(monkeypatch)

    multi = module.detect_multi_season_markers("Share Title", "file.mkv", ["a.mkv", "b.mkv"])
    mixed = module.detect_mixed_content("Share Title", "file.mkv", ["a.mkv", "b.mkv"])
    part = module.detect_part_markers("Share Title", "file.mkv")

    assert multi == {"is_multi_season": True, "seasons": [1, 2], "preferred_season": 1}
    assert mixed == {"is_mixed": True, "has_movie_markers": False, "has_tv_markers": True}
    assert part == {"is_part_movie": True, "part_number": 2}
    assert seen == [
        (
            "multi",
            {
                "share_title": "Share Title",
                "filename": "file.mkv",
                "video_samples": ["a.mkv", "b.mkv"],
            },
        ),
        (
            "mixed",
            {
                "share_title": "Share Title",
                "filename": "file.mkv",
                "video_samples": ["a.mkv", "b.mkv"],
            },
        ),
        ("part", ("Share Title", "file.mkv")),
    ]


def test_integration_source_uses_runtime_detection_support_delegate() -> None:
    source = INTEGRATION_PATH.read_text(encoding="utf-8")

    assert 'import_module("application.usecases.share_resolver.integration_support")' in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_detection")' not in source
