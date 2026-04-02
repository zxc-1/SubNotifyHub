from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
DEDUP_INIT = ROOT / "services/dedup/__init__.py"
CORE_INIT = ROOT / "services/dedup/core/__init__.py"
UTILS_INIT = ROOT / "services/dedup/utils/__init__.py"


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


def test_dedup_root_and_inner_packages_follow_live_exports(monkeypatch) -> None:
    services_pkg = ModuleType("services")
    services_pkg.__path__ = []  # type: ignore[attr-defined]
    dedup_pkg = ModuleType("services.dedup")
    dedup_pkg.__path__ = []  # type: ignore[attr-defined]
    dedup_utils_pkg = ModuleType("services.dedup.utils")
    dedup_utils_pkg.__path__ = []  # type: ignore[attr-defined]

    core_mod = ModuleType("services.dedup.core")
    core_mod.__path__ = []  # type: ignore[attr-defined]
    core_mod.DetectionResult = object()
    core_mod.DuplicateDetector = object()
    core_mod.QualityScorer = object()
    core_mod.SimilarGroup = object()
    core_mod.SimilarityMatcher = object()
    core_mod.SimilarMatch = object()
    core_mod.get_duplicate_detector = object()
    core_mod.get_scorer = object()
    core_mod.get_similarity_matcher = object()

    factory_mod = ModuleType("services.dedup.factory")
    factory_mod.create_cleaner_with_client = object()
    factory_mod.get_cloud115_client = object()
    factory_mod.get_cloud115_file_ops = object()
    factory_mod.get_emby_ops = object()
    factory_mod.reset_clients = object()

    models_mod = ModuleType("services.dedup.models")
    models_mod.VIDEO_EXTENSIONS = object()
    models_mod.AdultScoringWeights = object()
    models_mod.CleanRequest = object()
    models_mod.CleanResult = object()
    models_mod.DedupConfig = object()
    models_mod.DetectorConfig = object()
    models_mod.DuplicateGroup = object()
    models_mod.DuplicateMatch = object()
    models_mod.MediaFile = object()
    models_mod.MonitorConfig = object()
    models_mod.MonitorLog = object()
    models_mod.NormalScoringWeights = object()
    models_mod.ScanOptions = object()
    models_mod.ScanTaskStatus = object()
    models_mod.ScoreBreakdown = object()
    models_mod.ScoringConfig = object()
    models_mod.is_video_file = object()

    services_mod = ModuleType("services.dedup.services")
    services_mod.BatchLogActionResult = object()
    services_mod.Cleaner = object()
    services_mod.CleanFileResult = object()
    services_mod.DedupNotifier = object()
    services_mod.DedupScheduler = object()
    services_mod.FileDetail = object()
    services_mod.FileOpsService = object()
    services_mod.IngestMonitor = object()
    services_mod.LogActionResult = object()
    services_mod.MediaScanner = object()
    services_mod.NotifyConfig = object()
    services_mod.ScheduleConfig = object()
    services_mod.ScheduleStatus = object()
    services_mod.SetRecommendResult = object()
    services_mod.WhitelistManager = object()
    services_mod.get_cleaner = object()
    services_mod.get_dedup_notifier = object()
    services_mod.get_file_ops_service = object()
    services_mod.get_ingest_monitor = object()
    services_mod.get_media_scanner = object()
    services_mod.get_scheduler = object()
    services_mod.get_whitelist_manager = object()
    services_mod.reset_cleaner = object()

    stores_mod = ModuleType("services.dedup.stores")
    stores_mod.ConfigStore = object()
    stores_mod.FileState = object()
    stores_mod.IncrementalScanResult = object()
    stores_mod.IncrementalStore = object()
    stores_mod.OperationLogStore = object()
    stores_mod.PendingQueue = object()
    stores_mod.RuleTemplate = object()
    stores_mod.ScanHistoryEntry = object()
    stores_mod.ScanResult = object()
    stores_mod.ScanState = object()
    stores_mod.ScanStore = object()
    stores_mod.ScanSummary = object()
    stores_mod.TaskStore = object()
    stores_mod.TemplateStore = object()
    stores_mod.get_config_store = object()
    stores_mod.get_incremental_store = object()
    stores_mod.get_operation_log_store = object()
    stores_mod.get_pending_queue = object()
    stores_mod.get_scan_store = object()
    stores_mod.get_task_store = object()
    stores_mod.get_template_store = object()

    duplicate_detector_mod = ModuleType("services.dedup.core.duplicate_detector")
    duplicate_detector_mod.DetectionResult = object()
    duplicate_detector_mod.DuplicateDetector = object()
    duplicate_detector_mod.get_duplicate_detector = object()
    quality_scorer_mod = ModuleType("services.dedup.core.quality_scorer")
    quality_scorer_mod.QualityScorer = object()
    quality_scorer_mod._detect_audio_from_path = object()
    quality_scorer_mod._detect_codec_from_path = object()
    quality_scorer_mod._detect_hdr_from_path = object()
    quality_scorer_mod._detect_resolution_from_path = object()
    quality_scorer_mod._detect_source_from_path = object()
    quality_scorer_mod.get_scorer = object()
    similarity_mod = ModuleType("services.dedup.core.similarity")
    similarity_mod.SimilarGroup = object()
    similarity_mod.SimilarityMatcher = object()
    similarity_mod.SimilarMatch = object()
    similarity_mod.get_similarity_matcher = object()

    export_mod = ModuleType("services.dedup.utils.export")
    export_mod.ExportHelper = object()
    export_mod.export_to_csv = object()
    export_mod.export_to_json = object()
    export_mod.get_export_helper = object()
    rate_limiter_mod = ModuleType("services.dedup.utils.rate_limiter")
    rate_limiter_mod.ConcurrencyLimiter = object()
    rate_limiter_mod.RateLimiter = object()
    rate_limiter_mod.RateLimiterConfig = object()
    rate_limiter_mod.get_concurrency_limiter = object()
    rate_limiter_mod.get_rate_limiter = object()
    retry_mod = ModuleType("services.dedup.utils.retry")
    retry_mod.RetryConfig = object()
    retry_mod.RetryHelper = object()
    retry_mod.RetryResult = object()
    retry_mod.get_retry_helper = object()
    retry_mod.retry = object()

    extra = {
        "services": services_pkg,
        "services.dedup": dedup_pkg,
        "services.dedup.utils": dedup_utils_pkg,
        "services.dedup.core": core_mod,
        "services.dedup.factory": factory_mod,
        "services.dedup.models": models_mod,
        "services.dedup.services": services_mod,
        "services.dedup.stores": stores_mod,
        "services.dedup.core.duplicate_detector": duplicate_detector_mod,
        "services.dedup.core.quality_scorer": quality_scorer_mod,
        "services.dedup.core.similarity": similarity_mod,
        "services.dedup.utils.export": export_mod,
        "services.dedup.utils.rate_limiter": rate_limiter_mod,
        "services.dedup.utils.retry": retry_mod,
    }

    dedup_init = _load_module("services.dedup", DEDUP_INIT, "services.dedup", monkeypatch, extra)
    core_init = _load_module("services.dedup.core", CORE_INIT, "services.dedup.core", monkeypatch, extra)
    utils_init = _load_module("services.dedup.utils", UTILS_INIT, "services.dedup.utils", monkeypatch, extra)

    new_detector = object()
    new_media_file = object()
    new_cleaner = object()
    new_task_store = object()
    new_client_factory = object()
    core_mod.DuplicateDetector = new_detector
    models_mod.MediaFile = new_media_file
    services_mod.Cleaner = new_cleaner
    stores_mod.TaskStore = new_task_store
    factory_mod.get_cloud115_client = new_client_factory

    new_quality_scorer = object()
    new_detect_resolution = object()
    quality_scorer_mod.QualityScorer = new_quality_scorer
    quality_scorer_mod._detect_resolution_from_path = new_detect_resolution

    new_retry_helper = object()
    new_rate_limiter = object()
    retry_mod.RetryHelper = new_retry_helper
    rate_limiter_mod.RateLimiter = new_rate_limiter

    assert dedup_init.DuplicateDetector is new_detector
    assert dedup_init.MediaFile is new_media_file
    assert dedup_init.Cleaner is new_cleaner
    assert dedup_init.TaskStore is new_task_store
    assert dedup_init.get_cloud115_client is new_client_factory
    assert core_init.QualityScorer is new_quality_scorer
    assert core_init._detect_resolution_from_path is new_detect_resolution
    assert utils_init.RetryHelper is new_retry_helper
    assert utils_init.RateLimiter is new_rate_limiter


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
