# TG Entry Chain Root Cure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在严格遵守 repo-wide backlog spec 的前提下，把 `tg_bot` 入口链 `R1` 范围内的 8 个权威文件收口为可静态追踪的入口 root / registry seam / compat seam，根治主链继续依赖动态 owner 的问题，同时不抢跑 `R2 / R3 / R4` 专项。

**Architecture:** 本计划严格只覆盖 `Wave R1` 的 8 个权威文件，并按“contract 先行 -> registry policy 收紧 -> 入口 root 去动态 owner -> share compat seam 封口 -> docs / guardrail 回写”的顺序推进。`router.py`、`dispatcher.py`、`dispatch_message.py`、`parser.py` 属于入口 root owner；`feature_registry.py`、`url_handler_registry.py` 属于 config-driven registry owner；`share/service.py`、`callback_compat.py` 属于可保留但必须锁死不再吸入新逻辑的 compat seam，三类对象的治理目标不同，禁止用单一“删 import_module”套路硬抹。

**Tech Stack:** Python 3.12、pytest、ruff、repo-local governance docs / guardrails、Telegram bot routing modules

---

## 2026-04-26 核查状态

- 状态：`done`
- 已落实：`docs/GOVERNANCE_LEDGER.md` 已记录 `R1 Task 1-6 已完成`；`feature_registry / url_handler_registry` policy contract、`router / dispatcher / dispatch_message / parser` 入口 seam、`share service / callback_compat` compat seam 都已锁成 active seam。
- 关键证据：`docs/GOVERNANCE_LEDGER.md`、`tests/contract/test_tg_entry_chain_r1_scope_contract.py`、`tests/unit/test_feature_registry_r1_policy_contract.py`、`tests/unit/test_url_handler_registry_r1_policy_contract.py`、`tests/unit/test_app_router_r1_entry_contract.py`、`tests/unit/test_app_dispatcher_r1_entry_contract.py`、`tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py`、`tests/unit/test_common_parser_r1_root_contract.py`、`tests/unit/test_share_service_r1_compat_contract.py`、`tests/unit/test_share_callback_compat_r1_contract.py`
- 主线提交链：`347f137`、`a5491be`、`6ebd328`、`3af847f`、`1641927`、`79859ae`、`77c1b48`、`96a985b` 已把 R1 目标文件和验证链合入 `main`。
- 边界结论：`R2 / R3 / R4` 仍保持排除态，当前没有证据显示 R1 在主实现中偷并了后续波次职责。

**Parent Spec:** `docs/superpowers/specs/2026-04-23-repo-wide-dynamic-boundary-and-exception-backlog-design.md`

**Execution Note:** 本计划只写 `Wave R1`。`R2` 的 Cloud115 pseudo-facade 子簇、`R3` 的 `warn_once` owner 归因专项、`R4` 的 broad-exception 分档专项一律不得在本计划里偷并。若执行过程中发现必须改动未被本计划列名的生产文件才能成立，必须立即停止并回到 follow-up design / spec。

## Scope

- 本计划唯一权威范围是 `Wave R1` 的 8 个文件：
  - `tg_bot/app/router.py`
  - `tg_bot/app/dispatcher.py`
  - `tg_bot/app/dispatch_message.py`
  - `tg_bot/app/feature_registry.py`
  - `tg_bot/app/url_handler_registry.py`
  - `tg_bot/common/parser.py`
  - `tg_bot/features/share/service.py`
  - `tg_bot/features/share/callback_compat.py`
- 这 8 个文件是穷举范围，不是代表样本；不得少做，也不得自动扩边到其他 `tg_bot/app/*`、`tg_bot/features/share/*` 或 `tg_bot/features/*`。
- 本计划只处理：
  - 入口 root 的 canonical import / public seam / owner 可追踪性
  - registry 的 allowlist / disable list / import failure / register failure contract
  - compat seam 的“新生产代码不得继续依赖”与 live lookup 行为锁
- 本计划不处理：
  - `tg_bot/features/cloud115/__init__.py`
  - `tg_bot/features/cloud115/service.py`
  - `tg_bot/features/cloud115/offline_file_confirm.py`
  - `tg_bot/app/parse_urls.py`
  - `tg_bot/common/parser_share.py`
  - `tg_bot/features/share/callbacks.py`
  - `application/usecases/share_resolver/*`
  - `bootstrap/bootstrap_wiring.py`
  - `forward_bridge/*`
  - `integrations/tmdb_match/*`
  - `tg_bot/features/http_other/http_other_usecase.py`
- 只读证据文件允许阅读但不自动获得修改授权：
  - `tg_bot/app/handlers_share.py`
  - `tg_bot/app/handlers_cloud115.py`
  - `tg_bot/app/command_router.py`
  - `tg_bot/app/dispatcher_cb_routes.py`
  - `tg_bot/app/text_handlers.py`

## Hard Gates

### Gate 1: 范围 Gate

- `owner code write set` 只能是本计划列出的 8 个权威文件。
- 新增生产文件默认不允许；如发现必须新增生产文件或修改未列名生产文件才能达成目标，立即停止并回到 follow-up design。
- 新增测试文件、更新现有测试文件、更新 plan / ledger / CI / guardrail docs 可以作为 ancillary write set，但不得借此绕开 owner code write set 限制。

### Gate 2: Contract-First Gate

