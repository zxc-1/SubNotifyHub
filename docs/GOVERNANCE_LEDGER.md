# 治理台账（Skills 优化版）

## 目标

这份台账用来约束“屎山修正计划”在实施期的边界，防止每个 PR 借治理名义顺手扩大范围，最后把兼容契约、strict alignment 和历史稳定性一块儿带沟里去。

## Hotspot Governance 总纲对齐（2026-04-05）

- 本台账受 `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md` 约束。
- 若本台账、旧 spec、rollout plan 与 `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md` 在热点簇划分、治理顺序、边界判定上冲突，以该总纲为准。
- 但“当前已生效门禁”仍以本台账和仓库现行 CI / pre-commit / contract 配置为准，不能把 rollout 目标态当成现状。
- 当前 active merge gate 仍是 strict hotspot bundle、复杂度门禁、分层门禁、静默吞异常门、broad-exception contract 和热点同步 contract。
- `tests/contract/test_no_broad_exception_outside_boundaries.py` 与 `tools/baselines/broad_exception_paths.txt` 仍是 broad-exception 的机器真相源，且该 contract 已进入 PR gate。
- `tools/baselines/broad_exception_paths.txt` 属于 guardrail truth source；即便 PR 只改这个 baseline 文件，`tests / unit-fast` 里的 contract guardrail step 也必须照常运行。
- 新总纲定义的 `Crawler / Parser / Forward Bridge / Dedup Factory` 热点簇顺序，是后续治理 rollout 的主口径；它不会直接替代当前 strict hotspot bundle 的现行门禁职责。

## 当前工程门禁分类词表与累积验证

- 当前工程门禁统一使用 `docs-only`、`guardrail-truth-source-only`、`baseline-only`、`workflow-only`、`pre-commit-only`、`tests-only` 这套词表，不再另起主标签名。
- 现行裁决不是主标签裁决，而是按“触碰到的 truth-source surface 累积最低必跑验证”收口：命中 workflow / pre-commit / guardrail scripts / baselines / contract / active docs 哪一面，就累积那一面的最低验证。
- 现行 PR gate 的 fast guardrail 链只要命中 `python_code`、`ci_files` 或 `guardrail_truth_sources` 就必须保持可达；`baseline-only`、`workflow-only`、`pre-commit-only` 与受控 active docs 同步面都不能再按普通 docs-only 放过。
- 当前 `ci.yml` 的 changed-file detect 会显式识别 workflow、pre-commit、guardrail scripts、baselines、contract 与 active docs surface，并把这些命中统一汇总到 `guardrail_truth_sources`。
- 当前 active gate 的异常回退边界只允许回到 repo-local smoke；`workflow-only`、`pre-commit-only` 仍属于 truth-source surface，不允许重新降成普通 `docs-only`。
- 命中 `workflow-only`、`pre-commit-only`，或出现 `Git 基线异常` / `本地环境异常` 时，最低 smoke 至少要显式执行 `PYTHONPATH=. .venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt`、`PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths services/tgbot/usecases.py`、`PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --brief --paths services/crawler/usecases.py`，并验证 `.venv/bin/pre-commit run check-layering-baseline --all-files` 可达。

## PR 申报规则

每个 PR 必须声明以下内容，缺一项都不算治理 PR：

- 本 PR 清理的`风险类型`是什么。
- 本 PR 涉及的模块范围是什么。
- 本 PR 冻结的外部契约是什么。
- 本 PR 的失败测试、门禁命令、定向验证是什么。
- 本 PR 的回滚边界是什么。

禁止出现“顺手再改一点”的模糊表述。超出申报范围的改动，要么拆到下一 PR，要么在台账里补充并重新说明风险。

## 0406 Follow-up Exceptions（模板）

`0406` follow-up 的例外启动、standalone 例外和 conflict resolution 一律记在这一节；没有台账记录就视为没获批。

每条记录至少包含：

- `task id / task name`
- `approval type`
- `approved by`
- `approval date`
- `owner code write set`
- `ancillary write set`
- `stop condition / rollback trigger`
- `evidence link`

记录模板：

