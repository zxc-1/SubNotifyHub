# Task Plan: SubNotifyHub 下一阶段屎山整理优化计划（热点收缩 2.0）

## Goal
在 A-D 子计划收口后的基础上，继续压缩剩余运行时热点，按 `PR-10 -> PR-18` 顺序处理 crawler 编排、bot transport、外部适配层、dedup scanner 和 guardrail 2.0，要求外部契约冻结、每刀都能独立回滚、且不回退既有 strict-alignment 成果。

## Current Phase
Phase 5（PR-18 已完成，热点收缩 2.0 收口）

## Phases

### Phase 1: PR-10 CrawlerAdminUsecase 解体但外观不变
- [x] 补 `tests/unit/test_crawler_admin_handlers_pr10.py`，先把 facade -> handler live path 钉成红测
- [x] 新增 `services/crawler/plan_handlers.py`
- [x] 新增 `services/crawler/subscription_handlers.py`
- [x] 新增 `services/crawler/run_handlers.py`
- [x] 新增 `services/crawler/item_handlers.py`
- [x] 新增 `services/crawler/delivery_handlers.py`
- [x] 新增 `services/crawler/config_handlers.py`
- [x] 将 `CrawlerAdminUsecase` 的 plans / subscriptions / runs / items / delivery / config 改为薄 facade
- [x] 跑通 crawler admin / usecases / runs 定向回归
- [x] 将 `services/crawler/usecases.py` 压到 `1400` 行以内
- **Status:** complete

### Phase 2: PR-11 crawler 运行链 stage flow
- [x] 盘点 `crawler/pipeline/run_job.py` 与 `crawler/service_loops.py` 当前胖点
- [x] 先补 live-path / stage-flow 红测
- [x] 新增 `job_prepare_flow.py / job_persist_flow.py / job_finalize_flow.py`
- [x] 新增 `loop_submit_flow.py / loop_terminal_flow.py / loop_sleep_flow.py`
- [x] 保持 `DeliveryLoopContext` 为唯一 loop 执行上下文，不把参数重新撒回局部变量
- [x] 将 `run_job.py` 压到 `800` 行级别
- [x] 将 `service_loops.py` 压到 `800` 行级别以内
- **Status:** complete

### Phase 3: PR-12 ~ PR-18 继续主线
- [x] HDHive action discovery 分层（PR-12）
- [x] Telegram infra transport 分层（PR-13）
- [x] CD2 / Cloud115 client 分层
- [x] dedup scanner 主流程切片（PR-15）
- [x] share_resolver 真热点继续拆（PR-16）
- [x] hotlist / share115 / notifier 残余热点收口（PR-17）
- [x] guardrail 2.0 锁门（PR-18）
- **Status:** complete

### PR-15 已完成项（2026-03-24）
- [x] 补齐 exact-name 模块：
  - `services/dedup/services/scanner_control.py`
  - `services/dedup/services/scanner_progress.py`
  - `services/dedup/services/scanner_collect.py`
  - `services/dedup/services/scanner_grouping.py`
  - `services/dedup/services/scanner_sources.py`
  - `services/dedup/services/scanner_finalize.py`
- [x] `MediaScanner` 公开方法保持兼容，内部真实委托到新阶段模块
- [x] `scanner.py` 从厚实现改为 facade，不回退旧语义
- [x] 跑通 dedup scanner 定向红测、属性回归与全仓门禁

### PR-16 已完成项（2026-03-24）
- [x] 补齐 exact-name 承接模块：
  - `application/usecases/share_resolver/pre_resolve_support.py`
  - `application/usecases/share_resolver/flow_candidate_helpers.py`
  - `application/usecases/share_resolver/hints/hints_parts.py`
  - `application/usecases/share_resolver/tmdb_lookup_parts.py`
  - `application/usecases/share_resolver/candidate_merge_parts.py`
- [x] 旧入口真实薄化：
  - `pre_resolve.py`
  - `flow_candidates.py`
  - `hints/hints_core.py`
  - `tmdb_lookup_flow.py`
  - `candidate_merge.py`
- [x] 修复 hint pack 在无 bootstrap registry 时的 matcher 降级链
- [x] 修复 `tests/property/test_pre_resolve_properties.py` 中错误的顶层 `self` 形参
- [x] 跑通 share_resolver PR-16 定向红测、回归、`ruff / compileall / check_layering / check_modularity / scan_swallowed_exceptions`

### PR-17 已完成项（2026-03-24）
- [x] hotlist parser/store/resolver 全部薄化为 facade，不回退三期 exact-name contract
  - `douban_hotlist/parser.py`
  - `douban_hotlist/store.py`
  - `douban_hotlist/resolver.py`
