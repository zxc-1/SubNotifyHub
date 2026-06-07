# crawler-service-stop-drain TDD Evidence

- Behavior: `CrawlerService.stop()` should cancel and await its background loop tasks before closing the crawler DB pool and shared services.
- RED test: `tests/unit/crawler/test_plan_store_keywords.py::test_crawler_service_stop_waits_for_background_tasks_before_closing_pool`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_plan_store_keywords.py::test_crawler_service_stop_waits_for_background_tasks_before_closing_pool`
- RED failure: `task.cancelled()` was false and pytest reported the background task was destroyed while still pending.
- Implementation files: `crawler/service.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_plan_store_keywords.py::test_crawler_service_stop_waits_for_background_tasks_before_closing_pool`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_plan_store_keywords.py`; `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache crawler/service.py tests/unit/crawler/test_plan_store_keywords.py`
