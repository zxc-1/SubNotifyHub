# Governance Remediation Overall Execution Scheme

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to execute this scheme wave-by-wave. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `2026-04-13` 这批“工程门禁、热点 owner、配置入口、异常策略、通知链路、测试资产”治理问题拆成可串行推进的执行波次，避免再造一个新的大一统治理文档。

**Architecture:** 本文件只负责 orchestration，不直接替代任何对象级 plan。真正的文件边界、测试、命令和提交粒度以下面列出的对象级 plan 为准；本文件只定义依赖关系、共享写集冲突、波次顺序和 review checkpoint。

**Tech Stack:** Python 3.12、pytest、repo-local guardrails、FastAPI、Telegram bot modules、Markdown governance docs

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

## Scope

- 本文件只编排以下对象级 plan：
  - `docs/superpowers/plans/2026-04-13-engineering-guardrails-and-local-entry-rollout.md`
  - `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
  - `docs/superpowers/plans/2026-04-13-share-hotpath-deproxy-rollout.md`
  - `docs/superpowers/plans/2026-04-13-admin-config-schema-registry-rollout.md`
  - `docs/superpowers/plans/2026-04-13-exception-policy-governance-rollout.md`
  - `docs/superpowers/plans/2026-04-13-notifier-runtime-hotspot-rollout.md`
  - `docs/superpowers/plans/2026-04-13-test-asset-rationalization-rollout.md`
- 本文件明确不负责：
  - 直接改业务代码
  - 合并这些对象级 plan 的写集
  - 绕过现有 `ledger / CI / pre-commit / contract` 真相源

## Canonical Registry

| 对象 | 计划文件 | 当前问题 | 默认顺序 |
| --- | --- | --- | --- |
| 工程门禁与本地入口 | `2026-04-13-engineering-guardrails-and-local-entry-rollout.md` | `run_guardrails` 与 `tree_clean` 本地不可随手绿，CI / pre-commit / docs 存在多处同步面 | `Wave 0` |
| Crawler Admin Facade Follow-up | `2026-04-13-crawler-admin-facade-followup-rollout.md` | `services/crawler/usecases.py` 仍持有 facade、deps、snapshot glue、私有符号耦合 | `Wave 1` |
| Admin Config Schema Registry | `2026-04-13-admin-config-schema-registry-rollout.md` | `admin/routes_config.py` 仍手工维护 mapping、mask、codec、special merge | `Wave 1` |
| Exception Policy Governance | `2026-04-13-exception-policy-governance-rollout.md` | `except Exception` 分布过广，fail-fast / fail-open 没有统一矩阵 | `Wave 2` |
| Share Hotpath Deproxy | `2026-04-13-share-hotpath-deproxy-rollout.md` | `callbacks.py`、`parser_share.py`、`decision_rules.py` 继续靠代理层和大模块承载真实 owner | `Wave 3` |
| Notifier Runtime Hotspot | `2026-04-13-notifier-runtime-hotspot-rollout.md` | `notifier/worker.py`、`telegram_notifier.py` 仍过胖，阶段态与 transport/pipeline 边界不够清晰 | `Wave 3` |
| Test Asset Rationalization | `2026-04-13-test-asset-rationalization-rollout.md` | 超长 contract / unit 文件开始变成新的维护热点 | `Wave 4` |

## Status Snapshot (2026-04-22)

- [x] `Wave 0` 已完成：`tools.check_tree_clean.py`、`tools.run_guardrails.py` 与本地统一入口已落地，fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails --mode local` 退出 `0`。
- [x] `Wave 1` 已完成：`Crawler Admin` 与 `Admin Config` owner 收口已落地，且 `2026-04-19` 的 `Checkpoint B remediation` 已回填到原 rollout 边界说明。
- [x] `Wave 2` 已完成：异常策略矩阵、关键路径 contract 与 broad-exception baseline 已对齐；fresh 验证 `tests/contract/test_exception_policy_rollout_contract.py` 与 `tests/contract/test_no_broad_exception_outside_boundaries.py` 通过。
- [x] `Wave 3` 已完成：`phase-b-parser-gate-unlock` 已在 ledger 落账，`Share Hotpath` 与 `Notifier Runtime` owner 收口完成；fresh 验证 parser gate / share phase-c contract 通过。
- [x] `Wave 4` 已完成：测试 helper 下沉、热点测试拆分与剩余 contract complexity 收口后，fresh 验证 `pytest --collect-only -q` 收集稳定为 `595` 行，`tools.check_modularity --paths tests/contract tests/unit` 退出 `0`。

## Shared Write-Set Rules

- `docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`.github/workflows/ci.yml`、`.pre-commit-config.yaml` 一律视为全局共享写集。
- 同一波次内，只允许一个 implementer 修改上述全局共享文件。
- `tg_bot/common/parser_share.py` 同时属于 `Exception Policy` 与 `Share Hotpath` 的共享热点，因此 `Exception Policy` 里关于 parser 的清理必须先于 `Share Hotpath` 的 owner 重构。
- `admin/routes_config.py` 同时属于 `Admin Config` 与 `Exception Policy` 的共享热点，因此 `Admin Config` 的 schema/registry 落地要先于 `Exception Policy` 对该文件的宽泛异常清理。
- `tests/contract/test_engineering_guardrails_rollout_contract.py` 与 `tests/contract/test_governance_guardrails_contract.py` 视为工程真相源测试，不得与业务重构 task 同时修改。
- `Share Hotpath` 仍受 `Parser gate` 约束；即使排在 `Wave 3`，也必须继承 `2026-04-13-governance-remediation-spec.md` 中的前置 gate 规则。

## Parallel Matrix

| 组合 | 是否允许并行 | 原因 |
| --- | --- | --- |
| Engineering + 任意业务对象 | 禁止 | 门禁口径和本地入口是后续所有 plan 的裁判，必须先稳定 |
| Crawler Admin + Admin Config | 允许 | 生产代码写集分离，仅共享少量 docs/ledger，由主代理串行落账 |
| Admin Config + Exception Policy | 不建议 | 共享 `admin/routes_config.py`，先 schema 化再清异常更稳 |
| Exception Policy + Share Hotpath | 禁止 | 共享 `tg_bot/common/parser_share.py` |
| Share Hotpath + Notifier Runtime | 允许 | 代码写集分离，测试集也基本独立 |
| Test Asset Rationalization + 任何业务 plan | 不建议 | 超长测试拆分会放大 merge 冲突，放到最后最稳 |

## Wave Plan

### Wave 0: 恢复门禁可信度

- [x] **Step 1: 完成 Engineering plan 的 Task 1**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/unit/tools/test_check_modularity.py \
  tests/unit/tools/test_check_layering.py
```

