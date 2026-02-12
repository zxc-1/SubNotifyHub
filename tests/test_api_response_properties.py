"""API 响应格式属性测试。

Feature: api-response-standardization
"""

from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from hypothesis import given, settings, strategies as st

from api.responses import (
    ApiResponse,
    ErrorCodes,
    ErrorDetail,
    error_response,
    success_response,
    validation_error,
)


# ISO 8601 时间戳正则
ISO8601_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?$"
)

# 错误码格式正则：大写字母开头，后跟大写字母、数字或下划线
ERROR_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")


class TestProperty1SuccessResponseStructure:
    """Property 1: 成功响应结构一致性

    *For any* API endpoint that returns a successful response, the response
    SHALL contain `success=true`, a `data` field, and a valid ISO 8601 `timestamp`.

    **Validates: Requirements 1.1, 1.2, 1.3**
    """

    @given(
        data=st.one_of(
            st.none(),
            st.text(max_size=100),
            st.integers(),
            st.floats(allow_nan=False, allow_infinity=False),
            st.booleans(),
            st.dictionaries(st.text(max_size=20), st.text(max_size=50), max_size=5),
            st.lists(st.integers(), max_size=10),
        ),
        trace_id=st.one_of(st.none(), st.text(min_size=1, max_size=32)),
    )
    @settings(max_examples=100)
    def test_success_response_structure(self, data, trace_id):
        """Property 1: 成功响应包含 success=true, data, timestamp。

        Feature: api-response-standardization, Property 1: 成功响应结构一致性
        Validates: Requirements 1.1, 1.2, 1.3
        """
        response = success_response(data=data, trace_id=trace_id)
        body = json.loads(response.body)

        # 1.1: success 字段为 true
        assert body["success"] is True, "success 字段应为 true"

        # 1.2: 包含 data 字段
        assert "data" in body, "响应应包含 data 字段"

        # 1.3: timestamp 为有效 ISO 8601 格式
        assert "timestamp" in body, "响应应包含 timestamp 字段"
        assert ISO8601_PATTERN.match(
            body["timestamp"]
        ), f"timestamp 应为 ISO 8601 格式: {body['timestamp']}"

        # 验证 trace_id 传递
        if trace_id:
            assert body.get("trace_id") == trace_id

    def test_success_response_with_none_data(self):
        """1.5: 无数据时 data 字段为 null。"""
        response = success_response(data=None)
        body = json.loads(response.body)
        assert body["data"] is None


class TestProperty2ErrorResponseStructure:
    """Property 2: 错误响应结构一致性

    *For any* API endpoint that returns an error response, the response
    SHALL contain `success=false`, an `error` object with `code` and `message`
    fields, and a `trace_id`.

    **Validates: Requirements 2.1, 2.2, 2.4**
    """

    @given(
        code=st.sampled_from(
            [
                ErrorCodes.VALIDATION_ERROR,
                ErrorCodes.NOT_FOUND,
                ErrorCodes.INTERNAL_ERROR,
                ErrorCodes.FORBIDDEN,
                ErrorCodes.CONFLICT,
            ]
        ),
        message=st.text(min_size=1, max_size=200),
        trace_id=st.text(min_size=8, max_size=32, alphabet="abcdef0123456789"),
    )
    @settings(max_examples=100)
    def test_error_response_structure(self, code, message, trace_id):
        """Property 2: 错误响应包含 success=false, error.code, error.message, trace_id。

        Feature: api-response-standardization, Property 2: 错误响应结构一致性
        Validates: Requirements 2.1, 2.2, 2.4
        """
        response = error_response(code=code, message=message, trace_id=trace_id)
        body = json.loads(response.body)

        # 2.1: success 字段为 false
        assert body["success"] is False, "success 字段应为 false"

        # 2.2: 包含 error 对象，有 code 和 message 字段
        assert "error" in body, "响应应包含 error 字段"
        assert body["error"] is not None, "error 不应为 null"
        assert "code" in body["error"], "error 应包含 code 字段"
        assert "message" in body["error"], "error 应包含 message 字段"
        assert body["error"]["code"] == code
        assert body["error"]["message"] == message

        # 2.4: 包含 trace_id
        assert body.get("trace_id") == trace_id, "响应应包含 trace_id"

    def test_error_response_with_details(self):
        """2.5: 错误响应可包含 details 字段。"""
        details = {"fields": {"email": "Invalid format"}}
        response = error_response(
            code=ErrorCodes.VALIDATION_ERROR,
            message="Validation failed",
            details=details,
            trace_id="test123",
        )
        body = json.loads(response.body)
        assert body["error"]["details"] == details


