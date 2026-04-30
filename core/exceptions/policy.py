from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterator

from core.exceptions.runtime_template import build_runtime_policy_details as _build_runtime_policy_payload
from core.logging import get_trace_id
from tools.runtime_policy_targets import (
    ALLOWED_BROAD_CATCH_BOUNDARIES,
    ERROR_CATEGORY_MATRIX,
    ERROR_CLASS_MATRIX,
    FAIL_FAST_BOUNDARIES,
    HANDLING_SEMANTICS,
    INTEGRATION_LANE_MATRIX,
    OWNER_GROUPS,
    REAL_INTEGRATION_GROUPS,
)


@dataclass(frozen=True, slots=True)
class RuntimePolicyRegistryRow:
    error_code: str
    error_category: str
    error_class: str
    handling_semantics: str
    failure_stage: str
    owner_group: str
    notes: str = ""


_RUNTIME_POLICY_REGISTRY: tuple[RuntimePolicyRegistryRow, ...] = (
    RuntimePolicyRegistryRow(
        error_code="cfg.plugin.required_failed",
        error_category="configuration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="plugin_bootstrap",
        owner_group="adapter / infrastructure",
        notes="required plugin 装配失败必须终止启动。",
    ),
    RuntimePolicyRegistryRow(
        error_code="share.entry.runtime_failed",
        error_category="integration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="share_entry",
        owner_group="entry / router",
        notes="TG 分享入口在公开处理链路里发生未捕获运行时错误。",
    ),
    RuntimePolicyRegistryRow(
        error_code="crawler.job.runtime_failed",
        error_category="integration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="crawler_main_loop",
        owner_group="workflow / orchestrator",
        notes="crawler run_once 主循环中的 job 执行失败并进入 retry/backoff。",
    ),
    RuntimePolicyRegistryRow(
        error_code="forward.bridge.subscribe_task_failed",
        error_category="integration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="forward_bridge",
        owner_group="entry / router",
        notes="forward bridge 在调度订阅后台任务时失败，无法受理请求。",
    ),
    RuntimePolicyRegistryRow(
        error_code="forward.bridge.unsubscribe_task_failed",
        error_category="integration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="forward_bridge",
        owner_group="entry / router",
        notes="forward bridge 在调度取消订阅后台任务时失败，无法受理请求。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.retry.client_error",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_retry",
        owner_group="adapter / infrastructure",
        notes="HTTP 4xx 明确停止重试。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.retry.exhausted",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_retry",
        owner_group="adapter / infrastructure",
        notes="HTTP retry 已耗尽。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.safe_context.timeout",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
        owner_group="adapter / infrastructure",
        notes="safe_context 内超时。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.safe_context.connect_failed",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
        owner_group="adapter / infrastructure",
        notes="safe_context 内连接失败。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.safe_context.client_error",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
        owner_group="adapter / infrastructure",
        notes="safe_context 内 4xx 客户端错误。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.safe_context.server_error",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
        owner_group="adapter / infrastructure",
        notes="safe_context 内 5xx 服务端错误。",
    ),
    RuntimePolicyRegistryRow(
        error_code="http.safe_context.unexpected",
        error_category="http_api",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="http_safe_context",
        owner_group="adapter / infrastructure",
        notes="safe_context 内未归类异常。",
    ),
    RuntimePolicyRegistryRow(
        error_code="db.retry.integrity_failed",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_retry",
        owner_group="state / persistence",
        notes="完整性错误直接终止重试。",
    ),
    RuntimePolicyRegistryRow(
        error_code="db.retry.exhausted",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_retry",
        owner_group="state / persistence",
        notes="数据库 retry 已耗尽。",
    ),
    RuntimePolicyRegistryRow(
        error_code="db.safe_context.integrity_failed",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_safe_context",
        owner_group="state / persistence",
        notes="safe_context 内完整性错误。",
    ),
    RuntimePolicyRegistryRow(
        error_code="db.safe_context.retryable_failed",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_safe_context",
        owner_group="state / persistence",
        notes="safe_context 内可重试数据库错误最终失败。",
    ),
    RuntimePolicyRegistryRow(
        error_code="db.safe_context.unexpected",
        error_category="database",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="db_safe_context",
        owner_group="state / persistence",
        notes="safe_context 内未归类数据库异常。",
    ),
    RuntimePolicyRegistryRow(
        error_code="worker.notify.delivery_failed",
        error_category="integration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="notifier_worker",
        owner_group="workflow / orchestrator",
        notes="worker 通知投递最终失败，进入 retry/deadletter 边界。",
    ),
)

