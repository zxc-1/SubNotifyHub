from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
LOGGING_INIT = ROOT / "core/logging/__init__.py"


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


def test_core_logging_package_follows_live_exports(monkeypatch) -> None:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    logging_pkg = ModuleType("core.logging")
    logging_pkg.__path__ = []  # type: ignore[attr-defined]

    best_effort = ModuleType("core.logging.best_effort")
    best_effort.best_effort_log = object()

    bizlog = ModuleType("core.logging.bizlog")
    bizlog.BizLogger = object()
    bizlog._should_log_item = object()
    bizlog._stack_var = object()
    bizlog._throttle_map = object()
    bizlog._top = object()
    bizlog.get_biz_logger = object()
    bizlog.is_detail_enabled = object()

    bizlogger_adapter = ModuleType("core.logging.bizlogger_adapter")
    bizlogger_adapter.BizLoggerAdapter = object()
    bizlogger_adapter.get_biz_logger_adapter = object()

    logctx = ModuleType("core.logging.logctx")
    for name in [
        "get_indent",
        "get_kind",
        "get_parent_span_id",
        "get_phase",
        "get_req_method",
        "get_req_path",
        "get_span_id",
        "get_step",
        "get_trace_id",
        "inc_indent",
        "is_user_path",
        "set_indent",
        "set_kind",
        "set_phase",
        "set_request",
        "set_span",
        "set_step",
        "set_trace_id",
    ]:
        setattr(logctx, name, object())

    logging_setup = ModuleType("core.logging.logging_setup")
    for name in [
        "_ANSI",
        "_KIND_COLORS",
        "AutoKVFilter",
        "BizTextFormatter",
        "ContextFlowFilter",
        "ContextIndentFilter",
        "ContextKindFilter",
        "ContextSpanFilter",
        "ContextTraceFilter",
        "JsonLineFormatter",
        "_style",
        "get_kind_colors",
        "init_logging",
        "log_fetch",
        "log_ok",
        "log_run",
    ]:
        setattr(logging_setup, name, object())

    extra = {
        "core": core_pkg,
        "core.logging": logging_pkg,
        "core.logging.best_effort": best_effort,
        "core.logging.bizlog": bizlog,
        "core.logging.bizlogger_adapter": bizlogger_adapter,
        "core.logging.logctx": logctx,
        "core.logging.logging_setup": logging_setup,
    }

    logging_init = _load_module("core.logging", LOGGING_INIT, "core.logging", monkeypatch, extra)

    new_biz_logger = object()
    new_get_biz_logger = object()
    new_biz_logger_adapter = object()
    new_get_trace_id = object()
    new_init_logging = object()
    new_ansi = object()
    new_best_effort_log = object()
    bizlog.BizLogger = new_biz_logger
    bizlog.get_biz_logger = new_get_biz_logger
    bizlogger_adapter.BizLoggerAdapter = new_biz_logger_adapter
    logctx.get_trace_id = new_get_trace_id
    logging_setup.init_logging = new_init_logging
    logging_setup._ANSI = new_ansi
    best_effort.best_effort_log = new_best_effort_log

    assert logging_init.BizLogger is new_biz_logger
    assert logging_init.get_biz_logger is new_get_biz_logger
    assert logging_init.BizLoggerAdapter is new_biz_logger_adapter
    assert logging_init.get_trace_id is new_get_trace_id
    assert logging_init.init_logging is new_init_logging
    assert logging_init._ANSI is new_ansi
    assert logging_init.best_effort_log is new_best_effort_log
    assert callable(logging_init.get_logger)


def test_core_logging_package_source_does_not_keep_static_re_exports() -> None:
    source = LOGGING_INIT.read_text(encoding="utf-8")

    assert "from .best_effort import best_effort_log" not in source
    assert "from .bizlog import (" not in source
    assert "from .bizlogger_adapter import (" not in source
    assert "from .logctx import (" not in source
    assert "from .logging_setup import (" not in source
