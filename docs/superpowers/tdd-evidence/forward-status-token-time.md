# forward-status-token-time TDD Evidence

- Behavior: `ForwardUsecase.get_status()` 在 token 已连接且 `get_token_expiry()` 返回数值型签发时间戳时，不应把该值当成真实 expiry 导致 `bridge_ok` 误判为 false。
- RED test: `tests/unit/test_forward_usecase_status.py::test_get_status_keeps_bridge_ok_when_token_is_connected_and_timestamp_is_issue_time`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_forward_usecase_status.py`
- RED failure: `assert False is True`，`ForwardStatus.bridge_ok` 把数值型 issue timestamp 当成 expiry 比较后变为 false。
- Implementation files: `services/forward/usecases.py`, `tests/unit/test_forward_usecase_status.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_forward_usecase_status.py`
- Broader verification: `npm run test:clean -- tests/unit/test_forward_usecase_status.py tests/unit/test_forward_bridge_enable_flag.py`
