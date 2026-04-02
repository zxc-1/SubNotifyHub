from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
AUTOPICK_PATH = ROOT / "application/usecases/share_resolver/autopick.py"
SCORING_PATH = ROOT / "application/usecases/share_resolver/scoring.py"
SNAPSHOT_PATH = ROOT / "application/usecases/share_resolver/snapshot.py"
SNAPSHOT_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/snapshot_support.py"
UI_FILTER_PATH = ROOT / "application/usecases/share_resolver/ui_filter.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale hints facade::{name}")

    return _boom


def _logging_module() -> ModuleType:
    module = ModuleType("core.logging")

    class _Logger:
        def warn_once(self, *_args, **_kwargs) -> None:
            return None

        def detail(self, *_args, **_kwargs) -> None:
            return None

    module.get_biz_logger_adapter = lambda *_args, **_kwargs: _Logger()
    return module


def _load_scoring_with_stale_hints(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")
    hints_pkg._is_garbage_hint = _raise_stale("_is_garbage_hint")

    hints_validation = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    hints_validation._is_garbage_hint = lambda value: str(value or "").strip().lower() == "garbage"

    constants_module = ModuleType("application.usecases.share_resolver.constants")
    constants_module.COLLISION_RISK_MIN_COVERAGE = 0.85
    constants_module.COLLISION_RISK_MIN_SCORE = 0.95
    constants_module.COLLISION_WORDS_CJK = {"无名"}
    constants_module.COLLISION_WORDS_EN = {"young"}
    constants_module.SHORT_TITLE_MIN_COVERAGE = 0.7
    constants_module.SHORT_TITLE_MIN_SCORE = 0.9

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: SimpleNamespace(should_auto_pick=lambda _scored: False)

    pre_resolve_support = ModuleType("application.usecases.share_resolver.pre_resolve_support")

    class CandidateShim:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    pre_resolve_support.CandidateShim = CandidateShim

    module = ModuleType("application.usecases.share_resolver.scoring")
    module.__file__ = str(SCORING_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_validation": hints_validation,
        "application.usecases.share_resolver.constants": constants_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.pre_resolve_support": pre_resolve_support,
        "core.logging": _logging_module(),
        "application.usecases.share_resolver.scoring": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(SCORING_PATH.read_text(encoding="utf-8"), str(SCORING_PATH), "exec"), module.__dict__)
    return module


def _load_ui_filter_with_stale_hints(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")
    hints_pkg._is_garbage_hint = _raise_stale("_is_garbage_hint")

    hints_validation = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    hints_validation._is_garbage_hint = lambda value: str(value or "").strip().lower() == "garbage"

    module = ModuleType("application.usecases.share_resolver.ui_filter")
    module.__file__ = str(UI_FILTER_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_validation": hints_validation,
        "core.logging": _logging_module(),
        "application.usecases.share_resolver.ui_filter": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(UI_FILTER_PATH.read_text(encoding="utf-8"), str(UI_FILTER_PATH), "exec"), module.__dict__)
    return module


def _load_snapshot_with_stale_hints(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")
    hints_pkg._fast_hint_strong = _raise_stale("_fast_hint_strong")
    hints_pkg._is_garbage_hint = _raise_stale("_is_garbage_hint")

    hints_validation = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    hints_validation._fast_hint_strong = lambda *_args, **_kwargs: False
    hints_validation._is_garbage_hint = lambda value: str(value or "").strip().lower() == "garbage"

    task_registry_module = ModuleType("core.task_registry")
    task_registry_module.create_task_logged = lambda coro, *_args, **_kwargs: coro

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        SHARE_RESOLVER_BEST_VIDEO_ONLY=False,
        SHARE_RESOLVER_SNAPSHOT_DEEP_SCAN=False,
        SHARE_RESOLVER_EVIDENCE_TTL_SEC=60,
    )

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.share115 = lambda: SimpleNamespace()

    signatures_module = ModuleType("application.usecases.share_resolver.signatures")
    signatures_module.compute_share_file_sig = lambda **_kwargs: "sig"

    snapshot_support_module = ModuleType("application.usecases.share_resolver.snapshot_support")
    snapshot_support_module.__file__ = str(SNAPSHOT_SUPPORT_PATH)
    snapshot_support_module.__package__ = "application.usecases.share_resolver"

    snapshot_scan_flow = ModuleType("application.usecases.share_resolver.snapshot_scan_flow")
    snapshot_scan_flow.fetch_share_evidence = lambda **_kwargs: {"ok": True}

    module = ModuleType("application.usecases.share_resolver.snapshot")
    module.__file__ = str(SNAPSHOT_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_validation": hints_validation,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.signatures": signatures_module,
        "application.usecases.share_resolver.snapshot_support": snapshot_support_module,
        "application.usecases.share_resolver.snapshot_scan_flow": snapshot_scan_flow,
        "core.logging": _logging_module(),
        "core.task_registry": task_registry_module,
        "ports.settings_provider": settings_provider_module,
        "application.usecases.share_resolver.snapshot": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(
        compile(SNAPSHOT_SUPPORT_PATH.read_text(encoding="utf-8"), str(SNAPSHOT_SUPPORT_PATH), "exec"),
        snapshot_support_module.__dict__,
    )
    exec(compile(SNAPSHOT_PATH.read_text(encoding="utf-8"), str(SNAPSHOT_PATH), "exec"), module.__dict__)
    return module


def _load_autopick_with_stale_hints(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")
    hints_pkg._detect_mixed_content = _raise_stale("_detect_mixed_content")
    hints_pkg._detect_part_markers = _raise_stale("_detect_part_markers")

    hints_detection = ModuleType("application.usecases.share_resolver.hints.hints_detection")
    hints_detection._detect_mixed_content = lambda texts: {"is_mixed": bool(texts)}
    hints_detection._detect_part_markers = lambda texts: {"has_part_marker": bool(texts)}

    constants_module = ModuleType("application.usecases.share_resolver.constants")
    constants_module.AUTO_PICK_CONSENSUS_MIN_SCORE = 0.92
    constants_module.AUTO_PICK_EPISODE_MIN_EPISODE_SCORE = 0.91
    constants_module.AUTO_PICK_EPISODE_MIN_SCORE = 0.93
    constants_module.AUTO_PICK_EPISODE_MIN_STANDARD_RATE = 0.8
    constants_module.AUTO_PICK_L3_MIN_COVERAGE = 0.9
    constants_module.AUTO_PICK_L3_MIN_GAP = 0.06
    constants_module.AUTO_PICK_L3_MIN_SCORE = 0.95
    constants_module.AUTO_PICK_SINGLE_STRONG_MIN_COVERAGE = 0.92
    constants_module.AUTO_PICK_SINGLE_STRONG_MIN_SCORE = 0.97
    constants_module.MIXED_CONTENT_BLOCK_AUTO_PICK = True
    constants_module.PART_MOVIE_BLOCK_AUTO_PICK = True

    scoring_module = ModuleType("application.usecases.share_resolver.scoring")
    scoring_module.compute_collision_risk = lambda _title: {
        "collision_risky": False,
        "min_score_threshold": 0.85,
        "min_coverage_threshold": 0.7,
    }

    module = ModuleType("application.usecases.share_resolver.autopick")
    module.__file__ = str(AUTOPICK_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_detection": hints_detection,
        "application.usecases.share_resolver.constants": constants_module,
        "application.usecases.share_resolver.scoring": scoring_module,
        "core.logging": _logging_module(),
        "application.usecases.share_resolver.autopick": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(AUTOPICK_PATH.read_text(encoding="utf-8"), str(AUTOPICK_PATH), "exec"), module.__dict__)
    return module


def test_scoring_uses_live_hints_validation_submodule(monkeypatch) -> None:
    module = _load_scoring_with_stale_hints(monkeypatch)

    assert module._title_quality_score("garbage") == -1e6


def test_ui_filter_uses_live_hints_validation_submodule(monkeypatch) -> None:
    module = _load_ui_filter_with_stale_hints(monkeypatch)

    assert module.is_ui_keepable({"title": "garbage", "score": 1.0, "coverage": 1.0}) is False


def test_snapshot_uses_live_hints_validation_submodule(monkeypatch) -> None:
    module = _load_snapshot_with_stale_hints(monkeypatch)

    assert module._is_strong_evidence({"ok": True, "best_file": "video.mkv", "hint_name": "garbage"}) is False
    assert module._is_evidence_weak({"hint_name": "garbage"}) is True


def test_autopick_uses_live_hints_detection_submodule(monkeypatch) -> None:
    module = _load_autopick_with_stale_hints(monkeypatch)

    mixed = module.check_mixed_content_gate(["sample.mkv"])
    part = module.check_part_movie_gate(["sample.mkv"], "Dune")

    assert mixed == (False, "mixed_content", {"is_mixed": True})
    assert part == (False, "part_movie", {"has_part_marker": True})


def test_source_uses_direct_hints_submodules() -> None:
    scoring_source = SCORING_PATH.read_text(encoding="utf-8")
    ui_filter_source = UI_FILTER_PATH.read_text(encoding="utf-8")
    snapshot_source = SNAPSHOT_PATH.read_text(encoding="utf-8")
    snapshot_support_source = SNAPSHOT_SUPPORT_PATH.read_text(encoding="utf-8")
    autopick_source = AUTOPICK_PATH.read_text(encoding="utf-8")

    assert "from .hints import _is_garbage_hint" not in scoring_source
    assert "from .hints.hints_validation import _is_garbage_hint" in scoring_source

    assert "from .hints import _is_garbage_hint" not in ui_filter_source
    assert "from .hints.hints_validation import _is_garbage_hint" in ui_filter_source

    assert "from .hints import _fast_hint_strong, _is_garbage_hint" not in snapshot_support_source
    assert "from .hints.hints_validation import _fast_hint_strong, _is_garbage_hint" in snapshot_support_source
    assert "from .snapshot_support import (" in snapshot_source

    assert "from .hints import _detect_mixed_content, _detect_part_markers" not in autopick_source
    assert "from .hints.hints_detection import _detect_mixed_content, _detect_part_markers" in autopick_source
