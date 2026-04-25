from __future__ import annotations

import tools.guardrail_targets as guardrail_targets


def test_run_pre_commit_modularity_skips_non_hotspot_paths(monkeypatch) -> None:
    monkeypatch.setattr(
        guardrail_targets,
        "run_strict_modularity",
        lambda: (_ for _ in ()).throw(AssertionError("strict modularity should not run")),
    )

    assert guardrail_targets.run_pre_commit_modularity(["tests/unit/test_guardrail_targets.py"]) == 0


def test_run_pre_commit_modularity_runs_for_hotspot_paths(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_strict_modularity() -> int:
        calls.append("strict")
        return 7

    monkeypatch.setattr(guardrail_targets, "run_strict_modularity", fake_run_strict_modularity)

    assert guardrail_targets.run_pre_commit_modularity(["services/crawler/usecases.py"]) == 7
    assert calls == ["strict"]


def test_run_pre_commit_modularity_runs_for_empty_path_list(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_strict_modularity() -> int:
        calls.append("strict")
        return 5

    monkeypatch.setattr(guardrail_targets, "run_strict_modularity", fake_run_strict_modularity)

    assert guardrail_targets.run_pre_commit_modularity([]) == 5
    assert calls == ["strict"]


def test_guardrail_targets_main_dispatches_check_modularity(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_strict_modularity() -> int:
        calls.append("strict")
        return 3

    monkeypatch.setattr(guardrail_targets, "run_strict_modularity", fake_run_strict_modularity)

    assert guardrail_targets.main(["check-modularity"]) == 3
    assert calls == ["strict"]


def test_guardrail_targets_main_dispatches_pre_commit_check_modularity(monkeypatch) -> None:
    seen: list[list[str]] = []

    def fake_run_pre_commit_modularity(paths: list[str]) -> int:
        seen.append(paths)
        return 4

    monkeypatch.setattr(guardrail_targets, "run_pre_commit_modularity", fake_run_pre_commit_modularity)

    assert guardrail_targets.main(["pre-commit-check-modularity", "notifier/worker.py", "tests/unit/test_guardrail_targets.py"]) == 4
    assert seen == [["notifier/worker.py", "tests/unit/test_guardrail_targets.py"]]


def test_r1_tg_entry_owner_write_set_is_locked_in_guardrail_targets() -> None:
    assert guardrail_targets.R1_TG_ENTRY_OWNER_WRITE_SET == (
        "tg_bot/app/router.py",
        "tg_bot/app/dispatcher.py",
        "tg_bot/app/dispatch_message.py",
        "tg_bot/app/feature_registry.py",
        "tg_bot/app/url_handler_registry.py",
        "tg_bot/common/parser.py",
        "tg_bot/features/share/service.py",
        "tg_bot/features/share/callback_compat.py",
    )


def test_r1_tg_entry_excluded_paths_are_locked_in_guardrail_targets() -> None:
    assert guardrail_targets.R1_TG_ENTRY_EXCLUDED_PATHS == (
        "tg_bot/features/cloud115/__init__.py",
        "tg_bot/features/cloud115/service.py",
        "tg_bot/features/cloud115/offline_file_confirm.py",
        "tg_bot/app/parse_urls.py",
        "tg_bot/common/parser_share.py",
        "tg_bot/features/share/callbacks.py",
    )
