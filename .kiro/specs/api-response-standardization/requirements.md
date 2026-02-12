# Requirements Document

## Introduction

统一项目所有 API 端点的响应格式，建立一致的响应结构、错误码体系和分页规范，提升 API 的可预测性和易用性。

## Glossary

- **API_Response**: API 响应，包含 success、data、error 等标准字段
- **Error_Code**: 错误码，使用大写下划线格式的唯一标识符
- **Trace_ID**: 追踪 ID，用于关联请求和日志
- **Pagination**: 分页，用于列表类 API 的数据分页

## Requirements

### Requirement 1: 统一成功响应格式

**User Story:** As an API consumer, I want consistent success response format, so that I can easily parse API responses.

#### Acceptance Criteria

1. THE API_Response for successful requests SHALL include a `success` field with value `true`
2. THE API_Response SHALL include a `data` field containing the response payload
3. THE API_Response SHALL include a `timestamp` field with ISO 8601 format
4. THE API_Response MAY include a `trace_id` field for request correlation
5. WHEN the response has no data, THE `data` field SHALL be `null`

### Requirement 2: 统一错误响应格式

**User Story:** As an API consumer, I want consistent error response format, so that I can handle errors uniformly.

#### Acceptance Criteria

1. THE API_Response for failed requests SHALL include a `success` field with value `false`
2. THE API_Response SHALL include an `error` object with `code` and `message` fields
3. THE Error_Code SHALL use uppercase with underscores (e.g., `VALIDATION_ERROR`)
4. THE API_Response SHALL include a `trace_id` field for error correlation
5. THE API_Response MAY include a `details` field for additional error context
6. WHEN validation fails, THE `details` field SHALL contain field-level errors

### Requirement 3: 标准化 HTTP 状态码

**User Story:** As an API consumer, I want appropriate HTTP status codes, so that I can quickly identify response types.

#### Acceptance Criteria

1. THE system SHALL return 200 for successful GET/POST operations
2. THE system SHALL return 201 for successful resource creation
3. THE system SHALL return 400 for validation errors
4. THE system SHALL return 401 for authentication failures
5. THE system SHALL return 403 for authorization failures
6. THE system SHALL return 404 for not found errors
7. THE system SHALL return 409 for conflict errors
8. THE system SHALL return 500 for internal server errors
9. THE system SHALL return 503 for temporary/service unavailable errors

### Requirement 4: 创建响应模型

**User Story:** As a developer, I want reusable response models, so that I can easily create consistent responses.

#### Acceptance Criteria

1. THE system SHALL provide a `ApiResponse` generic model for all responses
2. THE system SHALL provide an `ErrorResponse` model for error responses
3. THE system SHALL provide helper functions to create success/error responses
4. THE models SHALL be compatible with FastAPI's response serialization
5. THE models SHALL support OpenAPI schema generation

### Requirement 5: 迁移现有端点

**User Story:** As a developer, I want existing endpoints migrated to the new format, so that the API is consistent.

#### Acceptance Criteria

1. THE `/health` endpoint SHALL return the standardized response format
2. THE `/emby/webhook` endpoint SHALL return the standardized response format
3. THE `/notify/mediahelp` endpoint SHALL return the standardized response format
4. THE `/tg/webhook` endpoint SHALL return the standardized response format
5. THE `/metrics/*` endpoints SHALL return the standardized response format
6. THE `/debug/*` endpoints SHALL return the standardized response format
7. WHEN migrating, THE system SHALL maintain backward compatibility where possible

### Requirement 6: 更新错误处理器

**User Story:** As a developer, I want error handlers to use the new format, so that all errors are consistent.

#### Acceptance Criteria

1. THE exception handlers SHALL return the standardized error response format
2. THE handlers SHALL preserve existing error codes where applicable
3. THE handlers SHALL include trace_id in all error responses
4. WHEN an unhandled exception occurs, THE handler SHALL return a generic error with trace_id

