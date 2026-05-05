# -*- coding: utf-8 -*-
"""Dedup OperationFile 风险路径字段访问契约。

历史上 ``GET /operations/{op_id}`` 曾访问 ``OperationFile.status``，但
``OperationFile`` dataclass 没有这个字段，命中带 files 的记录时会 500。
这里把该风险路径固定成可复跑 contract，避免局部守门失效。
"""

from __future__ import annotations

import ast
from dataclasses import fields
from pathlib import Path
from typing import Type

from pydantic import BaseModel

from services.dedup.api._schemas.operations import OperationFileItem
from services.dedup.models.operation import OperationFile

ROOT = Path(__file__).resolve().parents[2]


def _function_node(source: str, function_name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return node
    raise AssertionError(f"function not found: {function_name}")


def _is_log_files_iter(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "files"
        and isinstance(node.value, ast.Name)
        and node.value.id == "log"
    )


def _attributes_read_from_named_target(node: ast.AST, target_name: str) -> set[str]:
    attributes: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name) and child.value.id == target_name:
            attributes.add(child.attr)
    return attributes


def test_operation_file_loop_scanner_tracks_actual_loop_target_name() -> None:
    source = """
async def get_operation_detail(log):
    for file in log.files:
        item = {
            "file_id": file.file_id,
            "status": file.status,
        }
"""
    function = _function_node(source, "get_operation_detail")

    assert _attributes_read_from_operation_file_loops(function) == {"file_id", "status"}


def _attributes_read_from_operation_file_loops(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    attributes: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and _is_log_files_iter(node.iter):
            attributes.update(_attributes_read_from_named_target(node, node.target.id))
    return attributes


def _dataclass_field_names(model: Type[object]) -> set[str]:
    return {field.name for field in fields(model)}


def _pydantic_field_names(model: Type[BaseModel]) -> set[str]:
    return set(model.model_fields)


def test_operations_detail_only_reads_real_operation_file_fields() -> None:
    """``log.files`` 循环内不能访问 ``OperationFile`` 不存在的字段。"""
    source = (ROOT / "services" / "dedup" / "api" / "operations.py").read_text(encoding="utf-8")
    function = _function_node(source, "get_operation_detail")

    accessed = _attributes_read_from_operation_file_loops(function)
    valid = _dataclass_field_names(OperationFile)

    assert accessed == {"file_id", "original_path", "target_path", "size"}
    assert not (accessed - valid), f"OperationFile phantom fields: {sorted(accessed - valid)}"


def test_operation_file_response_schema_matches_operation_file_dataclass_subset() -> None:
    """文件级响应 schema 是 ``OperationFile`` 字段子集，不包含 log 级 ``status``。"""
    schema_fields = _pydantic_field_names(OperationFileItem)
    dataclass_fields = _dataclass_field_names(OperationFile)

    assert schema_fields == {"file_id", "original_path", "target_path", "size"}
    assert "status" not in schema_fields
    assert schema_fields <= dataclass_fields
