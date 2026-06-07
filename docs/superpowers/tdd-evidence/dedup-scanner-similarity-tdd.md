# dedup-scanner-similarity-tdd TDD Evidence

- Behavior: scanner grouping should group remaining files with the same normalized movie title as `similarity` after sha1/media_id grouping, while not grouping different years, different episodes, or codec-only matches.
- RED test: `tests/unit/test_dedup_scanner_similarity_grouping.py::test_group_duplicates_groups_remaining_files_by_similarity_name`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scanner_similarity_grouping.py`
- RED failure: `assert len(groups) == 1` failed because current implementation returned `[]`.
- Implementation files: `services/dedup/services/scanner_grouping.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scanner_similarity_grouping.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scanner_similarity_grouping.py` in aggregate PR branch.
