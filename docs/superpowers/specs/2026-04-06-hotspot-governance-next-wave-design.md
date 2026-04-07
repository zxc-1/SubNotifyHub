# Hotspot Governance 0406 Follow-up Spec

## 背景

`2026-04-05` 的热点治理总纲已经定义了主线热点簇、阶段顺序、分层规则和 guardrail 原则，但 `0406` 深读继续暴露出两段都需要改代码的 follow-up 工作：

1. 已经升格为当前 follow-up 波次的 3 组高风险热点：
   - `Crawler Pipeline`
   - `TG 分享入口`
   - `Cloak Backend`
2. 已经具备独立施工条件、但不适合继续散成额外入口文件的 next-wave 修正包：
   - `NQ-01 ~ NQ-10`

`0406` 的正确收口方式不是继续维护 `roadmap + next-wave rollout + 主 rollout` 三套入口，也不是把第二段代码计划硬降成口头 backlog，而是把两段修正统一并进同一套正式 `spec + plan`，同时继续服从 `0405` 的主线真相源。

## 目标

1. 把 `Crawler Pipeline`、`TG 分享入口`、`Cloak Backend` 收敛成 3 个边界清晰、可分别执行的热点治理对象。
2. 把 `NQ-01 ~ NQ-10` 明确纳入同一份正式 follow-up plan，不再散成独立 roadmap / next-wave 入口。
3. 保持 `0405` 主线口径稳定，不再让 `0406` 文档伪装成第二套总纲或第二套主计划，但也不再漏掉第二段代码修正内容。
4. 给执行者一份完整、单入口、可回归、可拆 PR 的 `0406` 代码修正方案。

## 约束

- 所有 `0406` 代码修正都走 TDD：先写失败测试，再做最小实现，再跑定向回归，再提交。
- 所有子域都必须保持小 PR 粒度；计划可以合并成一份，代码提交不能混成一个大锅。
- 过渡结构继续按 `0405 design` 的定义处理：
  - compat facade
  - lazy wrapper
  - barrel export
  - function bag handler
- 过渡结构允许短期保留，但禁止继续吸入新逻辑。
- 新增行为锁必须优先覆盖：
  - 输出 shape
  - 路由 / 编排决策
  - degraded / fallback 语义
  - 错误分类或失败回执
- 若拆分后新增模块，只允许把真实 owner 下沉到新模块，旧热点文件回退为 thin facade / orchestrator / compat surface，不能继续把新逻辑灌回原热点。
- 共享写集任务必须先声明串行关系；同一真实 owner、同一入口文件、同一热点抽象上的任务，不得被表述成可自由并行推进。
- `0406` 只保留一个正式 spec 和一个正式 plan，不再维护独立 roadmap 文件与 next-wave 总包文件。

## 现状校准（2026-04-06 仓库静态核对）

- 本节用于区分 `0406` 的目标态与仓库现状；若与下文“目标结构”冲突，以本节和配套 plan 中的 task 状态总表作为当前状态说明。
- 当前核对结论：
  - `Task 1 / 2 / 5 / 8 / 12 / 13 / 16`：`部分存在`
  - `Task 14`：`基本已缓解，但测试矩阵未补齐`
  - `Task 3 / 4 / 6 / 7 / 9 / 10 / 11 / 15`：`仍存在`
