# force-mode-cache-key TDD Evidence

- Behavior: `PageGateway` 快照缓存必须按 `force_mode` 隔离，避免 HTTP 与 STEALTH 强制模式复用同一缓存结果。
- RED test: `tests/unit/web_access/test_gateway.py::test_gateway_cache_key_separates_force_mode`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_gateway.py -k force_mode`
- RED failure: `AssertionError: assert 'http' == 'stealth'`，第二次 `force_mode=STEALTH_MODE` 命中了第一次 HTTP 快照缓存。
- Implementation files: `web_access/cache.py`, `tests/unit/web_access/test_gateway.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_gateway.py -k force_mode`
- Broader verification: `npm run test:clean -- tests/unit/web_access/test_gateway.py`
