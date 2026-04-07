from __future__ import annotations

import sqlite3

import httpx
import pytest

from core.exceptions import DatabaseError, NetworkError
from core.exceptions.db_handler import DatabaseRetryStrategy, db_safe_context, with_db_retry
from core.http.exception_handler import HttpRetryStrategy, http_safe_context, with_http_retry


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
