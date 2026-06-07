# backend-code-audit-20260607-v3 TDD Evidence

## cd2-import-failure

- Behavior: CD2 module import failure is reported as `CD2_TEST_FAILED` instead of crashing with `UnboundLocalError`.
- RED test: `tests/unit/test_crawler_run_handlers_cd2.py::test_test_cd2_maps_cd2_module_import_failure_to_test_failed`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py::test_test_cd2_maps_cd2_module_import_failure_to_test_failed`
- RED failure: `UnboundLocalError: cannot access local variable 'Cd2Error'`.
- Implementation files: `services/crawler/run_handlers.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py::test_test_cd2_maps_cd2_module_import_failure_to_test_failed tests/unit/test_crawler_run_handlers_cd2.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/test_api_mediahelp_context_fallback.py tests/unit/test_admin_config_test_endpoints.py tests/unit/test_webhook_security_mediahelp_notify.py tests/unit/test_db_pool_busy_timeout_config.py tests/unit/test_share115_parse.py tests/unit/test_share_resolver_score_field_precedence.py tests/unit/test_telegram_fallback_status_retry.py tests/unit/test_http_retry_helpers.py tests/unit/test_telegram_runtime_url_config.py tests/unit/test_force_mt_keeps_locked_candidate.py tests/unit/test_forward_bridge_user_subscriptions_filter.py tests/unit/test_tg_webhook_startup_role.py tests/unit/test_forward_bridge_sub_cache_multi_uuid.py tests/unit/test_forward_bridge_subscription_status.py tests/unit/test_forward_bridge_subscription_workflow.py`

## netdisk-rapid-stream-route

- Behavior: `/api/netdisk-rapid/tasks/stream` is matched by the static stream route before `/tasks/{task_id}`.
- RED test: `tests/contract/test_netdisk_rapid_admin_api_contract.py::test_tasks_stream_route_is_matched_before_dynamic_task_id`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_admin_api_contract.py::test_tasks_stream_route_is_matched_before_dynamic_task_id`
- RED failure: route endpoint resolved to `get_task`.
- Implementation files: `admin/routes_netdisk_rapid.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_admin_api_contract.py::test_tasks_stream_route_is_matched_before_dynamic_task_id tests/contract/test_netdisk_rapid_admin_api_contract.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## mediahelp-context-fallback

- Behavior: MediaHelp notify falls back to legacy worker when application context raises `TemporaryError`.
- RED test: `tests/unit/test_api_mediahelp_context_fallback.py::test_notify_mediahelp_falls_back_to_legacy_worker_when_app_context_not_ready`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_api_mediahelp_context_fallback.py::test_notify_mediahelp_falls_back_to_legacy_worker_when_app_context_not_ready`
- RED failure: `TemporaryError: Application context not ready` escaped instead of falling back.
- Implementation files: `api/mediahelp.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_api_mediahelp_context_fallback.py::test_notify_mediahelp_falls_back_to_legacy_worker_when_app_context_not_ready`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## admin-config-field-names

- Behavior: config self-check reads `WEBHOOK_TRUST_PROXY_HEADERS` and `NOTIFIER_WORKER_CONCURRENCY` current fields.
- RED test: `tests/unit/test_admin_config_test_endpoints.py::test_config_test_webhook_reports_secure_state`, `tests/unit/test_admin_config_test_endpoints.py::test_config_test_notifier_returns_summary_when_types_valid`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_admin_config_test_endpoints.py::test_config_test_webhook_reports_secure_state tests/unit/test_admin_config_test_endpoints.py::test_config_test_notifier_returns_summary_when_types_valid`
- RED failure: webhook returned `trust_proxy=False`; notifier returned concurrency `0`.
- Implementation files: `admin/routes_config.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_admin_config_test_endpoints.py::test_config_test_webhook_reports_secure_state tests/unit/test_admin_config_test_endpoints.py::test_config_test_webhook_reports_unsecured_state tests/unit/test_admin_config_test_endpoints.py::test_config_test_notifier_returns_summary_when_types_valid tests/unit/test_admin_config_test_endpoints.py::test_config_test_notifier_400_when_types_unknown`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## forward-public-notify-setting

- Behavior: `FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=True` allows MediaHelp notify without `MEDIAHELP_TOKEN`.
- RED test: `tests/unit/test_webhook_security_mediahelp_notify.py::test_verify_mediahelp_notify_allows_forward_public_notify_setting`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_webhook_security_mediahelp_notify.py::test_verify_mediahelp_notify_allows_forward_public_notify_setting`
- RED failure: raised `MEDIAHELP_TOKEN_REQUIRED`.
- Implementation files: `core/webhook_security.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_webhook_security_mediahelp_notify.py::test_verify_mediahelp_notify_allows_forward_public_notify_setting`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## sqlite-busy-timeout-config

