from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SERVICES_INIT = ROOT / "services/dedup/services/__init__.py"
STORES_INIT = ROOT / "services/dedup/stores/__init__.py"
MODELS_INIT = ROOT / "services/dedup/models/__init__.py"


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


def test_dedup_packages_follow_live_exports(monkeypatch) -> None:
    services_pkg = ModuleType("services")
    services_pkg.__path__ = []  # type: ignore[attr-defined]
    dedup_pkg = ModuleType("services.dedup")
    dedup_pkg.__path__ = []  # type: ignore[attr-defined]

    dedup_services_pkg = ModuleType("services.dedup.services")
    dedup_services_pkg.__path__ = []  # type: ignore[attr-defined]
    batch_ops = ModuleType("services.dedup.services.batch_ops")
    batch_ops.BatchCleanRequest = object()
    batch_ops.BatchCleanResult = object()
    batch_ops.BatchOpsService = object()
    batch_ops.BatchSelectCriteria = object()
    batch_ops.BatchSelectResult = object()
    batch_ops.get_batch_ops_service = object()
    cleaner = ModuleType("services.dedup.services.cleaner")
    cleaner.Cleaner = object()
    cleaner.get_cleaner = object()
    cleaner.reset_cleaner = object()
    file_ops = ModuleType("services.dedup.services.file_ops")
    file_ops.CleanFileResult = object()
    file_ops.FileDetail = object()
    file_ops.FileOpsService = object()
    file_ops.SetRecommendResult = object()
    file_ops.get_file_ops_service = object()
    ingest_monitor = ModuleType("services.dedup.services.ingest_monitor")
    ingest_monitor.BatchLogActionResult = object()
    ingest_monitor.IngestMonitor = object()
    ingest_monitor.LogActionResult = object()
    ingest_monitor.get_ingest_monitor = object()
    notifier = ModuleType("services.dedup.services.notifier")
    notifier.DedupNotifier = object()
    notifier.NotifyConfig = object()
    notifier.get_dedup_notifier = object()
    scanner = ModuleType("services.dedup.services.scanner")
    scanner.MediaScanner = object()
    scanner.get_media_scanner = object()
    scheduler = ModuleType("services.dedup.services.scheduler")
    scheduler.CronParser = object()
    scheduler.DedupScheduler = object()
    scheduler.ScheduleConfig = object()
    scheduler.ScheduleStatus = object()
    scheduler.get_scheduler = object()
    whitelist = ModuleType("services.dedup.services.whitelist")
    whitelist.WhitelistManager = object()
    whitelist.get_whitelist_manager = object()

    dedup_stores_pkg = ModuleType("services.dedup.stores")
    dedup_stores_pkg.__path__ = []  # type: ignore[attr-defined]
    config_store = ModuleType("services.dedup.stores.config_store")
    config_store.ConfigStore = object()
    config_store.ConfigValidationError = object()
    config_store.get_config_store = object()
    incremental_store = ModuleType("services.dedup.stores.incremental_store")
    incremental_store.FileState = object()
    incremental_store.IncrementalScanResult = object()
    incremental_store.IncrementalStore = object()
    incremental_store.ScanState = object()
    incremental_store.get_incremental_store = object()
    operation_log = ModuleType("services.dedup.stores.operation_log")
    operation_log.OperationLogStore = object()
    operation_log.get_operation_log_store = object()
    pending_queue = ModuleType("services.dedup.stores.pending_queue")
    pending_queue.PendingQueue = object()
    pending_queue.PendingQueueError = object()
    pending_queue.get_pending_queue = object()
    pending_queue.reset_pending_queue = object()
    scan_store = ModuleType("services.dedup.stores.scan_store")
    scan_store.ScanHistoryEntry = object()
    scan_store.ScanResult = object()
    scan_store.ScanStore = object()
    scan_store.ScanStoreError = object()
    scan_store.ScanSummary = object()
    scan_store.get_scan_store = object()
    scan_store.reset_scan_store = object()
    task_store = ModuleType("services.dedup.stores.task_store")
    task_store.TaskStore = object()
    task_store.get_task_store = object()
    template_store = ModuleType("services.dedup.stores.template_store")
    template_store.BUILTIN_TEMPLATES = object()
    template_store.RuleTemplate = object()
    template_store.TemplateStore = object()
    template_store.TemplateStoreError = object()
    template_store.get_template_store = object()
    template_store.reset_template_store = object()

    dedup_models_pkg = ModuleType("services.dedup.models")
    dedup_models_pkg.__path__ = []  # type: ignore[attr-defined]
    batch = ModuleType("services.dedup.models.batch")
    batch.BatchCleanRequest = object()
    batch.BatchCleanResult = object()
    batch.BatchSelectCriteria = object()
    batch.BatchSelectRequest = object()
    batch.BatchSelectResult = object()
    chart = ModuleType("services.dedup.models.chart")
    chart.BAR_COLORS = object()
    chart.PIE_COLORS = object()
    chart.ChartData = object()
    chart.ChartDataset = object()
    chart.create_bar_chart = object()
    chart.create_horizontal_bar_chart = object()
    chart.create_pie_chart = object()
    clean = ModuleType("services.dedup.models.clean")
    clean.CleanFileDetail = object()
    clean.CleanRequest = object()
    clean.CleanResult = object()
    config = ModuleType("services.dedup.models.config")
    config.DedupConfig = object()
    constants = ModuleType("services.dedup.models.constants")
    constants.VIDEO_EXTENSIONS = object()
    constants.is_video_file = object()
    media = ModuleType("services.dedup.models.media")
    media.DetectorConfig = object()
    media.DuplicateGroup = object()
    media.MediaFile = object()
    monitor = ModuleType("services.dedup.models.monitor")
    monitor.DuplicateMatch = object()
    monitor.MonitorConfig = object()
    monitor.MonitorLog = object()
    operation = ModuleType("services.dedup.models.operation")
    operation.OperationFile = object()
    operation.OperationLogEntry = object()
    operation.UndoResult = object()
    pending = ModuleType("services.dedup.models.pending")
    pending.PendingItem = object()
    pending.PendingList = object()
    scan = ModuleType("services.dedup.models.scan")
    scan.ScanOptions = object()
    scan.ScanTaskStatus = object()
    schedule_model = ModuleType("services.dedup.models.schedule")
    schedule_model.ScheduleConfig = object()
    schedule_model.ScheduleStatus = object()
    scoring = ModuleType("services.dedup.models.scoring")
    scoring.AdultScoringWeights = object()
    scoring.NormalScoringWeights = object()
    scoring.ScoreBreakdown = object()
    scoring.ScoringConfig = object()
    template = ModuleType("services.dedup.models.template")
    template.BUILTIN_TEMPLATES = object()
    template.RuleTemplate = object()
    template.TemplateWeights = object()
    template.get_builtin_template = object()
    whitelist_model = ModuleType("services.dedup.models.whitelist")
    whitelist_model.WhitelistData = object()
    whitelist_model.WhitelistItem = object()

    extra = {
        "services": services_pkg,
        "services.dedup": dedup_pkg,
        "services.dedup.services": dedup_services_pkg,
        "services.dedup.services.batch_ops": batch_ops,
        "services.dedup.services.cleaner": cleaner,
        "services.dedup.services.file_ops": file_ops,
        "services.dedup.services.ingest_monitor": ingest_monitor,
        "services.dedup.services.notifier": notifier,
        "services.dedup.services.scanner": scanner,
        "services.dedup.services.scheduler": scheduler,
        "services.dedup.services.whitelist": whitelist,
        "services.dedup.stores": dedup_stores_pkg,
        "services.dedup.stores.config_store": config_store,
        "services.dedup.stores.incremental_store": incremental_store,
        "services.dedup.stores.operation_log": operation_log,
        "services.dedup.stores.pending_queue": pending_queue,
        "services.dedup.stores.scan_store": scan_store,
        "services.dedup.stores.task_store": task_store,
        "services.dedup.stores.template_store": template_store,
        "services.dedup.models": dedup_models_pkg,
        "services.dedup.models.batch": batch,
        "services.dedup.models.chart": chart,
        "services.dedup.models.clean": clean,
        "services.dedup.models.config": config,
        "services.dedup.models.constants": constants,
        "services.dedup.models.media": media,
        "services.dedup.models.monitor": monitor,
        "services.dedup.models.operation": operation,
        "services.dedup.models.pending": pending,
        "services.dedup.models.scan": scan,
        "services.dedup.models.schedule": schedule_model,
        "services.dedup.models.scoring": scoring,
        "services.dedup.models.template": template,
        "services.dedup.models.whitelist": whitelist_model,
    }

    services_init = _load_module("services.dedup.services", SERVICES_INIT, "services.dedup.services", monkeypatch, extra)
    stores_init = _load_module("services.dedup.stores", STORES_INIT, "services.dedup.stores", monkeypatch, extra)
    models_init = _load_module("services.dedup.models", MODELS_INIT, "services.dedup.models", monkeypatch, extra)

    new_cleaner = object()
    new_file_ops_service = object()
    cleaner.Cleaner = new_cleaner
    file_ops.FileOpsService = new_file_ops_service

    new_config_store = object()
    new_scan_store = object()
    config_store.ConfigStore = new_config_store
    scan_store.ScanStore = new_scan_store

    new_media_file = object()
    new_template_weights = object()
    media.MediaFile = new_media_file
    template.TemplateWeights = new_template_weights

    assert services_init.Cleaner is new_cleaner
    assert services_init.FileOpsService is new_file_ops_service
    assert stores_init.ConfigStore is new_config_store
    assert stores_init.ScanStore is new_scan_store
    assert models_init.MediaFile is new_media_file
    assert models_init.TemplateWeights is new_template_weights


def test_dedup_package_sources_do_not_keep_static_re_exports() -> None:
    assert "from .cleaner import Cleaner, get_cleaner, reset_cleaner" not in SERVICES_INIT.read_text(encoding="utf-8")
    assert "from .config_store import ConfigStore, ConfigValidationError, get_config_store" not in STORES_INIT.read_text(encoding="utf-8")
    assert "from .media import DetectorConfig, DuplicateGroup, MediaFile" not in MODELS_INIT.read_text(encoding="utf-8")
