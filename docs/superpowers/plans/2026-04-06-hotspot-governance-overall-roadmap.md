# SubNotifyHub Hotspot Governance Overall Roadmap

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为热点治理提供独立于当前执行计划的总路线图，把当前主波次、下一轮扩展队列和升格规则分开管理，避免主执行文档与全局排队关系互相污染。

**Architecture:** 当前主执行序列继续留在 `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`，只负责 `PR-G1` 到 `PR-G15`。本路线图负责跨波次优先级、下一轮扩展治理项和“何时值得单独起新执行计划”的规则；当任一 `NQ-*` 项决定启动时，应从本路线图升格为独立执行计划，而不是回塞当前 rollout。

**Tech Stack:** Python 3.12, FastAPI, pytest, Ruff, pyright, repo-local guardrails scripts
**Spec Source:** `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
**Document Role:** roadmap annex / queue 管理文档，不直接充当 implementation plan

---

## 文档边界

- 当前执行计划：
  - `docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- 本文职责：
  - 汇总当前主波次的全局顺序与边界
  - 归档下一轮扩展治理项
  - 定义扩展项升格为独立执行计划的规则
- 本文不做的事：
  - 不替代主执行计划里的 `File Map`
  - 不直接充当任一扩展项的施工图
  - 不把下一轮候选项强塞回当前主执行序列

## Current Wave Snapshot

- 当前主波次仍以 `PR-G1` 到 `PR-G15` 为准，目标是先把最硬的 live-path 热点压平，再把持续门禁接稳。
- 当前波次按簇分为 8 组：
  - `Guardrails`：`PR-G1`
  - `Crawler Admin`：`PR-G2`、`PR-G3`
  - `Crawler Pipeline`：`PR-G10`、`PR-G11`
  - `Parser`：`PR-G4`、`PR-G5`
  - `TG Share Entry`：`PR-G12`、`PR-G13`
  - `Forward Bridge`：`PR-G6`、`PR-G7`
  - `Dedup Factory`：`PR-G8`、`PR-G9`
  - `Cloak Backend`：`PR-G14`、`PR-G15`

## Current Wave Order

1. `PR-G1` Guardrails
2. `PR-G2` Crawler tests
3. `PR-G3` Crawler split
4. `PR-G10` Crawler pipeline tests
5. `PR-G11` Crawler pipeline split
6. `PR-G4` Parser corpus
7. `PR-G5` Parser split
8. `PR-G12` TG share entry tests
9. `PR-G13` TG share entry split
10. `PR-G6` Forward Bridge tests
11. `PR-G7` Forward Bridge split
12. `PR-G8` Dedup tests
13. `PR-G9` Dedup split
14. `PR-G14` Cloak tests
15. `PR-G15` Cloak split

## Promotion Rules

- `NQ-*` 项只有在满足以下条件时，才值得升格为独立执行计划：
  - 已经能明确 live-path 症状、失败语义或性能浪费，不只是“文件看着挺大”
  - 文件边界、建议测试锁、预期治理方式已经清楚，不需要再靠口头补充
  - 不会和当前主执行序列共享高冲突写集，或者当前主执行序列已接近收尾
  - 能给出最小可验收出口，例如“影子实现清退”“payload 契约显式化”“异常模板 parity 锁住”
- 不满足这些条件时，保持在路线图里排队，不强行开工。
- 任一 `NQ-*` 项一旦批准执行，应新建独立计划文件，而不是把它塞回当前 rollout 的 `File Map`。

## Next-Wave Expansion Queue

### NQ-01 Cloud115 离线提交收口

**Scope:** 收敛 Cloud115 离线提交的“活实现 + 影子实现”双轨问题，统一失败语义、`job_id`、budget 和回执 contract。

**Files:**
- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Create: `tests/unit/test_cloud115_offline_submit_contract.py`
- Create: `tests/integration/test_cloud115_offline_submit_flow.py`

**Why Now:**
- 当前活路径在 `handlers_cloud115.py`，但 `dispatcher.py` 仍保留旧 `_run_cloud115_offline_submit`，导致异常透出、超时和空回执兜底双轨漂移。
- 这类“影子实现仍在线”最容易让后续修复改错文件。

**Suggested Governance Shape:**
- `测试锁 + 拆分`
- 先补 3 组 contract：超时、内部异常、空回执兜底。
- 再把旧实现改成显式转发或清退，入口只保留单一 saga / usecase。

### NQ-02 Dispatcher 入口瘦身与影子 Helper 护栏

**Scope:** 把 `tg_bot/app/dispatcher.py` 退回 update 入口、上下文构建和模块分发，不再容纳下载工具箱、审计工具箱和遗留业务 helper。

