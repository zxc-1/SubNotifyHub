from __future__ import annotations

import subprocess
from pathlib import Path

import tools.check_modularity as check_modularity


def _write(path: Path, text: str = "pass\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _completed(cmd: list[str], *, returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)


def test_changed_python_files_uses_worktree_diff_when_base_revision_is_unavailable(tmp_path, monkeypatch) -> None:
    target = tmp_path / "admin" / "routes_hotlist.py"
    _write(target)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(check_modularity, "_git_available", lambda: True)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)

    def fake_run(cmd: list[str], *, cwd: Path = tmp_path) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["git", "rev-parse", "HEAD~1"]:
            return _completed(cmd, returncode=128, stderr="fatal: ambiguous argument 'HEAD~1'")
        if cmd[:4] == ["git", "diff", "--name-only", "--diff-filter=AMCR"]:
            return _completed(cmd, stdout="admin/routes_hotlist.py\n")
        if cmd[:5] == ["git", "diff", "--name-only", "--cached", "--diff-filter=AMCR"]:
            return _completed(cmd, stdout="")
        if cmd[:4] == ["git", "ls-files", "--others", "--exclude-standard"]:
            return _completed(cmd, stdout="")
        if cmd[:2] == ["git", "ls-files"]:
            return _completed(cmd, stdout="admin/routes_hotlist.py\ncore/plugin_loader.py\n")
        raise AssertionError(f"Unexpected command: {cmd!r}")

    monkeypatch.setattr(check_modularity, "_run", fake_run)

    changed = check_modularity._changed_python_files()

    assert changed == [target.resolve()]


def test_changed_python_files_includes_untracked_python_files_before_fallback(tmp_path, monkeypatch) -> None:
    target = tmp_path / "tests" / "unit" / "tools" / "test_new_guardrail.py"
    _write(target)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(check_modularity, "_git_available", lambda: True)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)

    def fake_run(cmd: list[str], *, cwd: Path = tmp_path) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["git", "rev-parse", "HEAD~1"]:
            return _completed(cmd, returncode=128, stderr="fatal: ambiguous argument 'HEAD~1'")
        if cmd[:4] == ["git", "diff", "--name-only", "--diff-filter=AMCR"]:
            return _completed(cmd, stdout="")
        if cmd[:5] == ["git", "diff", "--name-only", "--cached", "--diff-filter=AMCR"]:
            return _completed(cmd, stdout="")
        if cmd[:4] == ["git", "ls-files", "--others", "--exclude-standard"]:
            return _completed(cmd, stdout="tests/unit/tools/test_new_guardrail.py\nREADME.md\n")
        if cmd[:2] == ["git", "ls-files"]:
            return _completed(cmd, stdout="pyproject.toml\nREADME.md\n")
        raise AssertionError(f"Unexpected command: {cmd!r}")

    monkeypatch.setattr(check_modularity, "_run", fake_run)

    changed = check_modularity._changed_python_files()

    assert changed == [target.resolve()]


def test_main_does_not_scan_fallback_paths_when_git_repo_has_no_detectable_python_changes(monkeypatch) -> None:
    monkeypatch.setattr(check_modularity, "_git_available", lambda: True)
    monkeypatch.setattr(check_modularity, "_changed_python_files", lambda: [])
    monkeypatch.setattr(
        check_modularity,
        "_fallback_paths",
        lambda: (_ for _ in ()).throw(AssertionError("fallback should not be used for git worktrees")),
    )

    assert check_modularity.main() == 0


def test_changed_python_files_can_force_include_untracked_when_git_snapshot_is_suspicious(tmp_path, monkeypatch) -> None:
    target = tmp_path / "services" / "new_hotspot.py"
    _write(target)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(check_modularity, "_git_available", lambda: True)
    monkeypatch.setattr(check_modularity, "MAX_UNTRACKED_FILES", 0)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    monkeypatch.setenv("MODULARITY_INCLUDE_UNTRACKED", "1")

    def fake_run(cmd: list[str], *, cwd: Path = tmp_path) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["git", "rev-parse", "HEAD~1"]:
            return _completed(cmd, returncode=128, stderr="fatal: ambiguous argument 'HEAD~1'")
        if cmd[:4] == ["git", "diff", "--name-only", "--diff-filter=AMCR"]:
            return _completed(cmd, stdout="")
        if cmd[:5] == ["git", "diff", "--name-only", "--cached", "--diff-filter=AMCR"]:
            return _completed(cmd, stdout="")
        if cmd[:4] == ["git", "ls-files", "--others", "--exclude-standard"]:
            return _completed(cmd, stdout="services/new_hotspot.py\nREADME.md\n")
        if cmd[:2] == ["git", "ls-files"]:
            return _completed(cmd, stdout="pyproject.toml\n")
        raise AssertionError(f"Unexpected command: {cmd!r}")

    monkeypatch.setattr(check_modularity, "_run", fake_run)

    changed = check_modularity._changed_python_files()

    assert changed == [target.resolve()]


def test_collect_explicit_python_paths_recurses_directories_and_deduplicates(tmp_path, monkeypatch) -> None:
    target_dir = tmp_path / "tg_bot" / "features" / "share"
    nested_file = target_dir / "nested" / "callbacks.py"
    direct_file = tmp_path / "web_access" / "executors" / "stealth_backends" / "cloak_backend.py"
    ignored_file = target_dir / "README.md"

    _write(nested_file)
    _write(direct_file)
    _write(ignored_file, "# docs\n")

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)

    paths = check_modularity._collect_explicit_python_paths(
        [
            Path("tg_bot/features/share"),
            Path("web_access/executors/stealth_backends/cloak_backend.py"),
            Path("tg_bot/features/share/nested/callbacks.py"),
        ]
    )

    assert paths == [nested_file.resolve(), direct_file.resolve()]


