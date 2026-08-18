from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
DEDUP_INIT = ROOT / "services/dedup/__init__.py"
CORE_INIT = ROOT / "services/dedup/core/__init__.py"
UTILS_INIT = ROOT / "services/dedup/utils/__init__.py"

PACKAGE_STUBS = {
    "services",
    "services.dedup",
    "services.dedup.core",
    "services.dedup.utils",
}

STUB_EXPORTS: dict[str, tuple[str, ...]] = {
    "services": (),
    "services.dedup": (),
    "services.dedup.utils": (),
    "services.dedup.core": (
        "DetectionResult",
        "DuplicateDetector",
        "QualityScorer",
        "SimilarGroup",
        "SimilarityMatcher",
        "SimilarMatch",
        "get_duplicate_detector",
        "get_scorer",
        "get_similarity_matcher",
    ),
    "services.dedup.factory": (
        "create_cleaner_with_client",
        "get_cloud115_client",
        "get_cloud115_file_ops",
        "get_emby_ops",
        "reset_clients",
    ),
    "services.dedup.models": (
        "VIDEO_EXTENSIONS",
        "AdultScoringWeights",
        "CleanRequest",
        "CleanResult",
        "DedupConfig",
        "DetectorConfig",
        "DuplicateGroup",
        "DuplicateMatch",
        "CleanPlan",
        "CleanPlanItem",
        "CleanPlanSummary",
        "CleanExecutionItem",
        "CleanExecutionResult",
        "FileFingerprint",
        "MediaFile",
        "MediaProvenance",
        "MonitorConfig",
        "MonitorLog",
        "NormalScoringWeights",
        "ScanOptions",
        "ScanTaskStatus",
        "ScoreBreakdown",
        "ScoringConfig",
        "is_video_file",
    ),
    "services.dedup.services": (
        "BatchLogActionResult",
        "Cleaner",
        "CleanFileResult",
        "DedupNotifier",
        "DedupScheduler",
        "FileDetail",
        "FileOpsService",
        "IndexService",
        "IngestMonitor",
        "LogActionResult",
        "MediaScanner",
        "NotifyConfig",
        "ScheduleConfig",
        "ScheduleStatus",
        "SetRecommendResult",
        "get_cleaner",
        "get_dedup_notifier",
        "get_file_ops_service",
        "get_index_service",
        "get_ingest_monitor",
        "get_media_scanner",
        "get_scheduler",
        "reset_cleaner",
    ),
    "services.dedup.stores": (
        "ConfigStore",
        "FileState",
        "IncrementalScanResult",
        "IncrementalStore",
        "OperationLogStore",
        "RuleTemplate",
        "ScanHistoryEntry",
        "ScanResult",
        "ScanState",
        "ScanStore",
        "ScanSummary",
        "TaskStore",
        "TemplateStore",
        "get_config_store",
        "get_incremental_store",
        "get_operation_log_store",
        "get_scan_store",
        "get_task_store",
        "get_template_store",
    ),
    "services.dedup.core.duplicate_detector": (
        "DetectionResult",
        "DuplicateDetector",
        "get_duplicate_detector",
    ),
    "services.dedup.core.quality_scorer": (
        "QualityScorer",
        "_detect_audio_from_path",
        "_detect_codec_from_path",
        "_detect_hdr_from_path",
        "_detect_resolution_from_path",
        "_detect_source_from_path",
        "get_scorer",
    ),
    "services.dedup.core.similarity": (
        "SimilarGroup",
        "SimilarityMatcher",
        "SimilarMatch",
        "get_similarity_matcher",
    ),
    "services.dedup.models.clean_plan": (
        "CleanExecutionItem",
        "CleanExecutionResult",
        "CleanPlan",
        "CleanPlanItem",
        "CleanPlanSummary",
        "CleanRequest",
        "FileFingerprint",
    ),
    "services.dedup.models.provenance": ("MediaProvenance",),
    "services.dedup.utils.export": (
        "ExportHelper",
        "export_to_csv",
        "export_to_json",
        "get_export_helper",
    ),
    "services.dedup.utils.rate_limiter": (
        "ConcurrencyLimiter",
        "RateLimiter",
        "RateLimiterConfig",
        "get_concurrency_limiter",
        "get_rate_limiter",
    ),
    "services.dedup.utils.retry": (
        "RetryConfig",
        "RetryHelper",
        "RetryResult",
        "get_retry_helper",
        "retry",
    ),
}


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name
    if hasattr(extra_modules.get(module_name), "__path__"):
        module.__path__ = []  # type: ignore[attr-defined]

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        if name == module_name:
            continue
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def _build_stub_module(module_name: str, export_names: tuple[str, ...]) -> ModuleType:
    module = ModuleType(module_name)
    if module_name in PACKAGE_STUBS:
        module.__path__ = []  # type: ignore[attr-defined]
    for export_name in export_names:
        setattr(module, export_name, object())
    return module


