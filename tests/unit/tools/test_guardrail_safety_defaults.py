from __future__ import annotations

import json
from pathlib import Path


def test_check_config_access_reads_canonical_settings_keys() -> None:
    from tools import check_config_access

    keys = check_config_access._settings_keys()

    assert len(keys) > 20
    assert "APP_ROLE" in keys
    assert "TG_BOT_TOKEN" in keys


def test_replay_deadletter_defaults_to_preview_without_http_client(tmp_path: Path, monkeypatch) -> None:
    from tools import replay_deadletter

    deadletter = tmp_path / "notify_deadletter.jsonl"
    deadletter.write_text(
        json.dumps({"reason": "unit", "trace_id": "t1", "ts": 1, "payload": {"Event": "library.new"}}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    def _unexpected_client(*_args, **_kwargs):
        raise AssertionError("preview mode must not create an HTTP client")

    monkeypatch.setattr(replay_deadletter.httpx, "Client", _unexpected_client)

    assert replay_deadletter.main(["--file", str(deadletter)]) == 0


def test_check_tree_clean_fix_keeps_patch_recovery_files(tmp_path: Path) -> None:
    from tools import check_tree_clean

    orig = tmp_path / "conflict.py.orig"
    rej = tmp_path / "conflict.py.rej"
    pyc = tmp_path / "module.pyc"
    orig.write_text("backup\n", encoding="utf-8")
    rej.write_text("reject\n", encoding="utf-8")
    pyc.write_bytes(b"cache")

    check_tree_clean.clean_transients(tmp_path)

    assert orig.exists()
    assert rej.exists()
    assert not pyc.exists()


def test_check_tree_clean_fix_removes_frontend_and_local_generated_artifacts(tmp_path: Path) -> None:
    from tools import check_tree_clean

    generated_dirs = [
        tmp_path / "frontend" / "dist",
        tmp_path / "frontend" / "coverage",
        tmp_path / "frontend" / "test-results",
        tmp_path / "frontend" / "playwright-report",
        tmp_path / ".tmp",
        tmp_path / ".playwright-mcp",
        tmp_path / "artifacts" / "local-ci",
    ]
    for directory in generated_dirs:
        directory.mkdir(parents=True)
        (directory / "generated.txt").write_text("generated\n", encoding="utf-8")
    junit = tmp_path / "artifacts" / "junit-unit-local.xml"
    junit.parent.mkdir(parents=True, exist_ok=True)
    junit.write_text("<testsuite />\n", encoding="utf-8")
    keep = tmp_path / "artifacts" / "manual-note.txt"
    keep.write_text("keep\n", encoding="utf-8")

    check_tree_clean.clean_transients(tmp_path)

    for directory in generated_dirs:
        assert not directory.exists()
    assert not junit.exists()
    assert keep.exists()


def test_fix_swallowed_exceptions_defaults_to_dry_run(tmp_path: Path) -> None:
    from tools import fix_swallowed_exceptions

    target = tmp_path / "sample.py"
    original = 'logger.exception("Swallowed exception in unit")\n'
    target.write_text(original, encoding="utf-8")

    assert fix_swallowed_exceptions.main(["--paths", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == original


def test_fix_swallowed_exceptions_apply_requires_explicit_paths() -> None:
    from tools import fix_swallowed_exceptions

    assert fix_swallowed_exceptions.main(["--apply"]) == 2