- 文件与测试落地校准：
  - 计划中涉及的 `12` 个新增 owner / runtime 代码文件当前均未创建。
  - 计划中显式列出的 `25` 个 `Test:` 目标当前仅已有 `5` 个：
    - `tests/unit/crawler/test_run_job_pr3.py`
    - `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
    - `tests/unit/test_share_callbacks_pr2.py`
    - `tests/unit/web_access/test_stealth_backends.py`
    - `tests/unit/web_access/test_cloak_backend_pr3.py`
- 分域现状：
  - `Crawler Pipeline`：discover helper 与 detail stage flow 已开始拆分，但 integration 行为锁、trace / cursor seam 与 owner 下沉仍未完成。
  - `TG 分享入口` 与 `Cloud115 / dispatcher`：入口编排仍分散在 `router.py`、`callbacks.py`、`resolve_no_tmdb.py`、`dispatcher.py`、`handlers_cloud115.py`、`type_hub_usecase.py`，共享写集未收口。
  - `Cloak Backend` 与 infra follow-up：部分失败语义已有 unit coverage，但 `cloak_backend.py` 仍过厚，integration flow 锁与 owner 文件未落地。
  - `Share Resolver` 与 `Dashboard`：TMDB payload builder / parser、dashboard degraded-path 已有局部缓解，但仍缺专用 contract / matrix 测试，不能视作完整收口。
  - `HDHive` 与 logging：长循环编排拆分、自诊断 owner 与对应测试仍未开始。

## 与 0405 主线关系

- `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - 继续定义热点治理的上位目标、主阶段顺序、分层规则和过渡结构政策。
- `docs/superpowers/plans/2026-04-05-hotspot-governance-rollout.md`
  - 继续作为主线 rollout 的执行来源，控制 `Guardrails -> Crawler -> Parser -> Forward Bridge -> Dedup Factory` 这条治理主链。
- 本文档与配套的 `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
  - 是一套合法的 follow-up `spec + plan`
  - 负责 `0406` 补充识别出的两段代码修正工作
  - 不把自己声明成新的上位 spec，也不替代 `0405` 主线 rollout

冲突规则：

1. 如果 `0406` follow-up 方案与 `0405` 主线总纲在阶段顺序、边界政策或 guardrail 口径上发生冲突，必须暂停受影响的 `0406` task，把冲突点回送到 `0405 spec / rollout` review；在 `0405` 真相源修订获批或拿到显式例外批准前，不得继续执行受影响 task。
2. 如果没有冲突，则允许 `0406` 作为单独批准、单独执行的 follow-up 波次存在；但它仍必须服从下文声明的 phase gate 与 follow-up exception 规则，不能把“合法 follow-up”误读成“独立主线”。
3. 若问题属于“当前已生效的主线阶段顺序或门禁现状”，仍以 `0405` 真相源和仓库现状为准，不把 `0406` 目标态误写成现状。

### Gate 映射与 follow-up exception

| 范围 | 对应 task | gate / 例外 | 启动条件 |
| --- | --- | --- | --- |
| `Crawler Pipeline` | `Task 1 ~ Task 2` | `Gate A` | 可作为当前 follow-up 波次默认开工项；仍需先补行为锁再收口 owner。 |
| `TG Crawler` workflow 锁 | `Task 10` | `Gate A` | 只允许锁定 crawler 交互工作流，不得借机扩写到 parser / dispatcher 主入口。 |
| `Cloak Backend`、异常 runtime template、`HDHive`、logging 自诊断 | `Task 5 ~ Task 6`、`Task 9`、`Task 15 ~ Task 16` | `Gate A exception` | 仅当 `owner code write set` 保持在各自隔离子域内，且不触碰 `parser / forward_bridge / dedup` 热点文件时，允许作为 infra follow-up 例外推进；`ancillary write set` 仅允许测试文件、审批记录文件与必要文档锚点越出子域，但不得承载新业务逻辑；一旦 `owner code write set` 扩张，必须停回 review。 |
| `TG 分享入口`、Cloud115 / dispatcher 入口收口、`MediaHelp` 工作流、share resolver 深水区 | `Task 3 ~ Task 4`、`Task 7 ~ Task 8`、`Task 11 ~ Task 13` | `Gate B` | 这些任务会触碰 TG 入口分发、share resolver 或 dispatcher 入口，不得早于 `Parser` gate 解锁；若需提前执行，必须以显式 follow-up exception 单独批准。 |
| dashboard degraded-path | `Task 14` | `Gate C opportunistic only` | 只允许在 `Forward Bridge` 阶段已解锁、且相关工作已触碰 dashboard 路径时顺带补齐；不得作为 `0406` 当前波次的独立先行 task。 |
| dedup 主治理 | 无 | `Gate D` | `0406` 当前不包含任何 `Dedup Factory` 主治理 task；若后续写集扩展到 dedup 主体，只能退回 `0405` 主线 review。 |

#### 例外批准记录规范

- `显式例外批准`、`单独批准`、`停回 review 后获批继续` 都不能靠口头描述或会话里的临时同意；必须落成仓库内可追溯记录。
- 批准主体：
  - 当前任务的人类 owner / 审阅者
  - 如冲突会改动 `0405` 真相源，则必须回到 `0405 spec / rollout` review 获批
- 批准载体：
  - `docs/GOVERNANCE_LEDGER.md` 的 `## 0406 Follow-up Exceptions（模板）` 区段中新增一条 follow-up exception / conflict resolution 记录
  - 同时在 `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md` 的对应 task 或 `Execution Handoff` 区段写明该记录引用
