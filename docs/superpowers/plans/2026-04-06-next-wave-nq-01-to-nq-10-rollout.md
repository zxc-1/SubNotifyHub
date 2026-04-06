# SubNotifyHub NQ-01 到 NQ-10 Consolidated Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `NQ-01` 到 `NQ-10` 的下一轮治理项收敛到一份总执行计划里，保留每个治理项独立可落地的 `Goal / Architecture / File Map / Task / Run / Commit` 骨架，避免目录里再散出 10 份入口文档。

**Architecture:** 本文档作为 next-wave 执行总包，内部仍按 `NQ-01` 到 `NQ-10` 分段维护，每段保持独立边界、独立测试锁和独立提交粒度；执行时不建议跨段混写，除非相邻治理项已经明确共享写集且同一轮一起起飞。当前主波次仍参考 `2026-04-06-hotspot-governance-rollout.md`，本文只负责 next-wave 的独立治理项。

**Tech Stack:** Python 3.12, FastAPI, pytest, Ruff, pyright, Telegram bot, share resolver, dashboard services
**Execution Environment:** 先在仓库根目录准备开发环境：`python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文命令默认在该环境中执行。
**Spec Source:** `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
**Document Role:** next-wave consolidated implementation plan，按 `NQ-*` 段独立执行

---

## 使用约束

- 本文档替代原先分散的 `NQ-01` 到 `NQ-10` 计划文件，作为唯一入口。
- 每个 `NQ-*` 段落都可单独启动、单独验证、单独提交。
- 每个 `NQ-*` 仍应保持自己的 `File Map` 和验证命令，不要把测试锁混成“大锅回归”。
- 如果某个 `NQ-*` 真正进入施工波次，优先在本文件里打勾推进；只有当内容膨胀到明显超出当前段落承载能力时，再二次拆单。

## NQ-01 Cloud115 Offline Submit Rollout

### Goal

把 Cloud115 离线提交流程收敛到单一入口，锁住 timeout / internal-error / empty-receipt contract，并清退 `dispatcher.py` 里的影子实现。

### Architecture

先补 app-entry contract tests，冻结 `handlers_cloud115.py`、`dispatcher.py`、`type_hub_usecase.py` 之间的职责边界。再把旧 `_run_cloud115_offline_submit(...)` 收敛为显式委托或删除，让 `job_id`、budget、回执文本和失败语义只保留一套 owner。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Create: `tests/unit/test_cloud115_offline_submit_contract.py`
- Create: `tests/integration/test_cloud115_offline_submit_flow.py`

### Task 1: 锁住离线提交 contract

- [ ] **Step 1: 先写 unit contract test，锁住 timeout / internal-error / empty-receipt 三组语义**
- [ ] **Step 2: 跑失败测试，确认当前双轨实现确实在漂**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_cloud115_offline_submit_flow_poll_direct_submodules_pr162.py`
Expected: FAIL，报错应指向统一回执 shape、timeout 语义或 `job_id` 透传不一致。

- [ ] **Step 3: 写 integration flow test，覆盖 router/app handler 到 feature/usecase 的真实提交流程**
- [ ] **Step 4: 在 `handlers_cloud115.py` 与 `type_hub_usecase.py` 中补最小 seam，统一返回字段、错误分类和回执拼装 owner**
- [ ] **Step 5: 复跑 contract + flow 回归，确认行为被冻结**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_cloud115_offline_submit_usecase_direct_dedup_flow_pr163.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/app/handlers_cloud115.py tg_bot/features/type_hub/type_hub_usecase.py tests/unit/test_cloud115_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py
git commit -m "refactor(cloud115): 锁定离线提交契约"
```

### Task 2: 清退 `dispatcher` 影子实现

- [ ] **Step 1: 把 `dispatcher.py::_run_cloud115_offline_submit(...)` 改成显式委托或直接删除，不再保留第二套业务真相**
- [ ] **Step 2: 校正 `router.py` 与 app handler 的入口 wiring，保证离线提交只走一条 saga / usecase 链**
- [ ] **Step 3: 跑主 contract 套件，确认入口已经单点化**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py`
Expected: PASS

- [ ] **Step 4: 跑邻接回归，确认旧 helper 清退后没有把现有 feature delegate 弄崩**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_direct_submodules_pr161.py tests/unit/test_cloud115_offline_submit_helpers_delegate_pr52.py tests/unit/test_http_other_usecase_direct_cloud115_offline_submit_pr216.py`
Expected: PASS

