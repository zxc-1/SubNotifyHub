# backend-hardening-loop-local TDD Evidence

## Webhook config availability

- Behavior: CD2 webhook must reject callbacks with 503 when crawler config cannot be loaded, instead of parsing the body after auth config is unavailable.
- RED test: `tests/unit/test_cd2_webhook_pr4.py::test_parse_cd2_webhook_rejects_when_config_cannot_load`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cd2_webhook_pr4.py::test_parse_cd2_webhook_rejects_when_config_cannot_load`
- RED failure: expected status `503`, got `400` after the code skipped auth config failure and parsed the request body.
- Implementation files: `api/webhook.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cd2_webhook_pr4.py::test_parse_cd2_webhook_rejects_when_config_cannot_load`
- Broader verification: included in the backend focused aggregate command below.

## Admin config and task registry guards

- Behavior: admin config webhook status should report `WEBHOOK_TRUST_PROXY_HEADERS`; unified config save should stop when the old env snapshot cannot be loaded; closed `TaskRegistry` should close rejected coroutine objects.
- RED test: `tests/unit/test_admin_config_test_endpoints.py::test_config_test_webhook_reports_secure_state`, `tests/unit/test_admin_config_usecases_pr4.py::test_save_unified_config_stops_when_env_snapshot_cannot_load`, `tests/unit/test_task_registry.py::test_task_registry_closes_coroutine_when_rejecting_after_shutdown`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_admin_config_test_endpoints.py tests/unit/test_admin_config_usecases_pr4.py::test_save_unified_config_stops_when_env_snapshot_cannot_load tests/unit/test_task_registry.py::test_task_registry_closes_coroutine_when_rejecting_after_shutdown`
- RED failure: `trust_proxy` stayed false, env snapshot load failure still saved config, and a rejected coroutine emitted `was never awaited`.
- Implementation files: `admin/routes_config.py`, `services/admin_config/usecases.py`, `core/task_registry.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_admin_config_test_endpoints.py tests/unit/test_admin_config_usecases_pr4.py::test_save_unified_config_stops_when_env_snapshot_cannot_load tests/unit/test_task_registry.py::test_task_registry_closes_coroutine_when_rejecting_after_shutdown`
- Broader verification: included in the backend focused aggregate command below.

## Loop-local async primitives

- Behavior: async locks/events/semaphores used by runtime singletons must not be reused across event loops after prior loop waiters bind them.
- RED test: `tests/unit/test_settings_runtime_split.py::test_settings_bus_wait_events_are_event_loop_local`, `tests/unit/test_loop_local_async_primitives.py`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_settings_runtime_split.py::test_settings_bus_wait_events_are_event_loop_local tests/unit/test_loop_local_async_primitives.py`
- RED failure: event/lock/semaphore objects were bound to the previous loop or missing loop-local accessors; cross-loop calls raised `RuntimeError` or reused locked primitives.
- Implementation files: `settings/runtime_reload.py`, `crawler/fetchers/http_client.py`, `application/usecases/share_resolver/snapshot_support.py`, `crawler/runtime.py`, `web_access/sessions.py`, `forward_bridge/state.py`, `integrations/tmdb_match/alias_enrichment.py`, `services/crawler/runtime_bootstrap.py`, `crawler/utils/circuit_breaker.py`, `crawler/utils/host_rate_limiter.py`, `services/dedup/stores/task_store.py`, `services/dedup/services/scheduler.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_settings_runtime_split.py::test_settings_bus_wait_events_are_event_loop_local tests/unit/test_loop_local_async_primitives.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_admin_config_test_endpoints.py tests/unit/test_admin_config_usecases_pr4.py::test_save_unified_config_stops_when_env_snapshot_cannot_load tests/unit/test_cd2_webhook_pr4.py::test_parse_cd2_webhook_rejects_when_config_cannot_load tests/unit/test_settings_runtime_split.py::test_settings_bus_wait_events_are_event_loop_local tests/unit/test_task_registry.py::test_task_registry_closes_coroutine_when_rejecting_after_shutdown tests/unit/test_loop_local_async_primitives.py`
