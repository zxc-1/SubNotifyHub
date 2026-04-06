# Hotspot Governance Design

## 背景

当前仓库的“屎山代码”已经不是单点问题，而是多种复杂度同时叠加：

- 超长函数：例如 `forward_bridge/subscriptions_tasks.py` 中的 `_create_mediahelp_sub_task_impl`、`tg_bot/common/parser.py` 中的 `parse_incoming_text`
- 职责混杂：配置读取、状态探测、外部调用、DTO 组装、日志降级混在同一模块
- 分支爆炸：主流程里同时承担 heuristics、fallback、side-effects 和错误映射
- broad except 泛滥：非 boundary 层也存在大量 `except Exception`
- 解析 / 编排 / IO 糊在一起：纯规则逻辑无法独立测试，编排层也无法稳定收口
- 热点模块反复被改但边界不清：compat facade、barrel export、function bag handler 仍被当作正式边界使用

仓库并非没有治理基础。现有护栏与治理资产包括：

- `tools/check_modularity.py`
- `tools/check_layering.py`
- `tools/scan_swallowed_exceptions.py`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`
- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/MODULE_STRUCTURE.md`
- `docs/EXCEPTION_HANDLING.md`
- `docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`

问题不在于“完全没治理”，而在于：

1. 现有治理规则还没有全部变成 merge gate。
2. 治理对象经常仍按“单文件”理解，而不是按“热点簇 + 调用面 + compat 层”理解。
3. 过渡结构没有被显式标记成过渡结构，导致拆分后仍旧靠旧出口回流耦合。

## 目标

1. 建立一个以“热点簇”为单位的治理蓝图，而不是继续按坏味道零散补洞。
2. 明确第一波治理顺序、真实边界和回归保护面，避免一上来拆错主线。
3. 把 `broad except`、复杂度、分层依赖、compat facade 管理统一进可执行门禁。
4. 为后续 rollout 提供唯一真相源，避免新旧 spec / plan / ledger 双轨运行。

## 非目标

1. 不做全仓一次性重构。
2. 不追求 90 天内清完全部历史债务。
3. 不优先处理低 churn、低风险、已基本收口的模块。
4. 不重写现有业务行为，只在补足行为锁后做边界回正。

## 唯一真相源

本设计文档是“热点治理总纲”，属于上位设计口径。

与现有文档的关系如下：