- [ ] **Step 5: 清理遗留导入、注释和兼容 wrapper，只保留单入口说明**
- [ ] **Step 6: 提交**

```bash
git add tg_bot/app/dispatcher.py tg_bot/app/router.py tg_bot/app/handlers_cloud115.py tg_bot/features/type_hub/type_hub_usecase.py
git commit -m "refactor(cloud115): 清退离线提交影子实现"
```

## NQ-02 Dispatcher Entry Thinning

### Goal

把 `tg_bot/app/dispatcher.py` 收回成 update 入口、上下文构建和模块分发层，不再承载下载工具箱、审计工具箱和遗留业务 helper。

### Architecture

先补入口 contract test，并在治理台账中明确“入口层不得继续长业务 helper”的 guardrail。再把下载、审计和业务 wrapper 显式下沉到 `dispatch_message.py`、`dispatch_audit.py`、`dispatch_callback.py`，让 `dispatcher.py` 回到薄 façade。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/dispatch_audit.py`
- Modify: `tg_bot/app/dispatch_callback.py`
- Create: `tests/unit/test_app_dispatcher_entry_contract.py`
- Modify: `docs/GOVERNANCE_LEDGER.md`

### Task 1: 补入口 contract 与治理护栏

- [ ] **Step 1: 新建 entry contract test，锁住 `dispatcher.py` 只保留 `process_update`、上下文构建和 route delegation**
- [ ] **Step 2: 跑失败测试，确认当前入口层仍挂着下载、审计和业务 helper**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py`
Expected: FAIL，报错应指向 `dispatcher.py` 仍包含下载、审计或业务 wrapper 实现。

- [ ] **Step 3: 在 `docs/GOVERNANCE_LEDGER.md` 里新增入口层 guardrail，明确哪些 helper 必须迁出**
- [ ] **Step 4: 用最小读取 seam 让新 contract test 能稳定识别 helper owner，不先动大重构**
- [ ] **Step 5: 复跑 entry contract 与现有前缀回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_prefixes_pr94.py tests/unit/test_app_dispatcher_live_common_helpers_pr127.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/app/dispatcher.py docs/GOVERNANCE_LEDGER.md tests/unit/test_app_dispatcher_entry_contract.py
git commit -m "test(dispatcher): 锁定入口层职责边界"
```

### Task 2: 迁出影子 helper 并收薄入口

- [ ] **Step 1: 把文件下载相关 helper 下沉到 `dispatch_message.py`，只在入口层保留显式调用**
- [ ] **Step 2: 把审计 meta 与 callback 辅助逻辑分别下沉到 `dispatch_audit.py`、`dispatch_callback.py`**
- [ ] **Step 3: 清退 `dispatcher.py` 中已不再被 live path 使用的业务 wrapper**
- [ ] **Step 4: 跑入口 contract 套件，确认 `dispatcher.py` 已经回薄**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_session_manager_pr124.py`
Expected: PASS

- [ ] **Step 5: 跑邻接分发回归，确认 message / callback 路径没被拆坏**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_app_dispatcher_live_common_helpers_pr127.py tests/unit/test_tg_dispatcher_pr2.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/dispatch_audit.py tg_bot/app/dispatch_callback.py
git commit -m "refactor(dispatcher): 收紧入口并清退影子 helper"
```

## NQ-03 Exception Runtime Template

### Goal

抽出 `HTTP / DB` 共用的 runtime template，统一 retry、callback、close 和最终错误映射，锁住 sync / async parity。

### Architecture

先补 parity tests 和 policy contract，把 `core/http/exception_handler.py` 与 `core/exceptions/db_handler.py` 里的共性行为冻结。再创建 `core/exceptions/runtime_template.py` 承接共享模板，把差异留在异常分类、close adapter 和最终错误映射层。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `core/http/exception_handler.py`
- Modify: `core/exceptions/db_handler.py`
- Create: `core/exceptions/runtime_template.py`
- Create: `tests/unit/test_exception_runtime_template_parity.py`
- Create: `tests/contract/test_exception_runtime_policy_contract.py`

### Task 1: 锁住 sync / async parity 与策略契约

- [ ] **Step 1: 新建 parity test，覆盖 retry、callback best-effort、close best-effort 和 sync / async 最终异常语义**
- [ ] **Step 2: 跑失败测试，确认当前 HTTP / DB 模板还在平行漂移**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_runtime_template_parity.py tests/contract/test_http_exception_handler_properties.py tests/contract/test_db_exception_handler_properties.py`
Expected: FAIL，报错应指向 sync / async 分支或 HTTP / DB 分支行为不一致。