class TestProperty3ErrorCodeFormat:
    """Property 3: 错误码格式一致性

    *For any* error response, the `error.code` field SHALL match the pattern
    `^[A-Z][A-Z0-9_]*$` (uppercase letters, digits, and underscores).

    **Validates: Requirements 2.3**
    """

    @given(
        code=st.from_regex(r"[A-Z][A-Z0-9_]{2,20}", fullmatch=True),
        message=st.text(min_size=1, max_size=100),
    )
    @settings(max_examples=100)
    def test_error_code_format(self, code, message):
        """Property 3: 错误码格式为大写下划线。

        Feature: api-response-standardization, Property 3: 错误码格式一致性
        Validates: Requirements 2.3
        """
        response = error_response(code=code, message=message)
        body = json.loads(response.body)

        error_code = body["error"]["code"]
        assert ERROR_CODE_PATTERN.match(
            error_code
        ), f"错误码应为大写下划线格式: {error_code}"

    def test_all_standard_error_codes_valid(self):
        """验证所有标准错误码格式正确。"""
        standard_codes = [
            ErrorCodes.VALIDATION_ERROR,
            ErrorCodes.INVALID_JSON,
            ErrorCodes.UNAUTHORIZED,
            ErrorCodes.FORBIDDEN,
            ErrorCodes.NOT_FOUND,
            ErrorCodes.CONFLICT,
            ErrorCodes.QUEUE_FULL,
            ErrorCodes.WORKER_NOT_STARTED,
            ErrorCodes.TEMPORARY_ERROR,
            ErrorCodes.CONFIG_ERROR,
            ErrorCodes.INTERNAL_ERROR,
            ErrorCodes.HTTP_ERROR,
            ErrorCodes.CONTEXT_NOT_READY,
            ErrorCodes.DISABLED,
        ]
        for code in standard_codes:
            assert ERROR_CODE_PATTERN.match(code), f"标准错误码格式无效: {code}"


class TestValidationError:
    """验证错误响应测试。"""

    def test_validation_error_structure(self):
        """验证错误响应包含字段级错误。"""
        field_errors = {"email": "Invalid format", "name": "Required"}
        response = validation_error(
            message="Validation failed",
            field_errors=field_errors,
            trace_id="test123",
        )
        body = json.loads(response.body)

        assert body["success"] is False
        assert body["error"]["code"] == "VALIDATION_ERROR"
        assert body["error"]["details"]["fields"] == field_errors
        assert response.status_code == 400


class TestApiResponseModel:
    """ApiResponse 模型测试。"""

    def test_model_serialization(self):
        """测试模型序列化。"""
        response = ApiResponse(
            success=True,
            data={"key": "value"},
            trace_id="abc123",
        )
        dumped = response.model_dump()

        assert dumped["success"] is True
        assert dumped["data"] == {"key": "value"}
        assert dumped["trace_id"] == "abc123"
        assert "timestamp" in dumped

    def test_error_detail_model(self):
        """测试 ErrorDetail 模型。"""
        error = ErrorDetail(
            code="TEST_ERROR",
            message="Test message",
            details={"extra": "info"},
        )
        dumped = error.model_dump()

        assert dumped["code"] == "TEST_ERROR"
        assert dumped["message"] == "Test message"
        assert dumped["details"] == {"extra": "info"}