Expected:
- 当前红灯被显式锁定

- [x] **Step 2: 完成 Engineering plan 的 Task 2-4**

结果要求：
- `tools/check_tree_clean.py` 支持 `release-surface` 与 `worktree-hygiene`
- `tools/run_guardrails.py` 支持本地模式与 CI 模式
- 本地统一入口脚本存在且文档说明完成

- [x] **Step 3: Wave 0 结束条件**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails --mode local
```

Expected:
- 开发机默认工作流可执行
- 若失败，失败原因是“真实代码/测试问题”，不是 `.venv / __pycache__ / Python 版本漂移`

### Wave 1: 收口管理面 owner

- [x] **Step 1: 并行启动 Crawler Admin 与 Admin Config 两条 plan**

限制：
- Crawler Admin implementer 不得修改 `admin/routes_config.py`
- Admin Config implementer 不得修改 `services/crawler/*`

- [x] **Step 2: 每条 plan 只先做 Task 1**

目的：
- 先补 contract / route boundary 红灯
- 不在第一步就直接搬大段逻辑

- [x] **Step 3: Wave 1 结束条件**

Expected:
- `services/crawler/usecases.py` 不再直接 import sibling private symbols
- `admin/routes_config.py` 的 field registry 已建立
- 是否进入 `Wave 2` 的裁决只以 `Admin Config Task 1` 完成状态为准；codec seam 明确属于 `Admin Config Task 2`，在 `Wave 2` 前不作为硬前置

### Wave 2: 统一异常策略，再清关键 fail-open

- [x] **Step 1: 执行 Exception Policy plan 的 Task 1**

要求：
- 先写矩阵与 contract
- 不直接全仓清 `except Exception`

- [x] **Step 2: 只清第一批关键路径**

范围：
- `bootstrap/bootstrap_app_factory.py`
- `bootstrap/bootstrap_wiring.py`
- `admin/routes_config.py`
- `tg_bot/common/parser_share.py`

- [x] **Step 3: Wave 2 结束条件**

Expected:
- fail-fast / degrade-with-log / best-effort 三档已成文
- 新的异常 contract 能区分关键链路与非关键链路

### Wave 3: 处理主业务热点

- [x] **Step 1: 先确认 `Parser gate` 已解锁，再并行启动 Share Hotpath 与 Notifier Runtime**

Run:

```bash
rg -n "### phase-b-parser-gate-unlock" docs/GOVERNANCE_LEDGER.md
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_parser_output_shape_contract.py \
  tests/unit/test_parser_url_sets_output_shape.py
```

Expected:
- `docs/GOVERNANCE_LEDGER.md` 中存在当前有效的 `phase-b-parser-gate-unlock`
- parser corpus / contract / output shape 锁保持通过
- 若任一检查失败，`Share Hotpath` 不得启动；`Notifier Runtime` 可继续独立推进

限制：
- Share implementer 不得修改 `notifier/*`
- Notifier implementer 不得修改 `tg_bot/*`、`application/usecases/share_resolver/*`

- [x] **Step 2: 每条 plan 按对象内 task 串行推进**

要求：
- Share 先去代理层，再拆 parser，再收 decision owner
- Notifier 先锁 worker 边界，再拆 telegram notifier pipeline

- [x] **Step 3: Wave 3 结束条件**

Expected:
- `callbacks.py` 不再承担模块级依赖代理
- `notifier/worker.py` 不再自持大段 enqueue / lifecycle / retry glue

### Wave 4: 测试资产瘦身

- [x] **Step 1: 执行 Test Asset plan**

要求：
- 先抽 helper，再拆超长文件
- 不改变测试语义与收集数

- [x] **Step 2: Wave 4 结束条件**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest --collect-only -q
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tests/contract tests/unit
```

Expected:
- collect 结果稳定
- 测试热点文件体量明显下降

## Review Checkpoints

- `Checkpoint A`
  - Wave 0 结束后
  - 确认门禁工具链可信，再允许触碰业务热点
- `Checkpoint B`
  - Wave 1 结束后
  - 确认管理面 owner 收口没有扩大写集
- `Checkpoint C`
  - Wave 2 结束后
  - 确认异常策略没有把关键启动链路改成误降级
- `Checkpoint D`
  - Wave 3 结束后
  - 确认 share / notifier 热点没有互相污染

## Stop Conditions

- 任一 plan 触碰未在该 plan `File Map` 中声明的核心业务热点时，立即停下。
- 任一 plan 导致 `tools.run_guardrails --mode local` 重新退化成“默认不可执行”，立即回滚该波次。
- 任一 plan 让 `tests/contract/test_governance_guardrails_contract.py`、`tests/contract/test_hotspot_guardrails_phase2_contract.py`、`tests/contract/test_no_broad_exception_outside_boundaries.py` 失稳，立即停止并补证据。