- [ ] **Step 3: 新建 policy contract，锁住错误映射、metrics 和 callback / close 失败时的 fail-open 行为**
- [ ] **Step 4: 用最小 seam 暴露当前 runtime path，确保后续抽模板时测试仍能定位差异**
- [ ] **Step 5: 复跑 parity + contract 套件，确认测试口径稳定**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_runtime_template_parity.py tests/contract/test_exception_runtime_policy_contract.py tests/contract/test_exception_mapping_properties.py tests/contract/test_exception_metrics.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add core/http/exception_handler.py core/exceptions/db_handler.py tests/unit/test_exception_runtime_template_parity.py tests/contract/test_exception_runtime_policy_contract.py
git commit -m "test(exceptions): 锁定运行时模板契约"
```

### Task 2: 抽共享 runtime template

- [ ] **Step 1: 在 `core/exceptions/runtime_template.py` 提取共享 wrapper / context template，只把异常分类、close adapter 和最终映射留给具体模块**
- [ ] **Step 2: 改写 `exception_handler.py` 与 `db_handler.py`，让它们只保留 HTTP / DB 特有策略而不再复制整套模板**
- [ ] **Step 3: 跑主 parity 套件，确认抽模板后行为没跑偏**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_runtime_template_parity.py tests/contract/test_exception_runtime_policy_contract.py`
Expected: PASS

- [ ] **Step 4: 跑现有异常性质回归，确认共享模板没有把既有 contract 弄坏**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_http_exception_handler_properties.py tests/contract/test_db_exception_handler_properties.py tests/contract/test_exception_mapping_properties.py tests/contract/test_exception_metrics.py`
Expected: PASS

- [ ] **Step 5: 清理重复 helper、重复日志文案和残余复制段，只保留模板调用点**
- [ ] **Step 6: 提交**

```bash
git add core/exceptions/runtime_template.py core/http/exception_handler.py core/exceptions/db_handler.py
git commit -m "refactor(exceptions): 抽取共享运行时模板"
```

## NQ-04 TG Crawler Handlers Workflow

### Goal

给 `tg_bot/features/crawler/handlers.py` 补真实交互工作流测试锁，冻结 `/crawler` panel、`/csearch`、`/cdeliver`、`/crun` 与 callback 主链语义。

### Architecture

先用 workflow tests 锁住 panel / search / item detail / deliver / run / callback 的用户视角行为，再在 `handlers.py` 里补最小测试 seam，避免一上来就拆文件把问题打散。若测试落地后仍然热点不降，再把它并入 crawler 主簇做后续结构拆分。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `tg_bot/features/crawler/handlers.py`
- Create: `tests/unit/test_tg_crawler_handlers_workflow.py`
- Create: `tests/integration/test_tg_crawler_panel_flow.py`

### Task 1: 锁住 panel / search / item detail 主链

- [ ] **Step 1: 新建 workflow unit test，覆盖 `/crawler` 面板展示、`/csearch` 搜索与 item 详情展示**
- [ ] **Step 2: 跑失败测试，确认当前只有 delegate coverage，没有真实工作流 coverage**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_crawler_handlers_workflow.py`
Expected: FAIL，报错应指向缺少 panel / search / detail workflow contract。

