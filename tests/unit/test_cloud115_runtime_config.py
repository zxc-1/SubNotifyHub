from __future__ import annotations

from integrations.cloud115 import runtime_config


def test_configure_cloud115_runtime_ignores_short_retry_backoff_tuple() -> None:
    original = runtime_config.get_cloud115_runtime()
    try:
        runtime_config.configure_cloud115_runtime(retry_backoff=(2.5, 3.5))
        baseline = runtime_config.get_cloud115_runtime().retry_backoff

        runtime_config.configure_cloud115_runtime(retry_backoff=(9.0,))

        assert runtime_config.get_cloud115_runtime().retry_backoff == baseline
    finally:
        runtime_config.configure_cloud115_runtime(
            qrcode_base_url=original.qrcode_base_url,
            passport_base_url=original.passport_base_url,
            referer_url=original.referer_url,
            cloud115_timeout_s=original.cloud115_timeout_s,
            http_default_timeout_s=original.http_default_timeout_s,
            retry_max_attempts=original.retry_max_attempts,
            retry_backoff=original.retry_backoff,
        )


def test_configure_cloud115_runtime_clamps_non_positive_timeouts_and_attempts() -> None:
    original = runtime_config.get_cloud115_runtime()
    try:
        runtime_config.configure_cloud115_runtime(
            cloud115_timeout_s=-1,
            http_default_timeout_s=0,
            retry_max_attempts=0,
        )

        config = runtime_config.get_cloud115_runtime()

        assert config.cloud115_timeout_s > 0
        assert config.http_default_timeout_s > 0
        assert config.retry_max_attempts >= 1
    finally:
        runtime_config.configure_cloud115_runtime(
            qrcode_base_url=original.qrcode_base_url,
            passport_base_url=original.passport_base_url,
            referer_url=original.referer_url,
            cloud115_timeout_s=original.cloud115_timeout_s,
            http_default_timeout_s=original.http_default_timeout_s,
            retry_max_attempts=original.retry_max_attempts,
            retry_backoff=original.retry_backoff,
        )