**Files:**
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/dispatch_audit.py`
- Modify: `tg_bot/app/dispatch_callback.py`
- Modify: `tests/unit/test_app_dispatcher_entry_contract.py`
- Modify: `docs/GOVERNANCE_LEDGER.md`

**Why Now:**
- `dispatcher.py` 仍同时持有 TG 文件下载、审计 meta、分享 / 离线 wrapper 和真正入口。
- scanner 会把影子 helper 的 broad catch 继续算进活跃风险，噪声会越来越大。

**Suggested Governance Shape:**
- `guardrail 扩围 + 拆分`
- 增加入口模块 guardrail：禁止入口层继续持有未被 live path 使用的业务 helper。
- 把下载、审计、业务 wrapper 全部显式转发到独立子模块。

### NQ-03 HTTP / DB 异常基础设施模板收口

**Scope:** 消除 `core/http/exception_handler.py` 与 `core/exceptions/db_handler.py` 的同步 / 异步模板复制，统一 retry、close、callback 和最终错误映射。

**Files:**
- Modify: `core/http/exception_handler.py`
- Modify: `core/exceptions/db_handler.py`
- Create: `core/exceptions/runtime_template.py`
- Create: `tests/unit/test_exception_runtime_template_parity.py`
- Create: `tests/contract/test_exception_runtime_policy_contract.py`

**Why Now:**
- 这两个模块已经是“同一套基础设施模板各抄一份”，后续改异常映射、日志字段或 close 策略时很容易漏同步。
- 它们还集中持有 broad catch 的 callback / close best-effort 兜底，长期漂移风险高。

**Suggested Governance Shape:**
- `基础设施共性治理 + 测试锁`
- 抽共享 runtime template，把差异收敛到异常分类表、close adapter、最终错误映射。
- 用参数化测试锁住 sync / async parity。

### NQ-04 TG Crawler 交互工作流测试锁

**Scope:** 把 `tg_bot/features/crawler/handlers.py` 从“包级委托测试充足”升级为“真实交互工作流有测试锁”。

**Files:**
- Modify: `tg_bot/features/crawler/handlers.py`
- Create: `tests/unit/test_tg_crawler_handlers_workflow.py`
- Create: `tests/integration/test_tg_crawler_panel_flow.py`

**Why Now:**
- 当前文件 `679` 行、`18` 个 broad catch，真正的 `/csearch`、`/cdeliver`、`/crun`、callback 工作流几乎没有被行为测试锁住。
- 现有测试更多在验证 package delegate，而不是用户真实操作链路。

**Suggested Governance Shape:**
- `测试锁优先`
- 先冻结 panel / search / deliver / run / callback 主链语义。
- 若测试锁落地后热点仍不收敛，再决定是否并入 crawler 主簇做拆分。

### NQ-05 MediaHelp 交互编排测试锁

**Scope:** 给 `tg_bot/features/mediahelp/handlers.py` 增加“菜单回调 + 订阅列表 + 115 / MediaHelp 交叉操作”的真实流程测试锁。

**Files:**
- Modify: `tg_bot/features/mediahelp/handlers.py`
- Create: `tests/unit/test_mediahelp_handlers_workflow.py`
- Create: `tests/integration/test_mediahelp_menu_flow.py`

**Why Now:**
- 当前文件 `726` 行、`17` 个 broad catch，动态 import、订阅缓存、115 操作和 MediaHelp API 全缠在一起。
- 现有测试偏重 live helper / delegate，不足以锁住主流程交互 contract。

**Suggested Governance Shape:**
- `测试锁优先`
- 先补菜单回调、订阅详情、搜索、目录选择、订阅执行这几条主链。
- 若行为锁暴露出明显边界问题，再升成独立拆分波次。

### NQ-06 TMDB Detail 调用预算收缩

**Scope:** 去掉 `share_resolver / TMDB` 热路径里过早、可能白打的 detail 请求，优先治理 `cached_fp_tid` seed 预热过早的问题。

**Files:**
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Create: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Create: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`

**Why Now:**
- `build_candidate_sets_flow(...)` 一进来就可能触发 `_collect_seed_candidates(...) -> fetch_tmdb_detail(...)`，哪怕后续 `Stage-A` 直接锁定返回，这趟请求也已经花出去了。
- 这是少数“实现改动不大、性能收益直接”的 share_resolver/TMDB 项。

**Suggested Governance Shape:**
- `secondary watchlist + 测试锁`
- 先锁住“锁定短路 / seed 已命中 / 无需 merge”这些场景不额外打 detail。
- 观察 TMDB 请求量和延迟后，再决定是否升优先级。

### NQ-07 TMDB Payload 契约显式化

**Scope:** 收口 `share_resolver / TMDB` 的候选结果、锁定结果和 candidate context payload，减少手搓 dict 的 shape drift。

**Files:**
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `application/usecases/share_resolver/flow_candidate_helpers.py`
- Modify: `application/usecases/share_resolver/tmdb_candidate_flow.py`
- Modify: `application/usecases/share_resolver/flow_types.py`
- Create: `tests/unit/test_share_resolver_tmdb_payload_contract.py`