- [ ] **Step 3: 新建 integration flow test，模拟 panel 打开、关键词搜索、翻页和查看详情链路**
- [ ] **Step 4: 在 `handlers.py` 中补最小测试 seam，只暴露可观测的 panel text / keyboard / callback route 行为**
- [ ] **Step 5: 复跑 workflow + 邻接 crawler handler 回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_package_delegate_pr41.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/features/crawler/handlers.py tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py
git commit -m "test(crawler): 锁定 tg crawler 面板工作流"
```

### Task 2: 锁住 deliver / run / callback 主链

- [ ] **Step 1: 扩 workflow tests，覆盖 `/cdeliver`、`/crun`、callback ack / reject / error fallback**
- [ ] **Step 2: 跑失败测试，确认 callback 与 run path 还没有被真实链路锁住**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py`
Expected: FAIL，失败点应集中在 deliver / run / callback 的状态转移和回执语义。

- [ ] **Step 3: 在 `handlers.py` 里补最小实现，统一 deliver / run / callback 的回复与异常兜底**
- [ ] **Step 4: 保持现有 helper owner 不变，只做 workflow contract 所需的最小修补**
- [ ] **Step 5: 复跑工作流与 crawler 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py tests/unit/test_crawler_service_pr4.py tests/unit/test_crawler_service_stage_flow_pr11.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/features/crawler/handlers.py tests/unit/test_tg_crawler_handlers_workflow.py tests/integration/test_tg_crawler_panel_flow.py
git commit -m "test(crawler): 锁定 tg crawler 交互回调链路"
```

## NQ-05 MediaHelp Handlers Workflow

### Goal

给 `tg_bot/features/mediahelp/handlers.py` 增加真实交互工作流测试锁，冻结菜单回调、订阅列表、目录选择与 MediaHelp / 115 交叉操作语义。

### Architecture

先从菜单和订阅详情链路入手，建立 workflow tests，确认当前 delegate tests 无法覆盖真实交互 contract。再补目录选择、订阅执行和跨 feature 操作链路，让 `handlers.py` 的主流程先被行为锁住，再决定后续是否拆模块。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `tg_bot/features/mediahelp/handlers.py`
- Create: `tests/unit/test_mediahelp_handlers_workflow.py`
- Create: `tests/integration/test_mediahelp_menu_flow.py`

### Task 1: 锁住菜单回调与订阅详情主链

- [ ] **Step 1: 新建 workflow unit test，覆盖主菜单打开、菜单 callback、订阅详情查看与搜索入口**
- [ ] **Step 2: 跑失败测试，确认当前 coverage 偏向 helper / delegate，没锁住真实菜单语义**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_mediahelp_handlers_workflow.py`
Expected: FAIL，报错应指向菜单回调或订阅详情工作流未被定义。

- [ ] **Step 3: 新建 integration menu flow test，模拟用户从菜单进入订阅页、查看详情、返回菜单的完整链路**
- [ ] **Step 4: 在 `handlers.py` 中补最小测试 seam，只暴露菜单 text / keyboard / callback data 行为，不做结构大拆**
- [ ] **Step 5: 复跑 workflow + 邻接 mediahelp handler 回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py tests/unit/test_mediahelp_handlers_live_helpers_pr95.py tests/unit/test_mediahelp_handlers_direct_hotlist_ui_pages_pr186.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/features/mediahelp/handlers.py tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py
git commit -m "test(mediahelp): 锁定菜单与订阅详情工作流"
```

### Task 2: 锁住目录选择、订阅执行与 115 交叉操作

- [ ] **Step 1: 扩 workflow tests，覆盖目录选择、订阅执行、115 持久化与 MediaHelp API 失败 fallback**
- [ ] **Step 2: 跑失败测试，确认跨 feature 交互 contract 还没被冻结**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py`
Expected: FAIL，失败点应集中在目录选择、订阅执行或 115 交叉操作语义。