- `docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
  - 继续保留，作为既有 Solution A 活跃计划集的来源
  - 受本总纲约束，不再独立扩展出与本总纲冲突的 rollout 顺序
- `docs/GOVERNANCE_LEDGER.md`
  - 继续作为 PR 准入和治理门禁台账
  - 受本总纲约束，增加热点簇和过渡结构口径
- `docs/MODULE_STRUCTURE.md`
  - 继续作为模块边界与 exact-name contract 的历史资产
- `docs/EXCEPTION_HANDLING.md`
  - 继续作为异常策略现状文档
  - 本总纲新增“层级异常政策”作为后续修订依据

补充约束：

- 若 `ledger / 旧 spec / rollout plan` 与本总纲在治理顺序、热点分组、边界判定上冲突，以本总纲为准。
- 若问题是“当前 CI / pre-commit / contract 已经生效了什么门禁”，在 `Task 1: Guardrails` 完成前，仍以 `docs/GOVERNANCE_LEDGER.md` 与仓库现行配置为准，不把目标态写成现状。

一句话：后续围绕热点治理新增的计划、PR、guardrail 说明，统一以本设计文档为上位口径；但对“当前已生效门禁”的判断，必须以 ledger 记录的现状为准。

## 热点基线与分级

### P0 热点簇

1. `Crawler` 簇
   - 主热点：`services/crawler/usecases.py`
   - 当前症状：`1063` 行；配置/DB/bootstrap/facade/service-locator 混杂；`12` 处 broad except
   - 优先级理由：已有 strict hotspot 与 contract 托底，适合作为第一刀样板

2. `Parser` 簇
   - 主热点：`tg_bot/common/parser.py` + `tg_bot/common/parser_share.py`
   - 当前症状：主解析函数 `338` 行；share/url/command/hint heuristic 混杂；`parser_share.py` 中 broad except 密集
   - 优先级理由：消息解析是高频入口，但当前行为锁不完整，必须在第二阶段先补 corpus

3. `Forward Bridge` 簇
   - 主热点：`forward_bridge/subscriptions_tasks.py` + `forward_bridge/subscriptions_core.py`
   - 当前症状：`531` 行单函数 workflow；compat facade 继续承担 barrel export
   - 优先级理由：业务主链重、回归风险高，不能抢第一刀

4. `Dedup Factory` 簇
   - 主热点：`services/dedup/factory.py`
   - 当前症状：伪 factory；实为 config + registry + gateway + lifecycle 混合；`17` 处 broad except
   - 优先级理由：消费者面广，但当前行为锁仍偏弱，应放在第四阶段

### 机会式清理

- `services/pages/dashboard_service_loader.py`
  - 只在 dashboard provider/assembler 再变更时顺手清
  - 不单独占一个主阶段

## 过渡结构定义

下列结构统一定义为“过渡结构”，不是目标边界：

- compatibility facade
- lazy wrapper
- barrel export
- function bag handler

治理要求：

1. 过渡结构允许短期保留。
2. 过渡结构禁止吸入新逻辑。
3. 过渡结构必须有迁移出口和验证面。
4. 实施计划和 PR 描述必须显式标记哪些文件属于过渡结构。

## 边界判定规则

### parser / normalizer / policy

- 允许：字符串清洗、结构化结果构造、轻量映射、规则判断
- 禁止：文件 IO、DB、HTTP、读取全局状态、broad except

### gateway / repository / external adapter

- 允许：外部 API、文件、DB、缓存、环境读取
- 必须：把底层异常映射成显式错误语义
- 禁止：业务分支决策、HTTP/TG 响应组装

### orchestrator / facade

- 允许：阶段编排、顺序控制、错误聚合、side-effects 协调
- 禁止：直接揉原始 JSON、直接读 env/file/db 细节

### composition root / bootstrap / registry

- 允许：依赖注入、实例构造、生命周期管理、缓存/重置策略
- 禁止：被业务模块反向导入承载业务逻辑

### compat facade / re-export surface

- 允许：导出过渡、迁移警告、兼容期桥接
- 禁止：新增行为逻辑

## broad except 政策

### 机器真相源

- 唯一机器真相源：`tools/baselines/broad_exception_paths.txt`
- 唯一 broad-exception contract：`tests/contract/test_no_broad_exception_outside_boundaries.py`

### 当前状态

- baseline 与 contract 已存在，可作为 broad-exception 治理的唯一机器依据。
- 当前 PR gate 已接入的是复杂度、分层依赖、静默吞异常与 hotspot 同步 contract。
- broad-exception contract 目前尚未作为现行 PR gate 的一部分，这一点必须和目标态区分。

### 人类解释层

- 存量债继续使用 `PATH_REASON_PREFIXES`
- 新增 baseline 条目必须进入精确 `TRACKED_PATH_REASONS`
- 新增 baseline 条目的最低准入条件：
  - 精确 path
  - 人类原因
  - 关联行为测试

### 层级规则

- parser / policy / presenter 层：禁止新增 broad catch
- gateway 层：允许 catch-all 仅用于外部边界保护，但必须输出显式 reason code
- orchestrator 层：只能在顶层兜底，且必须保留 degraded 语义与结构化日志

### 合并门禁

- `Task 1: Guardrails` 的目标之一，是把 broad-exception contract 提升为 PR gate。
- `scan_swallowed_exceptions.py` 仅作为“静默吞异常”门，不替代 broad-exception 政策

## 治理路线

### 总体策略

采用“热点簇治理 + 工程护栏同步收紧”。

注意：这里的“同步收紧”不是对所有候选热点一口气收紧，而是：

1. 先在已有护栏最强的簇上开刀
2. 在每个簇治理前，把对应验证面和 gate 补齐
3. 再把下一个簇纳入更严格门禁

### 阶段顺序

1. Guardrails
2. Crawler 簇
3. Parser 簇
4. Forward Bridge 簇
5. Dedup Factory 簇

## 模块簇设计

### 1. Crawler 簇

治理单元：

- `services/crawler/usecases.py`
- `admin/routes_crawler.py`
- `services/crawler/config_handlers.py`
- `services/crawler/status_query_handlers.py`
- `services/crawler/item_query_handlers.py`
- `services/crawler/plan_handlers.py`
- `services/crawler/subscription_handlers.py`
- `services/crawler/run_handlers.py`
- `services/crawler/item_handlers.py`

目标结构：

- `CrawlerAdminFacade`
- `CrawlerRuntimeBootstrap`
- `CrawlerConfigService`
- `CrawlerStatusService`
- `CrawlerQueryService`
- `typed handler context`

核心原则：

- 不再通过 function bag 向 handlers 传一包函数和状态
- 明确现有下沉 handlers 是复用、替代还是继续瘦身
- 保持 admin facade 对外返回 shape 不漂

### 2. Parser 簇

治理单元：

- `tg_bot/common/parser.py`
- `tg_bot/common/parser_share.py`
- `tg_bot/common/parser_commands.py`
- `tg_bot/common/parser_urls.py`
- `tg_bot/app/dispatch_message.py`
- `tg_bot/app/parse_urls.py`

目标结构：

- `ParsedInboundMessage`
- `MessageNormalizer`
- `CommandParser`
- `ShareUrlResolver`
- `UrlClassifier`
- `HintExtractor`

核心原则：

- 先冻结输出契约，再拆 heuristics
- `parse_urls.py` 视为真实旁路入口，不是顺手回归
- parser 主函数只负责组装，不再继续承担跨阶段启发式

### 3. Forward Bridge 簇

治理单元：

- `forward_bridge/subscriptions_tasks.py`
- `forward_bridge/subscriptions_core.py`
- `forward_bridge/subscription_api.py`
- `forward_bridge/sub_cache.py`
- `forward_bridge/sub_ops.py`
- `forward_bridge/jobs.py`
- `forward_bridge/routes.py`
- `forward_bridge/routes_subscription.py`
- `forward_bridge/subscriptions.py`

目标结构：

- `PayloadNormalizer`
- `CatalogResolver`
- `SubscriptionStateRepo`
- `MediaHelpSubscriptionGateway`
- `SubscriptionEvents`
- `SubscriptionWorkflow`

核心原则：

- `subscriptions_core.py` 和 `subscriptions.py` 明确降级为 compat facade / re-export surface
- `routes.py` 只做入口装配与稳定导出
- 先补行为矩阵，再碰主 workflow

### 4. Dedup Factory 簇

治理单元：

- `services/dedup/factory.py`
- `services/dedup/api/config.py`
- `services/dedup/api/scan.py`
- `services/dedup/api/sources.py`
- `services/dedup/services/file_ops.py`
- `services/dedup/services/scanner_sources_cloud115.py`
- `services/dedup/services/cleaner.py`

目标结构：

- `DedupConfigProvider`
- `ClientRegistry`
- `Cloud115Gateway`
- `EmbyGateway`
- `Bootstrap`

核心原则：

- API 不再碰私有 helper / 隐式生命周期
- factory 不再同时承担 config、registry、gateway、bootstrap
- 消费者测试必须与 lifecycle 测试一起跑

## 护栏落地矩阵

| 能力 | 真相源 | Merge gate 状态 | 说明 |
| --- | --- | --- | --- |
| 函数/文件复杂度 | `tools/check_modularity.py` | 已接入 | 保持 diff 模式 + strict hotspot bundle |
| 分层依赖 | `tools/check_layering.py` | 已接入 | 作为唯一 active layering gate |
| 静默吞异常 | `tools/scan_swallowed_exceptions.py` | 已接入 | 仅拦 `pass` 型静默吞异常 |
| broad except baseline | `test_no_broad_exception_outside_boundaries.py` | 规划中 | contract 与 baseline 已存在，但当前尚未接入现行 PR gate；Task 1 负责接入 |
| hotspot 同步 contract | `test_governance_guardrails_contract.py` / `test_hotspot_guardrails_phase2_contract.py` | 已接入 | 防路径名单分叉 |

## 30 / 60 / 90 天设计节奏

### 0-30 天

- 只做 Guardrails + Crawler 簇
- 目标：拿出第一套可复制样板
- 不要顺手开 Forward Bridge

### 31-60 天

- 做 Parser 簇
- 前提：补齐 corpus / golden 样本
- `parse_urls.py` 旁路必须同步覆盖

### 61-90 天

- 做 Forward Bridge 第一轮
- 目标：收 workflow 与 compat facade，不承诺一步瘦身到底
- Dedup Factory 只允许做补护栏准备，不承诺完整重构

### 90 天后

- Dedup Factory 正式进入主治理阶段

## 风险与回滚

### 主要风险

1. 把 compat facade 当作稳定边界，导致拆完依赖方向没变
2. 没有行为矩阵就先动 Forward Bridge，导致主链路盲飞
3. parser 只有 wiring tests，没有 corpus，导致假绿灯
4. broad-exception 政策继续停留在文档和 baseline，没真正进 PR gate

### 回滚原则

- 每个簇必须有独立回归命令
- 任何导致外部返回 shape 漂移的改动，优先回滚 façade / assembler 改动
- compat facade 如未完全收口，宁可保持过渡层，也不允许留下半残导出面

## 成功指标

1. 目标簇中 `>120` 行函数数下降
2. 非 boundary 层新增 broad catch 为 `0`
3. compat facade 不再吸入新逻辑
4. 新增需求的改动范围主要集中在 owner 模块，不再横跨 4-5 层
5. 每个簇都有固定验证命令、固定高信号测试、固定回滚边界

## 后续步骤

1. 用户审阅本 spec
2. 用户确认或要求修订
3. 以本 spec 为依据使用已生成的 rollout plan：
   - `docs/superpowers/plans/2026-04-05-hotspot-governance-rollout.md`
4. 若 spec 与 plan 有冲突，先修 plan，再进入执行
