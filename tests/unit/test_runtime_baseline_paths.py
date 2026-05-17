from __future__ import annotations

import scripts.runtime_baseline as mod


def test_default_report_path_defaults_to_debug_baseline_dir(monkeypatch) -> None:
    monkeypatch.delenv("DEBUG_BASELINE_DIR", raising=False)
    path = mod.default_report_path()
    assert "var/debug/baseline/runtime-single-container-all-" in str(path)


def test_runtime_media_dir_defaults_under_debug_root(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(mod, "PROJECT_ROOT", tmp_path)
    compose_path = tmp_path / "docker-compose.yaml"
    compose_path.write_text(
        "services:\n  subnotifyhub:\n    environment: {}\n    volumes: []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "SOURCE_COMPOSE_FILE", compose_path)
    _, metadata = mod.build_runtime_compose("demo")
    assert str(metadata["media_mount"]).endswith("var/debug/baseline/runtime-baseline-media")
