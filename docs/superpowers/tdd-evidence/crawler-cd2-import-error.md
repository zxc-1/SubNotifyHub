# crawler-cd2-import-error TDD Evidence

- Behavior: crawler CD2 test endpoint should map `integrations.cd2_client` import failures to a structured `CD2_TEST_FAILED` response instead of leaking `UnboundLocalError`.
- RED test: `tests/unit/test_crawler_run_handlers_cd2.py::test_test_cd2_maps_cd2_module_import_failure_to_test_failed`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py::test_test_cd2_maps_cd2_module_import_failure_to_test_failed`
- RED failure: import failure raised `UnboundLocalError` because `Cd2Error` was referenced before assignment.
- Implementation files: `services/crawler/run_handlers.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py::test_test_cd2_maps_cd2_module_import_failure_to_test_failed`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py`; `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/crawler/run_handlers.py tests/unit/test_crawler_run_handlers_cd2.py`
