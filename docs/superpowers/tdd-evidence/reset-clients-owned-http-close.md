# reset-clients-owned-http-close TDD Evidence

- Behavior: `bootstrap.reset_clients()` 在 Emby 回退到自建 `httpx.AsyncClient` 时，必须关闭该 owned fallback client，避免生命周期泄漏。
- RED test: `tests/unit/test_dedup_factory_lifecycle.py::test_reset_clients_closes_emby_owned_fallback_http_client`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_factory_lifecycle.py -k owned_fallback_http_client`
- RED failure: `assert False is True`，`bootstrap.reset_clients()` 后 fallback `httpx.AsyncClient.closed` 仍为 `False`。
- Implementation files: `services/dedup/client_registry.py`, `services/dedup/emby_gateway.py`, `tests/unit/test_dedup_factory_lifecycle.py`, `tools/baselines/broad_exception_paths.txt`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_factory_lifecycle.py -k owned_fallback_http_client`
- Broader verification: `npm run test:clean -- tests/unit/test_dedup_factory_lifecycle.py`; `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py -k broad_exception_scan_matches_committed_baseline`