- 最小记录字段：
  - `task id / task name`
  - `approval type`：`Gate A exception` / `early Gate B execution` / `standalone Task 14 exception` / `conflict resolution`
  - `approved by`
  - `approval date`
  - `owner code write set`
  - `ancillary write set`：仅允许测试文件、审批记录文件与必要的文档锚点引用
  - `stop condition / rollback trigger`
  - `evidence link`：对应 review 结论、PR、commit 或文档锚点
- 没有上述记录时，执行者必须视为“未获批”，不得把会话里的口头描述当成有效例外。
- 对 `Gate A exception`，`docs/GOVERNANCE_LEDGER.md`、该 task 对应测试文件与必要文档锚点都视为允许的 `ancillary write set`，但它们不能承载新的业务 owner、控制流或配置真相。

## 活跃修正带

### A. 升格热点波次

#### 1. Crawler Pipeline

**治理对象**

- `crawler/pipeline/run_job.py`
- `crawler/pipeline/job_prepare_flow.py`
- `crawler/pipeline/job_persist_flow.py`
- `crawler/pipeline/job_finalize_flow.py`

**当前症状**

- `run_job.py` 同时承担阶段编排、游标状态、失败回滚和可观测性拼装，已经具备新的“万能 orchestrator”倾向。
- pipeline 虽然和主 `Crawler` 簇强相关，但写集与回归面可以独立控制，适合作为 `0406` 的 follow-up 子域。

**目标结构**

- `run_job.py` 只保留入口编排与兼容导出。
- 阶段运行时和游标状态拆到独立 owner：
  - `job_cursor_state.py`
  - `job_stage_runtime.py`

#### 2. TG 分享入口

**治理对象**

- `tg_bot/app/router.py`
- `tg_bot/features/share/callbacks.py`
- `tg_bot/features/share/resolve_no_tmdb.py`

**当前症状**

- 分享提交、订阅回流、无 TMDB 回退和入口分流分散在多个热点文件里，导致“入口层 / workflow / compat side-entry”边界混乱。

**目标结构**

- `router.py` 只保留入口分发。
- `callbacks.py` 不再独占主流程。
- `resolve_no_tmdb.py` 回退成 side-entry / compat surface。
- 新 owner 明确落到：
  - `share_submit_workflow.py`
  - `share_subscription_gateway.py`
  - `share_entry_context.py`

#### 3. Cloak Backend

**治理对象**

- `web_access/executors/stealth_backends/cloak_backend.py`
- `web_access/executors/stealth_backends/cloak_support.py`

**当前症状**

- challenge 判定、session 创建、navigation、状态抽取和错误映射揉在一个 backend 入口里。

**目标结构**

- `cloak_backend.py` 回退为 backend 装配、兼容导出和边界错误映射入口。
- challenge / session / navigation 分别下沉到独立 owner：
  - `cloak_challenge_state.py`
  - `cloak_session_runtime.py`
  - `cloak_navigation.py`

### B. Next-Wave 修正包

`NQ-01 ~ NQ-10` 不是纯 future queue，而是同一份 follow-up plan 的第二执行带。它们仍然是正式代码修正任务，只是不再单独占一个 plan 文件。

#### 1. 影子实现与入口收口