- [x] 新增 hotlist 残余热点承接模块
  - `douban_hotlist/store_shared.py`
  - `douban_hotlist/store_subscription_ops.py`
  - `douban_hotlist/store_ignore_ops.py`
  - `douban_hotlist/store_seen_auto_ops.py`
  - `douban_hotlist/store_snapshot_ops.py`
  - `douban_hotlist/resolver_context_ops.py`
  - `douban_hotlist/resolver_tmdb_ops.py`
  - `douban_hotlist/resolver_subscription_ops.py`
- [x] notifier 封面解析链拆成 local / remote / probe 三段，保留旧 helper 名与 monkeypatch 点
  - `notifier/service/enrich_covers.py`
  - `notifier/service/enrich_covers_shared.py`
  - `notifier/service/enrich_covers_local_ops.py`
  - `notifier/service/enrich_covers_remote_ops.py`
  - `notifier/service/enrich_covers_probe_ops.py`
- [x] share115 resolve helper 群下沉到 compat helper 模块，旧入口继续保持
  - `integrations/share115/share115_resolve.py`
  - `integrations/share115/share115_resolve_helpers.py`
- [x] 补齐 `tests/unit/test_residual_hotspots_pr17.py` 的 live delegation 断言，覆盖 store / resolver / enrich_covers / share115 helper
- [x] 跑通 PR-17 定向红测、hotlist/notifier/share115 回归与结构门禁

### PR-18 已完成项（2026-03-24）
- [x] `services/crawler/usecases.py` 继续瘦身到 `1061` 行，补齐：
  - `services/crawler/status_query_handlers.py`
  - `services/crawler/item_query_handlers.py`
- [x] 旧 helper 导出继续保留兼容：
  - `query_subscription_status`
  - `query_queue_status`
  - `build_status_response`
  - `ItemsQueryError`
  - `parse_items_query`
  - `query_items_page`
  - `map_item_row`
  - `build_items_response`
- [x] strict hotspot bundle 扩容到新一阶段热点：
  - `services/crawler/usecases.py`
  - `crawler/service_loops.py`
  - `tg_bot/features/hdhive/action_discovery.py`
  - `tg_bot/infra/telegram_api.py`
  - `services/dedup/services/scanner.py`
  - `integrations/cd2_client.py`
  - `integrations/cloud115/client.py`
- [x] 更新锁门载体：
  - `docs/GOVERNANCE_LEDGER.md`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `.pre-commit-config.yaml`
  - `.github/workflows/ci.yml`
