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


def test_collect_explicit_python_paths_allows_repo_under_worktrees_dir(tmp_path, monkeypatch) -> None:
    repo_root = tmp_path / "project" / ".worktrees" / "feature"
    target_file = repo_root / "services" / "dashboard" / "usecases.py"
    _write(target_file)

    monkeypatch.setattr(check_modularity, "REPO_ROOT", repo_root)

    paths = check_modularity._collect_explicit_python_paths(["services/dashboard/usecases.py"])

    assert paths == [target_file.resolve()]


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


def test_tmdb_search_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "integrations/tmdb_match/search.py"]) == 0


def test_bootstrap_http_errors_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "bootstrap/http_errors.py"]) == 0


def test_core_recovery_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/exceptions/recovery.py"]) == 0


def test_core_http_exception_handler_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/http/exception_handler.py"]) == 0


def test_crawler_delivery_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "crawler/queue/delivery.py"]) == 0


def test_forward_sub_cache_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "forward_bridge/sub_cache.py"]) == 0


def test_services_runtime_usecases_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/runtime/usecases.py"]) == 0


def test_tg_parse_urls_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/parse_urls.py"]) == 0


def test_crawler_data_plane_paths_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "crawler/config.py", "crawler/pipeline/run_job.py", "crawler/subscriptions/loop.py"]) == 0


def test_tg_crawler_handlers_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/crawler/handlers.py"]) == 0


def test_tg_type_hub_usecase_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/type_hub/type_hub_usecase.py"]) == 0


def test_tg_hdhive_callbacks_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/hdhive/callbacks.py"]) == 0


def test_admin_hdhive_routes_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "admin/routes_hdhive.py"]) == 0


def test_bootstrap_request_logging_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "bootstrap/request_logging.py"]) == 0


def test_core_cache_poster_evict_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/cache/poster_cache_evict.py"]) == 0


def test_core_db_sync_pool_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/db/sync_pool.py"]) == 0


def test_core_env_dump_paths_pass_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/fs.py", "core/storage/fs.py"]) == 0


def test_core_plugins_loader_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/plugins/loader.py"]) == 0


def test_core_storage_env_store_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "core/storage/env_store.py"]) == 0


def test_crawler_scheduler_cron_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "crawler/scheduler/cron.py"]) == 0


def test_crawler_utils_torrent_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "crawler/utils/torrent.py"]) == 0


def test_domain_share115_url_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "domain/share115/url.py"]) == 0


def test_domain_tmdb_norm_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "domain/tmdb_match/norm.py"]) == 0


def test_domain_tmdb_scoring_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "domain/tmdb_match/scoring.py"]) == 0


def test_tg_dispatch_audit_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/dispatch_audit.py"]) == 0


def test_services_dedup_quality_scorer_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/dedup/core/quality_scorer.py"]) == 0


def test_web_access_policies_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "web_access/policies.py"]) == 0


def test_tg_dispatch_text_enrichment_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/dispatch_text_enrichment.py"]) == 0


def test_notifier_zh_cn_av_template_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/templates/zh_cn_av.py"]) == 0


def test_notifier_zh_cn_movie_template_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/templates/zh_cn_movie.py"]) == 0


def test_notifier_zh_cn_series_template_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/templates/zh_cn_series.py"]) == 0


def test_notifier_utils_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/utils.py"]) == 0


def test_notifier_composite_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/notifiers/composite.py"]) == 0


def test_tg_parser_commands_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/common/parser_commands.py"]) == 0


def test_notifier_metadata_emby_meta_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/metadata/emby_meta.py"]) == 0


def test_notifier_metadata_av_nfo_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/metadata/av_nfo.py"]) == 0


def test_notifier_metadata_mediainfo_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/metadata/mediainfo.py"]) == 0


def test_notifier_metadata_tmdb_client_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "notifier/metadata/tmdb_client.py"]) == 0


def test_settings_parsers_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "settings/parsers.py"]) == 0


def test_integrations_tmdb_gateway_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "integrations/tmdb_gateway.py"]) == 0


def test_integrations_tmdb_alias_enrichment_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "integrations/tmdb_match/alias_enrichment.py"]) == 0


def test_integrations_tmdb_autopick_logic_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "integrations/tmdb_match/autopick_logic.py"]) == 0


def test_integrations_tmdb_external_id_recall_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "integrations/tmdb_match/external_id_recall.py"]) == 0


def test_integrations_tmdb_guess_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "integrations/tmdb_match/tmdb_guess.py"]) == 0


def test_services_pages_dashboard_providers_emby_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/pages/dashboard/providers_emby.py"]) == 0


def test_services_pages_dashboard_discovery_loader_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/pages/dashboard_discovery_loader.py"]) == 0


def test_services_pages_dashboard_service_loader_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/pages/dashboard_service_loader.py"]) == 0


def test_services_pages_dashboard_watch_loader_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/pages/dashboard_watch_loader.py"]) == 0


def test_services_pages_usecases_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/pages/usecases.py"]) == 0


def test_services_dashboard_usecases_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/dashboard/usecases.py"]) == 0


def test_services_dedup_cloud115_ops_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/dedup/integrations/cloud115_ops.py"]) == 0


def test_services_dedup_batch_ops_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/dedup/services/batch_ops.py"]) == 0


def test_services_mediahelp_usecases_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/mediahelp/usecases.py"]) == 0


def test_services_settings_usecases_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "services/settings/usecases.py"]) == 0


def test_tg_command_router_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/command_router.py"]) == 0


def test_tg_dispatch_callback_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/dispatch_callback.py"]) == 0


def test_tg_handlers_cloud115_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/handlers_cloud115.py"]) == 0


def test_tg_handlers_share_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/app/handlers_share.py"]) == 0


def test_tg_features_account_handlers_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/account/handlers.py"]) == 0


def test_tg_features_hdhive_handlers_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/hdhive/handlers.py"]) == 0


def test_tg_features_hdhive_views_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/hdhive/views.py"]) == 0


def test_tg_features_mediahelp_handlers_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "tg_bot/features/mediahelp/handlers.py"]) == 0


def test_forward_bridge_endpoints_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "forward_bridge/endpoints.py"]) == 0


def test_forward_bridge_mh_api_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "forward_bridge/mh_api.py"]) == 0


def test_forward_bridge_routes_subscription_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "forward_bridge/routes_subscription.py"]) == 0


def test_forward_bridge_seasons_path_passes_strict_modularity_gate() -> None:
    assert check_modularity.main(["--paths", "forward_bridge/seasons.py"]) == 0
