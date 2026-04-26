from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SERVICES_INIT = ROOT / "services/dedup/services/__init__.py"
STORES_INIT = ROOT / "services/dedup/stores/__init__.py"
MODELS_INIT = ROOT / "services/dedup/models/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _load_module(
    module_name: str,
    file_path: Path,
    package_name: str,
    monkeypatch,
    extra_modules: dict[str, ModuleType],
) -> ModuleType:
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


def _build_root_modules() -> dict[str, ModuleType]:
    return {
        "services": _make_package("services"),
        "services.dedup": _make_package("services.dedup"),
    }


def _build_service_modules() -> dict[str, ModuleType]:
    return {
        "services.dedup.services": _make_package("services.dedup.services"),
        "services.dedup.services.batch_ops": _make_module(
            "services.dedup.services.batch_ops",
            BatchCleanRequest=object(),
            BatchCleanResult=object(),
            BatchOpsService=object(),
            BatchSelectCriteria=object(),
            BatchSelectResult=object(),
            get_batch_ops_service=object(),
        ),
        "services.dedup.services.cleaner": _make_module(
            "services.dedup.services.cleaner",
            Cleaner=object(),
            get_cleaner=object(),
            reset_cleaner=object(),
        ),
        "services.dedup.services.file_ops": _make_module(
            "services.dedup.services.file_ops",
            CleanFileResult=object(),
            FileDetail=object(),
            FileOpsService=object(),
            SetRecommendResult=object(),
            get_file_ops_service=object(),
        ),
        "services.dedup.services.ingest_monitor": _make_module(
            "services.dedup.services.ingest_monitor",
            BatchLogActionResult=object(),
            IngestMonitor=object(),
            LogActionResult=object(),
            get_ingest_monitor=object(),
        ),
        "services.dedup.services.notifier": _make_module(
            "services.dedup.services.notifier",
            DedupNotifier=object(),
            NotifyConfig=object(),
            get_dedup_notifier=object(),
        ),
        "services.dedup.services.scanner": _make_module(
            "services.dedup.services.scanner",
            MediaScanner=object(),
            get_media_scanner=object(),
        ),
        "services.dedup.services.scheduler": _make_module(
            "services.dedup.services.scheduler",
            CronParser=object(),
            DedupScheduler=object(),
            ScheduleConfig=object(),
            ScheduleStatus=object(),
            get_scheduler=object(),
        ),
        "services.dedup.services.whitelist": _make_module(
            "services.dedup.services.whitelist",
            WhitelistManager=object(),
            get_whitelist_manager=object(),
        ),
    }


def _build_store_modules() -> dict[str, ModuleType]:
    return {
        "services.dedup.stores": _make_package("services.dedup.stores"),
        "services.dedup.stores.config_store": _make_module(
            "services.dedup.stores.config_store",
            ConfigStore=object(),
            ConfigValidationError=object(),
            get_config_store=object(),
        ),
        "services.dedup.stores.incremental_store": _make_module(
            "services.dedup.stores.incremental_store",
            FileState=object(),
            IncrementalScanResult=object(),
            IncrementalStore=object(),
            ScanState=object(),
            get_incremental_store=object(),
        ),
        "services.dedup.stores.operation_log": _make_module(
            "services.dedup.stores.operation_log",
            OperationLogStore=object(),
            get_operation_log_store=object(),
        ),
        "services.dedup.stores.pending_queue": _make_module(
            "services.dedup.stores.pending_queue",
            PendingQueue=object(),
            PendingQueueError=object(),
            get_pending_queue=object(),
            reset_pending_queue=object(),
        ),
        "services.dedup.stores.scan_store": _make_module(
            "services.dedup.stores.scan_store",
            ScanHistoryEntry=object(),
            ScanResult=object(),
            ScanStore=object(),
            ScanStoreError=object(),
            ScanSummary=object(),
            get_scan_store=object(),
            reset_scan_store=object(),
        ),
        "services.dedup.stores.task_store": _make_module(
            "services.dedup.stores.task_store",
            TaskStore=object(),
            get_task_store=object(),
        ),
        "services.dedup.stores.template_store": _make_module(
            "services.dedup.stores.template_store",
            BUILTIN_TEMPLATES=object(),
            RuleTemplate=object(),
            TemplateStore=object(),
            TemplateStoreError=object(),
            get_template_store=object(),
            reset_template_store=object(),
        ),
    }