- [x] 新增 `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- [x] 跑通 PR-18 contract / strict hotspot / layering / swallowed-exception / crawler 定向回归

## Goal
基于现有三期 strict-alignment 与维护性治理成果，继续推进“工程护栏 + 兼容层退场 + 热点收口”治理，要求外部契约冻结、每个改动都可独立验收、且不得回退既有 exact-name/CI 锁门成果。

## Current Phase
Phase 6（子计划 D 已完成，Skills 优化版总计划收官）

## Phases

### Phase 1: 基线接管与台账落地
- [x] 确认当前目录为隔离 worktree，而不是直接在主工作区硬改
- [x] 读取现有 `task_plan.md / findings.md / progress.md`，识别历史治理成果
- [x] 为本轮“Skills 优化版屎山修正”建立独立执行 section
- **Status:** complete

### Phase 2: PR-0 工程护栏核验
- [x] 核验 `check_layering --baseline`、strict hotspot modularity、`scan_swallowed_exceptions`、`ruff + compileall`
- [x] 核验 CI / 文档 / 本地命令是否仍与当前仓库结构一致
- [x] 若有缺口，只做最小补丁修复
- **Status:** complete

### Phase 3: PR-1 兼容层内部退场
- [x] 盘点 deprecated shim / legacy import 的真实内部依赖
- [x] 清理内部主干对旧路径的依赖，旧入口继续保留兼容
- [x] 为兼容导入与内部新路径补契约测试
- **Status:** complete

### Phase 4: 定向验证与门禁回归
- [x] 先补失败测试，再做最小实现修复
- [x] 执行 `ruff / compileall / check_layering / strict hotspot modularity`
- [x] 执行 PR-0 / PR-1 定向测试并记录结果
- **Status:** complete

### Phase 5: 收口与下一阶段切换
- [x] 更新 findings/progress，记录剩余风险与下一 PR 入口
- [x] 明确是否进入子计划 B（share_resolver / crawler / share115 / hotlist）
- [x] 继续推进 PR-5：TG Bot callback 的 route/respond 分层
- [x] 继续推进 PR-5：share callback 的 action-flow / command-flow 瘦身
- [x] 继续推进 PR-7：tgbot info_json 的 snapshot/response helper 对齐
- [x] 继续推进 PR-6：telegram send 上下文字段（chunks/send_mode）落地
- [x] 继续推进 PR-6：telegram image fetch state 在真实下载链路中落地
- [x] 继续推进 PR-6 / PR-7：notifier / tgbot 配置保存链剩余瘦身
- [x] 子计划 C 整体验收：unit / property / strict hotspot / swallowed exceptions 全绿
- **Status:** complete

### Phase 6: 子计划 D 收口
- [x] 执行 PR-8：`services/dedup/stores/scan_store.py` 显式列治理，补齐旧库自动补列 / 回填 / 幂等测试
- [x] 完成 dead code / compat 台账，记录 `keep / dead-candidate` 证据链，不在证据不足时硬删
- [x] 执行 PR-9：更新 `docs/GOVERNANCE_LEDGER.md`、`docs/MODULE_STRUCTURE.md`、`docs/CI_LAYERED_STRATEGY.md`
- [x] 新增 Phase D 契约测试，锁定文档与治理规则同步
- [x] 跑完 `ruff / format / compileall / check_layering / check_modularity / scan_swallowed_exceptions` 与 Phase D 定向测试
- **Status:** complete

## Key Questions
1. 当前仓库的 Git 基线是否可信，还是只能把 strict hotspot `--paths` 当真门禁？
2. 哪些 compatibility shim 仍承担真实外部契约，哪些只是内部偷懒路径？
3. 已完成的三期 strict-alignment 成果里，哪些必须当作现状前提继续保留？

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| 以现有治理成果为起点，不重做已完成 PR | 避免“重复劳动式重构”把既有稳定性砸掉 |
| 默认只推进 `PR-0 -> PR-1` | 当前仓库基线异常，先把护栏与兼容层摸清楚最稳 |
| planning-with-files 继续使用，但以新增 section 方式接管 | 保留历史记录，同时给本轮执行独立台账 |
| 现阶段优先信任显式路径门禁，不依赖 diff/changed-only | 当前 Git 跟踪状态异常，差异扫描不可靠 |
| PR-8 只选 dedup `scan_store` 作为显式列切口 | 该处仍在用 `json_extract(summary_json, ...)` 做统计和筛选，风险集中且易定向验证 |
| dead code 清单只记录证据充分对象 | Git 基线异常，不能靠感觉批量判死刑 |

## Errors Encountered
| Error | Attempt | Resolution |
|-------|---------|------------|
| `git status` 几乎整仓 `??`，无法作为真实 changed-files 基线 | 1 | 先记录为仓库现状，后续优先使用 strict hotspot `--paths` 与定向测试 |
| `git worktree list` 显示路径与当前目录不一致 | 1 | 通过 `.git` 文件确认当前目录仍是链接到主仓库的隔离 worktree |

## Notes
- 本轮执行严格遵守：外部契约冻结，只允许先有失败测试的“小幅校正”。
- 已完成的三期 exact-name contract、CI 锁门、share_resolver/crawler/admin 等历史治理成果都视为当前基线，不允许回退。
- PR-0 的新增落地物：
  - `docs/GOVERNANCE_LEDGER.md`
  - `tests/contract/test_governance_guardrails_contract.py`
  - `docs/CI_LAYERED_STRATEGY.md` 与 `docs/EXCEPTION_HANDLING.md` 的 Git 基线异常回退策略说明
- PR-5 当前已落地的 share callback 切片：
  - `tg_bot/features/share/callback_flow.py`
  - `tg_bot/features/share/callback_response.py`
  - `tg_bot/features/share/callback_action_flow.py`
  - `tg_bot/features/share/command_flow.py`
  - `tests/unit/test_share_callbacks_pr2.py` 新增 live-path 委托断言
- PR-8 / PR-9 当前新增落地物：
  - `tests/unit/test_dedup_scan_store_pr8.py`
  - `tests/contract/test_governance_phase_d_contract.py`
  - `docs/GOVERNANCE_LEDGER.md` 新增显式列治理与 dead-candidate 台账
  - `docs/MODULE_STRUCTURE.md` 新增 dedup 显式列治理约束
  - `docs/CI_LAYERED_STRATEGY.md` 新增 Phase D 锁门说明

## Session: 2026-04-02（CC Switch Skills 同步链路排查与统一控制）

### Phase 1: 现状对账与根因定位
- [x] 核对 `~/.cc-switch/skills`、`~/.codex/skills`、`cc-switch.db.skills` 三处状态
- [x] 读取 `cc-switch` 官方源码中的 `SkillService::sync_to_app()`、`import_from_apps()`、`sync_current_to_live()`
- [x] 确认当前症状是“SSOT / DB 已更新，但 Codex live skills 目录未同步”
- **Status:** complete

### Phase 2: 环境级修复与统一控制
- [x] 新增用户侧同步脚本：`~/.cc-switch/bin/sync_codex_skills.py`
- [x] 新增 `launchd` 监听：`~/Library/LaunchAgents/com.dala.ccswitch.codex-skills-sync.plist`
- [x] 执行一次全量同步，将 `enabled_codex = 1` 的 `35` 个 skill 全部落到 `~/.codex/skills`
- [x] 通过 `touch ~/.cc-switch/settings.json` 验证监听器可触发自动重同步
- **Status:** complete

## Decisions Made（2026-04-02 Skills Sync）
| Decision | Rationale |
|----------|-----------|
| 不把 `~/.codex/skills` 整目录直接指向 `~/.cc-switch/skills` | 会破坏按 app 启用/禁用 skill 的粒度控制，未来 `Claude/Gemini` 专属 skill 也会泄给 `Codex` |
| 改为“读取 `cc-switch.db + SSOT` 后精确同步 `Codex` live dir” | 保持 `CC Switch` 为单一事实源，同时兼容官方 `enabled_codex` 语义 |

## Session: 2026-04-03（Solution A `writing-plans` 评审闭环修正）

### Phase 1: 第一轮 reviewer findings 收口
- [x] 等待并接收 `plan-document-reviewer` 的审查结果
- [x] 确认第一轮结论为 `不通过`
- [x] 将 findings 归类为 rollout 角色错误、scope 过大、step 过粗、review/handoff 缺失四类
- **Status:** complete

### Phase 2: 计划集结构重排
- [x] 将 `rollout` 从 `docs/superpowers/plans/` 挪到 `docs/superpowers/rollouts/`
- [x] 将旧 `foundation-guardrails`、`crawler-webaccess-boundaries` 挪入 `docs/superpowers/archive/`
- [x] 新增 shared spec：`docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- [x] 新增 5 份活跃子计划：
  - `2026-04-02-solution-a-docs-governance.md`
  - `2026-04-02-solution-a-shared-degraded-semantics.md`
  - `2026-04-02-solution-a-broad-exception-guardrail.md`
  - `2026-04-02-solution-a-crawler-boundaries.md`
  - `2026-04-02-solution-a-web-access-boundaries.md`
