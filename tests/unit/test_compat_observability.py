from __future__ import annotations

from typing import Any

import core.compat_observability as compat_observability


def test_record_deprecated_shim_import_emits_warn_once_with_structured_fields(
    monkeypatch,
) -> None:
    events: list[dict[str, Any]] = []

    class _Logger:
        def warn_once(self, msg, *args, key=None, **kwargs):
            events.append(
                {
                    "msg": msg,
                    "args": args,
                    "key": key,
                    "kwargs": kwargs,
                }
            )

    monkeypatch.setattr(compat_observability, "_get_logger", lambda: _Logger())

    def _trigger() -> None:
        compat_observability.record_deprecated_shim_import(
            shim_module="settings._legacy_all",
            canonical_target="settings.all.Settings / settings.runtime.get_settings",
        )

    _trigger()

    assert len(events) == 1
    event = events[0]
    assert "settings._legacy_all" in event["msg"]
    assert "settings.all.Settings / settings.runtime.get_settings" in event["msg"]
    assert event["key"].startswith("deprecated-shim-import:settings._legacy_all:")
    assert event["kwargs"]["事件"] == "deprecated_shim_import_hit"
    assert event["kwargs"]["shim_module"] == "settings._legacy_all"
    assert event["kwargs"]["canonical_target"] == "settings.all.Settings / settings.runtime.get_settings"
    assert event["kwargs"]["caller_module"] == __name__
    assert event["kwargs"]["caller_file"] == __file__
    assert isinstance(event["kwargs"]["caller_line"], int)
    assert event["kwargs"]["caller_line"] > 0


def test_record_deprecated_shim_import_is_fail_safe_when_logger_breaks(
    monkeypatch,
) -> None:
    class _BrokenLogger:
        def warn_once(self, msg, *args, key=None, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setattr(compat_observability, "_get_logger", lambda: _BrokenLogger())

    compat_observability.record_deprecated_shim_import(
        shim_module="core.logging_setup",
        canonical_target="core.logging.init_logging / core.logging.log_ok / core.logging.log_run",
    )
