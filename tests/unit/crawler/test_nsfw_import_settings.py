from __future__ import annotations

from settings.all import Settings


def test_nsfw_import_settings_defaults_and_env_override(monkeypatch) -> None:
    monkeypatch.delenv("CRAWLER_IMPORT_TMP_DIR", raising=False)
    monkeypatch.delenv("NSFW_IMPORT_MAX_BYTES", raising=False)

    defaults = Settings(_env_file=None)
    assert defaults.CRAWLER_IMPORT_TMP_DIR == ""
    assert defaults.NSFW_IMPORT_MAX_BYTES == 1024 * 1024 * 1024

    monkeypatch.setenv("CRAWLER_IMPORT_TMP_DIR", "/tmp/custom-imports")
    monkeypatch.setenv("NSFW_IMPORT_MAX_BYTES", "2048")
    overridden = Settings(_env_file=None)

    assert overridden.CRAWLER_IMPORT_TMP_DIR == "/tmp/custom-imports"
    assert overridden.NSFW_IMPORT_MAX_BYTES == 2048
