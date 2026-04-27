# R4B TG Entry Exception Policy Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `dispatch_message.py`、`parse_urls.py`、`parser_share.py` 的异常边界分成明确策略档位，并补齐当前 baseline 对 `dispatch_message.py` 与 `parse_urls.py` 的扫描缺口。

**Architecture:** 先锁 baseline gap 与 handoff 前置，再分别处理 message entry、URL parse、share parser 三条边界，最后串行回写 baseline / docs / contract。`dispatch_message.py` 必须等 `R1` 完成后再写。

**Tech Stack:** Python 3.12、pytest、Telegram bot message entry、parser exception policy、baseline guardrails

---

## 2026-04-27 核查状态

- 状态：`done`
- 已落实：R4B 已完成 TG 入口消息分发、URL 解析入口与分享链接解析兼容的 exception policy 分档；`tests/contract/test_r4_tg_entry_scope_contract.py`、`tests/unit/test_dispatch_message_exception_policy_r4_contract.py`、`tests/unit/test_parse_urls_exception_policy_r4_contract.py`、`tests/unit/test_parser_share_exception_policy_r4_contract.py` 已锁定 baseline gap、R1 handoff 与策略分档。
- 未落实：无；`router.py`、`dispatcher.py`、`feature_registry.py`、`url_handler_registry.py` 与 `tg_bot/common/parser.py` 未被 R4B 回写。
- 关键证据：`tg_bot/app/dispatch_message.py`、`tg_bot/app/parse_urls.py`、`tg_bot/common/parser_share.py`、`tools/baselines/broad_exception_paths.txt`、`tests/contract/test_r4_tg_entry_scope_contract.py`、`tests/unit/test_dispatch_message_exception_policy_r4_contract.py`、`tests/unit/test_parse_urls_exception_policy_r4_contract.py`、`tests/unit/test_parser_share_exception_policy_r4_contract.py`

**Truth Sources:**
- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`
- `docs/EXCEPTION_HANDLING.md`
- `tests/contract/test_exception_policy_rollout_contract.py`
- `tests/contract/test_governance_guardrails_contract.py`

**Preconditions:**
- `R1` 已 handoff，`tg_bot/app/dispatch_message.py` 不再与入口动态边界治理并写。
- 以下共享写集只能串行回写，任何时刻若被 `R4A / R4C / R4D` 或其他波次占用，必须立即停止：
  - `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - `docs/GOVERNANCE_LEDGER.md`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `docs/EXCEPTION_HANDLING.md`
  - `tools/baselines/broad_exception_paths.txt`
  - `tools/guardrail_targets.py`

## Scope

- 权威生产写集：
  - `tg_bot/app/dispatch_message.py`
  - `tg_bot/app/parse_urls.py`
  - `tg_bot/common/parser_share.py`
- 当前 baseline 已覆盖：
  - `tg_bot/common/parser_share.py`
- 当前 baseline 未覆盖：
  - `tg_bot/app/dispatch_message.py`
  - `tg_bot/app/parse_urls.py`

### Task 1: 锁 tg entry baseline gap 与 handoff 前置

**Files:**
- Create: `tests/contract/test_r4_tg_entry_scope_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Test: `tests/contract/test_r4_tg_entry_scope_contract.py`

- [ ] **Step 1: 写失败 contract，锁 baseline gap、shared-file responsibility 与 `R1` handoff 前置**
- [ ] **Step 2: 运行合同测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_tg_entry_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 3: 回写 docs truth source**
  - 仅在共享写集空闲时串行执行；若共享写集正被其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑合同测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_r4_tg_entry_scope_contract.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "docs(exception): 锁定 tg 入口分档前置"`

### Task 2: `dispatch_message.py` exception policy 分档

**Files:**
- Create: `tests/unit/test_dispatch_message_exception_policy_r4_contract.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- Test: `tests/unit/test_dispatch_message_exception_policy_r4_contract.py`
- Test: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`

- [ ] **Step 1: 写失败测试，区分用户拒绝、helper live import、UI 回刷、payload dispatch 策略档**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dispatch_message_exception_policy_r4_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- [ ] **Step 3: 写最小实现，不回碰 `R1` 动态边界 contract**
- [ ] **Step 4: 复跑测试**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dispatch_message_exception_policy_r4_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(tg_bot): 分档消息入口异常策略"`

### Task 3: `parse_urls.py` 与 `parser_share.py` exception policy 分档

**Files:**
- Create: `tests/unit/test_parse_urls_exception_policy_r4_contract.py`
- Create: `tests/unit/test_parser_share_exception_policy_r4_contract.py`
- Modify: `tg_bot/app/parse_urls.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py`
- Modify: `tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py`
- Modify: `tests/unit/test_common_parser_share_live_helpers_pr119.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_parse_urls_exception_policy_r4_contract.py`
- Test: `tests/unit/test_parser_share_exception_policy_r4_contract.py`
- Test: `tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py`
- Test: `tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py`
- Test: `tests/unit/test_common_parser_share_live_helpers_pr119.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，锁 telegra/share parser 边界的三档策略**
- [ ] **Step 2: 运行测试，确认当前先红**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_parse_urls_exception_policy_r4_contract.py tests/unit/test_parser_share_exception_policy_r4_contract.py tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py tests/unit/test_common_parser_share_live_helpers_pr119.py tests/contract/test_no_broad_exception_outside_boundaries.py`
- [ ] **Step 3: 写最小实现并串行回写 baseline**
  - 仅在 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/EXCEPTION_HANDLING.md`、`docs/GOVERNANCE_LEDGER.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py` 全部空闲时串行执行；若任一共享写集正被其他波次占用，立即停止并等待 handoff。
- [ ] **Step 4: 复跑 baseline / contract / guardrail tests**
  - Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_parse_urls_exception_policy_r4_contract.py tests/unit/test_parser_share_exception_policy_r4_contract.py tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py tests/unit/test_common_parser_share_live_helpers_pr119.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_governance_guardrails_contract.py`
- [ ] **Step 5: 提交**
  - Commit: `git commit -m "refactor(parser): 分档 URL 与 share 解析异常策略"`

## Stop Conditions

- 一旦需要修改 `router.py`、`dispatcher.py`、`feature_registry.py`、`url_handler_registry.py` 或 `tg_bot/common/parser.py`，立即停止。
- 一旦 `R1` 未 handoff 就试图改 `dispatch_message.py`，立即停止。
- 一旦 `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt` 或 `tools/guardrail_targets.py` 被其他波次占用，立即停止，禁止并行回写共享真相源。
