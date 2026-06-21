from __future__ import annotations

from pathlib import Path


def test_data_fallback_root_change_affects_cached_resolution(monkeypatch, tmp_path: Path) -> None:
    from core import data_paths as data_paths_mod
    from core.data_paths import clear_data_path_cache, resolve_file_with_data_fallback

    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    monkeypatch.setattr(data_paths_mod, "running_from_project_repo", lambda: True)
    clear_data_path_cache()

    try:
        monkeypatch.setenv("DATA_FALLBACK_ROOT", str(first_root))
        first, first_used_fallback = resolve_file_with_data_fallback("/data/blob_store", fallback_name="blob_store")

        monkeypatch.setenv("DATA_FALLBACK_ROOT", str(second_root))
        second, second_used_fallback = resolve_file_with_data_fallback("/data/blob_store", fallback_name="blob_store")

        assert first_used_fallback is True
        assert second_used_fallback is True
        assert first == first_root / "blob_store"
        assert second == second_root / "blob_store"
    finally:
        clear_data_path_cache()
