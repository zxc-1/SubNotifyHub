from __future__ import annotations

from crawler.service_runtime import reload_worker_runtime


class _Cfg:
    enabled = "false"
    poll_interval_ms = 1500

    def __getattr__(self, name: str):
        if name in {"t66y_sections", "x1080x_sections"}:
            return ()
        if name in {
            "x1080x_base_url",
            "network_user_agent",
            "network_proxy_url",
            "network_locale",
            "network_timezone_id",
            "browser_type",
            "sehuatang_discover_mode",
        }:
            return ""
        return 1


def test_reload_worker_runtime_parses_string_false_enabled() -> None:
    runtime = reload_worker_runtime({}, cfg=_Cfg(), poll_interval_ms=1000)

    assert runtime.enabled is False


def test_reload_worker_runtime_ignores_malformed_poll_interval() -> None:
    class _BadPollCfg(_Cfg):
        poll_interval_ms = "oops"

    runtime = reload_worker_runtime({}, cfg=_BadPollCfg(), poll_interval_ms=1000)

    assert runtime.poll_interval_ms == 1000
