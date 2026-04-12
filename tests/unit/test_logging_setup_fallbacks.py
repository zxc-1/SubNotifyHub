from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest

from core.logging import logging_setup

_TRACKED_LOGGERS = ("httpx", "httpcore", "uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture(autouse=True)
def _restore_logging_state():
    root = logging.getLogger()
    root_handlers = list(root.handlers)
    root_level = root.level
    tracked = {}
    for name in _TRACKED_LOGGERS:
        logger = logging.getLogger(name)
        tracked[name] = {
            "handlers": list(logger.handlers),
            "level": logger.level,
            "propagate": logger.propagate,
        }

    diagnostic_sites = getattr(logging_setup, "_LOGGING_DIAGNOSTIC_SITES", None)
    if isinstance(diagnostic_sites, set):
        diagnostic_sites.clear()

    yield

    for handler in list(root.handlers):
        root.removeHandler(handler)
        if handler not in root_handlers:
            try:
                handler.close()
            except Exception:
                continue
    for handler in root_handlers:
        root.addHandler(handler)
    root.setLevel(root_level)

    for name, state in tracked.items():
        logger = logging.getLogger(name)
        logger.handlers.clear()
        for handler in state["handlers"]:
            logger.addHandler(handler)
        logger.setLevel(state["level"])
        logger.propagate = state["propagate"]

    diagnostic_sites = getattr(logging_setup, "_LOGGING_DIAGNOSTIC_SITES", None)
    if isinstance(diagnostic_sites, set):
        diagnostic_sites.clear()


def _capture_stdio(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    stderr = io.StringIO()
    monkeypatch.setattr(logging_setup.sys, "stdout", io.StringIO())
    monkeypatch.setattr(logging_setup.sys, "stderr", stderr)
    monkeypatch.setattr(logging_setup.sys, "__stderr__", stderr)
    return stderr


def test_logging_setup_source_no_longer_keeps_formatter_builders() -> None:
    source = Path("core/logging/logging_setup.py").read_text(encoding="utf-8")
    assert "def _build_console_formatter" not in source
    assert "def _build_file_formatter" not in source


def test_logging_setup_source_no_longer_keeps_filters_or_init_logging() -> None:
    source = Path("core/logging/logging_setup.py").read_text(encoding="utf-8")
    assert "class ContextKindFilter" not in source
    assert "class ContextTraceFilter" not in source
    assert "class ContextFlowFilter" not in source
    assert "class ContextSpanFilter" not in source
    assert "class ContextIndentFilter" not in source
    assert "class AutoKVFilter" not in source
    assert "class MaxLevelFilter" not in source
    assert "class MinLevelFilter" not in source
    assert "def init_logging(" not in source


def test_logging_setup_source_no_longer_keeps_legacy_runtime_owners() -> None:
    source = Path("core/logging/logging_setup.py").read_text(encoding="utf-8")
    assert "_legacy_build_console_formatter" not in source
    assert "_legacy_build_file_formatter" not in source
    assert "_legacy_init_logging" not in source
    assert "_LegacyBizTextFormatter" not in source
    assert "_LegacyJsonLineFormatter" not in source
    assert "_LegacyContextKindFilter" not in source


def test_logging_fallback_reports_console_formatter_error_once(monkeypatch: pytest.MonkeyPatch) -> None:
    stderr = _capture_stdio(monkeypatch)
    monkeypatch.setattr(logging_setup, "_wants_color", lambda: False)
    monkeypatch.setattr(logging_setup, "get_log_file", lambda: None)

    def _raise_formatter(*args, **kwargs):
        raise RuntimeError("console formatter exploded")

    monkeypatch.setattr(logging_setup, "BizTextFormatter", _raise_formatter)

    try:
        logging_setup.init_logging("INFO")
        logging_setup.init_logging("INFO")
    except Exception as exc:  # pragma: no cover - red 阶段会走这里
        pytest.fail(f"init_logging 应在 formatter 创建失败时保持 fail-open，而不是抛出异常：{exc!r}")

    output = stderr.getvalue()
    assert output.count("core.logging.setup.diagnostics") == 1
    assert "site=console.formatter" in output
    assert "error=RuntimeError" in output
    assert len(logging.getLogger().handlers) == 2


def test_logging_fallback_reports_file_handler_error_once(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    stderr = _capture_stdio(monkeypatch)
    monkeypatch.setattr(logging_setup, "_wants_color", lambda: False)
    monkeypatch.setattr(logging_setup, "get_log_file", lambda: str(tmp_path / "app.log"))

    def _raise_handler(*args, **kwargs):
        raise PermissionError("disk denied")

    monkeypatch.setattr(logging_setup.logging.handlers, "RotatingFileHandler", _raise_handler)

    logging_setup.init_logging("INFO")
    logging_setup.init_logging("INFO")

    output = stderr.getvalue()
    assert output.count("core.logging.setup.diagnostics") == 1
    assert "site=file.handler" in output
    assert "error=PermissionError" in output
    assert len(logging.getLogger().handlers) == 2


def test_logging_fallback_reports_file_formatter_error_once(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    stderr = _capture_stdio(monkeypatch)
    monkeypatch.setattr(logging_setup, "_wants_color", lambda: False)
    monkeypatch.setattr(logging_setup, "get_log_file", lambda: str(tmp_path / "app.log"))
    monkeypatch.setattr(logging_setup, "_file_format", lambda: "json")

    def _raise_json_formatter(*args, **kwargs):
        raise RuntimeError("json formatter exploded")

    monkeypatch.setattr(logging_setup, "JsonLineFormatter", _raise_json_formatter)

    logging_setup.init_logging("INFO")
    logging_setup.init_logging("INFO")

    output = stderr.getvalue()
    assert output.count("core.logging.setup.diagnostics") == 1
    assert "site=file.formatter.json" in output
    assert "error=RuntimeError" in output
    assert len(logging.getLogger().handlers) == 3
