from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODELS_INIT = ROOT / "services/dedup/models/__init__.py"
UTILS_INIT = ROOT / "services/dedup/utils/__init__.py"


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
    module.__path__ = []  # type: ignore[attr-defined]

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        if name == module_name:
            continue
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def _build_fake_modules() -> dict[str, ModuleType]:
    return {
        "services": _make_package("services"),
        "services.dedup": _make_package("services.dedup"),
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
        "services.dedup.models.config": _make_module("services.dedup.models.config", DedupConfig=object()),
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
        "services.dedup.utils": _make_package("services.dedup.utils"),
        "services.dedup.utils.export": _make_module(
            "services.dedup.utils.export",
            ExportHelper=object(),
            export_to_csv=object(),
            export_to_json=object(),
            get_export_helper=object(),
        ),
        "services.dedup.utils.rate_limiter": _make_module(
            "services.dedup.utils.rate_limiter",
            ConcurrencyLimiter=object(),
            RateLimiter=object(),
            RateLimiterConfig=object(),
            get_concurrency_limiter=object(),
            get_rate_limiter=object(),
        ),
        "services.dedup.utils.retry": _make_module(
            "services.dedup.utils.retry",
            RetryConfig=object(),
            RetryHelper=object(),
            RetryResult=object(),
            get_retry_helper=object(),
            retry=object(),
        ),
    }


def test_dedup_models_utils_barrel_r2_contract_has_no_dynamic_getattr_proxy() -> None:
    for path in (MODELS_INIT, UTILS_INIT):
        source = path.read_text(encoding="utf-8")

        assert "from importlib import import_module" not in source
        assert "import_module(" not in source
        assert "def __getattr__(" not in source
        assert "def __getattribute__(" not in source
        assert "sys.modules[__name__].__class__" not in source
        assert "__class__ =" not in source
        assert "__import__(" not in source


def test_dedup_models_utils_barrel_r2_contract_uses_explicit_canonical_bindings(monkeypatch) -> None:
    modules = _build_fake_modules()
    models = _load_module("services.dedup.models", MODELS_INIT, "services.dedup.models", monkeypatch, modules)
    utils = _load_module("services.dedup.utils", UTILS_INIT, "services.dedup.utils", monkeypatch, modules)

    assert models.MediaFile is modules["services.dedup.models.media"].MediaFile
    assert models.TemplateWeights is modules["services.dedup.models.template"].TemplateWeights
    assert models.create_bar_chart is modules["services.dedup.models.chart"].create_bar_chart
    assert utils.RetryHelper is modules["services.dedup.utils.retry"].RetryHelper
    assert utils.RateLimiter is modules["services.dedup.utils.rate_limiter"].RateLimiter
    assert utils.export_to_json is modules["services.dedup.utils.export"].export_to_json
