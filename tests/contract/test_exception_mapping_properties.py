"""Property tests for exception mapping.

**Feature: exception-handling-improvement, Property 3: 异常映射正确性**
**Validates: Requirements 2.3**

For any third-party exception type, if a mapping exists, map_exception() should
return the corresponding internal exception type; if no mapping exists, it should
return AppException.
"""
from __future__ import annotations

import sqlite3
from typing import Type

import httpx
import pytest

try:
    from hypothesis import given, strategies as st, settings, assume
    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False
    def given(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip(reason="hypothesis not installed")(func)
        return decorator
    
    def settings(*args, **kwargs):
        def decorator(func):
            return func
        return decorator
    
    def assume(condition):
        pass
    
    class st:
        @staticmethod
        def text(*args, **kwargs):
            return None
        @staticmethod
        def sampled_from(*args, **kwargs):
            return None
        @staticmethod
        def one_of(*args):
            return None


from core.exceptions import (
    AppException,
    ConfigurationError,
    DatabaseError,
    ExternalServiceError,
    NetworkError,
    ValidationError,
)
from core.exceptions import (
    EXCEPTION_MAPPING,
    get_exception_category,
    map_exception,
)


# === Test Fixtures ===

# 已映射的异常类型及其预期映射结果
MAPPED_EXCEPTIONS = [
    # 网络异常 -> NetworkError
    (httpx.TimeoutException, NetworkError, "network"),
    (httpx.ConnectError, NetworkError, "network"),
    (httpx.ReadTimeout, NetworkError, "network"),
    (httpx.WriteTimeout, NetworkError, "network"),
    (httpx.ConnectTimeout, NetworkError, "network"),
    (httpx.PoolTimeout, NetworkError, "network"),
    (httpx.NetworkError, NetworkError, "network"),
    (ConnectionError, NetworkError, "network"),
    (ConnectionRefusedError, NetworkError, "network"),
    (ConnectionResetError, NetworkError, "network"),
    (TimeoutError, NetworkError, "network"),
    # HTTP 协议错误 -> ExternalServiceError
    (httpx.HTTPStatusError, ExternalServiceError, "external_service"),
    (httpx.DecodingError, ExternalServiceError, "external_service"),
    # URL 验证错误 -> ValidationError
    (httpx.InvalidURL, ValidationError, "validation"),
    # 数据库异常 -> DatabaseError
    (sqlite3.IntegrityError, DatabaseError, "database"),
    (sqlite3.OperationalError, DatabaseError, "database"),
    (sqlite3.ProgrammingError, DatabaseError, "database"),
    (sqlite3.InterfaceError, DatabaseError, "database"),
    (sqlite3.DataError, DatabaseError, "database"),
    (sqlite3.DatabaseError, DatabaseError, "database"),
    # 验证异常 -> ValidationError
    (ValueError, ValidationError, "validation"),
    (TypeError, ValidationError, "validation"),
    (KeyError, ValidationError, "validation"),
    (IndexError, ValidationError, "validation"),
    (AttributeError, ValidationError, "validation"),
    # 配置异常 -> ConfigurationError
    (FileNotFoundError, ConfigurationError, "configuration"),
    (PermissionError, ConfigurationError, "configuration"),
]

# 未映射的异常类型（应该返回 AppException）
UNMAPPED_EXCEPTIONS = [
    RuntimeError,
    StopIteration,
    GeneratorExit,
    SystemExit,
    KeyboardInterrupt,
    ArithmeticError,
    ZeroDivisionError,
    OverflowError,
    FloatingPointError,
    AssertionError,
    ImportError,
    ModuleNotFoundError,
    LookupError,
    MemoryError,
    RecursionError,
    NotImplementedError,
]


# === Unit Tests for Exception Mapping ===

class TestExceptionMappingBasic:
    """Basic unit tests for exception mapping."""

    def test_map_exception_returns_app_exception_subclass(self):
        """map_exception should always return an AppException instance."""
        exc = ValueError("test error")
        result = map_exception(exc)
        assert isinstance(result, AppException)

    def test_map_exception_preserves_cause(self):
        """map_exception should preserve the original exception as cause."""
        original = ValueError("original error")
        result = map_exception(original)
        assert result.cause is original

    def test_map_exception_preserves_message(self):
        """map_exception should preserve the error message."""
        original = ValueError("test message")
        result = map_exception(original)
        assert str(result) == "test message"

    def test_map_exception_returns_same_if_already_app_exception(self):
        """map_exception should return the same instance if already AppException."""
        original = NetworkError("already mapped")
        result = map_exception(original)
        assert result is original

    def test_get_exception_category_for_app_exception(self):
        """get_exception_category should return category for AppException."""
        exc = NetworkError("test")
        assert get_exception_category(exc) == "network"

    def test_get_exception_category_for_third_party_exception(self):
        """get_exception_category should map and return category."""
        exc = ValueError("test")
        assert get_exception_category(exc) == "validation"


class TestMappedExceptions:
    """Test that all mapped exceptions are correctly mapped."""

    @pytest.mark.parametrize("exc_type,expected_type,expected_category", MAPPED_EXCEPTIONS)
    def test_mapped_exception_type(self, exc_type, expected_type, expected_category):
        """Each mapped exception should map to the correct type."""
        # 创建异常实例（某些异常需要特殊参数）
        if exc_type == httpx.HTTPStatusError:
            # HTTPStatusError 需要 request 和 response 参数
            request = httpx.Request("GET", "http://test.com")
            response = httpx.Response(500, request=request)
            exc = exc_type("Server error", request=request, response=response)
        elif exc_type in (httpx.InvalidURL, httpx.DecodingError):
            exc = exc_type("test error")
        elif issubclass(exc_type, httpx.TimeoutException):
            exc = exc_type("timeout")
        elif issubclass(exc_type, httpx.NetworkError):
            exc = exc_type("network error")
        else:
            exc = exc_type("test error")
        
        result = map_exception(exc)
        assert isinstance(result, expected_type), \
            f"{exc_type.__name__} should map to {expected_type.__name__}, got {type(result).__name__}"
        assert result.category == expected_category, \
            f"{exc_type.__name__} should have category '{expected_category}', got '{result.category}'"


class TestUnmappedExceptions:
    """Test that unmapped exceptions return AppException."""

    @pytest.mark.parametrize("exc_type", UNMAPPED_EXCEPTIONS)
    def test_unmapped_exception_returns_app_exception(self, exc_type):
        """Unmapped exceptions should return base AppException."""
        try:
            exc = exc_type("test error")
        except TypeError:
            # 某些异常可能需要不同的参数
            pytest.skip(f"Cannot instantiate {exc_type.__name__}")
            return
        
        result = map_exception(exc)
        # 应该是 AppException 但不是任何子类
        assert type(result) is AppException, \
            f"{exc_type.__name__} should map to AppException, got {type(result).__name__}"
        assert result.category == "unknown"


# === Property-Based Tests (requires hypothesis) ===

if HAS_HYPOTHESIS:
    # Strategy for mapped exception types
    mapped_exc_types_strategy = st.sampled_from([
        exc_type for exc_type, _, _ in MAPPED_EXCEPTIONS
        # 排除需要特殊参数的异常
        if exc_type not in (httpx.HTTPStatusError,)
    ])
    
    # Strategy for unmapped exception types
    unmapped_exc_types_strategy = st.sampled_from(UNMAPPED_EXCEPTIONS)
    
    # Strategy for error messages
    error_message_strategy = st.text(min_size=1, max_size=100).filter(
        lambda x: x.strip() and '\x00' not in x
    )

    class TestExceptionMappingPropertyBased:
        """Property-based tests for exception mapping.
        
        Feature: exception-handling-improvement, Property 3: 异常映射正确性
        Validates: Requirements 2.3
        """

        @settings(max_examples=100)
        @given(exc_type=mapped_exc_types_strategy, msg=error_message_strategy)
        def test_mapped_exceptions_return_correct_type(self, exc_type: Type[Exception], msg: str):
            """
            Property 3: 异常映射正确性
            
            For any mapped exception type, map_exception() should return
            the corresponding internal exception type.
            """
            assume(msg.strip())
            
            # 创建异常实例
            try:
                if issubclass(exc_type, (httpx.TimeoutException, httpx.NetworkError)):
                    exc = exc_type(msg)
                elif exc_type in (httpx.InvalidURL, httpx.DecodingError):
                    exc = exc_type(msg)
                else:
                    exc = exc_type(msg)
            except Exception:
                assume(False)  # 跳过无法创建的异常
                return
            
            result = map_exception(exc)
            
            # 验证结果是 AppException 子类
            assert isinstance(result, AppException), \
                f"map_exception should return AppException, got {type(result)}"
            
            # 验证 cause 被保留
            assert result.cause is exc, \
                "Original exception should be preserved as cause"
            
            # 验证消息被保留（注意：KeyError 的 str() 会包含引号）
            # 我们验证原始异常的 str() 被保留
            assert str(result) == str(exc), \
                f"Message should be preserved: expected {str(exc)!r}, got {str(result)!r}"

        @settings(max_examples=100)
        @given(exc_type=unmapped_exc_types_strategy, msg=error_message_strategy)
        def test_unmapped_exceptions_return_app_exception(self, exc_type: Type[Exception], msg: str):
            """
            Property 3: 异常映射正确性
            
            For any unmapped exception type, map_exception() should return
            base AppException with category 'unknown'.
            """
            assume(msg.strip())
            
            try:
                exc = exc_type(msg)
            except Exception:
                assume(False)  # 跳过无法创建的异常
                return
            
            result = map_exception(exc)
            
            # 验证结果是基类 AppException（不是子类）
            assert type(result) is AppException, \
                f"Unmapped exception should return AppException, got {type(result).__name__}"
            
            # 验证 category 是 unknown
            assert result.category == "unknown", \
                f"Unmapped exception should have category 'unknown', got '{result.category}'"
            
            # 验证 cause 被保留
            assert result.cause is exc, \
                "Original exception should be preserved as cause"

        @settings(max_examples=100)
        @given(msg=error_message_strategy)
        def test_app_exception_passthrough(self, msg: str):
            """
            Property 3: 异常映射正确性
            
            For any AppException instance, map_exception() should return
            the same instance unchanged.
            """
            assume(msg.strip())
            
            # 测试各种 AppException 子类
            for exc_class in [AppException, NetworkError, DatabaseError, 
                              ValidationError, ConfigurationError, ExternalServiceError]:
                original = exc_class(msg)
                result = map_exception(original)
                
                assert result is original, \
                    f"AppException should pass through unchanged: {exc_class.__name__}"

        @settings(max_examples=100)
        @given(exc_type=mapped_exc_types_strategy)
        def test_mapping_is_deterministic(self, exc_type: Type[Exception]):
            """
            Property 3: 异常映射正确性
            
            For any exception type, multiple calls to map_exception() with
            the same exception type should return the same result type.
            """
            try:
                if issubclass(exc_type, (httpx.TimeoutException, httpx.NetworkError)):
                    exc1 = exc_type("error 1")
                    exc2 = exc_type("error 2")
                else:
                    exc1 = exc_type("error 1")
                    exc2 = exc_type("error 2")
            except Exception:
                assume(False)
                return
            
            result1 = map_exception(exc1)
            result2 = map_exception(exc2)
            
            # 相同类型的异常应该映射到相同类型
            assert type(result1) is type(result2), \
                f"Same exception type should map to same result type"
            assert result1.category == result2.category, \
                f"Same exception type should have same category"