def test_main_uses_explicit_paths_without_git_discovery(tmp_path, monkeypatch) -> None:
    target_dir = tmp_path / "notifier" / "service"
    target_file = target_dir / "dispatch.py"
    _write(target_file)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        check_modularity,
        "_changed_python_files",
        lambda: (_ for _ in ()).throw(AssertionError("git discovery should be skipped when --paths is provided")),
    )

    captured: list[Path] = []

    def fake_check_sizes(paths: list[Path]) -> list[str]:
        captured.extend(paths)
        return []

    monkeypatch.setattr(check_modularity, "_check_sizes", fake_check_sizes)
    monkeypatch.setattr(check_modularity, "_check_complexity_with_ruff", lambda paths: (0, ""))

    assert check_modularity.main(["--paths", "notifier/service"]) == 0
    assert captured == [target_file.resolve()]


def test_main_downgrades_repo_root_explicit_path_to_changed_file_discovery(tmp_path, monkeypatch) -> None:
    historical_file = tmp_path / "legacy" / "historical_debt.py"
    changed_file = tmp_path / "tools" / "check_modularity.py"
    _write(historical_file)
    _write(changed_file)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("MODULARITY_ALLOW_REPO_WIDE_PATHS", raising=False)

    changed = [changed_file.resolve()]
    monkeypatch.setattr(check_modularity, "_changed_python_files", lambda: changed)

    captured: list[Path] = []

    def fake_check_sizes(paths: list[Path]) -> list[str]:
        captured.extend(paths)
        return []

    monkeypatch.setattr(check_modularity, "_check_sizes", fake_check_sizes)
    monkeypatch.setattr(check_modularity, "_check_complexity_with_ruff", lambda paths: (0, ""))

    assert check_modularity.main(["--paths", "."]) == 0
    assert captured == changed
    assert historical_file.resolve() not in captured


def test_main_downgrades_repo_wide_explicit_file_snapshot_to_changed_file_discovery(tmp_path, monkeypatch) -> None:
    historical_file = tmp_path / "legacy" / "historical_debt.py"
    changed_file = tmp_path / "feature" / "changed.py"
    _write(historical_file)
    _write(changed_file)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("MODULARITY_ALLOW_REPO_WIDE_PATHS", raising=False)
    monkeypatch.setattr(check_modularity, "_tracked_python_files", lambda: [historical_file.resolve(), changed_file.resolve()])
    monkeypatch.setattr(check_modularity, "_changed_python_files", lambda: [changed_file.resolve()])

    captured: list[Path] = []

    def fake_check_sizes(paths: list[Path]) -> list[str]:
        captured.extend(paths)
        return []

    monkeypatch.setattr(check_modularity, "_check_sizes", fake_check_sizes)
    monkeypatch.setattr(check_modularity, "_check_complexity_with_ruff", lambda paths: (0, ""))

    assert check_modularity.main(["--paths", "legacy/historical_debt.py", "feature/changed.py"]) == 0
    assert captured == [changed_file.resolve()]


def test_main_can_force_repo_wide_explicit_file_snapshot_scan(tmp_path, monkeypatch) -> None:
    first_file = tmp_path / "legacy" / "historical_debt.py"
    second_file = tmp_path / "feature" / "changed.py"
    _write(first_file)
    _write(second_file)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("MODULARITY_ALLOW_REPO_WIDE_PATHS", "1")
    monkeypatch.setattr(check_modularity, "_tracked_python_files", lambda: [first_file.resolve(), second_file.resolve()])
    monkeypatch.setattr(
        check_modularity,
        "_changed_python_files",
        lambda: (_ for _ in ()).throw(AssertionError("forced repo-wide scan should not use changed-file discovery")),
    )

    captured: list[Path] = []

    def fake_check_sizes(paths: list[Path]) -> list[str]:
        captured.extend(paths)
        return []

    monkeypatch.setattr(check_modularity, "_check_sizes", fake_check_sizes)
    monkeypatch.setattr(check_modularity, "_check_complexity_with_ruff", lambda paths: (0, ""))

    assert check_modularity.main(["--paths", "legacy/historical_debt.py", "feature/changed.py"]) == 0
    assert captured == [first_file.resolve(), second_file.resolve()]


def test_collect_explicit_python_paths_skips_local_generated_directories(tmp_path, monkeypatch) -> None:
    tracked_file = tmp_path / "tools" / "check_modularity.py"
    tmp_file = tmp_path / ".tmp" / "historical_debt.py"
    worktree_file = tmp_path / ".worktrees" / "old_branch" / "historical_debt.py"
    _write(tracked_file)
    _write(tmp_file)
    _write(worktree_file)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", tmp_path)

    assert check_modularity._collect_explicit_python_paths(["."]) == [tracked_file.resolve()]


def test_cloud115_hotspot_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/cloud115"]) == 0


def test_douban_hotlist_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "douban_hotlist"]) == 0


def test_crawler_data_plane_paths_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "crawler/config.py", "crawler/pipeline/run_job.py", "crawler/subscriptions/loop.py"]) == 0