- 必须先补 `router / dispatcher / dispatch_message / parser / registry / share compat seam` 的失败 contract，再动生产实现。
- `registry` 的 contract 必须先锁：
  - 模块来源
  - `TG_BOT_FEATURES / EXTRA / DISABLED` 合并规则
  - import failure 语义
  - register failure 语义
- `dispatch_message.py` 在本计划只锁动态入口 seam 与 canonical parser contract；不得顺手把 broad catch 分档混进来。

### Gate 3: Shared-File Responsibility Gate

- `dispatch_message.py`
  - `R1` 主责：动态边界、依赖 seam、入口 owner 收口。
  - `R4` 次责：broad-exception 分档；本计划不得展开。
- `parser.py`
  - `R1` 主责：入口 parser root 的 canonical seam 与行为合同。
  - `parser_share.py` 属于 `R4`；本计划不得纳入实现。
- `callback_compat.py`
  - 可继续保留为历史兼容导出区。
  - 但本计划必须锁“新生产代码不得新增依赖”。

### Gate 4: Compat Seam Gate

- `tg_bot/features/share/service.py` 若继续保留 facade，内部主干必须走 canonical module，不得继续吸入新逻辑。
- `tg_bot/features/share/callback_compat.py` 必须保留 live lookup seam 的行为锁，但只允许作为历史 compat 出口，不允许新生产代码继续 import 它作为主链依赖。

### Gate 5: Stop Conditions

- 一旦发现需要把 `tg_bot/features/cloud115/__init__.py`、`tg_bot/features/cloud115/service.py`、`tg_bot/features/cloud115/offline_file_confirm.py` 纳入主实现，立即停止，转为 `R2` follow-up design。
- 一旦发现需要把 `tg_bot/app/parse_urls.py`、`tg_bot/common/parser_share.py`、`tg_bot/features/share/callbacks.py` 纳入主实现，立即停止，转为 `R4` follow-up design。
- 一旦为了统一 `warn_once` 语义、suppress policy 或 broad-exception 分档开始触碰 `R3 / R4` 主责文件，立即停止。
- 一旦 `handlers_share.py`、`handlers_cloud115.py`、`command_router.py`、`dispatcher_cb_routes.py`、`text_handlers.py` 从“只读证据”升级为“必改范围”，立即停止并补 follow-up design。
- 一旦多个任务需要同时争用全局共享写集 `docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`.pre-commit-config.yaml`、`tools/guardrail_targets.py`，立即停止并重拆计划。

## File Map

### Task 1: Wave R1 Scope Contract And Guardrail Truth Source

- Create: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tools/guardrail_targets.py`
- Modify: `tests/unit/tools/test_guardrail_targets.py`
- Test: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- Test: `tests/unit/tools/test_guardrail_targets.py`

### Task 2: Registry Policy Contracts

- Create: `tests/unit/test_feature_registry_r1_policy_contract.py`
- Create: `tests/unit/test_url_handler_registry_r1_policy_contract.py`
- Modify: `tg_bot/app/feature_registry.py`
- Modify: `tg_bot/app/url_handler_registry.py`
- Modify: `tests/unit/test_app_callback_route_helpers_live_modules_pr110.py`
- Modify: `tests/unit/test_app_route_builders_live_registry_pr104.py`
- Modify: `tests/unit/test_app_router_live_helpers_pr109.py`
- Test: `tests/unit/test_feature_registry_r1_policy_contract.py`
- Test: `tests/unit/test_url_handler_registry_r1_policy_contract.py`
- Test: `tests/unit/test_app_callback_route_helpers_live_modules_pr110.py`
- Test: `tests/unit/test_app_route_builders_live_registry_pr104.py`
- Test: `tests/unit/test_app_router_live_helpers_pr109.py`

### Task 3: Router Root Canonical Seam

- Create: `tests/unit/test_app_router_r1_entry_contract.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tests/unit/test_app_router_live_delegates_pr100.py`
- Modify: `tests/unit/test_app_router_live_helpers_pr109.py`
- Test: `tests/unit/test_app_router_r1_entry_contract.py`
- Test: `tests/unit/test_app_router_live_delegates_pr100.py`
- Test: `tests/unit/test_app_router_live_helpers_pr109.py`

### Task 4: Dispatcher Root Canonical Seam

- Create: `tests/unit/test_app_dispatcher_r1_entry_contract.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tests/unit/test_app_dispatcher_entry_contract.py`
- Modify: `tests/unit/test_app_dispatcher_live_modules_pr103.py`
- Modify: `tests/unit/test_app_dispatcher_live_prefixes_pr94.py`
- Test: `tests/unit/test_app_dispatcher_r1_entry_contract.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`
- Test: `tests/unit/test_app_dispatcher_live_modules_pr103.py`
- Test: `tests/unit/test_app_dispatcher_live_prefixes_pr94.py`

### Task 5: Dispatch Message And Parser Root Seam

- Create: `tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py`
- Create: `tests/unit/test_common_parser_r1_root_contract.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/common/parser.py`
- Modify: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- Modify: `tests/unit/test_app_dispatch_message_live_router_pr101.py`
- Modify: `tests/unit/test_common_parser_live_command_helper_pr115.py`
- Modify: `tests/unit/test_common_parser_live_share_helpers_pr116.py`
- Modify: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Modify: `tests/contract/test_parser_phase_b_gate_contract.py`
- Test: `tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py`
- Test: `tests/unit/test_common_parser_r1_root_contract.py`
- Test: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- Test: `tests/unit/test_app_dispatch_message_live_router_pr101.py`
- Test: `tests/unit/test_common_parser_live_command_helper_pr115.py`
- Test: `tests/unit/test_common_parser_live_share_helpers_pr116.py`
- Test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Test: `tests/contract/test_parser_phase_b_gate_contract.py`

