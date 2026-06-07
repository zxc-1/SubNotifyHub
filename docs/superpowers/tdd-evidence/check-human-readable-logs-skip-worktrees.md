# check-human-readable-logs-skip-worktrees TDD Evidence

- Behavior: `tools.check_human_readable_logs` must ignore Python files under `.worktrees/` so stale linked worktrees do not fail the active branch pre-commit check.
- RED test: `tests/unit/tools/test_check_human_readable_logs.py::test_check_human_readable_logs_skips_worktree_directories`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tools/test_check_human_readable_logs.py::test_check_human_readable_logs_skips_worktree_directories`
- RED failure: `assert 2 == 0`; checker reported `detail+exc_info call-site must be codemodded` for `.worktrees/old-branch/app/handler.py`.
- Implementation files: `tools/check_human_readable_logs.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tools/test_check_human_readable_logs.py::test_check_human_readable_logs_skips_worktree_directories` (`1 passed`)
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_human_readable_logs_static.py tests/unit/tools/test_check_human_readable_logs.py` (`3 passed`); `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache tools/check_human_readable_logs.py tests/unit/tools/test_check_human_readable_logs.py` (`All checks passed!`).
