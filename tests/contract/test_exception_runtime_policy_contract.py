from __future__ import annotations

import json
import sqlite3

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.responses import error_response
from bootstrap.http_errors import register_exception_handlers
from core.exceptions import DatabaseError, NetworkError
from core.exceptions.base import AppException
from core.exceptions.db_handler import DatabaseRetryStrategy, db_safe_context, with_db_retry
from core.exceptions.policy import (
    build_runtime_policy_details as build_registry_runtime_policy_details,
)
from core.exceptions.policy import (
    iter_runtime_policy_registry_rows,
)
from core.http.exception_handler import HttpRetryStrategy, http_safe_context, with_http_retry


def _assert_runtime_policy_fields(
    payload: dict[str, object],
    *,
    error_code: str,
    error_category: str,
    error_class: str,
    handling_semantics: str,
    failure_stage: str,
) -> None:
    assert payload["error_code"] == error_code
    assert payload["error_category"] == error_category
    assert payload["error_class"] == error_class
    assert payload["handling_semantics"] == handling_semantics
    assert payload["failure_stage"] == failure_stage
    assert "trace_id" in payload


class _SparseRuntimePolicyError(AppException):
    category = "configuration"
    error_code = "cfg.plugin.required_failed"
    status_code = 500

    def __init__(self) -> None:
        Exception.__init__(self, "required plugin failed")


def test_http_retry_callback_fail_open_still_maps_timeout_to_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    warn_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.http.exception_handler._biz.warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )
    monkeypatch.setattr("core.http.exception_handler._logger.warn", lambda *args, **kwargs: None)
    monkeypatch.setattr("core.http.exception_handler._logger.fail", lambda *args, **kwargs: None)

    call_count = 0

    def on_retry(exc: Exception, attempt0: int) -> None:
        raise RuntimeError(f"retry hook exploded: {attempt0}")

    @with_http_retry(
        strategy=HttpRetryStrategy(max_retries=1, backoff_base=0.0),
        on_retry=on_retry,
    )
    def timeout_func() -> None:
        nonlocal call_count
        call_count += 1
        raise httpx.TimeoutException("timeout")

    with pytest.raises(NetworkError):
        timeout_func()

    assert call_count == 2
    assert len(warn_calls) == 1
    assert warn_calls[0]["key"] == "http_retry_cb|on_retry|timeout_func|RuntimeError"


def test_http_safe_context_close_fail_open_still_maps_timeout_to_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    warn_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.http.exception_handler._biz.warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )
    monkeypatch.setattr("core.http.exception_handler._logger.fail", lambda *args, **kwargs: None)

    class BrokenClient:
        def __init__(self) -> None:
            self.close_count = 0

        def close(self) -> None:
            self.close_count += 1
            raise RuntimeError("close exploded")

    client = BrokenClient()

    with pytest.raises(NetworkError):
        with http_safe_context(client=client, context_name="http_contract", url="https://example.test", timeout=3.0):
            raise httpx.TimeoutException("timeout")

    assert client.close_count == 1
    assert len(warn_calls) == 1
    assert warn_calls[0]["key"] == "http_close_fail|http_contract|RuntimeError"


def test_http_safe_context_on_exception_callback_fail_open_still_maps_timeout_to_network_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    warn_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.http.exception_handler._biz.warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )

    def fail_logger(*args, **kwargs) -> None:
        raise RuntimeError("logger exploded")

    monkeypatch.setattr("core.http.exception_handler._logger.fail", fail_logger)

    with pytest.raises(NetworkError):
        with http_safe_context(context_name="http_contract_callback", url="https://example.test", timeout=3.0):
            raise httpx.TimeoutException("timeout")

    assert len(warn_calls) == 1
    assert warn_calls[0]["key"] == "http_safe_context_cb|on_exception|http_contract_callback|RuntimeError"


@pytest.mark.parametrize(
    ("exc_type", "message"),
    [
        (httpx.NetworkError, "network error"),
        (ConnectionError, "connection refused"),
        (TimeoutError, "request timed out"),
    ],
)
def test_http_safe_context_still_maps_network_family_to_network_error(
    monkeypatch: pytest.MonkeyPatch,
    exc_type: type[Exception],
    message: str,
) -> None:
    monkeypatch.setattr("core.http.exception_handler._logger.fail", lambda *args, **kwargs: None)

    with pytest.raises(NetworkError):
        with http_safe_context(context_name="http_contract_extra", url="https://example.test", timeout=3.0):
            raise exc_type(message)


def test_db_retry_callback_fail_open_still_maps_locked_error_to_database_error(monkeypatch: pytest.MonkeyPatch) -> None:
    warn_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.exceptions.db_handler._biz.warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )
    monkeypatch.setattr("core.exceptions.db_handler._logger.warn", lambda *args, **kwargs: None)
    monkeypatch.setattr("core.exceptions.db_handler._logger.fail", lambda *args, **kwargs: None)

    call_count = 0

    def on_retry(exc: Exception, attempt0: int) -> None:
        raise RuntimeError(f"retry hook exploded: {attempt0}")

    @with_db_retry(
        strategy=DatabaseRetryStrategy(max_retries=1, backoff_base=0.0),
        on_retry=on_retry,
    )
    def locked_func() -> None:
        nonlocal call_count
        call_count += 1
        raise sqlite3.OperationalError("database is locked")

    with pytest.raises(DatabaseError):
        locked_func()

    assert call_count == 2
    assert len(warn_calls) == 1
    assert warn_calls[0]["key"] == "db_retry_cb|on_retry|locked_func|RuntimeError"


