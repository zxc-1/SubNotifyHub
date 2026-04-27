# 治理台账（Skills 优化版）

## 目标

这份台账用来约束“屎山修正计划”在实施期的边界，防止每个 PR 借治理名义顺手扩大范围，最后把兼容契约、strict alignment 和历史稳定性一块儿带沟里去。

## Hotspot Governance 总纲对齐（2026-04-05）

- 本台账受 `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md` 约束。
- 若本台账、旧 spec、rollout plan 与该总纲在热点簇划分、治理顺序、边界判定上冲突，以该总纲为准。
- 但“当前已生效门禁”仍以本台账和仓库现行 CI / pre-commit / contract 配置为准，不能把 rollout 目标态当成现状。
- 当前 active merge gate 仍是 strict hotspot bundle、复杂度门禁、分层门禁、静默吞异常门、broad-exception contract 和热点同步 contract。
- broad-exception contract bundle 与 `tools/baselines/broad_exception_paths.txt` 仍是 broad-exception 的机器真相源，且该 bundle 已进入 PR gate。
- `tools/baselines/broad_exception_paths.txt` 属于 guardrail truth source；即便 PR 只改这个 baseline 文件，`tests / unit-fast` 里的 contract guardrail step 也必须照常运行。
- 新总纲定义的 `Crawler / Parser / Forward Bridge / Dedup Factory` 热点簇顺序，是后续治理 rollout 的主口径；它不会直接替代当前 strict hotspot bundle 的现行门禁职责。

## 当前工程门禁分类词表与累积验证

- 当前工程门禁统一使用 `docs-only`、`guardrail-truth-source-only`、`baseline-only`、`workflow-only`、`pre-commit-only`、`tests-only` 这套词表，不再另起主标签名。
- 现行裁决不是主标签裁决，而是按“触碰到的 truth-source surface 累积最低必跑验证”收口：命中 workflow / pre-commit / guardrail scripts / baselines / contract / active docs 哪一面，就累积那一面的最低验证。
- 现行 PR gate 的 fast guardrail 链只要命中 `python_code`、`ci_files` 或 `guardrail_truth_sources` 就必须保持可达；`baseline-only`、`workflow-only`、`pre-commit-only` 与受控 active docs 同步面都不能再按普通 docs-only 放过。
- 当前 `ci.yml` 的 changed-file detect 会显式识别 workflow、pre-commit、guardrail scripts、baselines、contract 与 active docs surface，并把这些命中统一汇总到 `guardrail_truth_sources`。
- changed-file classification 的机器真相源是 `tools/guardrail_manifest.py`，surface 优先级由 `CLASSIFICATION_SURFACE_PRECEDENCE` 固定；`tools/guardrail_targets.py` 只负责 CLI / adapter，docs 只解释治理原因和回退边界。
- contract guardrail bundle 的 machine manifest 是 `tools/guardrail_manifest.py::CONTRACT_GUARDRAIL_TESTS`；workflow 负责执行，contract 负责校验覆盖，台账不再复制测试文件清单。
- strict hotspot owner 是 `tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS`，CI、pre-commit 与 contract 只能消费 registry，不能在台账里维护第二份配置。
- 当前 active gate 的异常回退边界只允许回到 repo-local smoke；`workflow-only`、`pre-commit-only` 仍属于 truth-source surface，不允许重新降成普通 `docs-only`。
- 命中 `workflow-only`、`pre-commit-only`，或出现 `Git 基线异常` / `本地环境异常` 时，最低 smoke 至少要显式执行 repo-local layering、modularity 与 swallowed-exception smoke；具体路径由对应 registry 或显式 owner scope 提供，并验证 `.venv/bin/pre-commit run check-layering-baseline --all-files` 可达。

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
- ancillary write set: `tests/unit/test_exception_runtime_template_parity.py`、`相关 contract 测试`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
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
- ancillary write set: `tests/unit/test_tmdb_lookup_detail_budget.py`、`相关 contract 测试`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 tmdb lookup parts 子域之外，或在 detail budget 稳定前提前改 payload builder / tg 入口 / parser 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮按 Task 12 -> Task 13 串行执行的计划，批准先进入 Task 12。`

### task-13-tmdb-payload-contract

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `application/usecases/share_resolver/tmdb_lookup_parts.py`、`application/usecases/share_resolver/flow_candidate_helpers.py`、`application/usecases/share_resolver/tmdb_candidate_flow.py`、`application/usecases/share_resolver/flow_types.py`
- ancillary write set: `相关 unit 与 contract 测试`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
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
- ancillary write set: `相关 unit 与 contract 测试`、`tests/integration/test_cloud115_offline_submit_flow.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `只有在 Task 4 稳定后才允许启动；一旦写集扩张到 cloud115 offline submit 子域之外，或顺手改 share resolver / mediahelp / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮把 TG 入口主链限定为 Task 3 -> Task 4 -> Task 7 -> Task 8 串行施工的安排，批准在 Task 4 收口后进入 Task 7。`

### task-8-dispatcher-entry-thinning