def _build_extra_modules() -> dict[str, ModuleType]:
    return {module_name: _build_stub_module(module_name, export_names) for module_name, export_names in STUB_EXPORTS.items()}


def _load_root_and_inner_packages(monkeypatch, extra_modules: dict[str, ModuleType]) -> tuple[ModuleType, ModuleType, ModuleType]:
    return (
        _load_module("services.dedup", DEDUP_INIT, "services.dedup", monkeypatch, extra_modules),
        _load_module("services.dedup.core", CORE_INIT, "services.dedup.core", monkeypatch, extra_modules),
        _load_module("services.dedup.utils", UTILS_INIT, "services.dedup.utils", monkeypatch, extra_modules),
    )


def _replace_root_live_exports(extra_modules: dict[str, ModuleType]) -> dict[str, object]:
    replacements = {
        "DuplicateDetector": object(),
        "MediaFile": object(),
        "Cleaner": object(),
        "TaskStore": object(),
        "get_cloud115_client": object(),
    }
    extra_modules["services.dedup.core"].DuplicateDetector = replacements["DuplicateDetector"]
    extra_modules["services.dedup.models"].MediaFile = replacements["MediaFile"]
    extra_modules["services.dedup.services"].Cleaner = replacements["Cleaner"]
    extra_modules["services.dedup.stores"].TaskStore = replacements["TaskStore"]
    extra_modules["services.dedup.factory"].get_cloud115_client = replacements["get_cloud115_client"]
    return replacements


def _replace_inner_live_exports(extra_modules: dict[str, ModuleType]) -> dict[str, object]:
    replacements = {
        "QualityScorer": object(),
        "_detect_resolution_from_path": object(),
        "RetryHelper": object(),
        "RateLimiter": object(),
    }
    extra_modules["services.dedup.core.quality_scorer"].QualityScorer = replacements["QualityScorer"]
    extra_modules["services.dedup.core.quality_scorer"]._detect_resolution_from_path = replacements["_detect_resolution_from_path"]
    extra_modules["services.dedup.utils.retry"].RetryHelper = replacements["RetryHelper"]
    extra_modules["services.dedup.utils.rate_limiter"].RateLimiter = replacements["RateLimiter"]
    return replacements


def _assert_root_live_exports(dedup_init: ModuleType, replacements: dict[str, object]) -> None:
    assert dedup_init.DuplicateDetector is replacements["DuplicateDetector"]
    assert dedup_init.MediaFile is replacements["MediaFile"]
    assert dedup_init.Cleaner is replacements["Cleaner"]
    assert dedup_init.TaskStore is replacements["TaskStore"]
    assert dedup_init.get_cloud115_client is replacements["get_cloud115_client"]


def _assert_inner_live_exports(
    core_init: ModuleType,
    utils_init: ModuleType,
    replacements: dict[str, object],
    initial_utils: dict[str, object],
) -> None:
    assert core_init.QualityScorer is replacements["QualityScorer"]
    assert core_init._detect_resolution_from_path is replacements["_detect_resolution_from_path"]
    assert utils_init.RetryHelper is initial_utils["RetryHelper"]
    assert utils_init.RateLimiter is initial_utils["RateLimiter"]


def test_dedup_root_and_inner_packages_follow_live_exports(monkeypatch) -> None:
    extra_modules = _build_extra_modules()
    dedup_init, core_init, utils_init = _load_root_and_inner_packages(monkeypatch, extra_modules)

    initial_utils = {
        "RetryHelper": extra_modules["services.dedup.utils.retry"].RetryHelper,
        "RateLimiter": extra_modules["services.dedup.utils.rate_limiter"].RateLimiter,
    }
    root_replacements = _replace_root_live_exports(extra_modules)
    inner_replacements = _replace_inner_live_exports(extra_modules)

    _assert_root_live_exports(dedup_init, root_replacements)
    _assert_inner_live_exports(core_init, utils_init, inner_replacements, initial_utils)


def test_dedup_root_and_inner_package_sources_do_not_keep_static_re_exports() -> None:
    dedup_source = DEDUP_INIT.read_text(encoding="utf-8")
    core_source = CORE_INIT.read_text(encoding="utf-8")
    utils_source = UTILS_INIT.read_text(encoding="utf-8")

    assert "from .core import (" not in dedup_source
    assert "from .factory import (" not in dedup_source
    assert "from .models import (" not in dedup_source
    assert "from .services import (" not in dedup_source
    assert "from .stores import (" not in dedup_source
    assert "from .duplicate_detector import (" not in core_source
    assert "from .quality_scorer import (" not in core_source
    assert "from .similarity import (" not in core_source
    assert "from .export import (" not in utils_source
    assert "from .rate_limiter import (" not in utils_source
    assert "from .retry import (" not in utils_source
