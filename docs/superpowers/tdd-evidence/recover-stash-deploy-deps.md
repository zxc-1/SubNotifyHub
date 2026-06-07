# recover-stash-deploy-deps TDD Evidence

- Behavior: runtime 直接依赖必须完整出现在 `requirements/requirements.lock`，Docker 镜像使用锁定依赖构建。
- RED test: `tests/unit/tools/test_requirements_lock.py::test_runtime_requirements_are_present_in_lock_file`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/tools/test_requirements_lock.py::test_runtime_requirements_are_present_in_lock_file`
- RED failure: `requirements.lock` 缺少 `pillow`、`opencc-python-reimplemented`、`beautifulsoup4`、`sse-starlette`、`python-clouddrive2`。
- Implementation files: `Dockerfile`, `docker-compose.yaml`, `docker-entrypoint.sh`, `requirements/requirements.txt`, `requirements/requirements.lock`, `requirements/requirements-dev.lock`, `requirements/requirements-dev.nop115.txt`, `tests/unit/tools/test_requirements_lock.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/tools/test_requirements_lock.py`
- Broader verification: `rg -n "requirements-dev\\.nop115|nop115" . || true`; `sh -n docker-entrypoint.sh`; `docker compose -f docker-compose.yaml config`; `/Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pip install --dry-run -r requirements/requirements.lock`; `npm run clean`; pre-commit hooks on commit。