_RUNTIME_POLICY_INDEX = {row.error_code: row for row in _RUNTIME_POLICY_REGISTRY}


def has_runtime_policy(error_code: str | None) -> bool:
    return bool(error_code) and str(error_code) in _RUNTIME_POLICY_INDEX


def iter_runtime_policy_registry_rows() -> Iterator[RuntimePolicyRegistryRow]:
    return iter(_RUNTIME_POLICY_REGISTRY)


def runtime_policy_registry_row(error_code: str) -> RuntimePolicyRegistryRow:
    try:
        return _RUNTIME_POLICY_INDEX[error_code]
    except KeyError as exc:
        raise KeyError(f"未知 runtime policy error_code: {error_code}") from exc


def build_runtime_policy_details(error_code: str, *, trace_id: str | None = None) -> dict[str, str]:
    row = runtime_policy_registry_row(error_code)
    return _build_runtime_policy_payload(
        error_code=row.error_code,
        error_category=row.error_category,
        error_class=row.error_class,
        handling_semantics=row.handling_semantics,
        failure_stage=row.failure_stage,
        trace_id=trace_id,
    )


def build_runtime_policy_details_if_known(
    error_code: str | None,
    *,
    trace_id: str | None = None,
) -> dict[str, str] | None:
    if not has_runtime_policy(error_code):
        return None
    return build_runtime_policy_details(str(error_code), trace_id=trace_id)


def normalize_runtime_policy_details(
    details: dict[str, str] | None,
    *,
    trace_id: str | None = None,
) -> dict[str, str] | None:
    if details is None:
        return None

    normalized = {str(key): str(value) for key, value in details.items()}
    error_code = normalized.get("error_code")
    registry_payload = build_runtime_policy_details_if_known(error_code, trace_id=normalized.get("trace_id") or trace_id)
    if registry_payload is None:
        return normalized

    # registry 负责补齐 runtime policy 核心字段；额外诊断字段原样保留。
    return {
        **normalized,
        **registry_payload,
    }


def runtime_policy_registry_payload() -> tuple[dict[str, str], ...]:
    return tuple(asdict(row) for row in _RUNTIME_POLICY_REGISTRY)


def runtime_policy_log_kwargs(
    error_code: str,
    *,
    trace_id: str | None = None,
    **extra: str | int | float | bool | None,
) -> dict[str, str | int | float | bool]:
    payload = build_runtime_policy_details(error_code, trace_id=trace_id or get_trace_id() or None)
    merged: dict[str, str | int | float | bool] = dict(payload)
    for key, value in extra.items():
        if value is None:
            continue
        merged[str(key)] = value
    return merged


__all__ = [
    "ALLOWED_BROAD_CATCH_BOUNDARIES",
    "ERROR_CATEGORY_MATRIX",
    "ERROR_CLASS_MATRIX",
    "FAIL_FAST_BOUNDARIES",
    "HANDLING_SEMANTICS",
    "INTEGRATION_LANE_MATRIX",
    "OWNER_GROUPS",
    "REAL_INTEGRATION_GROUPS",
    "RuntimePolicyRegistryRow",
    "build_runtime_policy_details",
    "build_runtime_policy_details_if_known",
    "has_runtime_policy",
    "iter_runtime_policy_registry_rows",
    "normalize_runtime_policy_details",
    "runtime_policy_registry_payload",
    "runtime_policy_registry_row",
    "runtime_policy_log_kwargs",
]