- **Status:** complete

### Phase 3: 现有活跃计划细化
- [x] 重写 `dashboard / dedup / forward / settings / storage / share-resolver` 六份计划
- [x] 将原本“一步拆整个模块”的 Task 细化为更多 5 步循环
- [x] 去除代码块中的 `...` 占位符，改成明确签名、明确迁移动作或最小代码骨架
- [x] 为所有活跃计划补 `Review Loop / Execution Handoff`
- **Status:** complete

### Phase 4: 第二轮 reviewer 准备
- [x] 自查活跃计划集路径、数量、命名和 line count
- [x] 发起第二轮 `plan-document-reviewer` 审查
- [x] 根据第二轮结论补最终 approved/rework 状态
- **Status:** complete
| 用 `launchd WatchPaths` 盯 `cc-switch.db / settings.json / skills/` | 规避官方导入链路里“写库不落地”的缺口，减少后续手工补同步 |

## Errors Encountered（2026-04-02 Skills Sync）
| Error | Attempt | Resolution |
|-------|---------|------------|
| 本机没有现成的 `cc-switch` 源码目录可直接读取 | 1 | 改为用 GitHub API / raw 文件抓取目标源码片段做本地检索 |
| GitHub raw 频繁触发 `429 Too Many Requests` | 1 | 按限制退避后改走 GitHub Contents / Tree API，减少噪声请求 |

# Task Plan: x1080x Source Integration

## Goal
Add x1080x as a full crawler source (plugin + config + planner + meta + tests) with archiver-first magnet extraction.

## Current Phase
Phase 3

## Phases

### Phase 1: Requirements & Discovery
- [x] Understand user intent
- [x] Identify constraints and requirements
- [x] Document findings in findings.md
- **Status:** complete

### Phase 2: Planning & Structure
- [x] Define technical approach
- [x] Create project structure if needed
- [x] Document decisions with rationale
- **Status:** complete

### Phase 3: Implementation
- [ ] Execute the plan step by step
- [ ] Write code to files before executing
- [ ] Test incrementally
- **Status:** in_progress

### Phase 4: Testing & Verification
- [ ] Verify all requirements met
- [ ] Document test results in progress.md
- [ ] Fix any issues found
- **Status:** pending

### Phase 5: Delivery
- [ ] Review all output files
- [ ] Ensure deliverables are complete
- [ ] Deliver to user
- **Status:** pending