- `NQ-01` Cloud115 离线提交收口
- `NQ-02` Dispatcher 入口瘦身与影子 helper 清退

目标：

- 清退第二套业务真相
- 收回单一入口 owner
- 用 contract test 锁住提交 / 分发语义

#### 2. 基础设施模板与公共治理

- `NQ-03` HTTP / DB 异常 runtime template 收口
- `NQ-10` Logging fail-open 自诊断补强

目标：

- 统一异常运行时模板
- 保留 fail-open 行为同时补最小可观测性

#### 3. 真实交互工作流测试锁

- `NQ-04` TG Crawler 交互工作流测试锁
- `NQ-05` MediaHelp 交互编排测试锁
- `NQ-08` Dashboard degraded-path 测试矩阵

目标：

- 把真实用户交互与降级路径冻结成 workflow / degraded contract
- 避免只有 helper / delegate coverage，没有主链行为锁

#### 4. Share Resolver 与后台任务深水区治理

- `NQ-06` TMDB Detail 调用预算收缩
- `NQ-07` TMDB Payload 契约显式化
- `NQ-09` HDHive 自动签到编排拆分

目标：

- 收缩不必要的外部调用
- 显式化 payload builder / parser owner
- 把长循环服务拆成 planner / lock / executor 明确边界

#### NQ 明细约束表

| NQ | 治理对象 | 目标结构 / owner | 先补行为锁 | 启动条件 |
| --- | --- | --- | --- | --- |
| `NQ-01` | `tg_bot/app/handlers_cloud115.py`、`tg_bot/app/router.py`、`tg_bot/features/type_hub/type_hub_usecase.py` | 离线提交只保留单一 submit owner，清退影子入口 | `job_id`、`error_code`、回执 shape | `Gate B`；与 `Task 3 / 4 / 8` 共享入口写集，必须串行 |
| `NQ-02` | `tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/dispatch_audit.py`、`tg_bot/app/dispatch_callback.py` | `dispatcher.py` 回退为 process-update 入口，helper 下沉 | 导出集合、route delegation、callback / audit 分发 contract | `Gate B`；与 `NQ-01` 串行，且不得抢在分享入口收口前改 dispatcher 主入口 |
| `NQ-03` | `core/http/exception_handler.py`、`core/exceptions/db_handler.py` | 共用 `runtime_template` owner，统一 sync / async 错误运行时 | sync / async parity、HTTP / DB 错误策略一致性 | `Gate A exception`；`owner code write set` 超出异常 runtime 模板即停回 review，测试文件、审批记录与必要文档锚点按 `ancillary write set` 处理 |
| `NQ-04` | `tg_bot/features/crawler/handlers.py` | 把 crawler 面板交互冻结成单一 workflow contract | `panel -> search -> deliver -> run -> callback` 顺序 | `Gate A`；不得顺手改 parser / dispatcher 主入口 |
| `NQ-05` | `tg_bot/features/mediahelp/handlers.py` | 锁定 MediaHelp 菜单与执行编排，不新建第二套入口真相 | `menu -> detail -> select_dir -> execute` 顺序 | 默认按 `Gate B` 执行；若写集严格限制在 `handlers + tests`，可走显式例外审批 |
| `NQ-06` | `application/usecases/share_resolver/tmdb_lookup_parts.py` | 先收缩 detail 调用预算，再谈 payload / builder 演进 | detail call budget、short-circuit 语义 | `Gate B`；必须先于 `NQ-07` 稳定 |
| `NQ-07` | `application/usecases/share_resolver/tmdb_lookup_parts.py`、`flow_candidate_helpers.py`、`tmdb_candidate_flow.py`、`flow_types.py` | 显式化 payload builder / parser owner，禁止调用方手拼 dict | payload shape、字段集合、builder owner | `Gate B`；与 `NQ-06` 共享写集，必须串行 |
| `NQ-08` | `services/dashboard/usecases.py` | 只补 degraded-path 契约，不借机把 dashboard 变成独立主任务 | `partial`、`degraded_components`、fallback 语义 | `Gate C opportunistic only`；只有当同一已批准执行批次或同一 PR 中已有非 `NQ-08` 工作先触碰 `services/dashboard/usecases.py` 或 `tests/unit/test_dashboard_services_usecase.py` 时才可 piggyback；否则必须补一条 `standalone Task 14 exception` 批准记录 |
| `NQ-09` | `core/services/hdhive_checkin.py` | 拆成 `planner / lock / executor` 明确 owner 链 | `owner_chain`、长循环编排顺序 | `Gate A exception`；`owner code write set` 仅限 `HDHive` 子域，测试、审批记录与必要文档锚点按 `ancillary write set` 处理 |
| `NQ-10` | `core/logging/logging_setup.py` | 补 fail-open 自诊断 owner，不改变 fail-open 总体策略 | diagnostic report 次数、fallback 可观测性 | `Gate A exception`；`owner code write set` 仅限 logging 初始化子域，测试、审批记录与必要文档锚点按 `ancillary write set` 处理 |

