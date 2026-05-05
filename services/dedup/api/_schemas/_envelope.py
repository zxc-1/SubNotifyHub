# -*- coding: utf-8 -*-
"""Batch 10 (M3): 通用 envelope schema (handler 返回的 3 键内层)。

设计要点
========

1. **Envelope = handler 返回的 3 键内层** (``{success, data, timestamp}``), 而不是
   ``ResponseEnvelopeMiddleware`` 输出的 5 键外层 (``{success, data, error,
   timestamp, trace_id}``)。原因: ``response_model`` 在 FastAPI 序列化阶段生效,
   即 handler 返回的 dict → JSONResponse, 此时还没经过中间件。

2. **泛型 envelope**: 使用 Pydantic v2 + ``typing.Generic`` 直接派生
   ``DedupSuccessEnvelope[T]``, 每个 endpoint 只需要写自己的 ``data`` schema。

3. **错误响应不走 schema**: error path 都用 ``JSONResponse(status_code=...,
   content=_error_response(...))``, FastAPI 不会对 ``Response`` 实例再次校验
   ``response_model``, 错误 envelope 由 baseline 契约 + 中间件兜底。

4. **data/nested 子结构强制 ``extra="forbid"``**: 所有继承 ``_StrictData`` 的
   ``data`` 子模型遇到未声明字段会 fail-fast, 由 response validation 500 暴露
   schema drift。envelope 三键本身保持普通 ``BaseModel`` 泛型容器。
"""

from __future__ import annotations

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T", bound=BaseModel)


class _StrictData(BaseModel):
    """Phase A: 所有 ``data`` 子结构 / nested Item 模型的基类。

    配置 ``extra="forbid"``: handler 返回任何不在 schema 声明的字段都会直接
    触发 Pydantic ValidationError → 500。这是 M3 完美根治的最后一层:

    - 拦 "新增字段未同步 schema" 的静默 strip
    - 跟 nested baseline 合力覆盖嵌套 drift
    - 代价: handler 提前发布时, schema 没跟上就会在生产报 500; 依靠 CI
      阶段的 dedup 全量回归 + baseline 契约做早期发现

    **envelope 本身 (``DedupSuccessEnvelope``) 不继承这个**: envelope 三键
    (``success`` / ``data`` / ``timestamp``) 是硬合同, 不需要额外保护; 且
    ``Generic[T]`` 与 ``ConfigDict(extra=\"forbid\")`` 共存需要额外
    ``model_config`` 处理, 徒增复杂度。
    """

    model_config = ConfigDict(extra="forbid")


class DedupSuccessEnvelope(BaseModel, Generic[T]):
    """成功响应 envelope (handler 返回的 3 键内层)。

    经 ``ResponseEnvelopeMiddleware`` 后会被补成 5 键 (``error=None``,
    ``trace_id`` 注入), 那是中间件的职责, 不是 ``response_model`` 的范围。
    """

    success: Literal[True] = True
    data: T
    timestamp: str


__all__ = ["DedupSuccessEnvelope", "_StrictData"]
