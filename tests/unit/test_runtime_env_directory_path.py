from __future__ import annotations

from pathlib import Path


def test_poster_cache_dir_falls_back_when_managed_target_is_file(monkeypatch, tmp_path: Path) -> None:
    from core import runtime_env as runtime_env_mod
    from core.runtime_env import get_poster_cache_dir

    configured = tmp_path / "poster_cache"
    configured.write_text("not a directory", encoding="utf-8")
    fallback_root = tmp_path / "fallback"

    monkeypatch.setenv("POSTER_CACHE_DIR", str(configured))
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(fallback_root))
    monkeypatch.setattr(runtime_env_mod, "_running_from_project_repo", lambda: False)
    monkeypatch.setattr(runtime_env_mod, "_is_path_under", lambda _path, _prefix: True)

    assert get_poster_cache_dir() == fallback_root / "poster_cache"
