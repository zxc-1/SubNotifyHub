from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Cloud115RuntimeConfig:
    qrcode_base_url: str = "https://qrcodeapi.115.com"
    passport_base_url: str = "https://passportapi.115.com"
    referer_url: str = "https://115.com/"
    cloud115_timeout_s: float = 15.0
    http_default_timeout_s: float = 10.0
    retry_max_attempts: int = 3
    retry_backoff: tuple[float, float] = (0.0, 1.0)


_CONFIG = Cloud115RuntimeConfig()


def configure_cloud115_runtime(
    *,
    qrcode_base_url: str | None = None,
    passport_base_url: str | None = None,
    referer_url: str | None = None,
    cloud115_timeout_s: float | None = None,
    http_default_timeout_s: float | None = None,
    retry_max_attempts: int | None = None,
    retry_backoff: tuple[float, float] | None = None,
) -> None:
    global _CONFIG
    _CONFIG = Cloud115RuntimeConfig(
        qrcode_base_url=str(qrcode_base_url or _CONFIG.qrcode_base_url).rstrip("/"),
        passport_base_url=str(passport_base_url or _CONFIG.passport_base_url).rstrip("/"),
        referer_url=str(referer_url or _CONFIG.referer_url).rstrip("/") + "/",
        cloud115_timeout_s=float(cloud115_timeout_s if cloud115_timeout_s is not None else _CONFIG.cloud115_timeout_s),
        http_default_timeout_s=float(http_default_timeout_s if http_default_timeout_s is not None else _CONFIG.http_default_timeout_s),
        retry_max_attempts=int(retry_max_attempts if retry_max_attempts is not None else _CONFIG.retry_max_attempts),
        retry_backoff=tuple(retry_backoff if retry_backoff is not None else _CONFIG.retry_backoff),
    )


def get_cloud115_runtime() -> Cloud115RuntimeConfig:
    return _CONFIG