## Key Questions
1. What is the default base URL and fid? (https://agaghhh.cc, fid=244)
2. Should default crawl be full list or typeid filtered? (Full list)
3. Is archiver required for magnets? (Yes, archiver-first; fallback normal detail)

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| Independent x1080x plugin | Isolates site-specific logic and reduces coupling |
| Default full list (no typeid) | User requirement; avoids missing content |
| Archiver-first detail parsing | Reliable magnet visibility without VIP |
| Provide typeid map as optional sections | Supports user filters without hardcoding in planner |

## Errors Encountered
| Error | Attempt | Resolution |
|-------|---------|------------|
| pytest command not found | 1 | Tried python -m pytest |
| python command not found | 2 | Tried python3 -m pytest |
| python3 pytest collection failed (dataclass slots unsupported) | 3 | Skipped tests; environment python too old |

## Notes
- Update phase status as you progress: pending → in_progress → complete
- Re-read this plan before major decisions (attention manipulation)
- Log ALL errors - they help avoid repetition

---

# Task Plan: 项目维护性治理与屎山拆弹路线图

## Goal
基于当前代码体检结果，输出一份可执行、低爆炸半径、按收益排序的维护性治理路线图，优先解决分层失守、巨型函数、异常吞噬和高耦合热点模块问题。

## Current Phase
Phase 6

## Phases

### Phase 1: 现状盘点
- [x] 统计模块体量、超大文件、超长函数和异常吞噬热点
- [x] 抽样审查 admin / services / tg_bot / application / integrations / domain
- [x] 运行现有 guardrails，确认真实分层违规情况
- **Status:** complete

### Phase 2: 重构路线设计
- [x] 输出风险分级与优先级排序
- [x] 拆分出适合按 PR 落地的阶段计划
- [x] 明确每阶段的验收标准与回滚边界
- **Status:** complete

### Phase 3: 止血治理
- [x] 将 `check_layering` 纳入 CI 必过项，禁止新增 violation
- [x] 为新增/修改文件增加更严格的函数长度与文件长度门禁
- [x] 收敛边界层的兜底异常策略，减少无上下文 `except Exception`
- **Status:** complete

### Phase 4: 热点模块拆分
- [x] 拆分 `application/usecases/share_resolver/usecase.py::_resolve_tmdb_for_share`
- [x] 拆分 `tg_bot/app/dispatcher.py::_process_update_inner`
- [x] 拆分 `services/pages/view_models.py::build_dashboard_context`
- [x] 拆分 `services/crawler/usecases.py::status/items`
- [x] 将配置保存逻辑从 `admin/routes_config.py` 下沉为 service / command handler
- **Status:** complete

### Phase 5: 结构修复与数据模型治理
- [x] 清理跨层依赖（core/integrations/domain/application 违规 import）
- [x] 提升关键查询字段为显式列，减少 JSON 内埋字段扫描（AI Search `session_id` 已完成）
- [x] 统一日志与错误语义，修复复制粘贴型错误上下文
- **Status:** complete

### Phase 6: 验证与交付
- [x] 每个阶段补齐 targeted tests
- [x] 对关键入口做回归验证与 smoke
- [x] 更新维护文档，形成后续开发约束
- **Status:** complete

## Key Questions
1. 哪些问题必须先止血？（分层违规、超长函数、异常吞噬）
2. 哪些模块是最高收益热点？（share_resolver、tg_bot dispatcher、dashboard context、crawler status、config save）
3. 如何避免“大重构一把梭”导致回归？（按 PR 切片、每阶段只拆一类风险）

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| 先做止血，再做重构 | 先阻止继续长歪，比立刻全量手术更稳 |
| 优先拆热点函数，不全仓库平推 | 聚焦收益最高的 4-6 个入口，投入产出比最高 |
| guardrails 必须升级为 CI 门禁 | 现在规则存在但拦不住人，等于纸糊的护栏 |
| JSON 负载只留弹性字段，关键检索字段升列 | 降低后续查询、清理、迁移成本 |

## Errors Encountered
| Error | Attempt | Resolution |
|-------|---------|------------|
| `python` command not found | 1 | 改用 `python3` |
| `tools/check_layering.py` 直接运行找不到 `core` | 1 | 使用 `PYTHONPATH=. python3 -m tools.check_layering` |
| `tools/check_modularity.py` 直接运行找不到 `core` | 1 | 使用 `PYTHONPATH=. python3 -m tools.check_modularity` |

## Notes
- 已从路线图切换到实施阶段，当前按既定顺序推进：
  - PR-0 已完成
  - PR-1 已完成
  - PR-2 已完成
  - PR-3 已完成
  - PR-4 已完成
  - PR-5 已完成
  - PR-6 的 AI Search `session_id` 数据模型修复已完成
- 当前计划已按既定范围收官，后续仅保留历史小债清理与常规演进。

---

# Task Plan: CF 访问链路统一化（NSFW crawler）

## Goal
在不改业务功能语义的前提下，把当前分散在各插件内的“访问策略/挑战处理/会话复用”收敛为统一访问编排层，降低回归风险并提升可观测性。

## Current Phase
Phase 3

## Phases

### Phase 1: 全量代码盘点
- [x] 梳理 fetcher / plugin / scheduler / service / admin UI / tests
- [x] 标注现有契约与行为差异
- **Status:** complete

### Phase 2: 落地方案设计
- [x] 输出目标架构与模块边界
- [x] 细化分阶段改造步骤（文件级）
- [x] 定义验收标准与回滚方案
- **Status:** complete

### Phase 3: 实施准备
- [x] 补齐测试基线与迁移开关（PR-1 目标范围）
- [x] 生成实施任务拆分（PR 粒度）
- **Status:** in_progress

### Phase 4: 渐进实施
- [x] 按阶段改造并验证（PR-1：泄漏修复 + 缓存键修复）
- [x] 按阶段改造并验证（PR-2：访问编排器 + t66y 首迁）
- [x] 按阶段改造并验证（PR-3：sehuatang auto 链路迁移 + warmup_retry 修复）
- [x] 按阶段改造并验证（PR-4：x1080x 链路迁移）
- [x] 按阶段改造并验证（PR-5：circuit breaker 接入统一访问链）
- [ ] 灰度启用统一编排层
- **Status:** pending

### PR-1 已完成项（2026-03-15）
- [x] `BrowserProfileManager.apply` 在“existing fetcher + missing profile”场景关闭旧会话，避免跨 source/domain 切换泄漏
- [x] `crawler.plugins._cache_key` 纳入 `x1080x_seed_cookies`，确保运行时改 CK 会触发插件重建
- [x] 新增并通过单测：
  - `tests/unit/crawler/test_browser_profile_manager.py::test_ensure_browser_fetcher_for_ctx_closes_previous_fetcher_on_source_switch`
  - `tests/unit/crawler/test_plugins_cache_key.py`

### PR-2 已完成项（2026-03-15）
- [x] 新增统一访问编排器 `crawler/fetchers/access_orchestrator.py`（主链路 + challenge fallback）
- [x] `t66y` 接入编排器，保持原行为语义不变（仍返回 HTML，challenge 时回退 FlareSolverr）
- [x] 新增并通过单测：
  - `tests/unit/crawler/test_access_orchestrator.py`
  - `tests/unit/crawler/test_t66y_timeout_kw.py::test_t66y_get_html_uses_flaresolverr_when_http_hits_challenge`

### PR-3 已完成项（2026-03-15）
- [x] 编排器新增多阶段评估回退能力：`fetch_with_assessed_fallback_chain`
- [x] `sehuatang._fetch_html(mode=auto)` 迁移到统一编排器，保留原有 `http->fs->browser` 行为语义与日志语义
- [x] 修复 browser 模式 `warmup_retry` 元数据未透传问题
- [x] 新增并通过单测：
  - `tests/unit/crawler/test_access_orchestrator.py`（多阶段链路场景）
  - `tests/unit/crawler/test_sehuatang_fetch_chain_logging.py::test_fetch_html_browser_mode_warmup_retries_after_login_wall`

### PR-4 已完成项（2026-03-15）
- [x] `x1080x._get_html` 切到统一 challenge fallback 编排器（`http->fs`）
- [x] `x1080x._fetch_html` 切到统一评估回退编排器（queue-aware：`browser->http` / `http->browser`）
- [x] 保持兼容：当回退阶段返回空内容时，保留第一阶段非空结果
- [x] 新增并通过单测：
  - `tests/unit/crawler/test_x1080x_fetch_chain.py`

### PR-5 已完成项（2026-03-15）
- [x] `crawler/utils/circuit_breaker.py` 增强：策略读取、全局 breaker、状态快照
- [x] `access_orchestrator` 接入熔断控制流：`wait_if_open -> fetch -> record_success/failure -> 状态透传`
- [x] 插件接入：
  - `t66y` 的 `http->fs` 链路
  - `sehuatang auto` 的 `http->fs->browser` 链路
  - `x1080x` 的 queue-aware 链路
- [x] 新增并通过单测：
  - `tests/unit/crawler/test_access_orchestrator.py`（circuit 等待/失败/恢复）

### PR-6 已完成项（2026-03-15）
- [x] `crawler/config.py` 新增熔断配置项并纳入 `CrawlerConfig`：
  - `circuit_fail_threshold`
  - `circuit_cool_down_s`
  - `circuit_cool_down_jitter_s`
- [x] 运行时上下文透传（支持热更新）：
  - `crawler/runtime.py::_build_ctx`
  - `crawler/service.py` 初始化与 worker 热加载
- [x] 插件缓存键扩展：`crawler.plugins._cache_key` 纳入 `crawler_circuit_*`，避免策略变更后继续复用旧插件实例
- [x] 管理端配置链路打通：
  - `services/crawler/usecases.py::_default_config_from_env` 返回 `crawler.circuit_*`
  - `templates/pages/admin_crawler.html` 增加 3 个熔断配置输入项
  - `static/js/crawler.js` 支持加载/保存熔断配置
- [x] 管理页观测增强：
  - `services/crawler/usecases.py::status` 返回 `circuit.config/stats/hosts`
  - 状态卡新增 `CF 熔断` 行与 Top host 观测提示
- [x] 新增/更新并通过单测：
  - `tests/unit/crawler/test_crawler_config_browser_profile.py`（熔断配置读取）
  - `tests/unit/crawler/test_plugins_cache_key.py`（熔断策略变更触发插件重建）

### PR-7 已完成项（2026-03-15）
- [x] `services/crawler/usecases.py::status` 补齐状态卡后端数据：
  - `subs`：订阅总数/启用数/运行中扫描数/最近扫描状态与时间
  - `queue`：采集队列（pending/running/failed）与投递队列（pending/submitted/running/failed）
- [x] 通用表存在性检查能力：
  - 新增 `_table_exists(pool, schema, table)`
  - `_delivery_tasks_table_exists` 改为复用通用方法
- [x] `static/js/crawler.js::updateStatusPanel` 接入 `stSubs/stQueue` 渲染，不再显示占位 `—`
- [x] 全量回归通过：`tests/unit/crawler` 67 passed

---

# Task Plan: Top 10 Skills 适配度筛选（2026-03-23）

## Goal
结合帖子里的前 10 个 Skills / Framework 热度榜，按当前项目真实技术栈与仓库形态筛出“值得保留/适合补装/不建议折腾”的项，避免继续堆重复技能。

## Current Phase
Phase 2

## Phases

### Phase 1: 项目与榜单映射
- [x] 识别项目主技术栈与仓库形态
- [x] 提取帖子前 10 项并按类型分组
- [x] 识别当前已安装的技能与已卸载项
- **Status:** complete

### Phase 2: 适配度评估
- [x] 判断每项对当前项目的直接收益
- [x] 标记重叠、冲突与“看着热但不适配”的项
- [x] 给出按项目适配度而非热度的推荐顺序
- **Status:** complete

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| 保留 `Superpowers` | 对大体量 Python 仓库的 TDD、debug、plan、review 流程有直接收益 |
| 保留 `Context Engineering Skills` | 该仓库模块多、上下文重，context 管理与文件系统上下文很对路 |
| 保留 `planning-with-files` 单点技能 | 项目规则本身已要求复杂任务启用，和现有工作方式一致 |
| 不建议引入 `SuperClaude / Vercel Agent Skills / Antfu Skills` | 与当前 Codex + Python/FastAPI/crawler/tg bot 主体不够匹配或重叠成本高 |

---

# Task Plan: 垃圾代码治理优化方案诊断（2026-04-02）

## Goal
结合当前仓库真实结构，给出一份针对“屎山代码 / 兼容代码 / 兜底逻辑 / 热点文件 / 台账漂移”的详细优化方案，要求能落到模块、风险类型、实施顺序、验证方式，而不是泛泛而谈。

## Current Phase
Phase 2

## Phases

### Phase 1: 现状摸底与证据采样
- [x] 读取现有 `task_plan.md / findings.md / progress.md`，确认历史治理基线
- [x] 盘点仓库技术栈、目录规模、热点文件与 compat / fallback 分布
- [x] 抽样读取 `share_resolver / tg_bot / crawler / forward_bridge / cloud115` 代表性热点文件
- [x] 核验 deprecated shim 当前真实状态与台账是否一致
- **Status:** complete

### Phase 2: 输出治理方案
- [x] 按“兼容退场 / 兜底收束 / 热点瘦身 / 文档与护栏纠偏”四类整理问题
- [x] 给出分阶段治理路线、优先级、收益、风险与验证建议
- [x] 明确哪些动作适合先做、哪些必须等观测与契约补齐后再做
- **Status:** complete

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| 本轮只产出优化方案，不直接改业务代码 | 用户要的是方案，先把刀法和优先级讲透更值钱 |
| 方案以现有 guardrail 为基础，不建议推倒重来 | 仓库已有大量 contract / governance 资产，重构必须借力而不是重建 |
| 优先把“运行时代码债”和“认知债”分开治理 | 这仓库既有真实兼容逻辑，也有已删除对象仍留在台账里的文档漂移 |

---

# Task Plan: 方案 A 执行 Backlog（2026-04-02）

## Goal
把“垃圾代码治理”的方案 A 修正成符合 `writing-plans` 规范的计划集：一份总索引 + 多份子计划，并把原本过度压缩的 `PR-A0 ~ PR-A7` 恢复为更细的 `PR-A0 ~ PR-A15`。

## Current Phase
Phase 2

## Phases

### Phase 1: 执行计划定稿
- [x] 明确方案 A 的整体顺序与适用边界
- [x] 识别上一版计划不符合 `writing-plans` 的 scope / granularity 问题
- [x] 将总计划改成 rollout index，并新增按子系统拆分的子计划
- [x] 将 PR 队列从 `PR-A0 ~ PR-A7` 修正为 `PR-A0 ~ PR-A15`
- **Status:** complete

### Phase 2: 等待执行选择
- [ ] 确认是按 PR 逐条执行，还是先从 `PR-A0 ~ PR-A2` 开始试点
- **Status:** pending

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| 方案 A 继续采用“新骨架先落地、旧骨架后切流” | 当前仓库已有较强 contract 护栏，适合受控重构，不适合裸重写 |
| 总计划降格为 rollout index | `writing-plans` 不适合用一份 plan 覆盖所有独立子系统 |
| 子计划按子系统拆成 8 份 | 这样每份计划都能独立交付、独立回归、独立回滚 |
| PR 重新细化到 `PR-A0 ~ PR-A15` | 之前压成 `A7` 只是为了读起来顺，但不符合 bite-sized 要求 |

---

# Task Plan: Crawler Run Handler Follow-Ups（2026-04-05）

## Goal
在已完成 `validate_cron` 收口的基础上，继续串行治理 `services/crawler/run_handlers.py` 中剩余的两个热点：`run_plan_once` 和 `test_115`，要求异常语义更清晰、cookie 解析与 probe 边界可测试，且每刀都遵守 `implementer -> spec review -> code quality review -> fresh verification -> commit`。

## Current Phase
Phase 3（Task 1 / Task 2 已完成，本轮串行收口完成）

## Phases

### Phase 1: 联合 plan 定稿与 review loop
- [x] 读取现有 spec、worktree 状态与 planning files
- [x] 新建联合 implementation plan：
  - `docs/superpowers/plans/2026-04-05-crawler-run-handler-followups.md`
- [x] 派发只读 reviewer 子代理审计划
- [x] 修复 reviewer 指出的 cloud115 无参兼容缺口
- [x] 复审通过并关闭闲置 reviewer 子代理
- **Status:** complete

### Phase 2: Task 1 `run_plan_once` 异常语义收口
- [x] 补 direct handler test：成功 / 404 / 500 / `HTTPException` 直通
- [x] 补 `CrawlerAdminUsecase.run_plan_once()` delegation test
- [x] 引入显式“计划不存在”异常并更新 handler 映射
- [x] 修复 review 发现的导入异常覆盖与 404 回归锁定缺口
- [x] 跑 task-level fresh verification
- [x] 完成 Task 1 review loop 与提交（`2081f4a`）
- **Status:** complete

### Phase 3: Task 2 `test_115` 输入解析与 probe 边界收口
- [x] 补 direct handler test：显式 cookie 优先、env fallback、缺参错误、probe 透传
- [x] 补 `CrawlerAdminUsecase.test_115()` delegation test
- [x] 补 cloud115 service-level regression：
  - 显式 cookie 链路不回退 settings
  - 无参 wrapper 继续兼容 admin route 调用面
- [x] 补取消语义 / `close()` warning / probe 失败场景回归
- [x] 引入显式 cookie probe helper，并保留无参兼容 wrapper
- [x] 跑 task-level fresh verification
- [x] 完成 Task 2 review loop 与提交（`dde18b4`）
- **Status:** complete

## Decisions Made
| Decision | Rationale |
|----------|-----------|
| 两个热点共用 `services/crawler/run_handlers.py`，实现必须串行 | 避免同文件并行写冲突与 review 结果互相踩踏 |
| `run_plan_once` 本轮保留 broad-exception baseline | 本刀目标是先分清 404 与 500，不在这一刀里强拆全部 fallback |
| `test_115` 采用“显式 probe helper + 无参兼容 wrapper” | 既满足已解析 cookie 的新边界，又不改炸现有 `admin/routes_config.py` / `admin/routes_cloud115.py` 无参调用面 |
| plan 必须先 review 通过再进实现 | 用户要求按 superpowers 标准执行，不能拿未过审计划直接开刀 |
