from __future__ import annotations

from settings.all import Settings


def test_log_level_trims_before_uppercase() -> None:
    settings = Settings(_env_file=None, LOG_LEVEL=" debug ")  # type: ignore[call-arg]

    assert settings.LOG_LEVEL == "DEBUG"