def _build_model_modules() -> dict[str, ModuleType]:
    return {
        "services.dedup.models": _make_package("services.dedup.models"),
        "services.dedup.models.batch": _make_module(
            "services.dedup.models.batch",
            BatchCleanRequest=object(),
            BatchCleanResult=object(),
            BatchSelectCriteria=object(),
            BatchSelectRequest=object(),
            BatchSelectResult=object(),
        ),
        "services.dedup.models.chart": _make_module(
            "services.dedup.models.chart",
            BAR_COLORS=object(),
            PIE_COLORS=object(),
            ChartData=object(),
            ChartDataset=object(),
            create_bar_chart=object(),
            create_horizontal_bar_chart=object(),
            create_pie_chart=object(),
        ),
        "services.dedup.models.clean": _make_module(
            "services.dedup.models.clean",
            CleanFileDetail=object(),
            CleanRequest=object(),
            CleanResult=object(),
        ),
        "services.dedup.models.config": _make_module(
            "services.dedup.models.config",
            DedupConfig=object(),
        ),
        "services.dedup.models.constants": _make_module(
            "services.dedup.models.constants",
            VIDEO_EXTENSIONS=object(),
            is_video_file=object(),
        ),
        "services.dedup.models.media": _make_module(
            "services.dedup.models.media",
            DetectorConfig=object(),
            DuplicateGroup=object(),
            MediaFile=object(),
        ),
        "services.dedup.models.monitor": _make_module(
            "services.dedup.models.monitor",
            DuplicateMatch=object(),
            MonitorConfig=object(),
            MonitorLog=object(),
        ),
        "services.dedup.models.operation": _make_module(
            "services.dedup.models.operation",
            OperationFile=object(),
            OperationLogEntry=object(),
            UndoResult=object(),
        ),
        "services.dedup.models.pending": _make_module(
            "services.dedup.models.pending",
            PendingItem=object(),
            PendingList=object(),
        ),
        "services.dedup.models.scan": _make_module(
            "services.dedup.models.scan",
            ScanOptions=object(),
            ScanTaskStatus=object(),
        ),
        "services.dedup.models.schedule": _make_module(
            "services.dedup.models.schedule",
            ScheduleConfig=object(),
            ScheduleStatus=object(),
        ),
        "services.dedup.models.scoring": _make_module(
            "services.dedup.models.scoring",
            AdultScoringWeights=object(),
            NormalScoringWeights=object(),
            ScoreBreakdown=object(),
            ScoringConfig=object(),
        ),
        "services.dedup.models.template": _make_module(
            "services.dedup.models.template",
            BUILTIN_TEMPLATES=object(),
            RuleTemplate=object(),
            TemplateWeights=object(),
            get_builtin_template=object(),
        ),
        "services.dedup.models.whitelist": _make_module(
            "services.dedup.models.whitelist",
            WhitelistData=object(),
            WhitelistItem=object(),
        ),
    }


def _build_extra_modules() -> dict[str, ModuleType]:
    modules = _build_root_modules()
    modules.update(_build_service_modules())
    modules.update(_build_store_modules())
    modules.update(_build_model_modules())
    return modules


def test_dedup_packages_follow_live_exports(monkeypatch) -> None:
    extra = _build_extra_modules()

    services_init = _load_module("services.dedup.services", SERVICES_INIT, "services.dedup.services", monkeypatch, extra)
    stores_init = _load_module("services.dedup.stores", STORES_INIT, "services.dedup.stores", monkeypatch, extra)
    models_init = _load_module("services.dedup.models", MODELS_INIT, "services.dedup.models", monkeypatch, extra)

    initial_media_file = extra["services.dedup.models.media"].MediaFile
    initial_template_weights = extra["services.dedup.models.template"].TemplateWeights

    new_cleaner = object()
    new_file_ops_service = object()
    extra["services.dedup.services.cleaner"].Cleaner = new_cleaner
    extra["services.dedup.services.file_ops"].FileOpsService = new_file_ops_service

    new_config_store = object()
    new_scan_store = object()
    extra["services.dedup.stores.config_store"].ConfigStore = new_config_store
    extra["services.dedup.stores.scan_store"].ScanStore = new_scan_store

    new_media_file = object()
    new_template_weights = object()
    extra["services.dedup.models.media"].MediaFile = new_media_file
    extra["services.dedup.models.template"].TemplateWeights = new_template_weights

    assert services_init.Cleaner is new_cleaner
    assert services_init.FileOpsService is new_file_ops_service
    assert stores_init.ConfigStore is new_config_store
    assert stores_init.ScanStore is new_scan_store
    assert models_init.MediaFile is initial_media_file
    assert models_init.TemplateWeights is initial_template_weights


def test_dedup_package_sources_do_not_keep_dynamic_proxy_for_r2_models() -> None:
    assert "from .cleaner import Cleaner, get_cleaner, reset_cleaner" not in SERVICES_INIT.read_text(encoding="utf-8")
    assert "from .config_store import ConfigStore, ConfigValidationError, get_config_store" not in STORES_INIT.read_text(encoding="utf-8")
    model_source = MODELS_INIT.read_text(encoding="utf-8")
    assert "def __getattr__(" not in model_source
    assert "import_module(" not in model_source
    assert "def __getattribute__(" not in model_source