- Behavior: sync and async SQLite pools use `settings.timeouts.get_db_busy_timeout_ms()` for `PRAGMA busy_timeout`.
- RED test: `tests/unit/test_db_pool_busy_timeout_config.py::test_sync_pool_uses_db_busy_timeout_setting`, `tests/unit/test_db_pool_busy_timeout_config.py::test_async_pool_uses_db_busy_timeout_setting`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_db_pool_busy_timeout_config.py::test_sync_pool_uses_db_busy_timeout_setting tests/unit/test_db_pool_busy_timeout_config.py::test_async_pool_uses_db_busy_timeout_setting`
- RED failure: `assert 1000 == 4321` and `assert 1000 == 5432`.
- Implementation files: `core/db/sync_pool.py`, `core/db/async_pool.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_db_pool_busy_timeout_config.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## share115-trailing-bracket-note

- Behavior: valid 115 share URL followed by a bracketed title note remains parseable.
- RED test: `tests/unit/test_share115_parse.py::test_parse_share_url_ignores_trailing_bracketed_title`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share115_parse.py::test_parse_share_url_ignores_trailing_bracketed_title`
- RED failure: `AssertionError: assert None == 'abcd'`.
- Implementation files: `domain/share115/url.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share115_parse.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## share-resolver-score-field-precedence

- Behavior: alias boost and episode scoring treat `_fused_score` as authoritative when present, including explicit `0.0`.
- RED test: `tests/unit/test_share_resolver_score_field_precedence.py::test_alias_boost_uses_existing_fused_score_before_raw_score`, `tests/unit/test_share_resolver_score_field_precedence.py::test_episode_scoring_treats_zero_fused_score_as_explicit`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_score_field_precedence.py::test_alias_boost_uses_existing_fused_score_before_raw_score tests/unit/test_share_resolver_score_field_precedence.py::test_episode_scoring_treats_zero_fused_score_as_explicit`
- RED failure: `_fused_score` became `0.7` instead of `0.93`; episode total was `0.823` instead of `0.253`.
- Implementation files: `application/usecases/share_resolver/title_alias.py`, `application/usecases/share_resolver/episode_scoring.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_score_field_precedence.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## telegram-fallback-status-retry

- Behavior: local Telegram fallback caller propagates JSON response HTTP status so 429 is retryable.
- RED test: `tests/unit/test_telegram_fallback_status_retry.py::test_local_fallback_status_makes_telegram_429_retryable`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_telegram_fallback_status_retry.py::test_local_fallback_status_makes_telegram_429_retryable`
- RED failure: `Failed: DID NOT RAISE <class 'notifier.errors.RetryableNotifyError'>`.
- Implementation files: `notifier/telegram/telegram_fallback_caller.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_telegram_fallback_status_retry.py`
- Pre-push regression RED: `npm run pr:gate` failed `tests/unit/test_notifier_pipeline_pr6.py::test_local_telegram_fallback_caller_falls_back_to_local_httpx_and_closes_client` and `tests/unit/test_notifier_pipeline_pr6.py::test_local_telegram_fallback_caller_retries_without_parse_mode_when_tg_cannot_parse` because `_status` was attached to successful payloads.
- Regression GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_telegram_fallback_status_retry.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## http-retry-runtime-defaults

- Behavior: HTTP retry default config is resolved at call time, not frozen at module import.
- RED test: `tests/unit/test_http_retry_helpers.py::test_async_request_with_retry_default_config_is_resolved_at_call_time`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_http_retry_helpers.py::test_async_request_with_retry_default_config_is_resolved_at_call_time`
- RED failure: request retried and returned the second response despite runtime config max attempts `1`.
- Implementation files: `core/http/retry.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_http_retry_helpers.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## telegram-runtime-url-config

- Behavior: default Telegram runtime URL builder honors `settings.urls.get_telegram_api_url()`.
- RED test: `tests/unit/test_telegram_runtime_url_config.py::test_default_telegram_runtime_builder_uses_settings_url`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_telegram_runtime_url_config.py::test_default_telegram_runtime_builder_uses_settings_url`
- RED failure: returned hardcoded `https://api.telegram.org/...` instead of configured proxy URL.
- Implementation files: `integrations/telegram_runtime.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_telegram_runtime_url_config.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## force-mt-locked-media-key

- Behavior: forced media-type filtering preserves locked candidates with same `tmdb_id` but different `media_type`.
- RED test: `tests/unit/test_force_mt_keeps_locked_candidate.py::test_force_mt_keeps_locked_candidate_with_same_tmdb_id_but_different_media_type`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_force_mt_keeps_locked_candidate.py::test_force_mt_keeps_locked_candidate_with_same_tmdb_id_but_different_media_type`
- RED failure: locked movie candidate missing from result.
- Implementation files: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_force_mt_keeps_locked_candidate.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## forward-user-subscription-filter

