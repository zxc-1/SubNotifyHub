# Hotspot Governance 0412 Overall Execution Scheme

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to execute this scheme wave-by-wave. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `2026-04-12` 这批 8 份 hotspot governance plan 收口成一份单容器可执行的总方案，明确哪些对象可以并行、哪些必须串行、哪些受 gate 阻塞，以及每一波次的 review / ledger / merge 节奏。

**Architecture:** 本文件不是新的“大一统实现 plan”，也不替代 8 份对象级 plan；它只负责 orchestration。真正的代码边界、测试、提交和 gate 细节仍以下面列出的对象级 plan 为准。本文件只定义单容器下的执行波次、并行矩阵、共享写集冲突规则、review checkpoint 与 blocked 对象的解锁条件。

**Tech Stack:** Python 3.12、pytest、repo-local governance docs/ledger、single-container subagent-driven rollout

---

## Scope

- 本文件只负责以下 8 份 `2026-04-12` plan 的统一编排：
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-parser-gate-unlock.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-dedup-factory-phase-d-rollout.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-crawler-admin-entry-rollout.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-crawler-pipeline-runtime-seam-rollout.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-share-resolver-decision-owner-rollout.md`
  - `docs/superpowers/plans/2026-04-12-hotspot-governance-logging-fail-open-runtime-rollout.md`
- 本文件明确不负责：
  - 改写上述 8 份 plan 的对象级边界
  - 把多个对象的代码实现混到同一个 task
  - 覆盖 `2026-04-08-hotspot-governance-master-spec.md` 的 phase 顺序

## Canonical Registry

| 对象 | 阶段 | 计划文件 | 当前状态 | 并行口径 |
| --- | --- | --- | --- | --- |
| Parser | `Phase B` | `2026-04-12-hotspot-governance-parser-gate-unlock.md` | 已解锁 | 与 crawler admin / crawler pipeline 可并行 |
| TG 分享入口链 | `Phase C` | `2026-04-12-hotspot-governance-tg-entry-chain-rollout.md` | 已完成 | 与 Cloud115 Offline Entry 的共享热点已收口，不再占用 `router.py / dispatcher.py` |
| Cloud115 Offline Entry | `Phase C` | `2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md` | 已完成 | `router.py / dispatcher.py` 的 offline 共享热点已收口 |
| Dedup Factory | `Phase D` | `2026-04-12-hotspot-governance-dedup-factory-phase-d-rollout.md` | 已完成 | 当前线程 owner 已显式提前 unlock，owner 抽离、消费者重布线与 broad-exception baseline 均已收口 |
| Crawler Admin | `Phase C` | `2026-04-12-hotspot-governance-crawler-admin-entry-rollout.md` | 已完成 | 与 parser / crawler pipeline 可并行 |
| Crawler Pipeline | `Phase C` | `2026-04-12-hotspot-governance-crawler-pipeline-runtime-seam-rollout.md` | 已完成 | 与 parser / crawler admin 可并行 |
| Share Resolver | `Phase C` | `2026-04-12-hotspot-governance-share-resolver-decision-owner-rollout.md` | 已完成 | 可与 TG entry 并行，但不得共享写集 |
| Logging | `Phase D` | `2026-04-12-hotspot-governance-logging-fail-open-runtime-rollout.md` | 已完成 | 当前线程 owner 已显式提前 unlock，formatter/filter/bootstrap owner 与 legacy dead code 均已收口 |

## Single-Container Working Rules

- 这是单容器执行方案，不使用多 worktree、多容器、多分叉工作副本。
- 允许并行派 fresh subagent，但所有子代理都在同一容器、同一工作树里工作。
- 单容器下同时进行的 implementer 数量默认不超过 `3`。
- 主代理负责：
  - 派发任务
  - 汇总 review
  - 串行写 `docs/GOVERNANCE_LEDGER.md`
  - 决定进入下一波次
- 子代理负责：
  - 在被批准的对象级 plan 内执行单个 task
  - 不得顺手扩写到别的 plan owner

## Shared Write-Set Rules

- `docs/GOVERNANCE_LEDGER.md` 一律视为全局共享写集。
- 单容器下不允许两个 implementer 同时修改 `docs/GOVERNANCE_LEDGER.md`。
- `router.py / dispatcher.py` 视为 `TG Entry` 与 `Cloud115 Offline Entry` 的共享热点文件，因此这两份 plan 必须串行。
- parser 解锁记录 `phase-b-parser-gate-unlock` 是 `TG Entry`、`Cloud115 Offline Entry`、`Share Resolver` 的统一前置 gate。
- `Phase D` 对象不允许因为“正好没人做”就抢跑；没有 unlock 就只能停在 gate / blocked task。

## Parallel Matrix

| 组合 | 是否允许并行 | 原因 |
| --- | --- | --- |
| Parser + Crawler Admin | 允许 | 核心代码写集分离，仅共享 `GOVERNANCE_LEDGER.md`，由主代理串行写即可 |
| Parser + Crawler Pipeline | 允许 | 核心代码写集分离，仅共享 `GOVERNANCE_LEDGER.md` |
| Crawler Admin + Crawler Pipeline | 允许 | `services/crawler/usecases.py` 与 `crawler/pipeline/run_job.py` 分离 |
| Share Resolver + TG Entry | 允许 | parser 解锁后两者核心写集分离；仍需主代理串行落账 |
| TG Entry + Cloud115 Offline Entry | 禁止 | 共享 `router.py / dispatcher.py`，且 cloud115 plan 明确要求晚于 TG entry 稳定 |
| Share Resolver + Cloud115 Offline Entry | 不建议 | 虽无直接重叠 owner，但 cloud115 受 TG entry 链条前置限制，放同一波次只会制造排队 |
| Logging 收口验证 + 任意已完成对象 | 允许 | 仅做验证 / 文档收口，不再扩写主线 owner |
| Logging 结构拆分（历史） + 任意主线对象 | 历史记录 | 当前线程已完成，不再处于抢跑风险 |
| Dedup 结构拆分（历史） + 任意主线对象 | 历史记录 | 当前线程已完成，不再处于 blocked 管理 |

## Wave Plan

### Wave 0: Gate / Ledger Bootstrap

- [ ] **Step 1: 主代理统一建本轮 orchestrator checklist**

输出一份单轮执行 checklist，至少包含：
- 当前波次对象
- 当前波次 implementer 分配
- 当前波次 reviewer 分配
- 本波次需要由主代理串行写入的 ledger 条目

- [ ] **Step 2: 主代理确认 blocked 对象不误开工**

检查以下事实：
- `TG Entry` / `Cloud115 Offline Entry` / `Share Resolver` 仍未在 parser gate 解锁前启动
- `Logging` / `Dedup` 的旧 blocked 记录仅保留为历史过程，不再作为当前执行限制

- [ ] **Step 3: 若需要新审批记录，统一由主代理串行写 ledger**

Run: `rg -n "phase-b-parser-gate-unlock|plan-crawler-admin-phase-c|plan-crawler-pipeline-phase-c|plan-share-resolver-phase-c|phase-d-logging-fail-open-unlock|phase-d-dedup-factory-unlock" docs/GOVERNANCE_LEDGER.md`
Expected: 只允许主代理根据当前波次补充对应记录，不允许 implementer 各写各的。

### Wave 1: 并行启动三条不互踩的主线

**对象：**
- Parser
- Crawler Admin
- Crawler Pipeline

- [ ] **Step 1: 派 3 个 fresh implementer，分别只盯一个对象**

限制：
- Parser implementer 不得碰 `tg_bot/features/share/*`、`application/usecases/share_resolver/*`
- Crawler Admin implementer 不得碰 `crawler/pipeline/*`
- Crawler Pipeline implementer 不得碰 `services/crawler/usecases.py`

- [ ] **Step 2: 每个 implementer 只执行各自 plan 的 Task 1**

目标：
- Parser：先补 dedicated contract
- Crawler Admin：先锁 facade / route contract
- Crawler Pipeline：先锁 runtime seam contract

- [ ] **Step 3: 主代理串行收 review 和 ledger**

要求：
- 每完成一个 task，都要先 review 再决定是否进入下一 task
- 若 task 需要 ledger 回写，一律由主代理落

- [ ] **Step 4: Wave 1 完成条件**

只有同时满足以下条件才算 Wave 1 结束：
- parser plan 至少已把 `phase-b-parser-gate-unlock` 所需证据链补齐到可回写状态
- crawler admin Task 1 稳定
- crawler pipeline Task 1 稳定

### Wave 2: parser 解锁后的双并行

**前置：**
- `docs/GOVERNANCE_LEDGER.md` 中已存在当前有效的 `phase-b-parser-gate-unlock`

**对象：**
- Share Resolver
- TG Entry

- [ ] **Step 1: 先由主代理确认 parser gate 已真正落账**

Run: `rg -n "phase-b-parser-gate-unlock" docs/GOVERNANCE_LEDGER.md`
Expected: 能定位到当前有效记录；否则整波次不得启动。

- [ ] **Step 2: 派 2 个 fresh implementer 并行启动**

限制：
- Share Resolver implementer 不得碰 `tg_bot/features/share/*`
- TG Entry implementer 不得碰 `application/usecases/share_resolver/*`
- 两者都不得自行写 ledger

- [ ] **Step 3: 严格按对象内 task 串行推进**

要求：
- Share Resolver 只按 `Task 1 -> Task 2 -> Task 3`
- TG Entry 只按 `Task 1 -> Task 2 -> Task 3`
- 不允许把两份 plan 混成一个 PR / 一个 task

- [ ] **Step 4: Wave 2 完成条件**

只有同时满足以下条件才算 Wave 2 结束：
- share resolver 当前 task 已过 review
- TG entry 当前 task 已过 review
- `router.py / dispatcher.py` 没有待解冲突

### Wave 3: 串行推进 Cloud115 Offline Entry

**前置：**
- parser gate 已解锁
- TG Entry 对应 task 已稳定，且共享 `router.py / dispatcher.py` 的改动已收口

- [ ] **Step 1: 主代理确认 TG Entry 当前分支已稳定**

检查：
- TG entry plan 当前 task 已 review 通过
- `router.py / dispatcher.py` 没有未收口变更

- [ ] **Step 2: 单 implementer 启动 Cloud115 Offline Entry**

限制：
- 不允许再并发任何会修改 `router.py / dispatcher.py` 的任务

- [ ] **Step 3: Cloud115 plan 内部仍按 `Task 1 -> Task 2 -> Task 3` 串行**

要求：
- 回执 contract 先锁
- router / type-hub offline 入口再收
- dispatcher offline helper 最后清退

### Wave 4: Logging 历史波次记录

- [x] **Step 1: 初始阶段先以 blocked 记录锁 gate，随后在显式 unlock 后完成 Logging 全量收口**

结果：
- ledger 已从历史 `logging-phase-d-blocked` 收口到当前 `phase-d-logging-fail-open-unlock`
- formatter / filter / bootstrap 拆分与 legacy dead code 清理均已完成

- [x] **Step 2: 显式 unlock 后，Logging `Task 2 -> Task 3` 已执行完成**

检查：
- `docs/GOVERNANCE_LEDGER.md` 中必须存在当前有效的 `phase-d-logging-fail-open-unlock`

### Wave 5: Dedup 历史波次记录

- [x] **Step 1: 初始阶段先做 dedup gate 核查，随后在显式 unlock 后完成 Phase D**

Run: `rg -n "phase-d-dedup-factory-unlock|phase-b-parser-gate-unlock" docs/GOVERNANCE_LEDGER.md`
Expected: parser gate 已满足；旧 blocked gate 仅保留为历史记录，当前线程已显式提前 unlock。

- [x] **Step 2: 显式 unlock 后，Dedup Task 2-4 已执行完成**

说明：
- 当前总方案不再把 dedup 作为 blocked plan 保留；已完成对象只保留验证与文档收口动作。

## Review Checkpoints

- 每个对象级 plan 完成一个 task 后，都要经过一轮 reviewer 审查。
- 若 reviewer 报硬问题：
  - 先修当前 task
  - 再重审
  - 不得带着未处理 finding 进入下一 task
- 若 reviewer 通道失效：
  - 主代理做 fallback review
  - 只要有真实 finding，就必须回写到对应 plan 的 `Review Loop`

## Stop Conditions

- 任一 implementer 试图同时修改 `docs/GOVERNANCE_LEDGER.md`
- 任一 parser-dependent 对象在 parser gate 未解锁前启动
- `TG Entry` 与 `Cloud115 Offline Entry` 同时修改 `router.py / dispatcher.py`
- `Logging Task 2-3` 或 `Dedup Task 2-4` 在无 unlock 条件时抢跑
- 任一对象级 plan 的 reviewer finding 未清零就想进入下一个 task

## Recommended Start Order

- `第一波并行启动`
  - `Parser`
  - `Crawler Admin`
  - `Crawler Pipeline`
- `第二波并行启动`
  - `Share Resolver`
  - `TG Entry`
- `第三波串行启动`
  - `Cloud115 Offline Entry`
- `第四波机会式`
  - `Logging（历史波次，当前仅保留验证与文档收口）`
- `第五波历史记录`
  - `Dedup（历史波次，当前仅保留验证与文档收口）`

## Review Loop

- `2026-04-12` Iteration 1：本文件基于 8 份对象级 plan、其 gate 约束、共享写集和单容器限制收口为 orchestration 文档，不新增对象级实现边界。
- `2026-04-12` Iteration 2：主代理复核并行矩阵、wave 顺序、ledger 串行规则和 blocked 条件，确保不与现有对象级 plan 冲突。
- `2026-04-12` Iteration 3：Crawler Pipeline 已补完 Task 2 的 spec review / code quality review / fallback 自检链，当前 registry 状态更新为“Task 1-2 已完成，Task 3 待启动”，与对象级 plan 保持一致。
- `2026-04-12` Iteration 4：Crawler Pipeline 对象内 Task 3 也已完成并通过对象级验证，但 final global contract `tests/contract/test_no_broad_exception_outside_boundaries.py` 仍被 share-resolver 侧 broad-exception baseline 漂移阻塞；registry 状态因此更新为“对象内 Task 1-3 已完成，global contract 阻塞”。
- `2026-04-12` Iteration 5：broad-exception baseline 已补齐 share-resolver / crawler-admin 的 owner 迁移路径并按扫描器顺序重排；`PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py` 现已通过，Crawler Admin 与 Crawler Pipeline registry 状态统一更新为“已完成”。
- `2026-04-12` Iteration 6：Phase D 尾部对象先以最小 blocked 口径完成 gate 锁定：Logging 新增 `tests/contract/test_logging_phase_d_contract.py` 并在 ledger 落 `logging-phase-d-blocked`；Dedup 复核 parser gate 后先在 ledger 落 `dedup-phase-d-blocked`。
- `2026-04-12` Iteration 7：当前线程 owner 显式批准“这两个卡住的现在做”后，Logging 与 Dedup 两条 Phase D 已同步 unlock 并落地完成。fresh 验证包括：`PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py tests/unit/test_core_logging_package_live_exports_pr76.py tests/contract/test_structured_log_properties.py tests/contract/test_logging_color_properties.py`、`PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`、`PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`，以及对应 modularity 检查均通过。Canonical registry 因此更新为“Logging / Dedup 均已完成”。

## Execution Handoff

- 推荐执行方式：`Subagent-Driven`
- 单容器推荐并发上限：`3`
- 推荐立即启动的第一波对象：
  - `Parser`
  - `Crawler Admin`
  - `Crawler Pipeline`