### Task 6: Share Compat Seam Lockdown

- Create: `tests/unit/test_share_service_r1_compat_contract.py`
- Create: `tests/unit/test_share_callback_compat_r1_contract.py`
- Modify: `tg_bot/features/share/service.py`
- Modify: `tg_bot/features/share/callback_compat.py`
- Modify: `tests/unit/test_share_service_signature_delegate_pr63.py`
- Modify: `tests/unit/test_pick_share_ui_live_prefix_pr90.py`
- Modify: `tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py`
- Modify: `tests/unit/test_share_callbacks_service_delegate_pr55.py`
- Modify: `tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py`
- Modify: `tests/unit/test_share_callbacks_dependency_registry.py`
- Test: `tests/unit/test_share_service_r1_compat_contract.py`
- Test: `tests/unit/test_share_callback_compat_r1_contract.py`
- Test: `tests/unit/test_share_service_signature_delegate_pr63.py`
- Test: `tests/unit/test_pick_share_ui_live_prefix_pr90.py`
- Test: `tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py`
- Test: `tests/unit/test_share_callbacks_service_delegate_pr55.py`
- Test: `tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py`
- Test: `tests/unit/test_share_callbacks_dependency_registry.py`

### Task 7: Ledger / CI / Execution Gate Handoff

- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- Test: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`

## Parallel Execution Topology

- `Stage 0`: `Task 1` 必须先做，先把 `R1` scope / stop condition / shared truth source 锁进 contract。
- `Stage 1`: `Task 2` 必须先于 `Task 3 / Task 4 / Task 5` 完成，因为 `router / dispatcher` 都直接消费 registry 或其邻接行为。
- `Stage 2`:
  - `Task 3` 与 `Task 4` 可以并行。
  - `Task 5` 必须在 `Task 3 / Task 4` 之后启动，因为它要基于新的 dispatcher / router seam 锁 parser root 与 dispatch_message seam。
- `Stage 3`: `Task 6` 在 `Task 5` 之后串行执行，避免 `share/service.py` 与 `callback_compat.py` 的 compat gate 被入口 root 变更反复打回。
- `Stage 4`: `Task 7` 串行收口 docs / ledger / completion gate。

### Task 1: 先把 R1 权威范围和停止条件锁进 contract / guardrail truth source

**Files:**
- Create: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tools/guardrail_targets.py`
- Modify: `tests/unit/tools/test_guardrail_targets.py`
- Test: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- Test: `tests/unit/tools/test_guardrail_targets.py`

- [ ] **Step 1: 先写失败 contract，锁 `R1` 只允许 8 个权威文件**

```python
R1_OWNER_WRITE_SET = [
    "tg_bot/app/router.py",
    "tg_bot/app/dispatcher.py",
    "tg_bot/app/dispatch_message.py",
    "tg_bot/app/feature_registry.py",
    "tg_bot/app/url_handler_registry.py",
    "tg_bot/common/parser.py",
    "tg_bot/features/share/service.py",
    "tg_bot/features/share/callback_compat.py",
]

R1_EXCLUDED_FILES = [
    "tg_bot/features/cloud115/__init__.py",
    "tg_bot/features/cloud115/service.py",
    "tg_bot/features/cloud115/offline_file_confirm.py",
    "tg_bot/app/parse_urls.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/features/share/callbacks.py",
]


def test_r1_scope_contract_locks_owner_write_set_and_exclusions() -> None:
    ledger = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    ci_doc = Path("docs/CI_LAYERED_STRATEGY.md").read_text(encoding="utf-8")
    registry = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")

    for path in R1_OWNER_WRITE_SET:
        assert path in ledger
        assert path in ci_doc
        assert path in registry
    for path in R1_EXCLUDED_FILES:
        assert path in ledger
```

- [ ] **Step 2: 跑 contract / guardrail tests，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py \
  tests/unit/tools/test_guardrail_targets.py