- [ ] **Step 3: 在 `handlers.py` 中补最小实现，统一目录选择状态、执行回执和失败提示 owner**
- [ ] **Step 4: 保持动态 import 与缓存边界不变，只补 workflow contract 所需的最小修正**
- [ ] **Step 5: 复跑工作流与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py tests/unit/test_mediahelp_handlers_direct_feature_submodules_pr149.py tests/unit/test_mediahelp_handlers_direct_cloud115_persistence_pr217.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tg_bot/features/mediahelp/handlers.py tests/unit/test_mediahelp_handlers_workflow.py tests/integration/test_mediahelp_menu_flow.py
git commit -m "test(mediahelp): 锁定目录选择与执行链路"
```

## NQ-06 TMDB Detail Budget

### Goal

收缩 `share_resolver / TMDB` 热路径里的 detail 请求预算，避免 `Stage-A` 已经锁定或 seed 已命中时仍然提前白打 detail。

### Architecture

先补 budget contract tests，锁住“锁定短路 / seed 已命中 / 无需 merge”场景下不额外打 detail。再把 `tmdb_lookup_parts.py` 中的 detail fetch 推迟到真正需要 merge / disambiguation 的时点，保证收益来自调用时机收缩而不是大重构。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Create: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Create: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`

### Task 1: 锁住 detail budget contract

- [ ] **Step 1: 新建 unit budget test，覆盖 seed 已命中、Stage-A 已锁定、无需 merge 三组不该打 detail 的场景**
- [ ] **Step 2: 跑失败测试，确认当前热路径还会提前调用 detail**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py`
Expected: FAIL，报错应指向 `_collect_seed_candidates(...)` 或 `build_candidate_sets_flow(...)` 仍过早调用 detail。

- [ ] **Step 3: 新建 short-circuit contract test，锁住锁定返回场景下的 detail 调用次数为 0**
- [ ] **Step 4: 用最小 seam 暴露 detail fetch 计数或调用点，不重写整个 TMDB flow**
- [ ] **Step 5: 复跑 budget + 现有 TMDB 守卫回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py tests/unit/test_tmdb_autopick_year_guard.py tests/unit/test_tmdb_search_logging.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add application/usecases/share_resolver/tmdb_lookup_parts.py tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py
git commit -m "test(share-resolver): 锁定 tmdb detail 预算"
```

### Task 2: 推迟 detail fetch 到真正需要的时点

- [ ] **Step 1: 调整 `tmdb_lookup_parts.py`，让 detail fetch 只在 merge / disambiguation 真需要时发生**
- [ ] **Step 2: 保持 `Stage-A`、external-id lock 与 backdrop fallback 的既有 owner，不把预算优化扩成结构重写**
- [ ] **Step 3: 跑主预算套件，确认 detail 调用次数已经收缩**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py`
Expected: PASS

- [ ] **Step 4: 跑邻接 TMDB 回归，确认预算收缩没把候选质量和 fallback 弄坏**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_backdrop_images_fallback.py tests/unit/test_share_resolver_e2e_external_id_lock.py tests/unit/test_share_resolver_tmdb_candidate_direct_ports_access_pr270.py`
Expected: PASS

- [ ] **Step 5: 对修改文件跑静态检查并记录请求量观察点**
- [ ] **Step 6: 提交**

```bash
git add application/usecases/share_resolver/tmdb_lookup_parts.py tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py
git commit -m "perf(share-resolver): 收缩 tmdb detail 调用预算"
```

## NQ-07 TMDB Payload Contract

### Goal

把 `share_resolver / TMDB` 的锁定结果、候选结果和 candidate context payload 收口成显式 builder / parser，降低手搓 dict 带来的 shape drift。

### Architecture

先补 payload contract tests，冻结 `tmdb_lookup_parts.py`、`flow_candidate_helpers.py`、`tmdb_candidate_flow.py` 与 `flow_types.py` 之间的 payload shape。再把 lock payload、candidate payload、context payload 的组装与解析统一收进 `flow_types.py`，其余调用方只走 builder / parser，不再直接手拼 dict。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `application/usecases/share_resolver/flow_candidate_helpers.py`
- Modify: `application/usecases/share_resolver/tmdb_candidate_flow.py`
- Modify: `application/usecases/share_resolver/flow_types.py`
- Create: `tests/unit/test_share_resolver_tmdb_payload_contract.py`

### Task 1: 锁住 payload shape contract