**Why Now:**
- 当前 `_build_locked_pack(...)`、最终 `return {...}`、`_extract_locked_tid(...)`、`_build_candidate_pack(...)` 都在手工拼 / 拆 payload。
- shape drift 一旦发生，大量 broad catch 会把真问题吞成“继续降级”，排查成本高。

**Suggested Governance Shape:**
- `共享治理模式沉淀 + 测试锁`
- 在 `flow_types.py` 引入显式 builder / parser，给 lock payload、candidate payload、context payload 补 contract tests。
- 不插当前主执行序列，但要从“松散 watchlist”升级为明确簇内治理项。

### NQ-08 Dashboard Degraded-Path 测试矩阵

**Scope:** 为 `services/dashboard/usecases.py` 的多后端 fallback / degrade 逻辑补全测试矩阵，避免 dashboard 看着能用、实际全靠 best-effort 碰运气。

**Files:**
- Modify: `services/dashboard/usecases.py`
- Modify: `tests/unit/test_dashboard_services_usecase.py`
- Create: `tests/unit/test_dashboard_stats_usecase.py`
- Create: `tests/unit/test_dashboard_chart_usecase.py`

**Why Now:**
- 当前已有服务状态 fallback 测试，但 `get_stats`、`get_hotlist_preview`、`get_chart` 的 degraded-path 基本没锁。
- 这类 best-effort degrade 很适合先补测试锁，再决定是否拆模块。

**Suggested Governance Shape:**
- `测试锁优先`
- 先补 Emby 不可用、recent_store 回退、hotlist store 失败、chart 回退这几类矩阵。
- 暂不强插主计划拆分波次，先把 contract 立住。

### NQ-09 HDHive 自动签到编排拆分

**Scope:** 把 `core/services/hdhive_checkin.py` 的长循环拆成 planner / run-lock / executor / notifier / shutdown guard 五段，理清“避免漏签”和“避免重复执行”的边界。

**Files:**
- Modify: `core/services/hdhive_checkin.py`
- Create: `core/services/hdhive_checkin_planner.py`
- Create: `core/services/hdhive_checkin_lock.py`
- Create: `core/services/hdhive_checkin_executor.py`
- Create: `tests/unit/test_hdhive_checkin_workflow.py`

**Why Now:**
- 当前控制边界上的 broad catch 非常集中，尤其“执行锁写失败仍继续跑”的分支风险高。
- 这类后台任务 loop 如果继续混着调度、通知、停止收敛，后续很难稳定治理。

**Suggested Governance Shape:**
- `拆分 + 测试锁`
- 先锁 `lock 写失败仍执行`、`notify 失败不影响结果`、`stop timeout/cancel` 三类关键场景。
- 作为下一轮中优先级基础设施 / 后台任务治理项。

### NQ-10 Logging Fail-Open 自诊断补强

**Scope:** 保持 logging fail-open，但不再 silent-open；对 suppressed logging error 增加单次自诊断、计数器或 `stderr` fallback。

**Files:**
- Modify: `core/logging/logging_setup.py`
- Create: `tests/unit/test_logging_setup_fallbacks.py`

**Why Now:**
- 当前 logging 绝大多数失败路径都是“吞掉异常继续跑”，只有少数文件句柄失败还能看到告警。
- 真出事时，最该帮忙还原异常契约的日志基础设施可能先自己缩水。

**Suggested Governance Shape:**
- `基础设施共性治理`
- 不让 logging 抛异常，但要保留 suppressed error 的最小可观测性。
- 作为下一轮低于 NQ-03、NQ-09 的基础设施 watchlist 项。

## Suggested Next-Wave Order

1. `NQ-01` Cloud115 离线提交收口
2. `NQ-02` Dispatcher 入口瘦身与影子 Helper 护栏
3. `NQ-03` HTTP / DB 异常基础设施模板收口
4. `NQ-04` TG Crawler 交互工作流测试锁
5. `NQ-05` MediaHelp 交互编排测试锁
6. `NQ-06` TMDB Detail 调用预算收缩
7. `NQ-07` TMDB Payload 契约显式化
8. `NQ-08` Dashboard Degraded-Path 测试矩阵
9. `NQ-09` HDHive 自动签到编排拆分
10. `NQ-10` Logging Fail-Open 自诊断补强

## Roadmap Exit Signal

- 当前主执行计划与总路线图已经完成职责拆分：
  - `rollout.md` 只负责 `PR-G1` 到 `PR-G15`
  - `overall-roadmap.md` 只负责跨波次排队与下一轮扩展项
- `NQ-01` 到 `NQ-10` 全部已经完成文件边界、治理方式和推荐顺序归档，不再散落在临时调研结论里。
- 下一轮任何扩展项一旦决定启动，应新建独立执行计划，而不是回塞当前 rollout。