def test_db_safe_context_close_fail_open_still_maps_locked_error_to_database_error(monkeypatch: pytest.MonkeyPatch) -> None:
    warn_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.exceptions.db_handler._biz.warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )
    monkeypatch.setattr("core.exceptions.db_handler._logger.fail", lambda *args, **kwargs: None)

    class BrokenConnection:
        def __init__(self) -> None:
            self.close_count = 0

        def close(self) -> None:
            self.close_count += 1
            raise RuntimeError("close exploded")

    connection = BrokenConnection()

    with pytest.raises(DatabaseError):
        with db_safe_context(connection=connection, context_name="db_contract"):
            raise sqlite3.OperationalError("database is locked")

    assert connection.close_count == 1
    assert len(warn_calls) == 1
    assert warn_calls[0]["key"] == "db_close_fail|db_contract|RuntimeError"


def test_db_safe_context_on_exception_callback_fail_open_still_maps_locked_error_to_database_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    warn_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.exceptions.db_handler._biz.warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )

    def fail_logger(*args, **kwargs) -> None:
        raise RuntimeError("logger exploded")

    monkeypatch.setattr("core.exceptions.db_handler._logger.fail", fail_logger)

    with pytest.raises(DatabaseError):
        with db_safe_context(context_name="db_contract_callback"):
            raise sqlite3.OperationalError("database is locked")

    assert len(warn_calls) == 1
    assert warn_calls[0]["key"] == "db_safe_context_cb|on_exception|db_contract_callback|RuntimeError"


@pytest.mark.parametrize(
    ("exc_type", "message"),
    [
        (sqlite3.InterfaceError, "connection closed"),
        (ConnectionError, "connection refused"),
        (TimeoutError, "operation timed out"),
    ],
)
def test_db_safe_context_still_maps_retryable_connection_family_to_database_error(
    monkeypatch: pytest.MonkeyPatch,
    exc_type: type[Exception],
    message: str,
) -> None:
    monkeypatch.setattr("core.exceptions.db_handler._logger.fail", lambda *args, **kwargs: None)

    with pytest.raises(DatabaseError):
        with db_safe_context(context_name="db_contract_extra"):
            raise exc_type(message)


def test_http_retry_boundary_logs_runtime_policy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_calls: list[dict[str, object]] = []

    monkeypatch.setattr("core.http.exception_handler._logger.warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "core.http.exception_handler._logger.fail",
        lambda *args, **kwargs: fail_calls.append(kwargs),
    )

    @with_http_retry(strategy=HttpRetryStrategy(max_retries=1, backoff_base=0.0))
    def timeout_func() -> None:
        raise httpx.TimeoutException("timeout")

    with pytest.raises(NetworkError) as exc_info:
        timeout_func()

    assert fail_calls
    _assert_runtime_policy_fields(
        fail_calls[-1],
        error_code="http.retry.exhausted",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_retry",
    )
    _assert_runtime_policy_fields(
        exc_info.value.__dict__,
        error_code="http.retry.exhausted",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_retry",
    )


def test_http_safe_context_logs_runtime_policy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.http.exception_handler._logger.fail",
        lambda *args, **kwargs: fail_calls.append(kwargs),
    )

    with pytest.raises(NetworkError) as exc_info:
        with http_safe_context(context_name="http_contract_runtime", url="https://example.test", timeout=3.0):
            raise httpx.TimeoutException("timeout")

    assert fail_calls
    _assert_runtime_policy_fields(
        fail_calls[-1],
        error_code="http.safe_context.timeout",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
    )
    _assert_runtime_policy_fields(
        exc_info.value.__dict__,
        error_code="http.safe_context.timeout",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
    )
    assert fail_calls[-1]["trace_id"] == exc_info.value.__dict__["trace_id"]


def test_db_retry_boundary_logs_runtime_policy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_calls: list[dict[str, object]] = []

    monkeypatch.setattr("core.exceptions.db_handler._logger.warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "core.exceptions.db_handler._logger.fail",
        lambda *args, **kwargs: fail_calls.append(kwargs),
    )

    @with_db_retry(strategy=DatabaseRetryStrategy(max_retries=1, backoff_base=0.0))
    def locked_func() -> None:
        raise sqlite3.OperationalError("database is locked")

    with pytest.raises(DatabaseError) as exc_info:
        locked_func()

    assert fail_calls
    _assert_runtime_policy_fields(
        fail_calls[-1],
        error_code="db.retry.exhausted",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_retry",
    )
    _assert_runtime_policy_fields(
        exc_info.value.__dict__,
        error_code="db.retry.exhausted",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_retry",
    )