- [ ] **Step 1: 新建 payload contract test，覆盖 locked payload、candidate payload、context payload 的必填字段与默认值**
- [ ] **Step 2: 跑失败测试，确认当前仍有直接手拼 / 手拆 dict 的漂移点**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_tmdb_payload_contract.py`
Expected: FAIL，报错应指向 `_build_locked_pack(...)`、`_build_candidate_pack(...)` 或 payload parser 缺少统一 owner。

- [ ] **Step 3: 用最小 seam 在 `flow_types.py` 暴露 builder / parser 入口，先不改调用方 owner**
- [ ] **Step 4: 复跑 payload contract 与现有 flow-types 回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_tmdb_payload_contract.py tests/unit/test_share_resolver_flow_types.py`
Expected: PASS

- [ ] **Step 5: 再跑候选 helper 邻接回归，确认 contract 不会打崩现有 flow**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_usecase_direct_flow_candidate_helpers_pr286.py tests/unit/test_share_resolver_tmdb_candidate_direct_ports_access_pr270.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add application/usecases/share_resolver/flow_types.py tests/unit/test_share_resolver_tmdb_payload_contract.py
git commit -m "test(share-resolver): 锁定 tmdb payload 契约"
```

### Task 2: 把 builder / parser owner 固定到 `flow_types.py`

- [ ] **Step 1: 改写调用方，让 `tmdb_lookup_parts.py`、`flow_candidate_helpers.py`、`tmdb_candidate_flow.py` 都只通过 `flow_types.py` 的 builder / parser 读写 payload**
- [ ] **Step 2: 清理调用方里的手工 dict 组装与拆解，避免再出现第二套 shape owner**
- [ ] **Step 3: 跑主 payload 套件，确认 shape drift 已被收口**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_tmdb_payload_contract.py tests/unit/test_share_resolver_flow_types.py`
Expected: PASS

- [ ] **Step 4: 跑 share resolver 邻接回归，确认 builder / parser 收口没有影响候选决策链**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_usecase_direct_flow_candidate_helpers_pr286.py tests/unit/test_share_resolver_usecase_direct_decision_rules_pr285.py tests/unit/test_share_resolver_e2e_external_id_lock.py`
Expected: PASS

- [ ] **Step 5: 对修改文件跑静态检查，确保 import owner 没回流**
- [ ] **Step 6: 提交**

```bash
git add application/usecases/share_resolver/tmdb_lookup_parts.py application/usecases/share_resolver/flow_candidate_helpers.py application/usecases/share_resolver/tmdb_candidate_flow.py application/usecases/share_resolver/flow_types.py tests/unit/test_share_resolver_tmdb_payload_contract.py
git commit -m "refactor(share-resolver): 显式化 tmdb payload builder"
```

## NQ-08 Dashboard Degraded-Path

### Goal

为 dashboard 的 `get_stats`、`get_hotlist_preview`、`get_chart` 建立可回归的 degraded-path 契约，确保 fallback 生效时 `partial` 与 `degraded_components` 可观测且稳定。

### Architecture

保持 `services/dashboard/usecases.py` 作为唯一实现入口，不扩散到路由或页面层；先用测试锁住 Emby 失败、recent_store 回退、hotlist 失败、chart 回退这几类分支，再做最小实现修正。计划只覆盖 roadmap 已声明的 4 个文件边界，不引入额外模块拆分。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `services/dashboard/usecases.py`
- Modify: `tests/unit/test_dashboard_services_usecase.py`
- Create: `tests/unit/test_dashboard_stats_usecase.py`
- Create: `tests/unit/test_dashboard_chart_usecase.py`

### Task 1: 锁住 stats / hotlist 的 degraded-path 契约

- [ ] **Step 1: 在 `tests/unit/test_dashboard_stats_usecase.py` 新增统计场景矩阵，覆盖 Emby 失败回退、recent_store 回退、hotlist 失败与 `partial` / `degraded_components` 输出**
- [ ] **Step 2: 运行新测试，确认当前实现先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_stats_usecase.py`
Expected: FAIL，暴露 `get_stats()` 或 `get_hotlist_preview()` 的 degrade 契约尚未完整锁定。

