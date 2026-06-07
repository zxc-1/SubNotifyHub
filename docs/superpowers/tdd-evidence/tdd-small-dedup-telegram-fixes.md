# tdd-small-dedup-telegram-fixes TDD Evidence

- Behavior: Dedup pending mutation endpoints reject non-object JSON bodies with HTTP 400 instead of leaking AttributeError.
- RED test: `tests/unit/test_dedup_api_pending_json_object_body.py::test_pending_mutations_reject_non_object_json_body`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py`
- RED failure: `AttributeError: 'list' object has no attribute 'get'` from `services/dedup/api/pending.py`.
- Implementation files: `services/dedup/api/pending.py`, `tests/unit/test_dedup_api_pending_json_object_body.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_templates_api_errors.py tests/unit/test_tg_send_ops_chunks.py`

- Behavior: Dedup schedule mutation endpoints reject non-object JSON bodies with HTTP 400 instead of leaking AttributeError.
- RED test: `tests/unit/test_dedup_api_schedule_json_object_body.py::test_schedule_mutations_reject_non_object_json_body`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_schedule_json_object_body.py`
- RED failure: `AttributeError: 'list' object has no attribute 'get'` from `services/dedup/api/schedule.py`.
- Implementation files: `services/dedup/api/schedule.py`, `tests/unit/test_dedup_api_schedule_json_object_body.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_api_pending_json_object_body.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_templates_api_errors.py tests/unit/test_tg_send_ops_chunks.py`

- Behavior: Dedup file detail normalizes raw score breakdown dictionaries into the strict response schema.
- RED test: `tests/unit/test_dedup_files_score_breakdown_schema.py::test_file_detail_normalizes_score_breakdown_to_response_schema`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_files_score_breakdown_schema.py`
- RED failure: Pydantic validation reported missing `total`, `details`, and per-score fields while rejecting extra Chinese score keys.
- Implementation files: `services/dedup/api/files.py`, `tests/unit/test_dedup_files_score_breakdown_schema.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_api_pending_json_object_body.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_templates_api_errors.py tests/unit/test_tg_send_ops_chunks.py`

- Behavior: Dedup template API converts `TemplateStoreError` into controlled JSON responses.
- RED test: `tests/unit/test_dedup_templates_api_errors.py::test_create_template_store_conflict_returns_controlled_409`, `tests/unit/test_dedup_templates_api_errors.py::test_delete_template_store_error_returns_controlled_400`, `tests/unit/test_dedup_templates_api_errors.py::test_set_active_template_missing_name_returns_controlled_404`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_templates_api_errors.py`
- RED failure: `TemplateStoreError` escaped directly from create/delete/set-active handlers.
- Implementation files: `services/dedup/api/templates.py`, `tests/unit/test_dedup_templates_api_errors.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_templates_api_errors.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_api_pending_json_object_body.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_templates_api_errors.py tests/unit/test_tg_send_ops_chunks.py`

- Behavior: Telegram multi-chunk send returns after the first chunk fails to yield a message id, avoiding follow-up chunks after a failed first send.
- RED test: `tests/unit/test_tg_send_ops_chunks.py::test_tg_send_message_ret_stops_chunks_when_first_send_fails`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_tg_send_ops_chunks.py`
- RED failure: Not applicable in this branch; `origin/main` already had the production guard, so the focused regression test was GREEN immediately.
- Implementation files: `tests/unit/test_tg_send_ops_chunks.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_tg_send_ops_chunks.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_api_pending_json_object_body.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_templates_api_errors.py tests/unit/test_tg_send_ops_chunks.py`

- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub/.venv/bin/python3.12 -m ruff check --no-cache services/dedup/api/files.py services/dedup/api/pending.py services/dedup/api/schedule.py services/dedup/api/templates.py tests/unit/test_dedup_api_pending_json_object_body.py tests/unit/test_dedup_api_schedule_json_object_body.py tests/unit/test_dedup_files_score_breakdown_schema.py tests/unit/test_dedup_templates_api_errors.py tests/unit/test_tg_send_ops_chunks.py`
- Broader verification: `npm run clean`