```markdown
### [task-id]-[short-name]

- approval type:
- approved by:
- approval date:
- owner code write set:
- ancillary write set:
- stop condition / rollback trigger:
- evidence link:
```

plan 内的 `Approval record:` 统一回填这里的条目标题；若审批依据来自 review 结论、PR 或 commit，具体锚点统一写进该条记录的 `evidence link`。

### task-5-cloak-backend-failure-semantics

- approval type: `Gate A exception`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-06`
- owner code write set: `web_access/executors/stealth_backends/cloak_backend.py`
- ancillary write set: `tests/unit/web_access/test_stealth_backends.py`、`tests/unit/web_access/test_cloak_backend_pr3.py`、`tests/integration/test_web_access_cloak_backend_flow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦 owner code write set 扩张到 web_access/executors/stealth_backends/* 之外，或为补失败语义测试而引入新的 parser / forward_bridge / dedup / shared bootstrap 业务逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-06 在明确知晓 Task 5 需要 Gate A exception 台账后回复“继续”，据此批准继续推进。`

### task-6-cloak-backend-entry-thinning

- approval type: `Gate A exception`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-06`
- owner code write set: `web_access/executors/stealth_backends/cloak_backend.py`、`web_access/executors/stealth_backends/cloak_support.py`、`web_access/executors/stealth_backends/cloak_navigation.py`、`web_access/executors/stealth_backends/cloak_challenge_state.py`、`web_access/executors/stealth_backends/cloak_session_runtime.py`
- ancillary write set: `tests/unit/web_access/test_stealth_backends.py`、`tests/unit/web_access/test_cloak_backend_pr3.py`、`tests/integration/test_web_access_cloak_backend_flow.py`、`tests/unit/crawler/test_runtime_web_access_only.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 web_access/executors/stealth_backends/* 之外，或为收薄入口而顺手改 shared runtime / parser / forward_bridge / dedup 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户在 Task 5 闭环后继续要求“继续”推进；结合本轮同一 Cloak Backend 子域串行施工语境，批准继续进入 Task 6。`

### task-9-exception-runtime-template

- approval type: `Gate A exception`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-06`
- owner code write set: `core/http/exception_handler.py`、`core/exceptions/db_handler.py`、`core/exceptions/runtime_template.py`
- ancillary write set: `tests/unit/test_exception_runtime_template_parity.py`、`tests/contract/test_exception_runtime_policy_contract.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 HTTP / DB 异常 runtime 模板子域之外，或为收口 runtime template 而顺手改 shared bootstrap / parser / forward_bridge / dedup / tg 入口业务逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，主代理已明确告知 Task 7 / 8 仍受 Gate B 限制、下一个可执行项是 Task 9 且需新的 Gate A exception；用户随后于 2026-04-06 回复“继续”，据此批准进入 Task 9。`

### task-11-mediahelp-workflow-lock

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `tg_bot/features/mediahelp/handlers.py`
- ancillary write set: `tests/unit/test_mediahelp_handlers_workflow.py`、`tests/integration/test_mediahelp_menu_flow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 tg_bot/features/mediahelp/handlers.py 之外，或为补 workflow 锁而顺手改 router / dispatcher / share resolver / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求“没做完的接着做，可以使用多子代理完成各自并行任务”，据此批准在写集限制为 handlers + tests 的前提下提前执行 Task 11。`

### task-12-tmdb-detail-budget

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- ancillary write set: `tests/unit/test_tmdb_lookup_detail_budget.py`、`tests/contract/test_tmdb_lookup_short_circuit_contract.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 tmdb lookup parts 子域之外，或在 detail budget 稳定前提前改 payload builder / tg 入口 / parser 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮按 Task 12 -> Task 13 串行执行的计划，批准先进入 Task 12。`

### task-13-tmdb-payload-contract

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `application/usecases/share_resolver/tmdb_lookup_parts.py`、`application/usecases/share_resolver/flow_candidate_helpers.py`、`application/usecases/share_resolver/tmdb_candidate_flow.py`、`application/usecases/share_resolver/flow_types.py`
- ancillary write set: `tests/unit/test_share_resolver_tmdb_payload_contract.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `只有在 Task 12 稳定后才允许启动；一旦写集扩张到 share resolver payload 子域之外，或顺手改 dispatcher / parser / tg 入口逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮把 share resolver 主链限定为 Task 12 -> Task 13 串行施工的安排，批准在 Task 12 收口后进入 Task 13。`

### task-14-dashboard-degraded-path

- approval type: `standalone Task 14 exception`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `services/dashboard/usecases.py`
- ancillary write set: `tests/unit/test_dashboard_services_usecase.py`、`tests/unit/test_dashboard_stats_usecase.py`、`tests/unit/test_dashboard_chart_usecase.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 dashboard degraded-path 子域之外，或借补矩阵之名顺手改 forward bridge / parser / tg 入口 / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，review 已指出 Task 14 缺少 Gate C 证明链；用户随后明确要求“解决以上三个问题”，据此补齐 standalone Task 14 exception 台账，作为 dashboard degraded-path 收口的可追溯依据。`

### task-15-hdhive-checkin-split

- approval type: `Gate A exception`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `core/services/hdhive_checkin.py`、`core/services/hdhive_checkin_planner.py`、`core/services/hdhive_checkin_lock.py`、`core/services/hdhive_checkin_executor.py`
- ancillary write set: `tests/unit/test_hdhive_checkin_workflow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 HDHive 自动签到子域之外，或为拆分 owner 链顺手改 tg 入口 / parser / forward_bridge / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task，并允许使用多子代理处理独立子域；据此批准在 HDHive 子域内执行 Task 15。`

### task-16-logging-fail-open-diagnostics

- approval type: `Gate A exception`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `core/logging/logging_setup.py`
- ancillary write set: `tests/unit/test_logging_setup_fallbacks.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 logging 初始化子域之外，或为补 diagnostics 顺手改 shared bootstrap / service runtime / tg 入口逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task，并允许使用多子代理处理独立子域；据此批准在 logging 初始化子域内执行 Task 16。`

### task-3-share-entry-workflow

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `tg_bot/features/share/callbacks.py`、`tg_bot/app/router.py`、`tg_bot/features/share/resolve_no_tmdb.py`
- ancillary write set: `tests/unit/test_share_callbacks_pr2.py`、`tests/unit/test_tg_share_entry_workflow.py`、`tests/integration/test_tg_share_entry_flow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 TG 分享入口工作流子域之外，或为补 workflow 锁顺手改 dispatcher / cloud115 / share resolver / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮严格遵守 Task 3 -> Task 4 -> Task 7 -> Task 8 串行链的安排，批准先进入 Task 3。`

### task-4-share-entry-owner

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `tg_bot/features/share/callbacks.py`、`tg_bot/app/router.py`、`tg_bot/features/share/resolve_no_tmdb.py`、`tg_bot/features/share/share_submit_workflow.py`、`tg_bot/features/share/share_subscription_gateway.py`、`tg_bot/features/share/share_entry_context.py`
- ancillary write set: `tests/unit/test_share_callbacks_pr2.py`、`tests/unit/test_tg_share_entry_workflow.py`、`tests/integration/test_tg_share_entry_flow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `只有在 Task 3 稳定后才允许启动；一旦写集扩张到 TG 分享入口 owner 子域之外，或顺手改 cloud115 / dispatcher / parser / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮把 TG 入口主链限定为 Task 3 -> Task 4 -> Task 7 -> Task 8 串行施工的安排，批准在 Task 3 收口后进入 Task 4。`

### task-7-cloud115-offline-submit

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `tg_bot/app/handlers_cloud115.py`、`tg_bot/app/dispatcher.py`、`tg_bot/app/router.py`、`tg_bot/features/type_hub/type_hub_usecase.py`
- ancillary write set: `tests/unit/test_cloud115_offline_submit_contract.py`、`tests/integration/test_cloud115_offline_submit_flow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `只有在 Task 4 稳定后才允许启动；一旦写集扩张到 cloud115 offline submit 子域之外，或顺手改 share resolver / mediahelp / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮把 TG 入口主链限定为 Task 3 -> Task 4 -> Task 7 -> Task 8 串行施工的安排，批准在 Task 4 收口后进入 Task 7。`

### task-8-dispatcher-entry-thinning

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/dispatch_audit.py`、`tg_bot/app/dispatch_callback.py`
- ancillary write set: `tests/unit/test_app_dispatcher_entry_contract.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `只有在 Task 7 稳定后才允许启动；一旦写集扩张到 dispatcher 入口子域之外，或顺手改 share 入口 / cloud115 业务 owner / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮把 TG 入口主链限定为 Task 3 -> Task 4 -> Task 7 -> Task 8 串行施工的安排，批准在 Task 7 收口后进入 Task 8。`

## 风险类型字典

当前治理只允许按以下风险类型切片推进：

- `工程护栏`：CI、pre-commit、contract test、strict hotspot、基线命令。
- `兼容层退场`：内部主干不再依赖旧 shim / legacy import，但外部兼容入口继续保留。
- `热点瘦身`：把 God function / God module 拆成薄入口 + 阶段模块。
- `明确错误行为校正`：只修已有确定性错误，且必须先有失败测试。
- `数据模型治理`：关键查询字段升列、旧 JSON 只保留弹性数据。

## 兼容层分类规则

compatibility shim 默认不能直接删，必须先分类：

- `keep`：仍承担真实外部兼容职责，现阶段只允许继续变薄。
- `remove-later`：当前还有调用链或契约依赖，但已不建议新代码继续使用。
- `dead-candidate`：已有充分证据证明无真实调用、无兼容职责、无契约要求，可进入删除候选。

任何模块若想从 `dead-candidate` 进入真正删除，还必须补足“真实调用链为空 + 契约测试不依赖 + 回归验证通过”的证据。

## 删除准入阶段

本轮治理统一采用三段式删除流程，禁止跳步硬删：

- `dead-candidate`：先记录候选与证据，不动代码。
- `verified-dead`：补齐“未注册 / 无兼容职责 / 无真实调用链”三条证据，并确认契约测试不依赖。
- `remove`：只有在定向回归、contract test 和门禁全绿后，才允许真正删除。

一句人话：没证据别装懂，证据没齐别动刀。

## 门禁执行策略

### Git 基线正常时

- 可以使用 `PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --changed-only --brief`。
- 可以使用默认 `PYTHONPATH=. .venv/bin/python -m tools.check_modularity` 的 diff/staged 模式。

### Git 基线异常时

只要出现以下任一现象，就视为`Git 基线异常`：

- `git status` 大面积出现与真实改动不符的 `??`。
- `git ls-files` 结果明显异常。
- linked worktree 路径与仓库元数据对不上，导致 changed-files 检测不可信。

此时不得把 `changed-only` 结果当唯一依据，必须切到显式路径门禁：

- 运行 strict hotspot `PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths ...`。
- 对静默异常扫描使用 `PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --paths <显式目录>`。
- 用定向 `pytest` / `contract` 测试证明 live path 和兼容层没回归。

## strict hotspot bundle

当前 strict hotspot 路径固定为：

- `tg_bot/features/cloud115`
- `douban_hotlist`
- `crawler/config.py`
- `services/crawler/usecases.py`
- `crawler/pipeline/run_job.py`
- `crawler/service_loops.py`
- `crawler/service.py`
- `crawler/subscriptions/loop.py`
- `tg_bot/features/hdhive/action_discovery.py`
- `tg_bot/infra/telegram_api.py`
- `services/dedup/services/scanner.py`
- `services/dedup/factory.py`
- `integrations/cd2_client.py`
- `integrations/cloud115/client.py`
- `api/webhook.py`
- `core/logging/logging_setup.py`
- `core/middleware/response_envelope.py`
- `application/usecases/share_resolver`
- `integrations/share115`
- `notifier/mediahelp/format.py`
- `notifier/notifiers/aggregator.py`
- `notifier/telegram`
- `notifier/worker.py`
- `services/tgbot/usecases.py`
- `tg_bot/features/share/callbacks.py`
- `tg_bot/common/parser_share.py`

这组路径必须与以下位置保持同步：

- `.github/workflows/ci.yml`
- `.pre-commit-config.yaml`
- `docs/CI_LAYERED_STRATEGY.md`
- `tests/contract/test_governance_guardrails_contract.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`

补充说明：

- 这里记录的是当前 active merge gate 的热点路径，不等于 2026-04-05 总纲中的热点簇清单。
- 热点簇用于决定治理 rollout 顺序；strict hotspot bundle 用于约束当前复杂度门禁，两者职责不同，不能混写。

## PR-18：Guardrails 2.0 扩容（2026-03-24）

这轮把下一阶段刚治理过、但最容易重新长胖的运行时热点，正式纳入 strict hotspot bundle：

- `services/crawler/usecases.py`
- `crawler/service_loops.py`
- `tg_bot/features/hdhive/action_discovery.py`
- `tg_bot/infra/telegram_api.py`
- `services/dedup/services/scanner.py`
- `integrations/cd2_client.py`
- `integrations/cloud115/client.py`

执行规则不变，但锁门要求加码：

- 现行 PR gate 的 CI contract step 必须显式运行 `test_governance_guardrails_contract.py`、`test_hotspot_guardrails_phase2_contract.py`、`tests/contract/test_no_broad_exception_outside_boundaries.py`。
- 上述 broad-exception contract 已并入现行 guardrail truth source 累积裁决；只要命中 `baseline-only`、`workflow-only`、`pre-commit-only`、contract surface 或受控 active docs surface，就不能再按普通 `docs-only` 放过。
- 涉及 `docs-only` 或 `baseline-only`（如 `tools/baselines/broad_exception_paths.txt`）的 PR，必须补做显式验证并在 PR 申报里写明验证命令与结果。
- `.pre-commit-config.yaml` 的 strict hotspot hook 必须与上面的 bundle 完全同步。
- 文档、CI、pre-commit、contract 四处只要有一处漏了这些路径，就算 guardrail 失效。

## PR-8：数据模型治理落点（2026-03-23）

本轮显式列治理先收口到 dedup 历史扫描存储，不全仓乱开刀：

- `services/dedup/stores/scan_store.py`
  - `scan_results.duplicate_groups`
  - `scan_results.reclaimable_size`
- 上述两个字段现在属于`关键查询列`，用于统计与清理筛选。
- `summary_json` 继续保留，但职责降级为兼容快照与弹性载荷，不再承担统计/筛选查询主路径。
- 升级要求是：
  - 建表即带显式列；
  - 旧库自动补列；
  - 历史数据自动回填；
  - 查询不再使用 `json_extract(summary_json, ...)`。

## 当前 dead code / compat 台账（2026-03-23）

| 对象 | 分类 | 证据 | 当前动作 |
|------|------|------|----------|
| `crawler/plugins/_template.py` | `keep` | `crawler/README.md` 仍明确要求以该文件为插件脚手架，不属于运行时入口，但属于开发模板资产 | 保留，不纳入删除候选 |
| `crawler/plugins/__pycache__/sehua.cpython-312.pyc` | `dead-candidate` | 工作树内存在孤儿字节码；对应源码 `crawler/plugins/sehua.py` 不存在；`crawler/plugins/__init__.py` 只注册 `sehuatang/t66y/x1080x`；全仓搜索未发现运行时导入链 | 先记台账，不在 Git 基线异常场景下硬删 |

补充说明：

- 旧 findings 里提过的 `sehua.py`，当前工作树已经没有这个源码文件，所以不能继续把它当成“现存死代码”证据。
- 证据不足的对象一律不进 `dead-candidate`，最多记成 `remove-later` 或直接不立案，别拿猜测当治理。

## 当前执行备注（2026-03-23）

- 当前仓库存在 `Git 基线异常`，所以本轮治理默认优先信任 strict hotspot 与显式 `--paths` 校验。
- `changed-only` 结果仅作辅助手段，不得单独作为“没有问题”的证明。
- 三期 exact-name contract、兼容导出、旧入口 live path 都属于冻结资产，任何治理不得回退。