- [ ] **Step 3: 只在必要时调整 `tests/unit/test_dashboard_services_usecase.py` 的共享 stub / helper，避免新测试重复造假对象**
- [ ] **Step 4: 对 `services/dashboard/usecases.py` 做最小修正，确保 fallback 成功时仍保留 degraded 记录，失败时返回稳定 payload**
- [ ] **Step 5: 复跑 stats / hotlist 套件与既有 dashboard service 回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_stats_usecase.py tests/unit/test_dashboard_services_usecase.py`
Expected: PASS

- [ ] **Step 6: 再跑 dashboard API 烟雾并提交**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_api.py`
Expected: PASS

```bash
git add services/dashboard/usecases.py tests/unit/test_dashboard_services_usecase.py tests/unit/test_dashboard_stats_usecase.py
git commit -m "test(dashboard): 锁定统计降级路径"
```

### Task 2: 锁住 chart fallback / degrade 契约

- [ ] **Step 1: 为 chart 新增失败优先测试，覆盖 `INVALID_RANGE`、Emby chart 失败回退、recent_store 也失败时的零值图表与 degrade 标记**
- [ ] **Step 2: 运行 chart 新测试，确认当前实现先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_chart_usecase.py`
Expected: FAIL，直接暴露 `get_chart()` 当前把 degrade 状态丢成 `partial=False` 的问题。

- [ ] **Step 3: 修正 `get_chart()` 的 degrade 状态流，复用持久 `degraded` 集合，不再向 `_degrade()` 传临时 `set()`**
- [ ] **Step 4: 复跑 chart 与共享 usecase 回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_chart_usecase.py tests/unit/test_dashboard_services_usecase.py`
Expected: PASS

- [ ] **Step 5: 跑页面层烟雾回归，确认图表 payload 调整没有打歪上游 view model**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_view_models_pr3.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add services/dashboard/usecases.py tests/unit/test_dashboard_chart_usecase.py
git commit -m "test(dashboard): 锁定图表降级路径"
```

## NQ-09 HDHive Checkin Workflow

### Goal

把 HDHive 自动签到长循环拆成 planner / run-lock / executor 三段明确边界模块，并在原入口里保留服务壳与 shutdown guard，降低漏签、重签和停机不收敛风险。

### Architecture

继续以 `core/services/hdhive_checkin.py` 作为公开入口与服务生命周期壳，把随机调度与锁决策抽到新模块，再把一次执行与通知策略抽到 executor；测试以 workflow 为中心锁定“继续执行还是跳过”的关键决策，不把通知链和业务执行再搅成一锅。计划严格落在 roadmap 声明的 5 个文件边界内。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `core/services/hdhive_checkin.py`
- Create: `core/services/hdhive_checkin_planner.py`
- Create: `core/services/hdhive_checkin_lock.py`
- Create: `core/services/hdhive_checkin_executor.py`
- Create: `tests/unit/test_hdhive_checkin_workflow.py`

### Task 1: 抽离 planner / run-lock 决策边界

- [ ] **Step 1: 在 `tests/unit/test_hdhive_checkin_workflow.py` 新增 workflow 测试，覆盖随机窗口合法/非法、复用未来计划、已有每日执行锁时跳过、写锁失败仍继续但带 warning 语义**
- [ ] **Step 2: 运行 workflow 新测试，确认当前实现先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_checkin_workflow.py`
Expected: FAIL，说明 planner / lock 契约尚未被独立表达，现有长循环不便直接验证。

- [ ] **Step 3: 创建 `core/services/hdhive_checkin_planner.py`，迁移随机调度与每日计划写入相关逻辑**
- [ ] **Step 4: 创建 `core/services/hdhive_checkin_lock.py`，抽出执行锁读取、写入和继续/跳过决策**
- [ ] **Step 5: 复跑 workflow 与现有 HDHive 烟雾回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_checkin_workflow.py tests/unit/test_hdhive_service_pr_e2.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add core/services/hdhive_checkin.py core/services/hdhive_checkin_planner.py core/services/hdhive_checkin_lock.py tests/unit/test_hdhive_checkin_workflow.py
git commit -m "refactor(hdhive): 拆分签到调度与执行锁"
```

### Task 2: 抽离 executor / notifier 并收口 shutdown guard

- [ ] **Step 1: 扩 workflow 测试到执行与停机路径，覆盖 notify 失败不影响签到结果、随机模式执行后标记今日已跑、`stop()` 超时后的 cancel / wait 收敛**
- [ ] **Step 2: 运行扩展后的 workflow 测试，确认当前实现先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_checkin_workflow.py`
Expected: FAIL，聚焦执行与 shutdown guard 的边界尚未被独立锁住。