- Behavior: `/api/v1/subscribe/user/{username}` returns only subscriptions owned by that username.
- RED test: `tests/unit/test_forward_bridge_user_subscriptions_filter.py::test_forward_user_subscribe_list_filters_items_by_username`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_user_subscriptions_filter.py::test_forward_user_subscribe_list_filters_items_by_username`
- RED failure: bob subscription appeared in alice result.
- Implementation files: `forward_bridge/routes_subscription.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_user_subscriptions_filter.py tests/unit/test_forward_bridge_route_delegation_prb.py::test_forward_user_subscribe_list_delegates_to_canonical_handler tests/unit/test_forward_bridge_route_split.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## tg-webhook-api-role

- Behavior: Telegram webhook ensure hook runs on API role and skips worker-only role.
- RED test: `tests/unit/test_tg_webhook_startup_role.py::test_tg_webhook_ensure_hook_runs_on_api_role`, `tests/unit/test_tg_webhook_startup_role.py::test_tg_webhook_ensure_hook_skips_worker_only_role`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_webhook_startup_role.py::test_tg_webhook_ensure_hook_runs_on_api_role tests/unit/test_tg_webhook_startup_role.py::test_tg_webhook_ensure_hook_skips_worker_only_role`
- RED failure: API role returned skipped; worker-only returned run.
- Implementation files: `bootstrap/lifecycle_hooks.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_webhook_startup_role.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## forward-sub-cache-multi-uuid

- Behavior: subscription cache preserves all uuids for duplicate tmdb subscriptions while keeping legacy `uuid` compatibility.
- RED test: `tests/unit/test_forward_bridge_sub_cache_multi_uuid.py::test_refresh_sub_cache_preserves_all_uuids_for_same_tmdb_id`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_sub_cache_multi_uuid.py::test_refresh_sub_cache_preserves_all_uuids_for_same_tmdb_id`
- RED failure: `KeyError: 'uuids'`.
- Implementation files: `forward_bridge/sub_cache.py`, `forward_bridge/sub_models.py`, `forward_bridge/routes_subscription.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_sub_cache_multi_uuid.py tests/unit/test_forward_bridge_user_subscriptions_filter.py tests/unit/test_forward_bridge_subscription_status.py tests/unit/test_forward_bridge_subscription_workflow.py`
- Broader verification: same 70-test focused regression command listed in `cd2-import-failure`.

## Final verification

- Focused regression: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_run_handlers_cd2.py tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/test_api_mediahelp_context_fallback.py tests/unit/test_admin_config_test_endpoints.py tests/unit/test_webhook_security_mediahelp_notify.py tests/unit/test_db_pool_busy_timeout_config.py tests/unit/test_share115_parse.py tests/unit/test_share_resolver_score_field_precedence.py tests/unit/test_telegram_fallback_status_retry.py tests/unit/test_http_retry_helpers.py tests/unit/test_telegram_runtime_url_config.py tests/unit/test_force_mt_keeps_locked_candidate.py tests/unit/test_forward_bridge_user_subscriptions_filter.py tests/unit/test_tg_webhook_startup_role.py tests/unit/test_forward_bridge_sub_cache_multi_uuid.py tests/unit/test_forward_bridge_subscription_status.py tests/unit/test_forward_bridge_subscription_workflow.py` -> `70 passed`.
- Post-hook focused regression: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/test_admin_config_test_endpoints.py tests/unit/test_api_mediahelp_context_fallback.py tests/unit/test_crawler_run_handlers_cd2.py tests/unit/test_db_pool_busy_timeout_config.py tests/unit/test_force_mt_keeps_locked_candidate.py tests/unit/test_forward_bridge_sub_cache_multi_uuid.py tests/unit/test_forward_bridge_user_subscriptions_filter.py tests/unit/test_http_retry_helpers.py tests/unit/test_share115_parse.py tests/unit/test_share_resolver_score_field_precedence.py tests/unit/test_telegram_fallback_status_retry.py tests/unit/test_telegram_runtime_url_config.py tests/unit/test_tg_webhook_startup_role.py tests/unit/test_webhook_security_mediahelp_notify.py` -> `59 passed`.
- Post-push-failure regression: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_telegram_fallback_status_retry.py` -> `34 passed`.
- Lint: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache .` -> `All checks passed!`.
- Diff check: `git diff --check` -> passed.
- Cleanup: `npm run clean` -> `[OK] transients is clean`.
