from __future__ import annotations

from pathlib import Path


def test_blob_store_dir_falls_back_when_managed_target_is_file(monkeypatch, tmp_path: Path) -> None:
    from core import data_paths as data_paths_mod
    from core.data_paths import clear_data_path_cache
    from settings.all import Settings

    configured = tmp_path / "blob_store"
    configured.write_text("not a directory", encoding="utf-8")
    fallback_root = tmp_path / "fallback"

    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(fallback_root))
    monkeypatch.setattr(data_paths_mod, "running_from_project_repo", lambda: False)
    monkeypatch.setattr(data_paths_mod, "_is_path_under", lambda _path, _prefix: True)
    clear_data_path_cache()

    try:
        settings = Settings(_env_file=None, BLOB_STORE_DIR=str(configured))  # type: ignore[call-arg]
        assert settings.BLOB_STORE_DIR == str(fallback_root / "blob_store")
    finally:
        clear_data_path_cache()