- approval type: `early Gate B execution`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-07`
- owner code write set: `tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/dispatch_audit.py`、`tg_bot/app/dispatch_callback.py`
- ancillary write set: `相关 unit 与 contract 测试`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- stop condition / rollback trigger: `只有在 Task 7 稳定后才允许启动；一旦写集扩张到 dispatcher 入口子域之外，或顺手改 share 入口 / cloud115 业务 owner / shared bootstrap 逻辑，立即停止并退回 follow-up review。`
- evidence link: `当前线程内，用户于 2026-04-07 明确要求继续推进未完成 task；结合本轮把 TG 入口主链限定为 Task 3 -> Task 4 -> Task 7 -> Task 8 串行施工的安排，批准在 Task 7 收口后进入 Task 8。`

### phase-b-parser-gate-unlock

- approval type: `Phase B unlock`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `tg_bot/common/parser.py`、`tg_bot/common/parse_models.py`、`tg_bot/common/message_normalizer.py`
- ancillary write set: `tests/contract/test_parser_phase_b_gate_contract.py`、`tests/contract/test_parser_phase_b_gate_ledger_contract.py`、`tests/unit/tg_bot/test_parser_corpus.py`、`tests/unit/test_share115_parse.py`、`tests/unit/test_hint_text_raw_and_tv_hint.py`、`tests/unit/test_common_message_normalizer_live_owner_pr126.py`、`tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`、`docs/GOVERNANCE_LEDGER.md`
- stop condition / rollback trigger: `一旦问题定位扩张到 tg_bot/app/dispatcher.py、tg_bot/app/type_decision.py、tg_bot/features/share/*、tg_bot/app/handlers_cloud115.py 或 tg_bot/features/type_hub/type_hub_usecase.py，立即停止并退回对应 Phase C plan。`
- evidence link: `2026-04-12 parser gate bundle PASS:
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_contract.py
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_ledger_contract.py
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_common_message_normalizer_live_owner_pr126.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py
  PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py`

### plan-crawler-admin-phase-c

- approval type: `Phase C plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `对应 owner 模块`、`admin/routes_crawler.py`、`services/crawler/handler_context.py`、`services/crawler/config_service.py`、`services/crawler/status_service.py`、`services/crawler/query_service.py`、`services/crawler/runtime_bootstrap.py`、`services/crawler/config_handlers.py`、`services/crawler/plan_handlers.py`、`services/crawler/item_handlers.py`、`services/crawler/run_handlers.py`、`services/crawler/subscription_handlers.py`、`services/crawler/admin_runtime_snapshot.py`、`services/crawler/admin_service_factory.py`、`services/crawler/admin_usecase_factory.py`
- ancillary write set: `相关 contract 测试`、`相关 unit 与 contract 测试`、`tests/unit/test_crawler_usecases_pr3.py`、`tests/unit/test_crawler_admin_handlers_pr10.py`、`tests/unit/test_crawler_admin_chains_pr123.py`、`tests/unit/test_crawler_runs_endpoints_pr2.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-crawler-admin-entry-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `一旦写集扩张到 crawler/pipeline/*、services/dashboard/usecases.py、tg_bot/*、application/usecases/share_resolver/*、services/dedup/* 或 core/logging/*，立即停止并退回 Phase C spec review。`
- evidence link: `当前线程内，用户已明确要求按 0412 总方案继续推进；Task 1 route/facade contract 证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q 相关 contract 测试 相关 unit 与 contract 测试 tests/unit/test_crawler_admin_chains_pr123.py。Task 2 runtime snapshot owner 证据：先跑红测 PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py 并确认因 对应 owner 模块 仍声明 runtime snapshot helper 而失败；随后在 services/crawler/admin_runtime_snapshot.py 收口 owner、在 对应 owner 模块 保留 monkeypatch seam 兼容转发，复跑 PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_runs_endpoints_pr2.py 通过。Task 3 service factory 证据：先跑红测 PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py 并确认因 对应 owner 模块 仍声明 `_status_service / _query_service / _run_service` 且缺少 `_service_factory` 而失败；随后新增 services/crawler/admin_service_factory.py 并让 usecase 的 status/query/run 路径经由 factory 委派，复跑 PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py 通过，同时 PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths 对应 owner 模块 通过。后续已把 `tools/baselines/broad_exception_paths.txt` 中迁移到 `services/crawler/admin_runtime_snapshot.py` 的 broad-exception owner 路径补齐并按扫描器顺序重排；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q broad-exception contract bundle` 显示 `7 passed`，Crawler Admin 的 final global contract 已通过。`

### plan-crawler-pipeline-phase-c

- approval type: `Phase C plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `crawler/pipeline/run_job.py`、`crawler/pipeline/discover_stage.py`、`crawler/pipeline/candidate_stage.py`、`crawler/pipeline/detail_stage.py`、`crawler/pipeline/result_summary.py`
- ancillary write set: `相关 contract 测试`、`tests/unit/crawler/test_run_job_pr3.py`、`tests/unit/crawler/test_run_job_stage_flow_pr11.py`、`tests/integration/test_crawler_pipeline_consistency.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-crawler-pipeline-runtime-seam-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `一旦写集扩张到 对应 owner 模块、tg_bot/*、application/usecases/share_resolver/*、services/dedup/* 或 core/logging/*，立即停止并退回 Phase C spec review。`
- evidence link: `当前线程内，用户已明确要求按 0412 总方案继续推进；Task 1 runtime seam contract 证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q 相关 contract 测试 tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py。Task 2 discover / candidate stage owner 证据：先跑红测 PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py，并确认因 `run_job.py` 仍自持 `prepare_discover_job / persist_discovered_candidates` 而失败；随后新增 `crawler/pipeline/discover_stage.py`、`crawler/pipeline/candidate_stage.py`，让 `run_job.py` 通过 import seam 暴露旧 monkeypatch 入口并保留 coordinator 顺序，再复跑同一命令通过。Task 2 review 修正证据：spec review 首轮指出 detail enqueue fallback helper 提前越界到 `candidate_stage.py`，已收回 `run_job.py`；code quality review 指出 cold path 仍跨 owner 依赖私有 `_upsert_candidate_stage`，随后新增 `candidate_stage.mark_discovered_candidate_failed()` public seam，并补 `tests/unit/crawler/test_run_job_pr3.py::test_schedule_detail_jobs_marks_missing_magnet_failure_via_public_candidate_stage_seam` 与静态 alias seam 测试，fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py` 显示 `19 passed`，且 `git diff --check -- crawler/pipeline/run_job.py crawler/pipeline/discover_stage.py crawler/pipeline/candidate_stage.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py` 空输出。Task 3 detail / result owner 证据：implementer 子代理先跑红测 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py 相关 contract 测试`，失败点集中在 `run_job.py` 仍声明 `schedule_detail_jobs / build_discover_result` 且 `crawler.pipeline.detail_stage / crawler.pipeline.result_summary` 尚不存在；随后新增 `crawler/pipeline/detail_stage.py`、`crawler/pipeline/result_summary.py`，让 `run_job.py` 仅保留 coordinator 和 seam wrapper，spec review 通过、code quality review 未发现阻塞问题，并补 `tests/unit/crawler/test_run_job_pr3.py::test_run_job_detail_and_result_helpers_follow_stage_module_wrappers` 明确动态 wrapper 语义。fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py 相关 contract 测试` 显示 `23 passed`，`PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths crawler/pipeline/run_job.py` exit 0，且 `git diff --check -- crawler/pipeline/run_job.py crawler/pipeline/discover_stage.py crawler/pipeline/candidate_stage.py crawler/pipeline/detail_stage.py crawler/pipeline/result_summary.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py 相关 contract 测试 docs/GOVERNANCE_LEDGER.md docs/superpowers/plans/2026-04-12-hotspot-governance-crawler-pipeline-runtime-seam-rollout.md docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md` 空输出。后续已把 `tools/baselines/broad_exception_paths.txt` 中由 `flow_candidate_helpers.py / tmdb_lookup_parts.py` 迁移到 `candidate_locking.py / tmdb_stage_a.py / tmdb_stage_b.py` 的 broad-exception owner 路径补齐并按扫描器顺序重排；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q broad-exception contract bundle` 显示 `7 passed`，Crawler Pipeline 的 final global contract 已通过。`

### plan-share-resolver-phase-c

- approval type: `Phase C plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `application/usecases/share_resolver/tmdb_lookup_parts.py`、`application/usecases/share_resolver/tmdb_stage_a.py`、`application/usecases/share_resolver/tmdb_stage_b.py`、`application/usecases/share_resolver/flow_candidate_helpers.py`、`application/usecases/share_resolver/candidate_locking.py`、`application/usecases/share_resolver/decision_rules.py`、`application/usecases/share_resolver/decision_result_builder.py`、`application/usecases/share_resolver/flow_types.py`
- ancillary write set: `相关 contract 测试`、`相关 contract 测试`、`tests/unit/test_tmdb_lookup_detail_budget.py`、`相关 unit 与 contract 测试`、`tests/unit/test_decide_decision_rules_direct_submodules_pr178.py`、`tests/unit/test_share_resolver_hotspots_pr16.py`、`tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-share-resolver-decision-owner-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `一旦写集扩张到 tg_bot/common/parser.py、tg_bot/features/share/*、tg_bot/app/handlers_cloud115.py、tg_bot/features/type_hub/type_hub_usecase.py、services/dedup/* 或 core/logging/*，立即停止并退回 Phase C spec review。`
- evidence link: `当前线程内，phase-b-parser-gate-unlock 已于 2026-04-12 落账并通过 dedicated contract；用户随后继续要求推进，批准进入 Share Resolver Phase C。Task 1 状态核对证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q 相关 contract 测试 tests/unit/test_tmdb_lookup_detail_budget.py 相关 unit 与 contract 测试。Task 2 owner 抽离证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py 相关 contract 测试 相关 unit 与 contract 测试。Task 3 decision owner 收口证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py 相关 contract 测试 相关 unit 与 contract 测试 相关 contract 测试 tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py。结构门禁证据：PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths application/usecases/share_resolver/tmdb_lookup_parts.py application/usecases/share_resolver/flow_candidate_helpers.py application/usecases/share_resolver/decision_rules.py`

### plan-tg-entry-chain-phase-c

- approval type: `Phase C plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `tg_bot/app/router.py`、`tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/dispatch_callback.py`、`tg_bot/features/share/callbacks.py`、`tg_bot/features/share/resolve_no_tmdb.py`、`tg_bot/features/share/share_submit_workflow.py`、`tg_bot/features/share/share_subscription_gateway.py`、`tg_bot/features/share/share_entry_context.py`
- ancillary write set: `tests/unit/test_share_callbacks_pr2.py`、`tests/unit/test_tg_share_entry_workflow.py`、`tests/integration/test_tg_share_entry_flow.py`、`相关 unit 与 contract 测试`、`tests/unit/test_app_dispatcher_live_modules_pr103.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `一旦写集扩张到 tg_bot/common/parser.py、application/usecases/share_resolver/*、tg_bot/app/handlers_cloud115.py、tg_bot/features/type_hub/type_hub_usecase.py、tg_bot/features/mediahelp/*、services/dedup/* 或 core/logging/*，立即停止并退回 Phase C spec review。`
- evidence link: `当前线程内，phase-b-parser-gate-unlock 已于 2026-04-12 落账并通过 dedicated contract；用户随后继续要求推进 TG 分享入口链，批准进入 Phase C plan。Task 1 行为锁证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py。Task 2 owner 合同证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_tg_link_routing_policy_v8.py。Task 3 share-path 薄入口证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py。执行计划见 docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md。`
- current status: `历史记录；本条只保留 2026-04-12 Phase C 证据，不再作为当前 active write authorization。自 2026-04-23 repo-wide backlog 生效后，入口 root 当前以 plan-tg-entry-chain-r1-root-cure 为准；tg_bot/features/share/callbacks.py 改由 Wave R4 主责，不得再按本条直接施工。`

### plan-cloud115-offline-entry-phase-c

- approval type: `Phase C plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `tg_bot/app/handlers_cloud115.py`、`tg_bot/features/type_hub/type_hub_usecase.py`、`tg_bot/app/router.py`、`tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`
- ancillary write set: `相关 unit 与 contract 测试`、`相关 unit 与 contract 测试`、`tests/integration/test_cloud115_offline_submit_flow.py`、`tests/unit/test_app_router_direct_submodules_pr132.py`、`相关 unit 与 contract 测试`、`tests/unit/test_tg_dispatcher_pr2.py`、`tests/unit/test_app_dispatcher_live_modules_pr103.py`、`tests/unit/test_app_dispatcher_live_session_manager_pr124.py`、`tests/unit/test_app_dispatcher_live_common_helpers_pr127.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `一旦写集扩张到 tg_bot/features/share/*、tg_bot/common/parser.py、tg_bot/common/parser_share.py、application/usecases/share_resolver/*、tg_bot/app/dispatch_callback.py、tg_bot/app/dispatch_audit.py、tg_bot/features/mediahelp/*、services/dedup/* 或 core/logging/*，立即停止并退回 Phase C spec review。`
- evidence link: `当前线程内，phase-b-parser-gate-unlock 已于 2026-04-12 落账并通过 dedicated contract，且 plan-tg-entry-chain-phase-c 已回填 Task 1 ~ Task 3 全部通过的验证证据，满足 Cloud115 Offline Entry 启动前置。Task 1 回执 contract 证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py。Task 2 offline 入口语义证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_direct_submodules_pr132.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py。Task 3 dispatcher 清退证据：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_app_dispatcher_live_session_manager_pr124.py tests/unit/test_app_dispatcher_live_common_helpers_pr127.py。执行计划见 docs/superpowers/plans/2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md。`
- current status: `历史记录；本条只保留 2026-04-12 Cloud115 Offline Entry 证据，不再作为当前入口 root / Cloud115 pseudo-facade 的 active write authorization。当前入口 root 以 plan-tg-entry-chain-r1-root-cure 为准；Cloud115 cross-feature 子簇改由 Wave R2 follow-up 承接。`

### plan-tg-entry-chain-r1-root-cure

- approval type: `Wave R1 plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-25`
- owner code write set: `tg_bot/app/router.py`、`tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/feature_registry.py`、`tg_bot/app/url_handler_registry.py`、`tg_bot/common/parser.py`、`tg_bot/features/share/service.py`、`tg_bot/features/share/callback_compat.py`
- ancillary write set: `tests/contract/test_tg_entry_chain_r1_scope_contract.py`、`tests/unit/tools/test_guardrail_targets.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`tools/guardrail_targets.py`、`docs/superpowers/plans/2026-04-23-tg-entry-chain-root-cure-rollout.md`
- stop condition / rollback trigger: `一旦写集扩张到 tg_bot/features/cloud115/__init__.py、tg_bot/features/cloud115/service.py、tg_bot/features/cloud115/offline_file_confirm.py，立即停止并转为 R2 follow-up design；一旦写集扩张到 tg_bot/app/parse_urls.py、tg_bot/common/parser_share.py、tg_bot/features/share/callbacks.py，立即停止并转为 R4 follow-up design；一旦为了统一 warn_once、suppress policy 或 broad-exception 分档触碰 R3 / R4 主责语义，立即停止。`
- read-only evidence set: `tg_bot/app/handlers_share.py`、`tg_bot/app/handlers_cloud115.py`、`tg_bot/app/command_router.py`、`tg_bot/app/dispatcher_cb_routes.py`、`tg_bot/app/text_handlers.py`
- shared truth sources: `docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`tools/guardrail_targets.py`、`tests/contract/test_tg_entry_chain_r1_scope_contract.py`、`tests/unit/tools/test_guardrail_targets.py`
- current completion status: `R1 Task 1-6 已完成；feature_registry/url_handler_registry policy contract、router/dispatcher/dispatch_message/parser/share compat 均已锁定为当前 active seam。`
- verification snapshot: `Task 2 fresh：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_feature_registry_r1_policy_contract.py tests/unit/test_url_handler_registry_r1_policy_contract.py tests/unit/test_app_callback_route_helpers_live_modules_pr110.py tests/unit/test_app_route_builders_live_registry_pr104.py tests/unit/test_app_router_live_helpers_pr109.py && PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/app/feature_registry.py tg_bot/app/url_handler_registry.py tests/unit/test_feature_registry_r1_policy_contract.py tests/unit/test_url_handler_registry_r1_policy_contract.py；Task 3 fresh：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_r1_entry_contract.py tests/unit/test_app_router_live_delegates_pr100.py tests/unit/test_app_router_live_helpers_pr109.py；Task 4 fresh：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_r1_entry_contract.py tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_app_dispatcher_live_prefixes_pr94.py；Task 5 fresh：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py tests/unit/test_common_parser_r1_root_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py tests/unit/test_app_dispatch_message_live_router_pr101.py tests/unit/test_app_dispatch_message_live_parser_pr121.py tests/unit/test_app_dispatch_message_live_session_manager_pr122.py tests/unit/test_common_parser_live_command_helper_pr115.py tests/unit/test_common_parser_live_share_helpers_pr116.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/unit/test_common_parser_live_patterns_pr120.py tests/contract/test_parser_phase_b_gate_contract.py tests/unit/test_app_dispatcher_live_prefixes_pr94.py tests/unit/test_app_text_stack_direct_submodules_pr133.py && PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/app/dispatch_message.py tg_bot/common/parser.py tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py tests/unit/test_common_parser_r1_root_contract.py tests/unit/test_app_dispatch_message_live_router_pr101.py tests/unit/test_app_dispatch_message_live_parser_pr121.py tests/unit/test_common_parser_live_patterns_pr120.py；Task 6 fresh：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_service_r1_compat_contract.py tests/unit/test_share_callback_compat_r1_contract.py tests/unit/test_share_service_signature_delegate_pr63.py tests/unit/test_pick_share_ui_live_prefix_pr90.py tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py tests/unit/test_share_callbacks_service_delegate_pr55.py tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py tests/unit/test_share_callbacks_dependency_registry.py tests/unit/test_share_submit_workflow.py && PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/share/service.py tg_bot/features/share/callback_compat.py tests/unit/test_share_service_r1_compat_contract.py tests/unit/test_share_callback_compat_r1_contract.py tests/unit/test_share_callbacks_dependency_registry.py。`
- stop condition status: `截至 2026-04-25，R2 / R4 exclusion 未被拉入主实现，read-only evidence set 未升级为 owner write set，warn_once / suppress / broad-exception 主责也未在 R1 内被偷并。`
- evidence link: `当前线程内，用户于 2026-04-25 明确要求“按照计划开干吧”，并接受 R1 先行、R2 / R3 受 gate 约束、R4 后置的执行顺序；本条用于锁定 docs / guardrail truth source 的 R1 Stage 0。`

### plan-r2a-cloud115-pseudo-facade

- approval type: `Wave R2A completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `tg_bot/features/cloud115/__init__.py`、`tg_bot/features/cloud115/service.py`、`tg_bot/features/cloud115/offline_file_confirm.py`
- ancillary write set: `tests/unit/test_cloud115_package_r2_contract.py`、`tests/unit/test_cloud115_service_r2_contract.py`、`tests/unit/test_cloud115_offline_file_confirm_r2_contract.py`、`docs/superpowers/plans/2026-04-24-r2a-cloud115-pseudo-facade-rollout.md`
- current status: `done；Cloud115 pseudo-facade 已收成显式 live export / thin compat seam，R1 入口 root 与 Cloud115 cross-feature 子簇保持隔离。`

### plan-r2b-pure-barrel-live-export

- approval type: `Wave R2B completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `services/dedup/models/__init__.py`、`services/dedup/utils/__init__.py`、`domain/tmdb_match/__init__.py`、`tg_bot/storage/__init__.py`、`core/logging/__init__.py`
- ancillary write set: `tests/unit/test_dedup_models_utils_barrel_r2_contract.py`、`tests/unit/test_domain_tmdb_barrel_r2_contract.py`、`tests/unit/test_storage_logging_barrel_r2_contract.py`、`docs/superpowers/plans/2026-04-24-r2b-pure-barrel-live-export-rollout.md`
- current status: `done；dedup/domain/storage/logging pure barrel 已锁为 live export，web_access runtime facade 仍由 R2D 单独承接。`

### plan-r2d-web-access-runtime-facade

- approval type: `Wave R2D completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `web_access/__init__.py`
- ancillary write set: `tests/unit/test_web_access_runtime_facade_r2_contract.py`、`tests/unit/crawler/test_runtime_web_access_only.py`、`docs/superpowers/plans/2026-04-24-r2d-web-access-runtime-facade-rollout.md`
- current status: `done；web_access 保留受控 lazy/runtime facade 是设计目标，不再视为 R2B pure barrel 残留。`

### plan-r3b-bootstrap-warn-owner

- approval type: `Wave R3B completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `bootstrap/bootstrap_wiring.py`
- ancillary write set: `tests/unit/test_bootstrap_warn_owner_r3_contract.py`、`docs/superpowers/plans/2026-04-24-r3b-bootstrap-warn-owner-rollout.md`
- current status: `done；bootstrap warn owner / reason / degraded context 已完成归因回填，没有偷改 fail-fast / broad catch 分档。`

### plan-r3c-forward-bridge-warn-owner

- approval type: `Wave R3C completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `forward_bridge/state.py`
- ancillary write set: `tests/unit/test_forward_bridge_warn_owner_r3_contract.py`、`docs/superpowers/plans/2026-04-24-r3c-forward-bridge-warn-owner-rollout.md`
- current status: `done；forward bridge state lifecycle 已补齐 register_task / clear_pending / mark_pending / cancel_task / pending_active / _tick_loop / get_token_expiry 的 stable owner，禁止 generic warn / ignored owner 回流。`

### plan-r3d-tmdb-match-warn-owner

- approval type: `Wave R3D completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `integrations/tmdb_match/search.py`
- ancillary write set: `tests/unit/test_tmdb_search_warn_owner_r3_contract.py`、`tests/unit/test_tmdb_search_logging.py`、`docs/superpowers/plans/2026-04-24-r3d-tmdb-match-warn-owner-rollout.md`
- current status: `done；TMDB search optional capability degrade 已按 year/cache/config/params 来源拆分 owner。`

### plan-r3e-http-other-warn-owner

- approval type: `Wave R3E completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `tg_bot/features/http_other/http_other_usecase.py`
- ancillary write set: `tests/unit/test_http_other_warn_owner_r3_contract.py`、`tests/unit/test_http_other_live_prefixes_pr83.py`、`tests/unit/test_http_other_usecase_direct_share_resolve_pr252.py`、`tests/unit/test_http_other_usecase_direct_cloud115_offline_submit_pr216.py`、`docs/superpowers/plans/2026-04-24-r3e-http-other-warn-owner-rollout.md`
- current status: `done；http_other 的 session cleanup、message edit fallback、share/cloud115 delegate failure 已统一归因到真实 delegate owner。`

### plan-r4a-runtime-settings-exception-policy

- approval type: `Wave R4A completion`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- owner code write set: `services/runtime/usecases.py`、`services/settings/usecases.py`
- ancillary write set: `tests/contract/test_r4_runtime_settings_scope_contract.py`、`tests/unit/test_runtime_exception_policy_r4_contract.py`、`tests/unit/test_settings_exception_policy_r4_contract.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`docs/superpowers/plans/2026-04-24-r4a-runtime-settings-exception-policy-rollout.md`
- shared truth sources: `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py`
- current status: `done；R4A 已完成 runtime/settings exception policy 分档，settings snapshot load=fail-fast，runtime hot apply=degrade-with-log，rollback reload=best-effort。`
- stop condition / rollback trigger: `一旦需要扩边到 admin/routes_config.py 或 services/admin_config/*，立即停止；tests/unit/test_runtime_probe_contract.py 继续由 R4A 单写，R4D 只能通过 dashboard 专属 probe contract 补锁。`

### plan-r4b-tg-entry-exception-policy

- approval type: `Wave R4B plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- precondition status: `R1 已 handoff；plan-tg-entry-chain-r1-root-cure 的 R1 Task 1-6 已完成，dispatch_message.py 允许进入 R4B broad-exception 分档，但不得回退 R1 动态边界与 live helper 语义。`
- owner code write set: `tg_bot/app/dispatch_message.py`、`tg_bot/app/parse_urls.py`、`tg_bot/common/parser_share.py`
- ancillary write set: `tests/contract/test_r4_tg_entry_scope_contract.py`、`tests/unit/test_dispatch_message_exception_policy_r4_contract.py`、`tests/unit/test_parse_urls_exception_policy_r4_contract.py`、`tests/unit/test_parser_share_exception_policy_r4_contract.py`
- shared truth sources: `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py`
- baseline gap: `Task 1 已锁定 dispatch_message.py 与 parse_urls.py 原始 baseline gap；parser_share.py 已在 baseline 扫描面；Task 3 已将 parse_urls.py 纳入 broad-exception baseline 扫描面并回写 shared truth sources；dispatch_message.py 仍由专属 R4B unit contract 锁定，不进入 repo-wide broad-exception baseline 扫描面。`
- current status: `done；R4B 已完成 TG 入口消息分发、URL 解析入口与分享链接解析兼容的 exception policy 分档，专属 scope/unit contract 与 shared truth sources 已回写。`
- stop condition / rollback trigger: `一旦需要修改 router.py、dispatcher.py、feature_registry.py、url_handler_registry.py 或 tg_bot/common/parser.py，立即停止；一旦共享真相源被其他波次并行占用，立即停止并等待 handoff；禁止并行回写 baseline / contract / docs。`

### plan-r4c-share-resolver-callback-exception-policy

- approval type: `Wave R4C plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- precondition status: `R3 已 handoff；pre_resolve.py 已完成 R3 owner contract，允许进入 share resolver pre-resolve / TG 分享回调 broad-exception 分档，但不得回退 R3 owner/reason/degraded context 语义。`
- owner code write set: `application/usecases/share_resolver/pre_resolve.py`、`tg_bot/features/share/callbacks.py`
- ancillary write set: `tests/contract/test_r4_share_callback_scope_contract.py`、`tests/unit/test_pre_resolve_exception_policy_r4_contract.py`、`tests/unit/test_share_callbacks_exception_policy_r4_contract.py`
- shared truth sources: `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py`
- baseline gap: `pre_resolve.py 已在 broad-exception baseline 扫描面；Task 1 已锁定 callbacks.py 原始 broad-exception baseline gap，并将 callbacks.py 纳入 broad-exception baseline 扫描面。`
- current status: `done；R4C 已完成 share resolver pre-resolve 与 TG 分享回调 exception policy 分档，callbacks baseline gap、专属 unit contract 与 shared truth sources 已回写。`
- stop condition / rollback trigger: `一旦需要触碰 callback_compat.py、service.py 或其他 share_resolver/* 文件，立即停止并先补 scope；一旦共享真相源被其他波次并行占用，立即停止并等待 handoff；禁止并行回写 baseline / contract / docs。`

### plan-r4d-dashboard-sqlite-exception-policy

- approval type: `Wave R4D plan`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-27`
- precondition status: `R3 已 handoff；dashboard_health.py 已完成 R3 owner contract，允许进入 dashboard / sqlite broad-exception 分档，但不得回退 dashboard_health owner/reason/degraded context 语义。`
- owner code write set: `services/dashboard/usecases.py`、`core/services/dashboard_health.py`、`crawler/db/sqlite.py`
- ancillary write set: `tests/contract/test_r4_dashboard_sqlite_scope_contract.py`、`tests/unit/test_dashboard_exception_policy_r4_contract.py`、`tests/unit/test_dashboard_health_runtime_probe_r4_contract.py`、`tests/unit/test_sqlite_exception_policy_r4_contract.py`
- shared truth sources: `tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`tools/baselines/broad_exception_paths.txt`、`tools/guardrail_targets.py`
- baseline gap: `services/dashboard/usecases.py 已在 broad-exception baseline 扫描面；Task 1 已锁定 dashboard_health.py 与 crawler/db/sqlite.py 原始 broad-exception baseline gap，并将 dashboard_health.py 与 crawler/db/sqlite.py 纳入 broad-exception baseline 扫描面。`
- current status: `done；R4D 已完成 dashboard usecase / health 与 crawler SQLite adapter exception policy 分档，dashboard 专属 probe contract、sqlite rollback/cleanup 合同与 shared truth sources 已回写。`
- stop condition / rollback trigger: `一旦需要扩边到 services/pages/dashboard_service_loader.py 或整个 crawler/*，立即停止；tests/unit/test_runtime_probe_contract.py 只读，不得在 R4D 中修改；一旦共享真相源被其他波次并行占用，立即停止并等待 handoff；禁止并行回写 baseline / contract / docs。`

### phase-d-logging-fail-open-unlock

- approval type: `Phase D unlock`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `core/logging/logging_setup.py`、`core/logging/formatter_builders.py`、`core/logging/context_filters.py`、`core/logging/logging_bootstrap.py`
- ancillary write set: `相关 contract 测试`、`tests/unit/test_logging_setup_fallbacks.py`、`tests/unit/test_core_logging_package_live_exports_pr76.py`、`tests/contract/test_structured_log_properties.py`、`tests/contract/test_logging_color_properties.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-logging-fail-open-runtime-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `若写集扩张到 tg_bot/*、services/dedup/*、services/crawler/* 或 application/usecases/share_resolver/*，立即停止并退回 Logging Phase D review；当前 owner 已完成 formatter/filter/bootstrap 拆分后，只允许做验证与文档收口，不再追加额外功能。`
- evidence link: `当前线程内，用户明确要求“这两个卡住的现在做”并批准继续推进；Logging Phase D 已完成 formatter / filter / bootstrap owner 拆分，并追加清理 core/logging/logging_setup.py 内未再被引用的 _legacy_* dead code。fresh 验证：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py 相关 contract 测试 tests/unit/test_core_logging_package_live_exports_pr76.py tests/contract/test_structured_log_properties.py tests/contract/test_logging_color_properties.py；PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths core/logging/logging_setup.py。`

### logging-phase-d-blocked

- approval type: `Phase D blocked status（历史记录）`
- approved by: `主代理 gate 核查（当前线程）`
- approval date: `2026-04-12`
- owner code write set: `core/logging/logging_setup.py`
- ancillary write set: `相关 contract 测试`、`tests/unit/test_logging_setup_fallbacks.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-logging-fail-open-runtime-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `历史 blocked 记录；已由 phase-d-logging-fail-open-unlock 取代，不再作为当前态裁决依据。`
- evidence link: `2026-04-12 初次 gate 核查时，主代理曾先以 blocked 口径锁住 fallback contract；后续同线程已获得显式 unlock 并完成 Phase D 落地，本条仅保留作过程记录。`

### phase-d-dedup-factory-unlock

- approval type: `Phase D unlock`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `services/dedup/factory.py`、`services/dedup/bootstrap.py`、`services/dedup/config_provider.py`、`services/dedup/client_registry.py`、`services/dedup/cloud115_gateway.py`、`services/dedup/emby_gateway.py`、`services/dedup/api/config.py`、`services/dedup/api/scan.py`、`services/dedup/api/sources.py`、`services/dedup/services/file_ops.py`、`services/dedup/services/scanner_sources_cloud115.py`、`services/dedup/services/cleaner.py`
- ancillary write set: `相关 contract 测试`、`tests/unit/test_dedup_factory_lifecycle.py`、`tests/unit/test_scanner_sources_refactor.py`、`tests/unit/test_dedup_scan_api_live_imports_pr72.py`、`tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`、`broad-exception contract bundle`、`相关 contract 测试`、`tools/baselines/broad_exception_paths.txt`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-dedup-factory-phase-d-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `若写集扩张到 parser / share / logging / crawler 主线，立即停止并退回 master spec review；当前 Phase D 已完成 owner 抽离与消费者重布线后，只允许做 baseline、验证和文档收口。`
- evidence link: `当前线程内，用户明确要求“这两个卡住的现在做”并批准继续推进；Dedup Factory Phase D 已完成 config provider / client registry / Cloud115 gateway / Emby gateway / bootstrap seam 抽离，以及直接消费者重布线。fresh 验证：PYTHONPATH=. .venv/bin/python3.12 -m pytest -q 相关 contract 测试 tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py；PYTHONPATH=. .venv/bin/python3.12 -m pytest -q broad-exception contract bundle；PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/dedup/factory.py services/dedup/api/config.py services/dedup/api/scan.py services/dedup/api/sources.py services/dedup/services/file_ops.py services/dedup/services/scanner_sources_cloud115.py services/dedup/services/cleaner.py。broad-exception baseline 亦已迁移到新 owner 并补齐 reason coverage。`

### dedup-phase-d-blocked

- approval type: `Phase D blocked status（历史记录）`
- approved by: `主代理 gate 核查（当前线程）`
- approval date: `2026-04-12`
- owner code write set: `services/dedup/factory.py`、`services/dedup/api/config.py`、`services/dedup/api/scan.py`、`services/dedup/api/sources.py`、`services/dedup/services/file_ops.py`、`services/dedup/services/scanner_sources_cloud115.py`、`services/dedup/services/cleaner.py`
- ancillary write set: `tests/unit/test_dedup_factory_lifecycle.py`、`tests/unit/test_scanner_sources_refactor.py`、`tests/unit/test_dedup_scan_api_live_imports_pr72.py`、`tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-dedup-factory-phase-d-rollout.md`、`docs/superpowers/plans/2026-04-12-hotspot-governance-overall-execution-scheme.md`
- stop condition / rollback trigger: `历史 blocked 记录；已由 phase-d-dedup-factory-unlock 取代，不再作为当前态裁决依据。`
- evidence link: `2026-04-12 初次 gate 核查时，主代理曾按旧日期 gate 先记录 blocked；后续同线程已获得显式提前 unlock 并完成 Phase D 落地，本条仅保留作过程记录。`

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

当前 strict hotspot 路径不在台账中手抄，机器真相源固定为 `tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS`。这份 registry 是 active gate 的 owner；`.github/workflows/ci.yml`、`.pre-commit-config.yaml` 和 contract 只能消费它。

同步职责：

- CI 通过 `python -m tools.guardrail_targets check-modularity` 消费 registry。
- pre-commit 通过 `python -m tools.guardrail_targets pre-commit-check-modularity` 消费 registry。
- contract 验证 active gate、registry ownership、fallback 和累计验证规则，不再要求 docs 保存路径副本。
- docs 只解释为什么这些 owner scope 要进入 strict hotspot，不再复制配置。

补充说明：

- 这里记录的是当前 active merge gate 的 ownership 规则，不等于 2026-04-05 总纲中的热点簇清单。
- 热点簇用于决定治理 rollout 顺序；strict hotspot bundle 用于约束当前复杂度门禁，两者职责不同，不能混写。

## PR-18：Guardrails 2.0 扩容（2026-03-24）

这轮把下一阶段刚治理过、但最容易重新长胖的运行时热点，正式纳入 strict hotspot bundle。具体 owner scope 由 `tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS` 维护，台账只记录这条规则的治理目的和回退边界。

执行规则不变，但锁门要求加码：

- 现行 PR gate 的 CI contract step 必须运行 guardrail contract bundle；具体文件清单由 workflow 和 contract 自身维护，台账不再复制。
- 上述 broad-exception contract 已并入现行 guardrail truth source 累积裁决；只要命中 `baseline-only`、`workflow-only`、`pre-commit-only`、contract surface 或受控 active docs surface，就不能再按普通 `docs-only` 放过。
- 涉及 `docs-only` 或 `baseline-only`（如 `tools/baselines/broad_exception_paths.txt`）的 PR，必须补做显式验证并在 PR 申报里写明验证命令与结果。
- `.pre-commit-config.yaml` 的 strict hotspot hook 必须通过 registry 取 scope。
- 文档、CI、pre-commit、contract 四处只要有一处重新维护路径副本，就算 guardrail 真相源分裂。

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