def test_db_safe_context_logs_runtime_policy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        "core.exceptions.db_handler._logger.fail",
        lambda *args, **kwargs: fail_calls.append(kwargs),
    )

    with pytest.raises(DatabaseError) as exc_info:
        with db_safe_context(context_name="db_contract_runtime"):
            raise sqlite3.OperationalError("database is locked")

    assert fail_calls
    _assert_runtime_policy_fields(
        fail_calls[-1],
        error_code="db.safe_context.retryable_failed",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_safe_context",
    )
    _assert_runtime_policy_fields(
        exc_info.value.__dict__,
        error_code="db.safe_context.retryable_failed",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_safe_context",
    )
    assert fail_calls[-1]["trace_id"] == exc_info.value.__dict__["trace_id"]


@pytest.mark.parametrize(
    ("error_code", "failure_stage"),
    [
        ("http.retry.exhausted", "http_retry"),
        ("http.safe_context.timeout", "http_safe_context"),
        ("db.retry.exhausted", "db_retry"),
        ("db.safe_context.retryable_failed", "db_safe_context"),
    ],
)
def test_runtime_policy_registry_payload_matches_live_boundary_fields(
    error_code: str,
    failure_stage: str,
) -> None:
    payload = build_registry_runtime_policy_details(error_code, trace_id="trace-contract")

    assert payload["error_code"] == error_code
    assert payload["failure_stage"] == failure_stage
    assert payload["error_class"] == "真故障异常"
    assert payload["handling_semantics"] == "fail-fast"
    assert payload["trace_id"] == "trace-contract"


def test_runtime_policy_registry_covers_plugin_bootstrap_and_worker_runtime_taxonomy() -> None:
    rows = {row.error_code: row for row in iter_runtime_policy_registry_rows()}

    assert rows["cfg.plugin.required_failed"].failure_stage == "plugin_bootstrap"
    assert rows["cfg.plugin.required_failed"].error_category == "configuration"
    assert rows["cfg.plugin.required_failed"].owner_group == "adapter / infrastructure"

    assert rows["share.entry.runtime_failed"].failure_stage == "share_entry"
    assert rows["share.entry.runtime_failed"].error_category == "integration"
    assert rows["share.entry.runtime_failed"].owner_group == "entry / router"

    assert rows["crawler.job.runtime_failed"].failure_stage == "crawler_main_loop"
    assert rows["crawler.job.runtime_failed"].error_category == "integration"
    assert rows["crawler.job.runtime_failed"].owner_group == "workflow / orchestrator"

    assert rows["forward.bridge.subscribe_task_failed"].failure_stage == "forward_bridge"
    assert rows["forward.bridge.subscribe_task_failed"].error_category == "integration"
    assert rows["forward.bridge.subscribe_task_failed"].owner_group == "entry / router"
    assert rows["forward.bridge.unsubscribe_task_failed"].failure_stage == "forward_bridge"
    assert rows["forward.bridge.unsubscribe_task_failed"].error_category == "integration"
    assert rows["forward.bridge.unsubscribe_task_failed"].owner_group == "entry / router"

    assert rows["worker.notify.delivery_failed"].failure_stage == "notifier_worker"
    assert rows["worker.notify.delivery_failed"].error_category == "integration"
    assert rows["worker.notify.delivery_failed"].owner_group == "workflow / orchestrator"


def test_error_response_keeps_sparse_runtime_payload_without_fake_overwrite() -> None:
    response = error_response(
        code="cfg.plugin.required_failed",
        message="required plugin failed",
        trace_id="trace-sparse",
        details={
            "error_code": "cfg.plugin.required_failed",
            "error_type": "RuntimeError",
        },
        status_code=500,
    )

    body = json.loads(response.body)
    assert body["error"]["details"] == {
        "error_code": "cfg.plugin.required_failed",
        "error_category": "configuration",
        "error_class": "真故障异常",
        "handling_semantics": "fail-fast",
        "failure_stage": "plugin_bootstrap",
        "trace_id": "trace-sparse",
        "error_type": "RuntimeError",
    }


def test_http_boundary_handler_normalizes_runtime_fields_from_exception_payload() -> None:
    app = FastAPI()
    register_exception_handlers(app=app, settings=type("S", (), {"DEBUG_ENABLE_DEBUG_API": False})())

    @app.get("/_runtime_sparse_error")
    async def _runtime_sparse_error() -> None:
        exc = _SparseRuntimePolicyError()
        exc.error_category = "configuration"
        exc.trace_id = "stale-trace"
        raise exc

    with TestClient(app) as client:
        response = client.get("/_runtime_sparse_error", headers={"X-Trace-Id": "trace-handler"})

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["details"] == {
        "error_code": "cfg.plugin.required_failed",
        "error_category": "configuration",
        "error_class": "真故障异常",
        "handling_semantics": "fail-fast",
        "failure_stage": "plugin_bootstrap",
        "trace_id": "trace-handler",
    }
