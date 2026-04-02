from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HINTS_INIT = ROOT / "application/usecases/share_resolver/hints/__init__.py"
HINTS_SHADOW_MODULE = ROOT / "application/usecases/share_resolver/hints.py"


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_share_resolver_hints_package_follows_live_exports(monkeypatch) -> None:
    application_pkg = ModuleType("application")
    application_pkg.__path__ = []  # type: ignore[attr-defined]
    usecases_pkg = ModuleType("application.usecases")
    usecases_pkg.__path__ = []  # type: ignore[attr-defined]
    resolver_pkg = ModuleType("application.usecases.share_resolver")
    resolver_pkg.__path__ = []  # type: ignore[attr-defined]
    hints_pkg = ModuleType("application.usecases.share_resolver.hints")
    hints_pkg.__path__ = []  # type: ignore[attr-defined]

    hints_core = ModuleType("application.usecases.share_resolver.hints.hints_core")
    hints_core.build_hint_pack = object()

    hints_detection = ModuleType("application.usecases.share_resolver.hints.hints_detection")
    hints_detection._detect_mixed_content = object()
    hints_detection._detect_multi_season_markers = object()
    hints_detection._detect_part_markers = object()
    hints_detection._detect_regional_version = object()

    hints_episode = ModuleType("application.usecases.share_resolver.hints.hints_episode")
    hints_episode._extract_episode_set = object()

    hints_extraction = ModuleType("application.usecases.share_resolver.hints.hints_extraction")
    hints_extraction._extract_batch_title = object()
    hints_extraction._extract_share_fragment_hint = object()
    hints_extraction._extract_strict_year = object()
    hints_extraction._prioritize_video_samples = object()

    hints_subtitle = ModuleType("application.usecases.share_resolver.hints.hints_subtitle")
    hints_subtitle.SUBTITLE_GROUPS = object()
    hints_subtitle.SubtitleGroupInfo = object()
    hints_subtitle.detect_subtitle_group = object()
    hints_subtitle.extract_all_subtitle_groups = object()
    hints_subtitle.get_subtitle_group_quality_score = object()
    hints_subtitle.is_anime_subtitle_group = object()

    hints_validation = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    hints_validation._fast_hint_strong = object()
    hints_validation._is_garbage_hint = object()
    hints_validation._is_generic_share_title = object()
    hints_validation.clean_hints = object()
    hints_validation.pick_best_hint = object()

    extra = {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_core": hints_core,
        "application.usecases.share_resolver.hints.hints_detection": hints_detection,
        "application.usecases.share_resolver.hints.hints_episode": hints_episode,
        "application.usecases.share_resolver.hints.hints_extraction": hints_extraction,
        "application.usecases.share_resolver.hints.hints_subtitle": hints_subtitle,
        "application.usecases.share_resolver.hints.hints_validation": hints_validation,
    }

    hints_init = _load_module(
        "application.usecases.share_resolver.hints",
        HINTS_INIT,
        "application.usecases.share_resolver.hints",
        monkeypatch,
        extra,
    )

    new_build_hint_pack = object()
    new_detect_multi_season_markers = object()
    new_extract_share_fragment_hint = object()
    new_subtitle_group_info = object()
    new_clean_hints = object()
    hints_core.build_hint_pack = new_build_hint_pack
    hints_detection._detect_multi_season_markers = new_detect_multi_season_markers
    hints_extraction._extract_share_fragment_hint = new_extract_share_fragment_hint
    hints_subtitle.SubtitleGroupInfo = new_subtitle_group_info
    hints_validation.clean_hints = new_clean_hints

    assert hints_init.build_hint_pack is new_build_hint_pack
    assert hints_init._detect_multi_season_markers is new_detect_multi_season_markers
    assert hints_init._extract_share_fragment_hint is new_extract_share_fragment_hint
    assert hints_init.SubtitleGroupInfo is new_subtitle_group_info
    assert hints_init.clean_hints is new_clean_hints


def test_share_resolver_hints_package_source_does_not_keep_static_re_exports() -> None:
    source = HINTS_INIT.read_text(encoding="utf-8")

    assert "from .hints_core import (" not in source
    assert "from .hints_detection import (" not in source
    assert "from .hints_validation import (" not in source


def test_share_resolver_hints_import_resolves_to_package_init() -> None:
    module = importlib.import_module("application.usecases.share_resolver.hints")

    assert Path(module.__file__).resolve() == HINTS_INIT.resolve()
    assert getattr(module, "__path__", None)


def test_share_resolver_hints_shadow_module_file_removed() -> None:
    assert not HINTS_SHADOW_MODULE.exists()