```

Expected:
- FAIL，失败点集中在 `R1` scope、exclusion、ledger / CI / guardrail truth source 尚未同步。

- [ ] **Step 3: 写最小实现，只同步 truth source，不碰 R1 生产实现**

要求：
- `tools/guardrail_targets.py` 增加 `R1` 严格路径目标。
- `docs/GOVERNANCE_LEDGER.md` 追加 `plan-tg-entry-chain-r1-root-cure` 审批记录，显式写出 owner write set / ancillary write set / stop condition。
- `docs/CI_LAYERED_STRATEGY.md` 补 `R1` 验证矩阵与停止条件说明。
- 本 step 不允许修改任何 `tg_bot/app/*` 或 `tg_bot/features/share/*` 生产代码。

- [ ] **Step 4: 复跑 contract / guardrail tests，并对 changed files 跑 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py \
  tests/unit/tools/test_guardrail_targets.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tools/guardrail_targets.py \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py \
  tests/unit/tools/test_guardrail_targets.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  docs/GOVERNANCE_LEDGER.md \
  docs/CI_LAYERED_STRATEGY.md \
  tools/guardrail_targets.py \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py \
  tests/unit/tools/test_guardrail_targets.py
git commit -m "test(governance): 锁定 tg 入口链 R1 范围与停止条件"
```

### Task 2: 先把 registry policy contract 钉死，不把 registry 当成普通 facade 去乱砍

**Files:**
- Create: `tests/unit/test_feature_registry_r1_policy_contract.py`
- Create: `tests/unit/test_url_handler_registry_r1_policy_contract.py`
- Modify: `tg_bot/app/feature_registry.py`
- Modify: `tg_bot/app/url_handler_registry.py`
- Modify: `tests/unit/test_app_callback_route_helpers_live_modules_pr110.py`
- Modify: `tests/unit/test_app_route_builders_live_registry_pr104.py`
- Modify: `tests/unit/test_app_router_live_helpers_pr109.py`
- Test: `tests/unit/test_feature_registry_r1_policy_contract.py`
- Test: `tests/unit/test_url_handler_registry_r1_policy_contract.py`
- Test: `tests/unit/test_app_callback_route_helpers_live_modules_pr110.py`
- Test: `tests/unit/test_app_route_builders_live_registry_pr104.py`

- [ ] **Step 1: 先写失败测试，锁 feature / URL registry 的 policy 真相**

```python
def test_feature_registry_merges_base_extra_disabled_in_stable_order() -> None:
    settings = SimpleNamespace(
        TG_BOT_FEATURES=["a", "b", "a"],
        TG_BOT_FEATURES_EXTRA=["c", "b"],
        TG_BOT_FEATURES_DISABLED=["b"],
    )
    assert _get_feature_module_names(settings) == ("a", "c")


def test_build_callback_routes_skips_import_failures_with_stable_contract() -> None:
    routes = build_callback_routes(builtin_routes=["builtin"])
    assert routes[0] == "builtin"
    assert "broken-feature" not in repr(routes)
```

- [ ] **Step 2: 跑 registry tests，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_feature_registry_r1_policy_contract.py \
  tests/unit/test_url_handler_registry_r1_policy_contract.py \
  tests/unit/test_app_callback_route_helpers_live_modules_pr110.py \
  tests/unit/test_app_route_builders_live_registry_pr104.py
```

Expected:
- FAIL，失败点集中在 registry allowlist / disable list / import failure / register failure 语义未被显式 contract 化。

- [ ] **Step 3: 写最小实现，显式化 registry policy，不以“删光动态导入”为目标**

要求：
- `feature_registry.py` 与 `url_handler_registry.py` 保留 config-driven registry 机制。
- 把 feature module name 解析、去重、禁用、异常日志 site 变成稳定 contract。
- 如需提取本地 helper、常量或 typed contract，必须仍留在同文件内完成；不允许新增未授权生产文件。
- 不允许修改 `command_router.py`、`dispatcher_cb_routes.py`、`handlers_*`。

- [ ] **Step 4: 复跑 registry tests，并对 changed files 跑 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_feature_registry_r1_policy_contract.py \
  tests/unit/test_url_handler_registry_r1_policy_contract.py \
  tests/unit/test_app_callback_route_helpers_live_modules_pr110.py \
  tests/unit/test_app_route_builders_live_registry_pr104.py \
  tests/unit/test_app_router_live_helpers_pr109.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tg_bot/app/feature_registry.py \
  tg_bot/app/url_handler_registry.py \
  tests/unit/test_feature_registry_r1_policy_contract.py \
  tests/unit/test_url_handler_registry_r1_policy_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tg_bot/app/feature_registry.py \
  tg_bot/app/url_handler_registry.py \
  tests/unit/test_feature_registry_r1_policy_contract.py \
  tests/unit/test_url_handler_registry_r1_policy_contract.py \
  tests/unit/test_app_callback_route_helpers_live_modules_pr110.py \
  tests/unit/test_app_route_builders_live_registry_pr104.py \
  tests/unit/test_app_router_live_helpers_pr109.py
git commit -m "refactor(tg_bot): 收紧入口链 registry policy seam"
```

### Task 3: 把 router 从动态入口 owner 收成显式 seam，但不深入 R2 / R4 邻接簇

**Files:**
- Create: `tests/unit/test_app_router_r1_entry_contract.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tests/unit/test_app_router_live_delegates_pr100.py`
- Modify: `tests/unit/test_app_router_live_helpers_pr109.py`
- Test: `tests/unit/test_app_router_r1_entry_contract.py`
- Test: `tests/unit/test_app_router_live_delegates_pr100.py`
- Test: `tests/unit/test_app_router_live_helpers_pr109.py`

- [ ] **Step 1: 先写失败测试，锁 router public seam 与 root responsibility**

```python
import ast
from pathlib import Path


ROUTER_PATH = Path("tg_bot/app/router.py")


def _public_function_names() -> set[str]:
    tree = ast.parse(ROUTER_PATH.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not node.name.startswith("_")
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def test_router_public_api_only_keeps_r1_entry_seams() -> None:
    assert _public_function_names() == {
        "build_share_route_trace",
        "build_url_handlers",
        "dispatch_and_consume_urls",
        "handle_plain_text",
        "handle_url_sets",
        "resolve_telegra_and_normalize_url_sets",
        "spawn_bg_task",
        "summarize_action_types",
    }


def test_router_source_does_not_expand_into_r2_or_r4_files() -> None:
    source = Path("tg_bot/app/router.py").read_text(encoding="utf-8")
    assert 'import_module("tg_bot.features.cloud115.__init__")' not in source
    assert 'import_module("tg_bot.common.parser_share")' not in source
```

- [ ] **Step 2: 跑 router tests，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_app_router_r1_entry_contract.py \
  tests/unit/test_app_router_live_delegates_pr100.py \
  tests/unit/test_app_router_live_helpers_pr109.py
```

Expected:
- FAIL，失败点集中在 router public seam、local helper 边界、或 root owner 仍不够显式。

- [ ] **Step 3: 写最小实现，只收 router root，不进入 handlers / parse_urls / callbacks 主体**

要求：
- `router.py` 只保留入口 root 该承担的 orchestration 与 seam。
- 如需收紧 helper / `__getattr__` / public exports，只能在 `router.py` 内完成。
- 不允许修改 `handlers_share.py`、`handlers_cloud115.py`、`parse_urls.py`、`share/callbacks.py`。

- [ ] **Step 4: 复跑 router tests，并对 changed files 跑 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_app_router_r1_entry_contract.py \
  tests/unit/test_app_router_live_delegates_pr100.py \
  tests/unit/test_app_router_live_helpers_pr109.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tg_bot/app/router.py \
  tests/unit/test_app_router_r1_entry_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tg_bot/app/router.py \
  tests/unit/test_app_router_r1_entry_contract.py \
  tests/unit/test_app_router_live_delegates_pr100.py \
  tests/unit/test_app_router_live_helpers_pr109.py
git commit -m "refactor(tg_bot): 收紧路由入口根 seam"
```

### Task 4: 把 dispatcher 从动态入口 owner 收成稳定 update root

**Files:**
- Create: `tests/unit/test_app_dispatcher_r1_entry_contract.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tests/unit/test_app_dispatcher_entry_contract.py`
- Modify: `tests/unit/test_app_dispatcher_live_modules_pr103.py`
- Modify: `tests/unit/test_app_dispatcher_live_prefixes_pr94.py`
- Test: `tests/unit/test_app_dispatcher_r1_entry_contract.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`
- Test: `tests/unit/test_app_dispatcher_live_modules_pr103.py`
- Test: `tests/unit/test_app_dispatcher_live_prefixes_pr94.py`

- [ ] **Step 1: 先写失败测试，锁 dispatcher 只保留 update root seam**

```python
import ast
from pathlib import Path


DISPATCHER_PATH = Path("tg_bot/app/dispatcher.py")


def _public_function_names() -> set[str]:
    tree = ast.parse(DISPATCHER_PATH.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not node.name.startswith("_")
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def test_dispatcher_public_api_only_keeps_update_entry_root() -> None:
    assert _public_function_names() == {
        "process_update",
        "build_update_context",
        "route_update",
    }


def test_dispatcher_source_does_not_keep_legacy_getattr_export_surface() -> None:
    source = Path("tg_bot/app/dispatcher.py").read_text(encoding="utf-8")
    assert "__getattr__" not in source or "process_message_update" not in source
```

- [ ] **Step 2: 跑 dispatcher tests，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_app_dispatcher_r1_entry_contract.py \
  tests/unit/test_app_dispatcher_entry_contract.py \
  tests/unit/test_app_dispatcher_live_modules_pr103.py \
  tests/unit/test_app_dispatcher_live_prefixes_pr94.py
```

Expected:
- FAIL，失败点集中在 dispatcher legacy export surface、update root seam 或 live module contract。

- [ ] **Step 3: 写最小实现，只收 dispatcher root，不修改 dispatch_callback / dispatcher_cb_routes**

要求：
- `dispatcher.py` 只保留 update 入口 root 该承担的 orchestration。
- 不允许修改 `dispatch_callback.py`、`dispatcher_cb_routes.py`、`command_router.py`。
- 如果去掉某些 legacy export，需要用测试证明外部 contract 已被更窄入口替代。

- [ ] **Step 4: 复跑 dispatcher tests，并对 changed files 跑 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_app_dispatcher_r1_entry_contract.py \
  tests/unit/test_app_dispatcher_entry_contract.py \
  tests/unit/test_app_dispatcher_live_modules_pr103.py \
  tests/unit/test_app_dispatcher_live_prefixes_pr94.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tg_bot/app/dispatcher.py \
  tests/unit/test_app_dispatcher_r1_entry_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tg_bot/app/dispatcher.py \
  tests/unit/test_app_dispatcher_r1_entry_contract.py \
  tests/unit/test_app_dispatcher_entry_contract.py \
  tests/unit/test_app_dispatcher_live_modules_pr103.py \
  tests/unit/test_app_dispatcher_live_prefixes_pr94.py
git commit -m "refactor(tg_bot): 收紧更新分发入口根"
```

### Task 5: 收紧 dispatch_message 与 parser root 的 canonical seam，不抢跑 R4

**Files:**
- Create: `tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py`
- Create: `tests/unit/test_common_parser_r1_root_contract.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/common/parser.py`
- Modify: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- Modify: `tests/unit/test_app_dispatch_message_live_router_pr101.py`
- Modify: `tests/unit/test_app_dispatch_message_live_parser_pr121.py`
- Modify: `tests/unit/test_app_dispatch_message_live_session_manager_pr122.py`
- Modify: `tests/unit/test_common_parser_live_command_helper_pr115.py`
- Modify: `tests/unit/test_common_parser_live_share_helpers_pr116.py`
- Modify: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Modify: `tests/unit/test_common_parser_live_patterns_pr120.py`
- Modify: `tests/contract/test_parser_phase_b_gate_contract.py`
- Test: `tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py`
- Test: `tests/unit/test_common_parser_r1_root_contract.py`
- Test: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- Test: `tests/unit/test_app_dispatch_message_live_router_pr101.py`
- Test: `tests/unit/test_app_dispatch_message_live_parser_pr121.py`
- Test: `tests/unit/test_app_dispatch_message_live_session_manager_pr122.py`
- Test: `tests/unit/test_common_parser_live_command_helper_pr115.py`
- Test: `tests/unit/test_common_parser_live_share_helpers_pr116.py`
- Test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Test: `tests/unit/test_common_parser_live_patterns_pr120.py`
- Test: `tests/contract/test_parser_phase_b_gate_contract.py`

- [ ] **Step 1: 先写失败测试，锁 dispatch_message / parser 的 R1 责任边界**

```python
import ast
from pathlib import Path


DISPATCH_MESSAGE_PATH = Path("tg_bot/app/dispatch_message.py")
PARSER_PATH = Path("tg_bot/common/parser.py")


def _public_function_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not node.name.startswith("_")
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def test_dispatch_message_r1_contract_only_keeps_message_entry_public_surface() -> None:
    assert _public_function_names(DISPATCH_MESSAGE_PATH) == {
        "authorize_message_user",
        "dispatch_message_payload",
        "normalize_message_or_edited_message",
        "process_message_update",
    }


def test_dispatch_message_r1_source_does_not_keep_legacy_live_lookup_export_bridge() -> None:
    source = DISPATCH_MESSAGE_PATH.read_text(encoding="utf-8")
    assert '__getattr__(name: str)' not in source
    assert 'globals().get("parse_incoming_text"' not in source
    assert 'globals().get("parse_incoming_message"' not in source


def test_parser_root_contract_replaces_dynamic_pattern_exports_with_explicit_re_exports() -> None:
    source = PARSER_PATH.read_text(encoding="utf-8")
    assert 'def _url_re()' not in source
    assert 'def _tmdb_explicit_re()' not in source
    assert 'def _tmdb_re()' not in source
    assert 'def __getattr__(name: str):' not in source
    assert "from tg_bot.common.patterns import URL_RE, TMDB_EXPLICIT_RE, TMDB_RE" in source
```

- [ ] **Step 2: 跑 dispatch_message / parser tests，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py \
  tests/unit/test_common_parser_r1_root_contract.py \
  tests/unit/test_app_dispatch_message_live_helpers_pr106.py \
  tests/unit/test_app_dispatch_message_live_router_pr101.py \
  tests/unit/test_app_dispatch_message_live_parser_pr121.py \
  tests/unit/test_app_dispatch_message_live_session_manager_pr122.py \
  tests/unit/test_common_parser_live_command_helper_pr115.py \
  tests/unit/test_common_parser_live_share_helpers_pr116.py \
  tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py \
  tests/unit/test_common_parser_live_patterns_pr120.py \
  tests/contract/test_parser_phase_b_gate_contract.py
```

Expected:
- FAIL，失败点集中在 `dispatch_message.py` 仍通过 `__getattr__` 暴露 legacy live lookup seam，或 `parser.py` 仍保留 `_url_re / _tmdb_* / __getattr__` 的动态 pattern export 旧实现，而对应的 live-pattern 合同还没同步迁移。

- [ ] **Step 3: 写最小实现，只收 R1 seam，不做 broad-exception / parser_share 专项**

要求：
- `dispatch_message.py` 只处理 dynamic seam 与 parser entry contract。
- `parser.py` 只处理 root delegate / re-export / public seam。
- `dispatch_message.py` 的目标态是：对外只保留 `authorize_message_user / dispatch_message_payload / normalize_message_or_edited_message / process_message_update` 这组公开入口；`parse_incoming_text / parse_incoming_message / tg_audit_trim / emit_message_audit_logs / SESSION_MANAGER` 等 legacy bridge 不再通过 `__getattr__` 对外兜售。
- `parser.py` 的目标态是：保留 `URL_RE / TMDB_EXPLICIT_RE / TMDB_RE` 的 live pattern contract，但从 `__getattr__ + _url_re/_tmdb_*` 动态导出迁到显式 canonical import / re-export；不要把已有 live-pattern 行为合同直接删没了。
- 不允许修改 `tg_bot/common/parser_share.py`、`tg_bot/app/parse_urls.py`、`tg_bot/features/share/callbacks.py`。
- 不允许以“顺手整理异常”为理由修改 broad catch policy。

- [ ] **Step 4: 复跑 dispatch_message / parser tests，并对 changed files 跑 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py \
  tests/unit/test_common_parser_r1_root_contract.py \
  tests/unit/test_app_dispatch_message_live_helpers_pr106.py \
  tests/unit/test_app_dispatch_message_live_router_pr101.py \
  tests/unit/test_app_dispatch_message_live_parser_pr121.py \
  tests/unit/test_app_dispatch_message_live_session_manager_pr122.py \
  tests/unit/test_common_parser_live_command_helper_pr115.py \
  tests/unit/test_common_parser_live_share_helpers_pr116.py \
  tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py \
  tests/unit/test_common_parser_live_patterns_pr120.py \
  tests/contract/test_parser_phase_b_gate_contract.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tg_bot/app/dispatch_message.py \
  tg_bot/common/parser.py \
  tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py \
  tests/unit/test_common_parser_r1_root_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tg_bot/app/dispatch_message.py \
  tg_bot/common/parser.py \
  tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py \
  tests/unit/test_common_parser_r1_root_contract.py \
  tests/unit/test_app_dispatch_message_live_helpers_pr106.py \
  tests/unit/test_app_dispatch_message_live_router_pr101.py \
  tests/unit/test_app_dispatch_message_live_parser_pr121.py \
  tests/unit/test_app_dispatch_message_live_session_manager_pr122.py \
  tests/unit/test_common_parser_live_command_helper_pr115.py \
  tests/unit/test_common_parser_live_share_helpers_pr116.py \
  tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py \
  tests/unit/test_common_parser_live_patterns_pr120.py \
  tests/contract/test_parser_phase_b_gate_contract.py
git commit -m "refactor(tg_bot): 收紧消息分发与解析入口 seam"
```

### Task 6: 收紧 share compat seam，锁“可保留但不准继续长”

**Files:**
- Create: `tests/unit/test_share_service_r1_compat_contract.py`
- Create: `tests/unit/test_share_callback_compat_r1_contract.py`
- Modify: `tg_bot/features/share/service.py`
- Modify: `tg_bot/features/share/callback_compat.py`
- Modify: `tests/unit/test_share_service_signature_delegate_pr63.py`
- Modify: `tests/unit/test_pick_share_ui_live_prefix_pr90.py`
- Modify: `tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py`
- Modify: `tests/unit/test_share_callbacks_service_delegate_pr55.py`
- Modify: `tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py`
- Modify: `tests/unit/test_share_callbacks_dependency_registry.py`
- Modify: `tests/unit/test_share_submit_workflow.py`
- Test: `tests/unit/test_share_service_r1_compat_contract.py`
- Test: `tests/unit/test_share_callback_compat_r1_contract.py`
- Test: `tests/unit/test_share_service_signature_delegate_pr63.py`
- Test: `tests/unit/test_pick_share_ui_live_prefix_pr90.py`
- Test: `tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py`
- Test: `tests/unit/test_share_callbacks_service_delegate_pr55.py`
- Test: `tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py`
- Test: `tests/unit/test_share_callbacks_dependency_registry.py`
- Test: `tests/unit/test_share_submit_workflow.py`

- [ ] **Step 1: 先写失败测试，锁 compat seam 的允许与禁止**

```python
from pathlib import Path


PRODUCTION_ROOTS = (
    "tg_bot",
    "application",
    "services",
    "core",
    "integrations",
    "notifier",
    "bootstrap",
    "forward_bridge",
    "domain",
    "web_access",
    "ports",
    "settings",
    "crawler",
)


def test_callback_compat_production_import_surface_is_empty() -> None:
    offenders: list[str] = []
    for root in PRODUCTION_ROOTS:
        root_path = Path(root)
        if not root_path.exists():
            continue
        for path in root_path.rglob("*.py"):
            normalized = path.as_posix()
            source = path.read_text(encoding="utf-8")
            if "callback_compat" in source:
                offenders.append(normalized)
    assert offenders == []


def test_callback_compat_contract_is_legacy_export_zone_only() -> None:
    source = Path("tg_bot/features/share/callback_compat.py").read_text(encoding="utf-8")
    assert "build_share_entry_trace" in source
    assert "import_module(\"tg_bot.features.share.service\")" not in source
    assert "import_module(\"tg_bot.features.share.share_submit_workflow\")" in source


def test_share_service_contract_stays_thin_and_does_not_grow_registry_or_owner_logic() -> None:
    source = Path("tg_bot/features/share/service.py").read_text(encoding="utf-8")
    assert "_EXPORT_MAP" in source
    assert "register_callbacks" not in source
    assert "register_commands" not in source
    assert "build_share_entry_trace" not in source


def test_share_callback_owner_contract_stays_on_dependency_registry_not_on_callback_compat() -> None:
    source = Path("tests/unit/test_share_callbacks_dependency_registry.py").read_text(encoding="utf-8")
    segment = source.split("def test_share_callbacks_owner_uses_dependency_registry_without_compat_import", 1)[1]
    assert "callback_compat" not in segment
```

- [ ] **Step 2: 跑 share compat tests，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_service_r1_compat_contract.py \
  tests/unit/test_share_callback_compat_r1_contract.py \
  tests/unit/test_share_service_signature_delegate_pr63.py \
  tests/unit/test_pick_share_ui_live_prefix_pr90.py \
  tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py \
  tests/unit/test_share_callbacks_service_delegate_pr55.py \
  tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py \
  tests/unit/test_share_callbacks_dependency_registry.py \
  tests/unit/test_share_submit_workflow.py
```

Expected:
- FAIL，失败点集中在受控生产根目录内仍存在 `callback_compat` 依赖，或 owner-side contract 还不足以阻止“legacy compat 还在但主链继续吃它”的假完成态。

- [ ] **Step 3: 写最小实现，只锁 compat seam，不把 callbacks 主体并入**

要求：
- `service.py` 仍可保留 thin compatibility facade，但必须明确 canonical module / local exports / allowed surface。
- `callback_compat.py` 仍可保留 legacy live lookup seam，但要把“新生产代码禁止依赖”落实为 contract / doc / ledger 口径。
- “新生产代码禁止依赖”合同必须只扫描受控生产根目录，不得全仓字符串扫到 `.worktrees/`、`.codex/`、`.venv/` 等旁路目录。
- 若仓库当前不存在生产代码对 `callback_compat.py` 的直接依赖，也要把“生产 import surface 为空、owner-side contract 继续防回流”写进 contract / ledger，而不是只靠一个天然会绿的空扫测试。
- 不允许修改 `tg_bot/features/share/callbacks.py`。

- [ ] **Step 4: 复跑 share compat tests，并对 changed files 跑 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_service_r1_compat_contract.py \
  tests/unit/test_share_callback_compat_r1_contract.py \
  tests/unit/test_share_service_signature_delegate_pr63.py \
  tests/unit/test_pick_share_ui_live_prefix_pr90.py \
  tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py \
  tests/unit/test_share_callbacks_service_delegate_pr55.py \
  tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py \
  tests/unit/test_share_callbacks_dependency_registry.py \
  tests/unit/test_share_submit_workflow.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tg_bot/features/share/service.py \
  tg_bot/features/share/callback_compat.py \
  tests/unit/test_share_service_r1_compat_contract.py \
  tests/unit/test_share_callback_compat_r1_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tg_bot/features/share/service.py \
  tg_bot/features/share/callback_compat.py \
  tests/unit/test_share_service_r1_compat_contract.py \
  tests/unit/test_share_callback_compat_r1_contract.py \
  tests/unit/test_share_service_signature_delegate_pr63.py \
  tests/unit/test_pick_share_ui_live_prefix_pr90.py \
  tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py \
  tests/unit/test_share_callbacks_service_delegate_pr55.py \
  tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py \
  tests/unit/test_share_callbacks_dependency_registry.py \
  tests/unit/test_share_submit_workflow.py
git commit -m "refactor(tg_bot): 锁定 share 兼容出口边界"
```

### Task 7: 回写 ledger / CI completion gate，形成 R1 handoff

**Files:**
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- Test: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`

- [ ] **Step 1: 写失败 contract，锁 R1 完成态必须写回 ledger / CI**

```python
def test_r1_completion_gate_mentions_registry_root_parser_and_share_compat() -> None:
    ledger = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    ci_doc = Path("docs/CI_LAYERED_STRATEGY.md").read_text(encoding="utf-8")
    assert "feature_registry/url_handler_registry policy contract" in ledger
    assert "router/dispatcher/dispatch_message/parser/share compat" in ci_doc
```

- [ ] **Step 2: 跑 completion gate test，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py
```

Expected:
- FAIL，失败点集中在 ledger / CI 尚未回写完成态。

- [ ] **Step 3: 写最小实现，回写 R1 完成证据**

要求：
- `docs/GOVERNANCE_LEDGER.md` 记录 R1 完成态、关键验证命令、stop condition 未被触发的证据。
- `docs/CI_LAYERED_STRATEGY.md` 补 R1 推荐验证矩阵与执行顺序。
- 不新增新的生产代码变更。

- [ ] **Step 4: 复跑 completion gate test，并对 changed files 跑 ruff / markdown lint if available**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  docs/GOVERNANCE_LEDGER.md \
  docs/CI_LAYERED_STRATEGY.md \
  tests/contract/test_tg_entry_chain_r1_scope_contract.py
git commit -m "docs(governance): 回写 tg 入口链 R1 完成关口"
```

## Verification Matrix

- `Task 1`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_tg_entry_chain_r1_scope_contract.py tests/unit/tools/test_guardrail_targets.py`
- `Task 2`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_feature_registry_r1_policy_contract.py tests/unit/test_url_handler_registry_r1_policy_contract.py tests/unit/test_app_callback_route_helpers_live_modules_pr110.py tests/unit/test_app_route_builders_live_registry_pr104.py`
- `Task 3`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_r1_entry_contract.py tests/unit/test_app_router_live_delegates_pr100.py tests/unit/test_app_router_live_helpers_pr109.py`
- `Task 4`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_r1_entry_contract.py tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_app_dispatcher_live_prefixes_pr94.py`
- `Task 5`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py tests/unit/test_common_parser_r1_root_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py tests/unit/test_app_dispatch_message_live_router_pr101.py tests/unit/test_common_parser_live_command_helper_pr115.py tests/unit/test_common_parser_live_share_helpers_pr116.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/contract/test_parser_phase_b_gate_contract.py`
- `Task 6`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_service_r1_compat_contract.py tests/unit/test_share_callback_compat_r1_contract.py tests/unit/test_share_service_signature_delegate_pr63.py tests/unit/test_pick_share_ui_live_prefix_pr90.py tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py tests/unit/test_share_callbacks_service_delegate_pr55.py tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py tests/unit/test_share_callbacks_dependency_registry.py`
- 所有实现任务完成后：
  - `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/app/router.py tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/feature_registry.py tg_bot/app/url_handler_registry.py tg_bot/common/parser.py tg_bot/features/share/service.py tg_bot/features/share/callback_compat.py`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_tg_entry_chain_r1_scope_contract.py`
  - `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/app/router.py tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/feature_registry.py tg_bot/app/url_handler_registry.py tg_bot/common/parser.py tg_bot/features/share/service.py tg_bot/features/share/callback_compat.py`

## Final Completion Criteria

- `R1` 的 8 个权威文件全部完成 contract-first 收口。
- `feature_registry.py`、`url_handler_registry.py` 的 registry policy contract 已显式化。
- `router.py`、`dispatcher.py`、`dispatch_message.py`、`parser.py` 的入口 root seam 已可静态追踪。
- `share/service.py`、`callback_compat.py` 被锁为可保留但不得继续长的 compat seam。
- 未触发任何 `R2 / R3 / R4` stop condition。
- `docs/GOVERNANCE_LEDGER.md` 与 `docs/CI_LAYERED_STRATEGY.md` 已回写 R1 完成态与验证矩阵。