### 共享写集与串行规则

- `tg_bot/app/router.py` 是 `Task 3 / 4 / 7` 的共享入口文件；这些 task 只能串行推进，不得并行切 PR。
- `tg_bot/app/dispatcher.py` 与 `tg_bot/app/dispatch_*` 是 `Task 7 / 8` 的共享入口链；必须先稳定离线提交 contract，再收紧 dispatcher 入口。
- `application/usecases/share_resolver/tmdb_lookup_parts.py` 是 `Task 12 / 13` 的共享 owner；必须先锁调用预算，再做 payload builder 显式化。
- `services/dashboard/usecases.py` 只允许机会式 piggyback，不允许通过“当前没人改所以我先改”来规避 `Gate C`。
- 任一 task 一旦把写集扩展进 `parser / forward_bridge / dedup factory` 主热点，当前 spec 即失效，必须停回 `0405` 主线 review。

## 活跃计划集

| 执行带 | 计划文件 | 覆盖范围 | 执行要求 |
| --- | --- | --- | --- |
| 升格热点波次 | `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md` | `Task 1 ~ Task 6` | 先行为锁，再 owner 收口 |
| next-wave 修正包 | `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md` | `Task 7 ~ Task 16` | 按子域独立推进，单独验证、单独提交 |

## 非目标

1. 不重写 `0405` 已批准的主线阶段顺序。
2. 不把 `0406` 写成新的 roadmap annex。
3. 不在没有行为锁的前提下直接大拆 `run_job.py`、分享入口链路、`cloak_backend.py` 或 `NQ-*` 涉及的热点模块。
4. 不把所有 `0406` 子域混成同一个 PR；计划可以统一成一份，代码提交仍必须按子域拆分。

## 验收标准

1. `0406` 目录口径只保留一份正式 spec 和一份正式 plan，不再额外维护 roadmap / next-wave 双入口。
2. 正式 plan 保留 `For agentic workers` 头部、`## File Map`、`### Task N`、5 步循环、定向命令、提交命令、`## Review Loop`、`## Execution Handoff`。
3. `NQ-01 ~ NQ-10` 明确存在于正式 plan 内，而不是被降回纯 future queue。
4. 冲突处理必须明确收敛到“暂停受影响 task -> 回到 `0405` review -> 获批后继续”，不能把 `0406` 写成可直接改主线真相源的入口。
5. 每个 `NQ` 都必须在 spec 或 plan 中显式写出治理对象、先补行为锁、目标 owner 和启动条件；不能只剩主题名与抽象目标。
6. 正式 plan 必须显式标出 `Gate A / B / C / D` 映射、follow-up exception 和共享写集串行关系。
7. 任一执行者阅读本文和对应 plan 后，都能明确知道：
   - `0405` 仍是主线真相源
   - `0406` 是合法的 follow-up 代码修正方案
   - `0406` 里有两段正式代码修正内容，而不是只剩 3 个热点簇
   - 哪些 task 当前可启动，哪些必须等待 gate 或显式例外批准
