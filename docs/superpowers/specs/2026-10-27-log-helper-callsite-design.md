# 日志位置列：业务封装函数指向真正的调用方（2026-10-27）

## 背景
#280 让 `findCaller` 跳过 `core/logging` 与 `contextlib` 的帧，但 `core/logging` 之外"替调用方写日志"的封装仍把自己当成位置：`safe_call` / `safe_context` / `suppress`，以及各模块的 `_warn_*` / `_log_*` 小工具。

## 方案
- `core/log_helper.py`：无依赖的 `@log_helper`，只把函数的 code object 登记进集合，返回原函数本身（不包装、无运行期开销）。`core.suppress` 这类刻意不在顶层依赖 `core.logging` 的模块也能用。
- `core/logging/callsite.py` 的 `resolve_callsite()`：沿栈向外，跳过 stdlib logging 内部帧（不计数，与 `findCaller` 一致）以及"本包 / contextlib / 已登记 helper"的帧，落在第一个业务帧，返回 `stacklevel`。
- 位置列模块名：跳过了 helper 时，落点帧的 `__name__` 记为 `_callsite_module`，位置列用它代替 logger 名。否则 `core.exceptions.safe_call:fetch_poster:212` 这种组合指不到任何文件。`record.name` 不变：过滤、CI 日志闸门照旧按 logger 名匹配；JSON 多一个 `callsite_module` 字段（仅在跳过 helper 时出现）。没跳过 helper 的日志行完全不变。
- 跳出项目时回退：跳过封装后若落到项目外的帧（asyncio 任务根、框架回调），改落在最外层的项目内封装帧，不把位置记到第三方代码里。
- 调用方自己传的 `stacklevel`：保持 stdlib 语义，在落点基础上再往外数。

## 标记范围
只标"主要职责就是替调用方写日志"的函数：`safe_call`（`_handle_exception` + 两个 wrapper）、`safe_context` / `async_safe_context` + `_handle_context_exception`、`suppress`，以及扫描出的纯日志封装（`_warn_bootstrap`、`_warn_pre_resolve`、`trace_info`、`forward_bridge.config.log` 等）。

不标：做实事、失败时才打一条调用方给的文案的函数（`_safe_delete_message`、`try_markup_edit` 等）。日志说的就是它自己那一步，位置本来就对。`core.env_utils._detail` 位于 `core.logging` 之下、用 stdlib logger，也不标。

## 验证
`tests/unit/test_log_helper_callsite.py`：`safe_call` 同步 / 异步 / 作为任务根，`safe_context` 同步 / 异步，`suppress`（自带与传入 logger），嵌套 helper，非函数报错，无 helper 的普通日志不变，真实的 `_warn_bootstrap`。另外跑全量 unit + contract，以及真实 `init_logging` 端到端。