- [ ] **Step 3: 创建 `core/services/hdhive_checkin_executor.py`，抽出一次签到执行、通知策略应用与通知文本拼装**
- [ ] **Step 4: 缩减 `core/services/hdhive_checkin.py`，让 loop 只负责 orchestration，`HDHiveCheckinService.start/stop()` 只保留任务创建与 shutdown guard**
- [ ] **Step 5: 跑执行链回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_checkin_workflow.py tests/unit/test_hdhive_service_pr_e2.py`
Expected: PASS

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_action_discovery_pr12.py tests/unit/test_hdhive_media_info_and_labels.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add core/services/hdhive_checkin.py core/services/hdhive_checkin_executor.py tests/unit/test_hdhive_checkin_workflow.py
git commit -m "refactor(hdhive): 拆分签到执行与停机收口"
```

## NQ-10 Logging Fail-Open Diagnostics

### Goal

保持 logging fail-open 行为不抛异常，但为 suppressed internal logging error 增加最小可观测性，让 formatter / filter / setup 出问题时至少留下单次诊断与计数痕迹。

### Architecture

只修改 `core/logging/logging_setup.py`，加入轻量内部 diagnostics helper，统一处理 setup、formatter、filter 的 suppressed error；不改 `core.logging` 的对外 live export，不把诊断再递归打回主 logging 管道。测试以新 fallback 用例为主，再配合现有颜色契约与 live export 回归做护栏。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

### File Map

- Modify: `core/logging/logging_setup.py`
- Create: `tests/unit/test_logging_setup_fallbacks.py`

### Task 1: 给 setup / handler 失败路径加统一诊断出口

- [ ] **Step 1: 在 `tests/unit/test_logging_setup_fallbacks.py` 覆盖文件 handler 创建失败、重复同站点错误只输出一次、`init_logging()` 失败时仍 fail-open 这三类场景**
- [ ] **Step 2: 运行新测试，确认当前实现先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py`
Expected: FAIL，暴露当前除了文件 handler 创建失败之外，没有统一 diagnostics 契约或计数能力。

- [ ] **Step 3: 在 `logging_setup.py` 增加内部 diagnostics helper，记录站点 key、次数，并在首次出错时走 `stderr` fallback**
- [ ] **Step 4: 把 helper 接到 `init_logging()` 的 handler / file setup 路径，统一替换零散 `except Exception: continue` 风格**
- [ ] **Step 5: 跑新测试与 logging 包导出回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/unit/test_core_logging_package_live_exports_pr76.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add core/logging/logging_setup.py tests/unit/test_logging_setup_fallbacks.py
git commit -m "feat(logging): 增加 fail-open 诊断出口"
```

### Task 2: 给 formatter / filter 的 silent-open 分支补自诊断

- [ ] **Step 1: 扩 fallback 测试到 formatter / filter，覆盖 `AutoKVFilter.filter()` 与 `BizTextFormatter.format()` 内部异常时的 fail-open + diagnostics 行为**
- [ ] **Step 2: 运行扩展后的 fallback 测试，确认当前实现先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py`
Expected: FAIL，说明 silent-open 分支虽然不中断调用，但仍不可观测。

- [ ] **Step 3: 把共享 diagnostics helper 接入 formatter / filter 的 suppressed 分支，不改变 formatter 文本格式和 filter 返回契约**
- [ ] **Step 4: 复跑 fallback 测试，确认 fail-open 与 diagnostics 同时成立**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py`
Expected: PASS

- [ ] **Step 5: 跑颜色契约与 live export 回归，确认 diagnostics 没有影响输出格式与导出行为**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_logging_color_properties.py tests/unit/test_core_logging_package_live_exports_pr76.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add core/logging/logging_setup.py tests/unit/test_logging_setup_fallbacks.py
git commit -m "test(logging): 锁定 fail-open 自诊断"
```
