# Progress Log

## Session: 2026-04-03（Solution A 计划评审整改）

### Phase 1: 第一轮 `writing-plans` reviewer 结果
- **Status:** complete
- Actions taken:
  - 接收 reviewer 结论：`不通过`
  - 确认 5 类硬问题：
    - rollout 文件冒充 plan
    - `foundation` 与 `crawler/web_access` scope 仍然过大
    - 多份计划的 Task/Step 仍然过粗
    - 多处代码块含 `...` 占位符
    - 全部计划缺 `Review Loop / Execution Handoff`
- Current outcome:
  - 旧版 `方案 A` 计划集不能直接交给 zero-context 执行者落地
  - 必须先做计划文档重构，不能直接进入实现

### Phase 2: 活跃计划集重排
- **Status:** complete
- Actions taken:
  - 将 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-refactor-rollout.md` 移到 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/rollouts/2026-04-02-solution-a-refactor-rollout.md`
  - 将以下 superseded 计划移到 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/archive/`
    - `2026-04-02-solution-a-foundation-guardrails.md`
    - `2026-04-02-solution-a-crawler-webaccess-boundaries.md`
  - 新增 shared spec：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
  - 新增 5 份活跃子计划：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-docs-governance.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-shared-degraded-semantics.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-broad-exception-guardrail.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-crawler-boundaries.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-web-access-boundaries.md`
- Current outcome:
  - 活跃计划集已从“8 份大包”调整为“11 份 focused plans + 1 份 rollout index + 1 份 shared spec”
  - `PR` 编号也同步修正为 `PR-A0 ~ PR-A16`

### Phase 3: 活跃计划细化
- **Status:** complete
- Actions taken:
  - 重写以下 6 份旧活跃计划：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-dashboard.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md`
  - 为所有活跃计划补齐：
    - `## File Map`
    - `### Task N`
    - 5 步执行循环
    - `## Review Loop`
    - `## Execution Handoff`
  - 清除代码块里的 `...` 占位符，改成明确签名、明确调用或具体迁移动作
- Current outcome:
  - 第二轮 reviewer 将只看活跃计划集，不再把 rollout index 和 superseded 计划算进 executable plan 范围
  - 所有活跃计划都已经补齐 `Review Loop / Execution Handoff`，并在 reviewer 通过后切到 approved 状态

### Phase 4: 第二轮 reviewer 通过
- **Status:** complete
- Actions taken:
  - 使用独立 reviewer 对 11 份活跃计划 + shared spec 做第二轮复审
  - 先修复 `share-resolver` 计划里缺失的 `findings.md / progress.md` 同步 task
  - 再修复 `share-resolver` 里台账检查文案与目标文案不一致的问题
- Current outcome:
  - 活跃计划集最终结论：`通过`
  - reviewer 明确给出：`无阻塞性问题`
  - 当前文档状态已经从 `Pending re-review / wait for reviewer approval` 全部切到 approved / ready for execution choice

## Session: 2026-03-31（Compatibility Debt PR-A / C 档推进）

### Phase 1: C 档硬阻塞清理与全仓回归收口
- **Status:** complete（代码门禁、发布构建、环境收口均已完成）
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/build_release.py`
    - 修复 guardrail `main()` 参数串传
    - `python -m tools.build_release --out dist` 不再误把 `--out` 传给下游检查器
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cloud115/client.py`
    - 移除 module-level `asyncio.Lock()`
    - 改为 `core.loop_local.loop_local(...)` 承载 loop-local 限流状态
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/services/dashboard_health.py`
    - Telegram 健康检查改走 `ports.tg_bot_api`
    - Cloud115 健康检查改为动态导入，消除 `core -> integrations` 静态依赖
  - 更新 `share_resolver` facade patch 面：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/decide.py`
    - 保留 facade patch 点，同时同步到底层 live module，避免 stale module / monkeypatch 面失效
  - 修复后端剩余 property / unit / modularity 回归：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/services/scheduler.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/cloud115/offline_file_confirm.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/config.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/stores/config_store.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_validation.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/persist.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/app/parse_urls.py`
  - 修复前端 contract 与活跃资源门禁：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/static/asset-manifest.json`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_frontend_active_assets_contract.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_frontend_no_scattered_fetch.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_frontend_template_js_contracts.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_frontend_route_exists.py`
  - 修复 structured logging / warn-fail contract：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_warn_fail_has_next_steps.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_structured_log_properties.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/logging/bizlog.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/logging/logging_setup.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolve_no_tmdb.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/plugins/x1080x.py`
  - 清理 / 迁出 release tree 禁止的本地产物：
    - 将 `.venv` 与 `.vscode` 迁到 `/Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/`
    - 删除仓库内 `__pycache__ / .pytest_cache / .ruff_cache / .DS_Store / *.pyc / *.pyo / *.orig / *.rej`
- Current outcome:
  - `tests/property`：全绿
  - `tests/unit`：全绿
  - `tests/integration`：全绿
  - `tests/contract`：全绿
  - `pytest -q`：全绿，仅 2 条 `integration.py is deprecated` 的 `DeprecationWarning`，不阻塞
  - `tools.run_guardrails`：全绿通过
  - `tools.build_release`：全绿通过，已生成外置 release 包

## Test / Command Results（2026-03-31 Compatibility Debt PR-A）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_asyncio_globals` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering_imports` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.build_release --out dist` | 不再参数串传；当时仍报 `Tree is not clean` | 历史记录 |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails` | 当时仅 `tools.check_tree_clean` 失败 | 历史记录 |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_parallel_scan_properties.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_decide_year_missing_weak.py tests/unit/test_strong_eq_auto_bind.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tools/test_check_modularity.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_scheduler.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q` | 当前仅剩 13 个 contract 失败 | 记录 |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q` | passed（仅 2 条 `DeprecationWarning`，不阻塞） | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.run_guardrails` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.build_release --out /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/release_dist` | passed，生成 `emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz` | ✓ |

### Phase 2: PR-F / CD-002 admin legacy alias boundary
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_admin_legacy_alias_boundary.py`
    - 锁定 `admin/routes_dedup_api.py` 只能保留 canonical router 双 include 的薄 alias 形状
    - 锁定仓库主干不得重新 import / 访问 `admin.routes_base.ENV_LOCAL_PATH`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 新增 `CD-002` 证据条目与 `PR-F` 记录
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 回填 `CD-002` 的 contract 证据、验证命令与目标窗口
- Current outcome:
  - `CD-002` 已从“文档记账”推进到“可执行门禁”
  - `admin/routes_dedup_api.py` 继续保持 canonical dedup router 的双 include 薄 alias，不回退为本地业务逻辑承载点
  - `ENV_LOCAL_PATH` 继续只留在 `admin.routes_base.py` 作为 deprecated alias，不允许仓库主干重新消费
  - 定向验证已通过：`tests/contract/test_admin_legacy_alias_boundary.py`、`tests/unit/test_admin_legacy_page_redirects.py`、`tests/unit/test_dedup_export_api.py`、`ruff check tests/contract/test_admin_legacy_alias_boundary.py`

## Test / Command Results（2026-03-31 PR-F / CD-002）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_admin_legacy_alias_boundary.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/unit/test_admin_legacy_page_redirects.py tests/unit/test_dedup_export_api.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_admin_legacy_alias_boundary.py` | passed | ✓ |

### Phase 3: PR-G / CD-004 settings legacy shim boundary
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py`
    - 锁定 `settings._legacy_all` 只能保留 canonical re-export 薄壳
    - 锁定该 shim 必须继续发出 `DeprecationWarning`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 新增 `CD-004` 证据条目与 `PR-G` 记录
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 回填 `CD-004` 的 boundary contract 与验证命令
- Current outcome:
  - `CD-004` 已从“deprecated 说明 + 黑名单”推进到“thin-shim boundary contract”
  - `settings._legacy_all` 继续保持 canonical re-export shim，不回退为本地 settings / helper owner
  - 该 shim 在 import / reload 时继续发出 `DeprecationWarning`
  - 定向验证已通过：`tests/contract/test_settings_legacy_all_boundary.py`、`tests/contract/test_settings_runtime_validity.py`、`tests/contract/test_no_deprecated_imports.py`、`ruff check tests/contract/test_settings_legacy_all_boundary.py`

## Test / Command Results（2026-03-31 PR-G / CD-004）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_settings_legacy_all_boundary.py tests/contract/test_settings_runtime_validity.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_settings_legacy_all_boundary.py` | passed | ✓ |

### Phase 4: PR-H / CD-005 core shim thin boundary
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_core_shim_boundaries.py`
    - 锁定 `core.logging_setup / core.bizlogger_adapter / core.env_store` 只能保留 canonical re-export 薄壳
    - 锁定这 3 个 shim import / reload 时必须继续发出 `DeprecationWarning`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 新增 `CD-005` 证据条目与 `PR-H` 记录
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 回填 `CD-005` 的 thin-boundary contract 与验证命令
- Current outcome:
  - `CD-005` 已从“deprecated import 黑名单”推进到“thin shim boundary contract”
  - `core.logging_setup / core.bizlogger_adapter / core.env_store` 继续保持 canonical re-export shim，不回退为本地 owner
  - 这 3 个 shim 在 import / reload 时继续发出 `DeprecationWarning`
  - 定向验证已通过：`tests/contract/test_core_shim_boundaries.py`、`tests/contract/test_no_deprecated_imports.py`、`tests/contract/test_submodule_api_properties.py`、`ruff check tests/contract/test_core_shim_boundaries.py`

## Test / Command Results（2026-03-31 PR-H / CD-005）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_core_shim_boundaries.py tests/contract/test_submodule_api_properties.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_core_shim_boundaries.py` | passed | ✓ |

### Phase 5: PR-I / CD-006 notifier shim thin boundary
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py`
    - 锁定 `notifier.config / models / services / security` 只能保留 canonical re-export 薄壳
    - 锁定 `notifier.config` 在 import / reload 时必须继续发出 `DeprecationWarning`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 在既有 `CD-006` 证据条目回填 `PR-I` 结果
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 回填 `CD-006` 的 thin-boundary contract 与验证命令
- Current outcome:
  - `CD-006` 已从“内部主干断旧路”推进到“notifier 顶层 shim boundary contract”
  - `notifier.config / models / services / security` 继续保持 canonical re-export shim，不回退为顶层本地 owner
  - `notifier.config` 在 import / reload 时继续发出 `DeprecationWarning`；当前测试仅记录为预期 warning，不阻塞
  - 定向验证已通过：`tests/contract/test_notifier_shim_boundaries.py`、`tests/contract/test_no_deprecated_imports.py`、`tests/unit/test_notifier_helpers_pr6.py`、`tests/unit/test_notifier_pipeline_pr6.py`、`ruff check tests/contract/test_notifier_shim_boundaries.py`

## Test / Command Results（2026-03-31 PR-I / CD-006）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_notifier_shim_boundaries.py tests/unit/test_notifier_helpers_pr6.py tests/unit/test_notifier_pipeline_pr6.py` | passed（含 `notifier.config` 预期 `DeprecationWarning`） | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_notifier_shim_boundaries.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_admin_legacy_alias_boundary.py tests/contract/test_settings_legacy_all_boundary.py tests/contract/test_core_shim_boundaries.py tests/contract/test_notifier_shim_boundaries.py tests/contract/test_no_deprecated_imports.py` | passed（仅 `notifier.config` 预期 `DeprecationWarning`） | ✓ |

### Phase 6: PR-J / CD-002 legacy alias observability
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/admin/routes_dedup_api.py`
    - 在历史 `/api/dedup/*` alias include 上新增 `_record_legacy_dedup_alias_hit(...)`
    - 命中时记录 `事件="admin_dedup_legacy_alias_hit"`、`path`、`method`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`
    - 锁定旧 `/api/dedup/*` alias 命中会记录结构化事件
    - 锁定 `/admin/api/dedup/*` canonical 路不会误记 legacy alias 事件
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 在既有 `CD-002` 证据条目回填 `PR-J` 观测结果
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 回填 `CD-002` 的 alias hit observability 与验证命令
- Current outcome:
  - `CD-002` 已从“只有边界门禁”推进到“有观测、可评估退场条件”
  - 历史 `/api/dedup/*` alias 命中时会记录 `admin_dedup_legacy_alias_hit`
  - canonical `/admin/api/dedup/*` 路不会误记 legacy alias 事件
  - 定向验证已通过：`tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`、`tests/unit/test_dedup_export_api.py`、`tests/contract/test_admin_legacy_alias_boundary.py`、`ruff check admin/routes_dedup_api.py tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`

## Test / Command Results（2026-03-31 PR-J / CD-002）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/unit/test_admin_dedup_legacy_alias_observability_prj.py tests/unit/test_dedup_export_api.py tests/contract/test_admin_legacy_alias_boundary.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check admin/routes_dedup_api.py tests/unit/test_admin_dedup_legacy_alias_observability_prj.py` | passed | ✓ |

### Phase 7: PR-K / CD-004 CD-005 CD-006 deprecated shim import observability
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/compat_observability.py`
    - 提供 `record_deprecated_shim_import(...)` 通用 helper
    - 统一记录 `事件="deprecated_shim_import_hit"`、`shim_module`、`canonical_target`、`caller_module`、`caller_file`、`caller_line`
    - 使用 `warn_once` 做每进程去重，避免 compat 观测自己刷成日志屎山
  - 更新以下 shim，在 import 时补统一观测：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/settings/_legacy_all.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/logging_setup.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/bizlogger_adapter.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/env_store.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/config.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/models.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/services.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/security.py`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_compat_observability.py`
    - 锁定 helper 会发出带调用来源字段的结构化 `warn_once`
    - 锁定 helper 必须保持 fail-safe，不得因日志器异常反咬 shim 导入
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_observability.py`
    - 锁定 `CD-004 / CD-005 / CD-006` 这 8 个目标 shim 在 import / reload 时必须继续命中统一观测 helper
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 回填 `PR-K` 的统一 deprecated shim import-hit 口径
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 回填 `CD-004 / CD-005 / CD-006` 的 import-hit observability 与验证命令
- Current outcome:
  - `CD-004 / CD-005 / CD-006` 已从“只有 thin-shim boundary + DeprecationWarning”推进到“有统一 import-hit 观测”
  - 这批 shim 被导入时会记录 `deprecated_shim_import_hit`
  - 日志字段会带出 `caller_module / caller_file / caller_line`，后续可据此盘点真实调用来源
  - 观测采用 `warn_once` 去重，避免兼容壳把日志面刷爆
  - 定向验证已通过：`tests/unit/test_compat_observability.py`、`tests/contract/test_deprecated_shim_observability.py`、`tests/contract/test_settings_legacy_all_boundary.py`、`tests/contract/test_core_shim_boundaries.py`、`tests/contract/test_notifier_shim_boundaries.py`、`ruff check`、`py_compile`

## Test / Command Results（2026-03-31 PR-K / CD-004 CD-005 CD-006）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/unit/test_compat_observability.py tests/contract/test_deprecated_shim_observability.py tests/contract/test_settings_legacy_all_boundary.py tests/contract/test_core_shim_boundaries.py tests/contract/test_notifier_shim_boundaries.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check core/compat_observability.py settings/_legacy_all.py core/logging_setup.py core/bizlogger_adapter.py core/env_store.py notifier/config.py notifier/models.py notifier/services.py notifier/security.py tests/unit/test_compat_observability.py tests/contract/test_deprecated_shim_observability.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m py_compile core/compat_observability.py settings/_legacy_all.py core/logging_setup.py core/bizlogger_adapter.py core/env_store.py notifier/config.py notifier/models.py notifier/services.py notifier/security.py tests/unit/test_compat_observability.py tests/contract/test_deprecated_shim_observability.py` | passed | ✓ |

### Phase 8: PR-L / CD-004 CD-005 CD-006 shim 消费面审计与 retire gate 草拟
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py`
    - 用 AST + `importlib.import_module(...)` 常量实参识别真实导入消费
    - 把“真实导入消费”和“纯文本提及”拆开记账
    - 统一按 `runtime / tests / tools / scripts / docs` 分类，避免 grep 把文档和业务混成一锅
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/tools/test_audit_deprecated_shim_surface.py`
    - 锁定静态 import、动态 import、纯文本提及、去重和报表摘要口径
  - 跑审计基线并回填 `progress / findings / evidence / ledger`
    - 当前 `CD-004 / CD-005 / CD-006` 的仓库内真实导入消费全部不在业务主干
    - 真实导入仅剩 6 处，且全部位于 contract 测试
- Current outcome:
  - `settings._legacy_all`：仓库内真实导入仅剩 `tests/contract/test_settings_legacy_all_boundary.py` 1 处动态 import；`runtime / tools / scripts` 为 0
  - `core.logging_setup / core.bizlogger_adapter / core.env_store`：仓库内真实导入为 0；剩余只有 docs / tools / tests 文本提及与 shim 自身文案
  - `notifier.config / models / services / security`：仓库内真实导入仅剩 `tests/contract/test_notifier_shim_boundaries.py` 5 处动态 import；`runtime / tools / scripts` 为 0
  - 这意味着 `CD-004 / CD-005 / CD-006` 的下一步已经不是“再断仓库内旧路”，而是进入观察窗口、迁移说明、外部调用方确认

## Test / Command Results（2026-03-31 PR-L / CD-004 CD-005 CD-006）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/unit/tools/test_audit_deprecated_shim_surface.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tools/audit_deprecated_shim_surface.py tests/unit/tools/test_audit_deprecated_shim_surface.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.audit_deprecated_shim_surface --json` | passed；真实导入消费仅剩 tests 6 处，runtime 为 0 | ✓ |

### Phase 8.1: PR-L2 / deprecated shim retire gate 自动化
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_retire_gate.py`
    - 直接消费 `tools.audit_deprecated_shim_surface.collect_surface(...)`
    - 锁定 `runtime / tools / scripts` 的 `actual_imports` 必须继续为 `0`
    - 锁定 tests 侧只允许 `tests/contract/test_notifier_shim_boundaries.py` 的 `5` 处动态 import 与 `tests/contract/test_settings_legacy_all_boundary.py` 的 `1` 处动态 import
  - 同步更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 把 retire gate 从“后续门槛描述”升级成“已自动化 contract”
  - 同步回填 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 记录 retire gate 的 allowed-list 与最新定向验证
- Current outcome:
  - deprecated shim retire gate 已从“草拟规则”升级成自动化 contract
  - 仓内 `actual_imports` 当前只剩 `6` 处 boundary contract 动态导入，allowed-list 已写死
  - `CD-004 / CD-005 / CD-006` 的下一步重点继续留在外部调用方迁移确认与 import-hit 观察窗口

## Test / Command Results（2026-03-31 PR-L2 / CD-004 CD-005 CD-006）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_deprecated_shim_retire_gate.py tests/unit/tools/test_audit_deprecated_shim_surface.py tests/contract/test_no_deprecated_imports.py tests/contract/test_notifier_shim_boundaries.py tests/contract/test_settings_legacy_all_boundary.py` | passed（仅 `notifier.config` 预期 `DeprecationWarning`） | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_deprecated_shim_retire_gate.py tests/unit/tools/test_audit_deprecated_shim_surface.py tests/contract/test_no_deprecated_imports.py tests/contract/test_notifier_shim_boundaries.py tests/contract/test_settings_legacy_all_boundary.py` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.audit_deprecated_shim_surface --json` | passed；真实导入消费仅剩 boundary contract 6 处 | ✓ |

### Phase 8.2: PR-L3 / deprecated shim retire rollout plan
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 把 `CD-004 / CD-005 / CD-006` 的后续主线拆成外部调用方盘点、import-hit 观察、迁移确认、retire 决策四段
    - 明确 `deprecated_shim_import_hit` 的关键字段、建议观察节奏与每周复盘模板
    - 把 `14` 天 / `2` 个小版本这类观察窗口写成明牌，避免后续每次临场拍脑袋
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 补上 retire rollout plan 直链
  - 更新发布摘要 / copy pack / release checklist / compatibility ledger
    - 统一把口径改成“retire gate 已自动化，后续重点是外部迁移确认与 import-hit 观察窗口”
- Current outcome:
  - `PR-A` 之后关于 deprecated shim 的仓内门禁、对外迁移说明、发布口径和后续执行计划已经串成闭环
  - 下一条主线已经从“仓内再补什么测试”切到“仓外还有谁在吃旧入口”

### Phase 8.3: PR-L4 / deprecated shim external consumer tracker
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 把 `CD-004 / CD-005 / CD-006` 的 shim、canonical、观察窗口、仓内基线和外部调用方占位行写成可直接填报的台账
    - 增加 import-hit 周报区与 retire 决策检查框，避免 rollout plan 只有步骤没有落表
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 补上 external consumer tracker 直链
- Current outcome:
  - deprecated shim 的后续工作已经不只是“有计划”，而是连 owner 要填的追踪表都准备好了
  - 下一步可以直接开始按 shim 分组盘点仓外消费者，而不是先花时间搭表

### Phase 8.4: PR-L5 / deprecated shim runbook 回填与 tracker 模板化
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 把外部调用方追踪表的默认负责人改成 `Settings / Core / Notifier owner` 明牌占位，而不是一排 `待补`
    - 新增“首轮 owner 认领模板”与“首周 review 记录模板”，让 tracker 从占位表升级成可直接开工的执行表
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md`
    - 补上首轮启动顺序，明确先 owner 认领、再查日志、再回填 tracker、最后才做 retire 判断
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 回填 observability runbook 与 tracker 模板化这轮文档收口，避免证据链停在 `PR-L4`
  - 更新发布摘要 / copy pack：
    - 补上 migration map、external tracker、observability runbook 三件套直链
    - 明确发布后执行顺序已经不是“继续观察”，而是按文档模板持续填报与复盘
- Current outcome:
  - deprecated shim 的后续治理已经从“有 retire gate、有 rollout plan”推进到“有 runbook、有认领模板、有周复盘模板”
  - `PR-A` 剩余动作现在可以直接交给 owner 按周执行，而不是继续停留在口头跟进

### Phase 8.5: PR-L6 / deprecated shim 执行包口径对齐
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 在 `Phase R1` 补上“先 owner 认领、再查 import-hit、再回填 tracker”的启动顺序
    - 明确每周复盘优先直接复用 tracker 内置模板，不再另起临时表
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-compatibility-debt-pr-a-release-checklist.md`
    - 把 deprecated shim 后续执行明确收成 migration map + tracker + runbook 三件套
    - 在“已知风险 / 后续建议”里补明后续不要再靠口头同步
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-ledger.md`
    - 把 `CD-004` owner 从 `待定` 对齐成 `Settings owner`
    - 把 `PR-L5` 的 tracker / runbook 执行包补进台账证据与下一步动作
- Current outcome:
  - deprecated shim 这条线的 `plan / checklist / ledger / tracker / runbook` 已经对齐到同一套执行顺序
  - 后续如果还有人继续拿“到底按哪份文档走”打岔，那就纯属没看文档，不是文档没写

### Phase 8.6: PR-L7 / deprecated shim 首轮排期明牌化
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 新增以 `2026-03-31` 为起点的首轮排期表
    - 明确 `2026-04-01` owner 认领、`2026-04-06` 首周 review、`2026-04-14` `CD-004` 预审窗口
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 把首周 review 周期预填成 `2026-03-31 ~ 2026-04-06`
    - 把认领截止从空白占位升级成“建议 2026-04-01”
    - 增加首轮交付物检查单，避免只填表不交付
- Current outcome:
  - deprecated shim 这条线现在已经不只是“按什么步骤做”，而是连“这周先做什么、下周看什么”都明牌了
  - 后续 owner 接手时不需要自己重新排首周节奏，直接照表推进即可

### Phase 8.7: PR-L8 / deprecated shim 状态字典与催办文案模板
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 新增状态字典，明确 `待 owner 认领 / 已认领待盘点 / 迁移中 / 待验证 / 可预审 / 已关闭` 的使用条件
    - 新增“最新证据填写示例”和“推荐状态流转”，避免每个人自己发明状态名
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md`
    - 新增 owner 认领催办、首周 review 催办、命中后催迁移 3 份现成文案
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-release-summary.md`
    - 补上首轮日期节奏，方便发布后直接转运营跟进
- Current outcome:
  - deprecated shim 这条线现在连“状态怎么写、催办怎么发、证据怎么记”都已经有现成模板了
  - 后续 owner 真接手时，基本不需要再自己重新组织语言

### Phase 8.8: PR-L9 / deprecated shim 空结果落表约定
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 新增字段填写约定，明确没发现外部调用方时也不能留空
    - 补上“未发现调用方”的 `最新证据` 示例
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md`
    - 新增“没发现外部调用方时怎么落表”步骤
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md`
    - 新增“未发现外部调用方回填文案”模板
- Current outcome:
  - 后续哪怕首轮盘点结果是“没发现”，也已经有统一写法，不会再把 tracker 永远挂成 `待补`
  - deprecated shim 这条线的执行口径进一步从“有模板”推进到“连空结果都知道怎么记”

### Phase 8.9: PR-L10 / deprecated shim 三件套导航与全 shim 查询示例
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 新增“三件套怎么配合用”，把 migration map / tracker / runbook / copy pack 的职责拆明
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md`
    - 把 grep / jq 示例从局部 shim 扩到 `CD-004 / CD-005 / CD-006` 全量 shim
    - 补上 copy pack 直链，方便命中后直接取沟通模板
- Current outcome:
  - deprecated shim 这条线现在不仅知道“看哪几份文档”，还知道“每份文档各管哪一摊”
  - 运维 / owner 查日志时不用再自己拼 `core.env_store / notifier.security` 这类命令了

### Phase 8.10: PR-L11 / deprecated shim 外部仓库盘点命令模板
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 新增外部仓库 / 脚本盘点命令模板，覆盖 `CD-004 / CD-005 / CD-006` 全量 shim
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 新增“首轮盘点记录模板”和“首轮盘点最低要求”
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md`
    - 新增“请求下游仓库自查文案”
- Current outcome:
  - owner 现在不仅知道查日志，还知道怎么去外部仓库和脚本目录里直接搜旧入口
  - deprecated shim 首轮盘点已经从“要查一下”升级成“有命令、有记录模板、有催办话术”

### Phase 8.11: PR-L12 / deprecated shim owner 任务面板
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 新增“按 owner 的本周任务清单”和“本周任务完成打勾区”
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 新增“按 owner 划分的首轮完成定义”
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md`
    - 新增“本周任务派发文案”
- Current outcome:
  - deprecated shim 这条线已经不只是有模板，而是连 `Settings / Core / Notifier owner` 本周各自该交什么都拆明了
  - 后面如果还要推进，就该开始真填任务，不是再补管理口径

### Phase 8.12: PR-L13 / deprecated shim 本地工作区盘点基线回填
- **Status:** complete
- Actions taken:
  - 使用 `rg` 对 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop` 做本地工作区盘点
    - 排除当前仓库与本地备份
    - 仅扫描代码 / 脚本 / 配置文件中的 shim import 与动态导入写法
    - 结果均为无命中
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 新增“本地工作区盘点基线”
    - 把首轮盘点记录模板预填成“本机 Desktop 工作区未发现命中”
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 回填本地工作区附加盘点结论
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 把本地工作区盘点结论补进当前基线
- Current outcome:
  - deprecated shim 这条线终于不只是空模板了，已经有一份真实的本地环境盘点基线
  - 当前可以明确说：至少在本机 `Desktop / 项目` 工作区范围内，没有扫到这批 shim 的仓外代码级消费

### Phase 8.13: PR-L14 / deprecated shim tracker 半实填与首周交接面板
- **Status:** complete
- Actions taken:
  - 先复核文档改动质量：
    - `git diff --check -- docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md progress.md docs/compatibility-debt-evidence-pr-a.md` 通过
  - 再用显式排除目录的本地遍历脚本复核 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop`
    - 排除 `SubNotifyHub / SubNotifyHub.__local_backup__ / .git / node_modules / .venv / venv / __pycache__ / dist / build`
    - 仅检查代码 / 脚本 / 配置文件中的 `settings._legacy_all`、`core.(logging_setup|bizlogger_adapter|env_store)`、`notifier.(config|models|services|security)`
    - 两个范围结果都为 `0` 命中
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 把 `4.0` 外部调用方追踪表从 `待补` 推进成“本机工作区未发现，待 owner 继续确认”的半实填状态
    - 在 `5.0` 增加已完成的本机基线盘点勾选
    - 在 `5.1` 预填一条 `2026-03-31` 基线记录，明确仍待补 owner / import-hit / deploy 私仓确认
    - 把 `5.2 / 5.4` 中已满足的检查项打勾，避免继续假装全表都没动
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 明确 tracker 已进入“本机工作区未发现 + deploy / 私仓待继续确认”的预填状态
    - 补明当前已完成与仍未完成的首轮交付物边界
- Current outcome:
  - deprecated shim 这条线已经从“有模板但没填”推进到“有真实基线、剩余余量明确、可直接交给 owner 往下补”的状态
  - 当前最该干的已经不是继续造模板，而是按 tracker 里写明的余量去补 owner 认领、`deprecated_shim_import_hit` 周报和 deploy / cron / 外部私仓确认

### Phase 8.14: PR-L15 / deprecated shim 外部盘点脚本化
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/sweep_external_deprecated_shims.py`
    - 支持对多个外部根目录做统一扫描
    - 支持额外 `--exclude-path`
    - 同时输出 Python 真实导入、纯文本提及与每个 shim 的汇总计数
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - 锁定“能扫到真实导入 + 文本提及 / 能排除目录 / 零命中报告”三种关键行为
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 在外部仓库盘点章节补上新工具用法
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 补明本机基线已被新工具统一复核
  - 实际执行：
    - `python -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --json`
    - 结果：累计扫描 `588` 个文件，`actual_imports / text_references` 全为 `0`
- Current outcome:
  - deprecated shim 后续盘点不再依赖手抄 `rg`，owner 现在有统一脚本可复用
  - 当前本机工作区基线不仅“人工扫过”，而且已经有可重复执行的脚本化复核结果

### Phase 8.15: PR-L16 / deprecated shim tracker markdown 输出
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/sweep_external_deprecated_shims.py`
    - 新增 `--as-of`
    - 新增 `--tracker-markdown`
    - 让脚本直接输出可粘贴到 tracker 的 `4.3` 盘点记录与 `5.1` review 基线
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - 新增 tracker markdown 零命中与命中样本两类断言
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 补明 `--tracker-markdown` 用法
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 补明 owner 可直接用 `--tracker-markdown` 生成回填表格
  - 验证通过：
    - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tools/sweep_external_deprecated_shims.py tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --as-of 2026-03-31 --tracker-markdown`
    - `git diff --check -- tools/sweep_external_deprecated_shims.py tests/unit/tools/test_sweep_external_deprecated_shims.py docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md progress.md docs/compatibility-debt-evidence-pr-a.md`
- Current outcome:
  - owner 现在不只是有统一扫描脚本，而且扫完就能直接拿到 tracker-ready 的 markdown
  - deprecated shim 这条线从“可复核”又往前推到了“可直接回填”

### Phase 8.16: PR-L17 / owner 专属盘点命令接入 copy pack
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/sweep_external_deprecated_shims.py`
    - 新增 `--owner-group all|settings|core|notifier`
    - 允许按责任域过滤输出
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - 新增 owner-group 过滤断言
    - 新增单 owner markdown 输出断言
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md`
    - 在 owner 催办和任务派发文案里补上 owner 专属命令模板
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-release-summary.md`
    - 在推荐后续动作里补上 `--owner-group ... --tracker-markdown` 的执行建议
  - 实际验证：
    - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tools/sweep_external_deprecated_shims.py tests/unit/tools/test_sweep_external_deprecated_shims.py`
    - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --owner-group core --as-of 2026-03-31 --tracker-markdown`
- Current outcome:
  - 各 owner 现在可以直接拿到自己责任域的一行盘点表，不用先抱整张总表自己裁
  - deprecated shim 外部盘点已经从“可脚本化”进一步推进到“可按 owner 直接下发”

## Session: 2026-03-24（热点收缩 2.0 / PR-10）

### Phase 1: PR-10 CrawlerAdminUsecase 解体但外观不变
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_crawler_admin_handlers_pr10.py`
    - 先让 facade -> handler live path 因模块缺失而失败
    - 再作为回归锁，防止后续“文件存在但没接线”
  - 新增 handler 模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/plan_handlers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/subscription_handlers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/run_handlers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/item_handlers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/delivery_handlers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/config_handlers.py`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/usecases.py`
    - 新增 facade 依赖打包 helper
    - 旧公开方法改为薄转发
    - 保留 `status / health` 现有 helper 链，不回退
  - 追加修正：
    - `delivery_handlers.py` 再拆内部 helper，避免新文件刚落地就继续超长超复杂
  - 当前体量结果：
    - `services/crawler/usecases.py` 行数：`2184 -> 1365`

## Test / Command Results（2026-03-24 PR-10）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_admin_handlers_pr10.py` | 先红（模块不存在）后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_admin_chains_pr123.py` | 6 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_runs_endpoints_pr2.py` | 15 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py` | 16 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1080 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity` | Git 基线异常下保守跳过未跟踪文件 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief --paths services/crawler/usecases.py services/crawler/*.py` | `0 blocked / 0 recorded` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/crawler/usecases.py ...` | 仍报 `usecases.py` 1200 行阈值与 `query_queue_status/query_items_page` 复杂度问题 | 记录到下一刀 |

## Session: 2026-03-24（热点收缩 2.0 / PR-11）

### Phase 2: PR-11 crawler 运行链 stage flow
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/crawler/test_run_job_stage_flow_pr11.py`
    - 锁定 `run_detail_job(...)` 真实经过 `job_prepare_flow / job_persist_flow / job_finalize_flow`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/job_prepare_flow.py`
    - `DetailJobContext`
    - `prepare_detail_job(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/job_persist_flow.py`
    - `download_cover_if_needed(...)`
    - `persist_detail_item(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/job_finalize_flow.py`
    - `finalize_detail_job_success(...)`
    - `finalize_detail_job_failure(...)`
    - `build_detail_job_result(...)`
    - `max_candidate_tid(...)`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/pipeline/run_job.py`
    - `run_detail_job(...)` 变为 stage orchestrator
    - `_download_cover_if_needed(...)` 变为薄委托
    - 文件行数降到 `800`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_crawler_service_stage_flow_pr11.py`
    - 锁定 `service_loops` 的 sleep / submit / terminal wrapper live path
  - 新增 loop stage 模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/loop_sleep_flow.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/loop_submit_flow.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/loop_terminal_flow.py`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/service_loops.py`
    - 旧 helper 名称保留
    - 真实逻辑下沉到新模块
    - 文件行数降到 `646`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/__init__.py`
    - 导出新的 loop stage 模块

## Test / Command Results（2026-03-24 PR-11）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_stage_flow_pr11.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/unit/crawler/test_run_job_pr3.py` | 5 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_service_stage_flow_pr11.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_service_stage_flow_pr11.py tests/unit/test_crawler_service_pr4.py` | 17 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check crawler/pipeline/run_job.py crawler/pipeline/job_prepare_flow.py crawler/pipeline/job_persist_flow.py crawler/pipeline/job_finalize_flow.py tests/unit/crawler/test_run_job_stage_flow_pr11.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check crawler/service_loops.py crawler/loop_sleep_flow.py crawler/loop_submit_flow.py crawler/loop_terminal_flow.py crawler/__init__.py tests/unit/test_crawler_service_stage_flow_pr11.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q crawler/pipeline/run_job.py crawler/pipeline/job_prepare_flow.py crawler/pipeline/job_persist_flow.py crawler/pipeline/job_finalize_flow.py crawler/service_loops.py crawler/loop_sleep_flow.py crawler/loop_submit_flow.py crawler/loop_terminal_flow.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/unit/test_crawler_service_stage_flow_pr11.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths crawler/pipeline/run_job.py crawler/pipeline/job_prepare_flow.py crawler/pipeline/job_persist_flow.py crawler/pipeline/job_finalize_flow.py crawler/service_loops.py crawler/loop_sleep_flow.py crawler/loop_submit_flow.py crawler/loop_terminal_flow.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |

## Session: 2026-03-24（热点收缩 2.0 / PR-12）

### Phase 3: PR-12 HDHive action discovery 分层
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_hdhive_action_discovery_pr12.py`
    - 先让 `discovery_*` 模块缺失时红掉
    - 再锁定旧 helper / 旧入口真实委托到新模块
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/hdhive/discovery_chunks.py`
    - 承接 `_next` 静态脚本提取、build id、manifest 补充、candidate 提取
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/hdhive/discovery_scoring.py`
    - 承接 login / checkin / unlock / url / encrypt / decrypt 评分
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/hdhive/discovery_login.py`
    - `build_router_state_tree_login_auth_safe(...)`
    - `probe_login_action_exists(...)`
    - `discover_login_action_id(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/hdhive/discovery_checkin.py`
    - `build_router_state_tree_dashboard_app_safe(...)`
    - `probe_checkin_action_exists(...)`
    - `discover_checkin_action_id(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/hdhive/discovery_resource.py`
    - `probe_action_exists_on_route(...)`
    - `parse_flight_line1(...)`
    - `discover_resource_unlock_action_id(...)`
    - `discover_resource_url_action_id(...)`
    - `discover_resource_cipher_action_id(...)`
  - 重写 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/hdhive/action_discovery.py`
    - 保留 `ActionDiscoveryResult`
    - 保留所有旧 helper / 旧 public 入口
    - 真正转发到新模块，不是空壳 import
  - 当前体量变化：
    - `tg_bot/features/hdhive/action_discovery.py`：`1808 -> 161` 行

## Test / Command Results（2026-03-24 PR-12）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_action_discovery_pr12.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_action_discovery_pr12.py tests/unit/test_layering_pr5.py` | 29 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/hdhive/action_discovery.py tg_bot/features/hdhive/discovery_chunks.py tg_bot/features/hdhive/discovery_scoring.py tg_bot/features/hdhive/discovery_login.py tg_bot/features/hdhive/discovery_checkin.py tg_bot/features/hdhive/discovery_resource.py tests/unit/test_hdhive_action_discovery_pr12.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check tg_bot/features/hdhive/action_discovery.py tg_bot/features/hdhive/discovery_chunks.py tg_bot/features/hdhive/discovery_scoring.py tg_bot/features/hdhive/discovery_login.py tg_bot/features/hdhive/discovery_checkin.py tg_bot/features/hdhive/discovery_resource.py tests/unit/test_hdhive_action_discovery_pr12.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q tg_bot/features/hdhive/action_discovery.py tg_bot/features/hdhive/discovery_chunks.py tg_bot/features/hdhive/discovery_scoring.py tg_bot/features/hdhive/discovery_login.py tg_bot/features/hdhive/discovery_checkin.py tg_bot/features/hdhive/discovery_resource.py tests/unit/test_hdhive_action_discovery_pr12.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/features/hdhive/action_discovery.py tg_bot/features/hdhive/discovery_chunks.py tg_bot/features/hdhive/discovery_scoring.py tg_bot/features/hdhive/discovery_login.py tg_bot/features/hdhive/discovery_checkin.py tg_bot/features/hdhive/discovery_resource.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |

## Session: 2026-03-24（热点收缩 2.0 / PR-13）

### Phase 3: PR-13 Telegram infra transport 分层
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_telegram_api_pr13.py`
    - 先让新 transport 模块缺失时红掉
    - 再锁定旧 facade 入口真实委托到新模块
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/infra/telegram_send_ops.py`
    - 承接 send text / chunk / fallback / ordered json 调用链
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/infra/telegram_edit_ops.py`
    - 承接 edit message / edit reply markup 等编辑链路
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/infra/telegram_media_ops.py`
    - 承接 photo / document / multipart payload 组装与发送
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/infra/telegram_retry_ops.py`
    - 承接 retry / backoff / recoverable error 判定
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/infra/telegram_audit_ops.py`
    - 承接 audit message / callback answer 等审计辅助链
  - 重写 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/infra/telegram_api.py`
    - 保留旧公开函数名与 import path
    - 真实转发到新模块
    - 保持旧 monkeypatch 点兼容，避免现有测试断线
  - 当前体量变化：
    - `tg_bot/infra/telegram_api.py`：`1054 -> 364` 行

## Test / Command Results（2026-03-24 PR-13）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_telegram_api_pr13.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_telegram_api_pr13.py tests/unit/test_telegram_api_pr5.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/infra/telegram_api.py tg_bot/infra/telegram_audit_ops.py tg_bot/infra/telegram_retry_ops.py tg_bot/infra/telegram_send_ops.py tg_bot/infra/telegram_media_ops.py tg_bot/infra/telegram_edit_ops.py tests/unit/test_telegram_api_pr13.py tests/unit/test_telegram_api_pr5.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check tg_bot/infra/telegram_api.py tg_bot/infra/telegram_audit_ops.py tg_bot/infra/telegram_retry_ops.py tg_bot/infra/telegram_send_ops.py tg_bot/infra/telegram_media_ops.py tg_bot/infra/telegram_edit_ops.py tests/unit/test_telegram_api_pr13.py tests/unit/test_telegram_api_pr5.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q tg_bot/infra/telegram_api.py tg_bot/infra/telegram_audit_ops.py tg_bot/infra/telegram_retry_ops.py tg_bot/infra/telegram_send_ops.py tg_bot/infra/telegram_media_ops.py tg_bot/infra/telegram_edit_ops.py tests/unit/test_telegram_api_pr13.py tests/unit/test_telegram_api_pr5.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/infra/telegram_api.py tg_bot/infra/telegram_audit_ops.py tg_bot/infra/telegram_retry_ops.py tg_bot/infra/telegram_send_ops.py tg_bot/infra/telegram_media_ops.py tg_bot/infra/telegram_edit_ops.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |

## Session: 2026-03-24（热点收缩 2.0 / PR-14）

### Phase 3: PR-14 CD2 / Cloud115 client 分层
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_storage_clients_pr14.py`
    - 先让 `cd2_transport / cd2_offline_flow / cd2_task_flow / cloud115_transport / cloud115_fs_flow / cloud115_file_ops` 缺失时红掉
    - 再锁定 facade -> exact-name module 的 live path
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cd2_transport.py`
    - 承接 `Cd2Client._connect(...)`
    - 承接 `Cd2Client._call_rpc(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cd2_offline_flow.py`
    - 承接 `add_offline(...)`
    - 承接 `_add_offline_cloudapi(...)`
    - 承接 `build_add_offline_out(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cd2_task_flow.py`
    - 承接 `_find_in_list(...)`
    - 承接 `_norm_task_info(...)`
    - 承接 `get_download_task(...)`
    - 承接 `_get_task_via_proto(...)`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cd2_client.py`
    - 保留旧 helper / 旧类 / 旧方法名
    - 旧实现改为薄转发
    - 当前体量变化：`1193 -> 423`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cloud115_transport.py`
    - 承接 `Cloud115Client._await_with_timeout(...)`
    - 承接 SDK request 包装
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cloud115_fs_flow.py`
    - 承接 `get_downpath(...)`
    - 承接 `list_downpath(...)`
    - 承接 `fs_list_folders(...)`
    - 承接 `list_child_folders(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cloud115_file_ops.py`
    - 承接 storage / quota
    - 承接 `move_files / delete_files / move_file / delete_file`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/cloud115/client.py`
    - 保留旧类 / 旧公开方法
    - 主实现全部下沉到 transport / fs / file_ops
    - 当前体量变化：`1066 -> 408`

## Test / Command Results（2026-03-24 PR-14）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_clients_pr14.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_clients_pr14.py tests/unit/test_cd2_client_task_match.py tests/unit/test_cloud115_alignment_pr3.py` | 20 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check integrations/cd2_client.py integrations/cd2_transport.py integrations/cd2_offline_flow.py integrations/cd2_task_flow.py integrations/cloud115/client.py integrations/cloud115_transport.py integrations/cloud115_fs_flow.py integrations/cloud115_file_ops.py tests/unit/test_storage_clients_pr14.py tests/unit/test_cd2_client_task_match.py tests/unit/test_cloud115_alignment_pr3.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check integrations/cd2_client.py integrations/cd2_transport.py integrations/cd2_offline_flow.py integrations/cd2_task_flow.py integrations/cloud115/client.py integrations/cloud115_transport.py integrations/cloud115_fs_flow.py integrations/cloud115_file_ops.py tests/unit/test_storage_clients_pr14.py tests/unit/test_cd2_client_task_match.py tests/unit/test_cloud115_alignment_pr3.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q integrations/cd2_client.py integrations/cd2_transport.py integrations/cd2_offline_flow.py integrations/cd2_task_flow.py integrations/cloud115/client.py integrations/cloud115_transport.py integrations/cloud115_fs_flow.py integrations/cloud115_file_ops.py tests/unit/test_storage_clients_pr14.py tests/unit/test_cd2_client_task_match.py tests/unit/test_cloud115_alignment_pr3.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths integrations/cd2_client.py integrations/cd2_transport.py integrations/cd2_offline_flow.py integrations/cd2_task_flow.py integrations/cloud115/client.py integrations/cloud115_transport.py integrations/cloud115_fs_flow.py integrations/cloud115_file_ops.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1107 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity` | Git 基线异常场景提示跳过大批量未跟踪文件，无新增问题 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | 0 blocked / 0 recorded | ✓ |

## Session: 2026-03-24（热点收缩 2.0 / PR-15）

### Phase 3: PR-15 dedup scanner 主流程切片
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_dedup_scanner_pr15.py`
    - 先让 `scanner_control / scanner_progress / scanner_collect / scanner_grouping / scanner_sources / scanner_finalize` 缺失时红掉
    - 再锁定 `MediaScanner` facade -> exact-name module 的 live path
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/services/scanner_finalize.py`
    - 承接 `run_scan(...)`
    - 承接 `get_results(...)`
    - 承接 `get_duplicate_groups(...)`
  - 接线 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/services/scanner.py`
    - 保留旧类 / 旧方法名 / 旧 import path
    - 旧实现全部改为薄委托
    - `MediaScanner` 只保留 facade 与共享 helper 暴露点
  - 校正 facade 委托细节：
    - async wrapper 改为关键字透传 `progress_callback`
    - `_update_incremental_state(...)` 与 `_run_scan(...)` 保留委托返回值，满足 live-path 红测
  - 兼容静态门禁：
    - `scanner.py` 对 `is_av_style / create_task_logged` 明确标注为给 sibling module 用的兼容再导出
    - `scanner_sources.py / scanner_finalize.py` 收紧 import 与长行，过 `ruff`

## Test / Command Results（2026-03-24 PR-15）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scanner_pr15.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_user_experience.py tests/property/test_scanner.py tests/unit/test_dedup_export_api.py` | 41 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check services/dedup/services/scanner.py services/dedup/services/scanner_control.py services/dedup/services/scanner_progress.py services/dedup/services/scanner_collect.py services/dedup/services/scanner_grouping.py services/dedup/services/scanner_sources.py services/dedup/services/scanner_finalize.py tests/unit/test_dedup_scanner_pr15.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check services/dedup/services/scanner.py services/dedup/services/scanner_control.py services/dedup/services/scanner_progress.py services/dedup/services/scanner_collect.py services/dedup/services/scanner_grouping.py services/dedup/services/scanner_sources.py services/dedup/services/scanner_finalize.py tests/unit/test_dedup_scanner_pr15.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q services/dedup/services/scanner.py services/dedup/services/scanner_control.py services/dedup/services/scanner_progress.py services/dedup/services/scanner_collect.py services/dedup/services/scanner_grouping.py services/dedup/services/scanner_sources.py services/dedup/services/scanner_finalize.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/dedup/services/scanner.py services/dedup/services/scanner_control.py services/dedup/services/scanner_progress.py services/dedup/services/scanner_collect.py services/dedup/services/scanner_grouping.py services/dedup/services/scanner_sources.py services/dedup/services/scanner_finalize.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1114 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity` | Git 基线异常场景提示跳过大批量未跟踪文件，无新增问题 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | 0 blocked / 0 recorded | ✓ |

## Session: 2026-03-23（Skills 优化版屎山修正计划接管）

### Phase 1: 基线接管与台账落地
- **Status:** complete
- Actions taken:
  - 读取并复核 skills：
    - `using-superpowers`
    - `executing-plans`
    - `planning-with-files`
    - `brainstorming`
    - `test-driven-development`
    - `using-git-worktrees`
  - 运行 planning session catchup：
    - 结果为 Codex 环境暂不支持原生 session 解析，按仓库现状人工接管
  - 核验当前执行环境：
    - 当前分支：`codex/nsfw-access`
    - 当前目录是链接 worktree，不是主仓库直接工作区
    - `git status` 几乎整仓 `??`，确认 Git diff/changed-only 逻辑不可靠
  - 读取现有 `task_plan.md / findings.md / progress.md`，确认仓库内已经有历史治理与 strict-alignment 成果
  - 为本轮“SubNotifyHub 屎山代码修正计划方案（Skills 优化版）”追加独立台账 section

## Test / Command Results（2026-03-23 起步核验）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1066 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| `python3 ~/.codex/skills/planning-with-files/scripts/session-catchup.py "$(pwd)"` | Codex 环境未实现 native session parsing，已改为人工接管 | ✓ |

### Phase 2: PR-0 工程护栏核验
- **Status:** complete
- Actions taken:
  - 审核 `.github/workflows/ci.yml`、`.pre-commit-config.yaml`、`docs/CI_LAYERED_STRATEGY.md`、`docs/EXCEPTION_HANDLING.md`、`docs/MODULE_STRUCTURE.md`
  - 确认 strict hotspot bundle 已在 CI / pre-commit / 文档中落地
  - 识别真实缺口：
    - 缺少独立治理台账文档
    - `docs/EXCEPTION_HANDLING.md` 未明确 Git 基线异常时应改用显式 `--paths` / strict hotspot
  - 先写失败契约测试，再补文档：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_governance_guardrails_contract.py`
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/GOVERNANCE_LEDGER.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/CI_LAYERED_STRATEGY.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/EXCEPTION_HANDLING.md`

### Phase 3: PR-1 兼容层内部退场
- **Status:** complete
- Actions taken:
  - 使用 `tools.migrate_imports --dirs ...` 对业务主干目录做 dry-run 盘点，结果为 `No import changes detected`
  - 运行兼容层契约测试，确认当前内部主干没有继续引入受控 deprecated import
  - 结论：PR-1 在当前主干上以“核验通过、无需额外代码迁移”收口

## Test / Command Results（2026-03-23 PR-0 / PR-1 收口）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_governance_guardrails_contract.py` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py tests/contract/test_import_path_equivalence.py tests/contract/test_bootstrap_module_independence.py tests/contract/test_config_deprecation_warnings.py` | 全绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1067 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths ...` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief --paths ...` | 0 blocked / 0 recorded | ✓ |

### Phase 5: PR-5 share callbacks route/respond 分层（进行中）
- **Status:** in_progress
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/callback_flow.py`
    - `route_pick_callback()`
    - `run_share_pick_commit_pipeline()`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/callback_response.py`
    - `respond_invalid_callback_data()`
    - `render_correction_choices()`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/callbacks.py`
    - `process_pick_callback()` 改为委托 route helper
    - `_share_pick_commit_job()` 改为委托 stage runner
    - invalid callback / correction render 改为委托 response helper
  - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_callbacks_pr2.py`
    - route helper live-path 测试
    - stage runner live-path 测试
    - invalid response helper live-path 测试
    - correction render helper live-path 测试

## Test / Command Results（2026-03-23 PR-5 当前切片）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py -k 'delegates_to_route_helper or delegates_to_stage_runner'` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py -k 'invalid_response_helper or correction_action_delegates_to_render_helper'` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py` | 11 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/share/callbacks.py tg_bot/features/share/callback_flow.py tg_bot/features/share/callback_response.py tests/unit/test_share_callbacks_pr2.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q tg_bot/features/share tests/unit/test_share_callbacks_pr2.py` | passed | ✓ |

### Phase 5: PR-5 share callbacks action-flow / command-flow（追加切片）
- **Status:** in_progress
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/callback_action_flow.py`
    - `run_cancel_action(...)`
    - `run_correction_action(...)`
    - `run_commit_action(...)`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/command_flow.py`
    - `run_map_command(...)`
    - `run_unbind_command(...)`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/callbacks.py`
    - `handle_cancel_action(...)` 改为委托 action-flow
    - `handle_correction_action(...)` 改为委托 action-flow
    - `handle_commit_action(...)` 改为委托 action-flow
    - `handle_cmd_map(...)` 改为委托 command-flow
    - `handle_cmd_unbind(...)` 改为委托 command-flow
  - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_callbacks_pr2.py`
    - action-flow live-path 委托断言
    - command-flow live-path 委托断言
  - 当前体量变化：
    - `tg_bot/features/share/callbacks.py`：`1124 -> 981` 行

## Test / Command Results（2026-03-23 PR-5 追加切片）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py -k 'delegates_to_action_flow'` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py -k 'delegates_to_command_flow'` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py` | 16 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/share/callbacks.py tg_bot/features/share/callback_action_flow.py tg_bot/features/share/callback_flow.py tg_bot/features/share/callback_response.py tg_bot/features/share/command_flow.py tests/unit/test_share_callbacks_pr2.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q tg_bot/features/share tests/unit/test_share_callbacks_pr2.py` | passed | ✓ |

### Phase 5: PR-7 tgbot info_json helper chain（追加切片）
- **Status:** in_progress
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/tgbot/usecases.py`
    - 新增 `load_tgbot_info_snapshot(...)`
    - 新增 `build_tgbot_info_response(...)`
    - `info_json(...)` 改为薄入口，统一走 `snapshot -> response` 链
  - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_notifier_pipeline_pr6.py`
    - `info_json` live-path helper 委托断言
    - 继续保留 `_success_response` effective 默认值回归测试

## Test / Command Results（2026-03-23 PR-7 追加切片）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py -k 'info_json_delegates_to_snapshot_helpers or success_response_json_uses_reloaded_effective_defaults or config_json_delegates_to_snapshot_helpers'` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check services/tgbot/usecases.py tests/unit/test_notifier_pipeline_pr6.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q services/tgbot/usecases.py tests/unit/test_notifier_pipeline_pr6.py` | passed | ✓ |

### Phase 5: PR-6 telegram send context snapshot（追加切片）
- **Status:** in_progress
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/telegram/telegram_notifier.py`
    - `build_send_chunks(...)` 现在会把 chunk 文本快照写入 `TelegramSendContext.chunks`
    - `resolve_send_image(...)` 现在会根据当前上下文写入 `TelegramSendContext.send_mode`
    - `finalize_send_metrics(...)` 增加 `send_mode / chunk_count` 观测字段
  - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_notifier_pipeline_pr6.py`
    - `build_send_chunks` 上下文快照断言
    - `resolve_send_image` send_mode/fallback_reason 断言

## Test / Command Results（2026-03-23 PR-6 追加切片）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py -k 'build_send_chunks_populates_context_snapshot or resolve_send_image_sets_send_mode_and_fallback_reason or telegram_send_delegates_to_new_helper_chain'` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py` | 21 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check notifier/mediahelp/format.py notifier/telegram/telegram_notifier.py notifier/worker.py services/tgbot/usecases.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q notifier/mediahelp/format.py notifier/telegram/telegram_notifier.py notifier/worker.py services/tgbot/usecases.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py` | passed | ✓ |

### Phase 5: PR-6 telegram image fetch state（追加切片）
- **Status:** in_progress
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/telegram/telegram_media.py`
    - `download_remote_image(...)` 现在会把 `url_norm / status_code / content_type / photo_bytes / photo / skip_reason` 真实写回 `TelegramImageFetchState`
  - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_notifier_helpers_pr6.py`
    - HTTP client 缺失时的 state 构造与 `skip_reason`
    - 成功下载时的 `status_code / photo_bytes / photo`
  - 额外复核：
    - `_success_response()` 默认值回归测试仍通过，确认用户反复贴的 review finding 当前是已修问题

## Test / Command Results（2026-03-23 PR-6 image state 切片）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_helpers_pr6.py -k 'download_remote_image'` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_helpers_pr6.py -k 'download_remote_image or build_mediahelp_notification_delegates_to_new_helper_chain'` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py` | 23 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check notifier/telegram/telegram_media.py tests/unit/test_notifier_helpers_pr6.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q notifier/telegram/telegram_media.py tests/unit/test_notifier_helpers_pr6.py` | passed | ✓ |

### Phase 5: 子计划 C 整体验收
- **Status:** complete
- Actions taken:
  - 复核 Cloud115 callback 薄路由现状：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/cloud115/callbacks.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/cloud115/callback_flows.py`
  - 运行子计划 C 聚合验证：
    - share callbacks
    - cloud115 alignment
    - notifier pipeline/helpers
    - notifier / tgbot property tests
    - strict hotspot modularity
    - swallowed exceptions 显式路径扫描

## Test / Command Results（2026-03-23 子计划 C 收口）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_cloud115_alignment_pr3.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py` | 44 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_notifier.py tests/property/test_tgbot_properties.py` | 23 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/share/callbacks.py tg_bot/features/share/callback_flow.py tg_bot/features/share/callback_response.py tg_bot/features/share/callback_action_flow.py tg_bot/features/share/command_flow.py tg_bot/features/cloud115/callbacks.py tg_bot/features/cloud115/callback_flows.py notifier/mediahelp/format.py notifier/telegram notifier/worker.py services/tgbot/usecases.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_cloud115_alignment_pr3.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py tests/property/test_notifier.py tests/property/test_tgbot_properties.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q tg_bot/features/share/callbacks.py tg_bot/features/share/callback_flow.py tg_bot/features/share/callback_response.py tg_bot/features/share/callback_action_flow.py tg_bot/features/share/command_flow.py tg_bot/features/cloud115/callbacks.py tg_bot/features/cloud115/callback_flows.py notifier/mediahelp/format.py notifier/telegram notifier/worker.py services/tgbot/usecases.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_cloud115_alignment_pr3.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_notifier_helpers_pr6.py tests/property/test_notifier.py tests/property/test_tgbot_properties.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/features/share/callbacks.py tg_bot/features/share/callback_flow.py tg_bot/features/share/callback_response.py tg_bot/features/share/callback_action_flow.py tg_bot/features/share/command_flow.py tg_bot/features/cloud115/callbacks.py tg_bot/features/cloud115/callback_flows.py notifier/mediahelp/format.py notifier/telegram notifier/worker.py services/tgbot/usecases.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief --paths tg_bot/features/share/callbacks.py tg_bot/features/cloud115/callbacks.py tg_bot/features/cloud115/callback_flows.py notifier/mediahelp/format.py notifier/telegram notifier/worker.py services/tgbot/usecases.py` | `0 blocked / 0 recorded` | ✓ |

# Progress Log

## Session: 2026-03-22（维护性治理 PR-3）

### Phase 4: 热点模块拆分（dashboard + crawler）
- **Status:** complete（PR-3 范围）
- Actions taken:
  - 拆分 `services/pages/view_models.py::build_dashboard_context`
    - 新增 4 个 loader：
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/pages/dashboard_recent_loader.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/pages/dashboard_watch_loader.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/pages/dashboard_discovery_loader.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/pages/dashboard_service_loader.py`
    - `build_dashboard_context` 改为薄 orchestrator，统一 `asyncio.gather` 收集 loader patch 并 merge 回 `DashboardContext`
  - 拆分 `services/crawler/usecases.py`
    - `status` 改为 helper 编排：
      - `load_crawler_config_snapshot`
      - `query_db_health`
      - `query_cd2_health`
      - `query_circuit_status`
      - `query_subscription_status`
      - `query_queue_status`
      - `build_status_response`
    - `items` 改为 helper 编排：
      - `parse_items_query`
      - `query_items_page`
      - `map_item_row`
      - `build_items_response`
  - 新增 targeted tests：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_dashboard_view_models_pr3.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_crawler_usecases_pr3.py`

## Test Results（维护性治理 PR-3）
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-3 targeted | `./.venv/bin/python -m pytest -q tests/unit/test_dashboard_view_models_pr3.py tests/unit/test_crawler_usecases_pr3.py` | 9 passed | ✓ |
| existing related unit | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_sqlite_endpoint_regressions.py` | 7 passed | ✓ |
| full unit sweep | `./.venv/bin/python -m pytest -q tests/unit` | 全绿 | ✓ |
| integration sweep | `./.venv/bin/python -m pytest -q tests/integration` | 2 passed | ✓ |
| lint | `./.venv/bin/ruff check ...` | passed | ✓ |
| format | `./.venv/bin/ruff format --check ...` | passed | ✓ |
| compile | `./.venv/bin/python -m compileall -q ...` | passed | ✓ |
| layering | `PYTHONPATH=. ./.venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| modularity | `MODULARITY_MAX_FUNC_LINES=200 MODULARITY_MAX_FILE_LINES=1500 MODULARITY_MAX_COMPLEXITY=12 PYTHONPATH=. ./.venv/bin/python -m tools.check_modularity` | passed（Git 基线异常场景下触发 skip 提示，无新增问题） | ✓ |

## Notes（维护性治理 PR-3）
- 目标函数长度已验证：
  - `build_dashboard_context = 56`
  - `status = 30`
  - `items = 52`
- 当前仍有仓库级 `datetime.utcnow()` deprecation warning，但不影响本轮 PR-3 行为与门禁结果，可留待后续统一清理。

## Session: 2026-03-22（维护性治理 PR-4）

### Phase 4: 热点模块拆分（admin config）
- **Status:** complete（PR-4 范围）
- Actions taken:
  - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/admin_config/usecases.py`
    - 新增 `AdminConfigSaveResult`
    - 新增 `build_unified_config()`
    - 新增 `save_unified_config(payload, *, app, user)`
    - 用 hook 注入方式接管 config build/save/reload/apply/rollback 编排
  - 瘦身 `/Users/dala/Desktop/项目/0322/SubNotifyHub/admin/routes_config.py`
    - 新增 `_build_admin_config_usecase()`
    - `admin_config_all` 改为委托 usecase
    - `save_admin_config` 改为 5 行薄路由，仅负责读 body + 调 service
  - 新增 targeted tests：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_admin_config_usecases_pr4.py`

## Test Results（维护性治理 PR-4）
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-4 targeted | `./.venv/bin/python -m pytest -q tests/unit/test_admin_config_usecases_pr4.py tests/unit/test_unified_config_api.py` | 14 passed | ✓ |
| lint | `./.venv/bin/ruff check ...` | passed | ✓ |
| format | `./.venv/bin/ruff format --check ...` | passed | ✓ |
| compile | `./.venv/bin/python -m compileall -q ...` | passed | ✓ |
| layering | `PYTHONPATH=. ./.venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| modularity | `MODULARITY_MAX_FUNC_LINES=200 MODULARITY_MAX_FILE_LINES=1500 MODULARITY_MAX_COMPLEXITY=12 PYTHONPATH=. ./.venv/bin/python -m tools.check_modularity` | passed（Git 基线异常场景下触发 skip 提示，无新增问题） | ✓ |
| full sweep | `./.venv/bin/python -m pytest -q tests/unit tests/integration` | 全绿 | ✓ |

## Notes（维护性治理 PR-4）
- `save_admin_config = 5` 行，已明显低于目标 `<= 60`
- route 不再持有配置保存/回滚业务流程，保存逻辑已由 `AdminConfigUsecase` 统一编排
- 当前仓库仍有 `datetime.utcnow()` deprecation warning，属于既有问题，和 PR-4 无关

## Session: 2026-03-15

### Phase 1: Requirements & Discovery
- **Status:** complete
- **Started:** 2026-03-15
- Actions taken:
  - Reviewed existing crawler plugins, config, planner, and meta flows
  - Confirmed x1080x base URL and fid
  - Drafted and refined x1080x design spec
- Files created/modified:
  - /Users/dala/Desktop/SubNotifyHub/docs/superpowers/specs/2026-03-15-x1080x-design.md

### Phase 2: Planning & Structure
- **Status:** complete
- Actions taken:
  - Created task_plan.md, findings.md, progress.md for planning-with-files
- Files created/modified:
  - /Users/dala/Desktop/SubNotifyHub/task_plan.md
  - /Users/dala/Desktop/SubNotifyHub/findings.md
  - /Users/dala/Desktop/SubNotifyHub/progress.md

### Phase 3: Implementation
- **Status:** in_progress
- Actions taken:
  - Added x1080x plugin with archiver-first magnet extraction and fallback
  - Wired x1080x into config, runtime/service context, planner, and UI meta
  - Added unit tests for archiver and fallback parsing
- Files created/modified:
  - /Users/dala/Desktop/SubNotifyHub/crawler/plugins/x1080x.py
  - /Users/dala/Desktop/SubNotifyHub/crawler/plugins/__init__.py
  - /Users/dala/Desktop/SubNotifyHub/crawler/config.py
  - /Users/dala/Desktop/SubNotifyHub/crawler/runtime.py
  - /Users/dala/Desktop/SubNotifyHub/crawler/service.py
  - /Users/dala/Desktop/SubNotifyHub/crawler/scheduler/planner.py
  - /Users/dala/Desktop/SubNotifyHub/services/crawler/usecases.py
  - /Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_x1080x_archiver_parse.py

## Test Results
| Test | Input | Expected | Actual | Status |
|------|-------|----------|--------|--------|
| unit: x1080x archiver parse | python3 -m pytest tests/unit/crawler/test_x1080x_archiver_parse.py | pass | collection error (dataclass slots) | ✗ |

## Error Log
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-15 | pytest: command not found | 1 | Switched to python -m pytest |
| 2026-03-15 | python: command not found | 2 | Switched to python3 -m pytest |
| 2026-03-15 | dataclass slots not supported (python3) | 3 | Skipped tests |

## 5-Question Reboot Check
| Question | Answer |
|----------|--------|
| Where am I? | Phase 3 |
| Where am I going? | Phase 4-5 |
| What's the goal? | Add x1080x end-to-end with archiver magnets |
| What have I learned? | See findings.md |
| What have I done? | See above |

---

## Session: 2026-03-15 (CF 访问链路统一化方案)

### Phase 1: 全量代码盘点
- **Status:** complete
- Actions taken:
  - 全量扫描与读取 anti-bot 相关代码：`crawler/fetchers/*`, `crawler/plugins/*`, `crawler/pipeline/run_job.py`, `crawler/service.py`, `crawler/runtime.py`
  - 读取管理端配置链路：`services/crawler/usecases.py`, `templates/pages/admin_crawler.html`, `static/js/crawler.js`
  - 读取核心契约测试：browser factory/profile/fetcher 合同测试，sehuatang/x1080x/t66y 相关测试
  - 识别到两处高优先级风险：跨 source 的 browser 会话泄漏风险、`x1080x_seed_cookies` 运行时配置可能被插件缓存吞掉
  - 记录统一化改造机会点与风险点到 findings.md
- Files created/modified:
  - /Users/dala/Desktop/SubNotifyHub/task_plan.md
  - /Users/dala/Desktop/SubNotifyHub/findings.md
  - /Users/dala/Desktop/SubNotifyHub/progress.md

### Phase 2: 落地方案设计
- **Status:** in_progress
- Next:
  - 输出可执行的分阶段实施方案（模块边界、文件级改动清单、测试与验收）

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-1 实施)

### Phase 3: 实施准备 / Phase 4: 渐进实施（PR-1）
- **Status:** complete（PR-1 范围）
- Actions taken:
  - 先写测试并验证失败（TDD 红灯）：
    - `test_ensure_browser_fetcher_for_ctx_closes_previous_fetcher_on_source_switch`
    - `test_get_plugins_rebuilds_cache_when_seed_cookies_changed`
  - 修复 `crawler/fetchers/browser_profiles.py`：
    - `existing_fetcher != None 且 current_profile is None` 时，创建新 fetcher 后显式关闭旧 fetcher；关闭失败时抛出明确异常并回收新 fetcher。
  - 修复 `crawler/plugins/__init__.py`：
    - `_cache_key` 新增 `x1080x_seed_cookies` 字段。
  - 新增测试文件：
    - `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_plugins_cache_key.py`
- Files created/modified:
  - `/Users/dala/Desktop/SubNotifyHub/crawler/fetchers/browser_profiles.py`
  - `/Users/dala/Desktop/SubNotifyHub/crawler/plugins/__init__.py`
  - `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_browser_profile_manager.py`
  - `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_plugins_cache_key.py`

## Test Results (PR-1)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-1 targeted | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_browser_profile_manager.py tests/unit/crawler/test_plugins_cache_key.py tests/unit/crawler/test_x1080x_seed_cookies.py` | 9 passed | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest -q tests/unit/crawler` | 49 passed, 1 failed (`test_fetch_html_browser_mode_warmup_retries_after_login_wall`) | ⚠︎ (unrelated existing failure, not in PR-1 touched path) |

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-2 实施)

### Phase 4: 渐进实施（PR-2）
- **Status:** complete（PR-2 范围）
- Actions taken:
  - 新增统一访问编排器：
    - `/Users/dala/Desktop/SubNotifyHub/crawler/fetchers/access_orchestrator.py`
    - 提供 `fetch_text_with_challenge_fallback` 和 `TextFetchOutcome`
  - 迁移 t66y：
    - `t66y._get_html` 改为调用编排器，保留既有回退语义
  - 新增测试：
    - `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_access_orchestrator.py`
    - 扩展 `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_t66y_timeout_kw.py`

## Test Results (PR-2)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-2 targeted | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_access_orchestrator.py tests/unit/crawler/test_t66y_timeout_kw.py tests/unit/crawler/test_browser_profile_manager.py tests/unit/crawler/test_plugins_cache_key.py` | 13 passed | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest -q tests/unit/crawler` | 54 passed, 1 failed (`test_fetch_html_browser_mode_warmup_retries_after_login_wall`) | ⚠︎ (已知现存失败，非 PR-2 改动路径) |

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-3 实施)

### Phase 4: 渐进实施（PR-3）
- **Status:** complete（PR-3 范围）
- Actions taken:
  - 扩展访问编排器：
    - `fetch_with_assessed_fallback_chain`
    - 统一多阶段链路回退与 `fallback_reason` 聚合
  - 迁移 `sehuatang`：
    - `mode=auto` 从手写分支迁移到编排器（`http->fs->browser`）
    - 保留原有降级日志与 blocker 评估逻辑
  - 修复 metadata 透传：
    - browser 热身重试标记 `warmup_retry` 写回最终 `meta`
  - 扩展测试：
    - `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_access_orchestrator.py` 新增多阶段链路测试

## Test Results (PR-3)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-3 targeted | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_access_orchestrator.py tests/unit/crawler/test_sehuatang_fetch_chain_logging.py tests/unit/crawler/test_sehuatang_discover_parse.py` | 14 passed | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest -q tests/unit/crawler` | 58 passed | ✓ |

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-4 实施)

### Phase 4: 渐进实施（PR-4）
- **Status:** complete（PR-4 范围）
- Actions taken:
  - 迁移 `x1080x._get_html`：
    - 从手写 `http->fs` 分支切到 `fetch_text_with_challenge_fallback`
  - 迁移 `x1080x._fetch_html`：
    - queue-aware 分支改为 `fetch_with_assessed_fallback_chain`
    - `browser` 队列：`browser->http`
    - `http` 队列：`http->browser`
  - 保持兼容：
    - 回退阶段空结果时，保留第一阶段非空 HTML
  - 新增测试：
    - `/Users/dala/Desktop/SubNotifyHub/tests/unit/crawler/test_x1080x_fetch_chain.py`

## Test Results (PR-4)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-4 targeted | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_access_orchestrator.py tests/unit/crawler/test_x1080x_fetch_chain.py tests/unit/crawler/test_x1080x_browser_bootstrap.py tests/unit/crawler/test_x1080x_archiver_parse.py tests/unit/crawler/test_x1080x_seed_cookies.py` | 17 passed | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest -q tests/unit/crawler` | 63 passed | ✓ |

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-5 实施)

### Phase 4: 渐进实施（PR-5）
- **Status:** complete（PR-5 范围）
- Actions taken:
  - 增强 `crawler/utils/circuit_breaker.py`：
    - `wait_if_open` 返回等待秒数
    - 新增 `snapshot(host)` 状态快照
    - 新增 `build_circuit_policy_from_ctx`
    - 新增 `get_global_circuit_breaker`
  - 增强 `crawler/fetchers/access_orchestrator.py`：
    - 两种编排函数接入 `circuit + host`
    - 自动执行 wait/record
    - 输出 `circuit_*` 观测字段
  - 插件接入：
    - `t66y`、`sehuatang(auto)`、`x1080x`
  - 扩展测试：
    - `test_access_orchestrator.py` 增加 circuit 行为测试

## Test Results (PR-5)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-5 targeted | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_access_orchestrator.py tests/unit/crawler/test_t66y_timeout_kw.py tests/unit/crawler/test_sehuatang_fetch_chain_logging.py tests/unit/crawler/test_x1080x_fetch_chain.py tests/unit/crawler/test_x1080x_browser_bootstrap.py tests/unit/crawler/test_x1080x_archiver_parse.py tests/unit/crawler/test_x1080x_seed_cookies.py` | 25 passed | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest -q tests/unit/crawler` | 65 passed | ✓ |

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-6 实施)

### Phase 4: 渐进实施（PR-6）
- **Status:** complete（PR-6 范围）
- Actions taken:
  - 配置模型扩展：
    - `crawler/config.py` 增加 `circuit_fail_threshold / circuit_cool_down_s / circuit_cool_down_jitter_s`
  - 运行时透传与热更新：
    - `crawler/runtime.py`、`crawler/service.py` 的 ctx 注入 `crawler_circuit_*`
- 插件重建条件扩展：
  - `crawler/plugins/__init__.py::_cache_key` 加入 `crawler_circuit_*`

---

## Session: 2026-03-22（项目维护性治理路线图）

### Phase 1: 现状盘点
- **Status:** complete
- Actions taken:
  - 统计目录规模与 Python 文件数量，确认项目约有 `1000` 个 Python 文件。
  - 统计超长文件、超长函数、`except Exception` 热点分布。
  - 抽查 `admin / services / application / tg_bot / integrations / domain / web_access` 关键入口与高风险模块。
  - 运行 `PYTHONPATH=. python3 -m tools.check_layering`，确认真实分层违规共 `27` 条。
- Files created/modified:
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/task_plan.md`
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/findings.md`
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/progress.md`

### Phase 2: 路线设计
- **Status:** complete
- Actions taken:
  - 形成“先止血、再拆热点、后修数据与文档”的三层治理策略。
  - 确认最高优先级热点：
    - `application/usecases/share_resolver/usecase.py::_resolve_tmdb_for_share`
    - `tg_bot/app/dispatcher.py::_process_update_inner`
    - `services/pages/view_models.py::build_dashboard_context`
    - `services/crawler/usecases.py::status / items`
    - `admin/routes_config.py::save_admin_config`
  - 确认 guardrails 需要升级为 CI 门禁，而不是只留作本地脚本。

## Test Results
| Check | Command | Actual | Status |
|------|---------|--------|--------|
| layering | `PYTHONPATH=. python3 -m tools.check_layering` | 27 violations | ⚠ |
| modularity | `PYTHONPATH=. python3 -m tools.check_modularity` | exited 0（对历史热点约束有限） | ✓ |

## Error Log
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-22 | `python: command not found` | 1 | 改用 `python3` |
| 2026-03-22 | `tools/check_layering.py` 直接运行找不到 `core` | 1 | 改为 `PYTHONPATH=. python3 -m tools.check_layering` |

## Session: 2026-03-22（项目维护性治理实施）

### Phase 3: 止血治理（PR-0）
- **Status:** complete
- Actions taken:
  - 为 `tools/check_layering.py` 增加 `--baseline` 基线比对能力，只对新增 violation 返回非零退出码。
  - 新增 `tools/baselines/check_layering.txt`，固化当前 `27` 条分层违规，作为“只许减不许增”的门禁基线。
  - 更新 `.github/workflows/ci.yml`：
    - `PYTHONPATH=. python -m tools.check_layering --baseline tools/baselines/check_layering.txt`
    - `PYTHONPATH=. python -m tools.check_modularity`
    - `PYTHONPATH=. python -m tools.scan_swallowed_exceptions --summary || true`
    - 固定 `check_modularity` 阈值：函数 `200` 行、文件 `1500` 行、复杂度 `12`
  - 在 `docs/EXCEPTION_HANDLING.md` 写入“仅边界层允许 `except Exception`”团队规则。
  - 新增单测：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/tools/test_check_layering.py`

### Phase 5: 结构修复与数据模型治理（PR-6 / AI Search 子项）
- **Status:** complete
- Actions taken:
  - 先补测试并验证红灯：
    - `record(..., session_id=...)` 新参数能力
    - 旧库 `summary_json.session_id` 到显式列的惰性回填
    - `get_by_session_id()` 命中超过 `500` 条之外的历史老记录

## Test Results（维护性治理）
| Check | Command | Actual | Status |
|------|---------|--------|--------|
| PR-0 unit | `./.venv/bin/python -m pytest -q tests/unit/tools/test_check_layering.py` | passed | ✓ |
| PR-0 layering gate | `PYTHONPATH=. ./.venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| PR-0 modularity gate | `MODULARITY_MAX_FUNC_LINES=200 MODULARITY_MAX_FILE_LINES=1500 MODULARITY_MAX_COMPLEXITY=12 PYTHONPATH=. ./.venv/bin/python -m tools.check_modularity` | passed | ✓ |
| PR-0 swallowed summary | `PYTHONPATH=. ./.venv/bin/python -m tools.scan_swallowed_exceptions --summary` | non-zero as expected（CI 非阻塞） | ✓ |

## Error Log（维护性治理补充）
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-22 | `python -m ruff` 找不到模块 | 1 | 改查 `ruff` 可执行路径 |
| 2026-03-22 | `./.venv/bin/ruff` 不存在 | 2 | 确认当前环境未安装 `ruff`，本轮无法执行该项检查 |
| 2026-03-22 | `crawler/service.py` 在应用启动路径触发 `SyntaxError: expected 'except' or 'finally' block` | 1 | 记录为仓库现存问题，未在本轮维护性重构范围内修复 |

## Session: 2026-03-22（PR-1 share_resolver 拆分）

### Phase 4: 热点模块拆分（PR-1）
- **Status:** complete
- Actions taken:
  - 新增内部状态模型：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/flow_types.py`
    - `ResolveShareCommand`
    - `ResolveShareState`
  - 新增流程模块：
    - `flow_prepare.py`
    - `flow_explicit.py`
    - `flow_candidates.py`
    - `flow_finalize.py`
  - 将 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/usecase.py` 重写为薄 orchestrator：
    - 初始化 `command/state`
    - 调 `prepare`
    - 按 explicit / non-explicit 分支进入对应 flow
    - 统一交给 `flow_finalize`
  - 保留 `usecase.py` 上的既有 monkeypatch 注入点：
    - `fetch_share_evidence`
    - `build_hint_pack`
    - `pre_resolve_from_names_and_caches`
    - `build_candidate_sets`
    - `decide_best_candidate`
    - `finalize`
  - 当前长度检查：
    - `_resolve_tmdb_for_share` 所在文件 `usecase.py` 为 `96` 行

## Test Results（PR-1 / PR-6 相关）
| Check | Command | Actual | Status |
|------|---------|--------|--------|
| PR-1 flow types red | `./.venv/bin/python -m pytest -q tests/unit/test_share_resolver_flow_types.py` | failed: `flow_types` 模块不存在 | ✓（预期红灯） |
| PR-1 targeted green | `./.venv/bin/python -m pytest -q tests/unit/test_share_resolver_flow_types.py tests/unit/test_share_resolver_e2e_external_id_lock.py tests/unit/test_decision_weak_single_logging_and_flags.py tests/unit/test_cache_hit_type_weak_mapping.py` | 5 passed | ✓ |
| layering gate | `PYTHONPATH=. ./.venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| modularity gate | `MODULARITY_MAX_FUNC_LINES=200 MODULARITY_MAX_FILE_LINES=1500 MODULARITY_MAX_COMPLEXITY=12 PYTHONPATH=. ./.venv/bin/python -m tools.check_modularity` | passed | ✓ |

## Session: 2026-03-22（PR-2 dispatcher 拆分 + ruff 安装）

### Phase 4: 热点模块拆分（PR-2）
- **Status:** complete（PR-2 范围）
- Actions taken:
  - 安装 `ruff` 到虚拟环境，当前版本：
    - `ruff 0.15.7`
  - 新增 Telegram dispatcher 内部模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/app/dispatch_callback.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/app/dispatch_message.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/app/dispatch_audit.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/app/dispatch_text_enrichment.py`
  - 将 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/app/dispatcher.py::_process_update_inner` 收缩为薄路由器：
    - 判断 update 类型
    - 构造统一 `UpdateContext`
    - 调 `process_callback_update(...)` 或 `process_message_update(...)`
  - 保留向后兼容入口：
    - `dispatcher._extract_inline_keyboard_urls` 仍存在，只是代理到新模块
  - 为兼容新版 `ruff`，更新：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/check_modularity.py`
    - 复杂度检查由 `--max-complexity` 改为 `--config lint.mccabe.max-complexity=<N>`
  - 新增 / 扩展 targeted tests：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_tg_dispatcher_pr2.py`

## Test Results（PR-2）
| Check | Command | Actual | Status |
|------|---------|--------|--------|
| PR-2 red | `./.venv/bin/python -m pytest -q tests/unit/test_tg_dispatcher_pr2.py` | 5 failed（模块不存在 / dispatcher 未分流） | ✓（预期红灯） |
| PR-2 targeted green | `./.venv/bin/python -m pytest -q tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py` | 12 passed | ✓ |
| ruff check | `./.venv/bin/ruff check tg_bot/app/dispatcher.py tg_bot/app/dispatch_callback.py tg_bot/app/dispatch_message.py tg_bot/app/dispatch_text_enrichment.py tg_bot/app/dispatch_audit.py tools/check_modularity.py tests/unit/test_tg_dispatcher_pr2.py` | passed | ✓ |
| ruff format | `./.venv/bin/ruff format --check tg_bot/app/dispatcher.py tg_bot/app/dispatch_callback.py tg_bot/app/dispatch_message.py tg_bot/app/dispatch_text_enrichment.py tg_bot/app/dispatch_audit.py tools/check_modularity.py tests/unit/test_tg_dispatcher_pr2.py` | passed | ✓ |

## Session: 2026-03-22（维护性治理收官）

### Phase 6: 验证与交付
- **Status:** complete
- Actions taken:
  - 清理仓库 Python 代码中的 `datetime.utcnow()` 用法，统一改为项目内 UTC helper 或等价的 timezone-aware 写法：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/usecases.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dashboard/usecases.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/emby/client.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/crawler/delivery_notify.py`
  - 改善 `tools/check_modularity.py` 的本地脏工作区体验：
    - 新增 `MODULARITY_INCLUDE_UNTRACKED=1` 显式开关
    - 当 Git 基线疑似异常时，开发者可强制纳入未跟踪 Python 文件做 modularity 检查
  - 收口维护性治理计划文档状态：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/task_plan.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/progress.md`
  - 新增回归测试：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_no_datetime_utcnow.py`
    - 扩展 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/tools/test_check_modularity.py`

## Test Results（维护性治理收官）
| Check | Command | Actual | Status |
|------|---------|--------|--------|
| datetime cleanup red | `PYTHONPATH=. ./.venv/bin/python -m pytest -q tests/unit/test_no_datetime_utcnow.py` | failed: 命中 6 处 `datetime.utcnow()` | ✓（预期红灯） |
| datetime + modularity targeted | `PYTHONPATH=. ./.venv/bin/python -m pytest -q tests/unit/test_no_datetime_utcnow.py tests/unit/tools/test_check_modularity.py` | passed | ✓ |
| unit sweep | `PYTHONPATH=. ./.venv/bin/python -m pytest -q tests/unit` | 全绿 | ✓ |
| integration sweep | `PYTHONPATH=. ./.venv/bin/python -m pytest -q tests/integration` | 3 passed | ✓ |
| layering gate | `PYTHONPATH=. ./.venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| swallowed exception gate | `PYTHONPATH=. ./.venv/bin/python -m tools.scan_swallowed_exceptions --changed-only --brief` | 0 issues | ✓ |
| modularity gate | `MODULARITY_MAX_FUNC_LINES=200 MODULARITY_MAX_FILE_LINES=1500 MODULARITY_MAX_COMPLEXITY=12 PYTHONPATH=. ./.venv/bin/python -m tools.check_modularity` | passed（Git 基线异常场景输出提示，无新增问题） | ✓ |
| ruff check | `./.venv/bin/python -m ruff check ...` | passed | ✓ |
| ruff format | `./.venv/bin/python -m ruff format --check ...` | passed | ✓ |
| compile | `./.venv/bin/python -m compileall -q ...` | passed | ✓ |
| compile | `./.venv/bin/python -m compileall -q tg_bot/app tools/check_modularity.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py` | passed | ✓ |
| layering gate | `PYTHONPATH=. ./.venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |

## Error Log（PR-2 / ruff）
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-22 | 安装最新版 `ruff` 后，`tools.check_modularity` 因 `--max-complexity` 参数失效 | 1 | 改 `tools/check_modularity.py`，使用 `--config lint.mccabe.max-complexity=<N>` 兼容新版 CLI |
| 2026-03-22 | 本地 `check_modularity` 在 fallback 模式命中仓库现存复杂度热点 `notifier/service/dispatch.py::register_plugin_parsers_and_handlers` | 1 | 记录为历史债，非 PR-2 新引入问题；当前工作区 diff 状态导致本地验证无法只看本次改动文件 |
| 2026-03-22 | `tools/check_modularity.py` 直接运行找不到 `core` | 1 | 改为 `PYTHONPATH=. python3 -m tools.check_modularity` |
  - 管理端配置接线：
    - `services/crawler/usecases.py::_default_config_from_env` 返回 `crawler.circuit_*`
    - `templates/pages/admin_crawler.html` 增加熔断 3 参数输入
    - `static/js/crawler.js` 支持熔断配置加载/保存
  - 管理端观测增强：
    - `crawler/utils/circuit_breaker.py` 增加全局 breaker 状态快照接口
    - `services/crawler/usecases.py::status` 返回 `circuit.config/stats/hosts`
    - 页面状态卡展示 `CF 熔断` 与 Top host 摘要
  - 测试补充：
    - `test_crawler_config_browser_profile.py` 增加熔断配置读取断言
    - `test_plugins_cache_key.py` 增加熔断策略变化触发插件重建断言

## Test Results (PR-6)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| PR-6 targeted | `./.venv/bin/python -m pytest -q tests/unit/crawler/test_crawler_config_browser_profile.py tests/unit/crawler/test_plugins_cache_key.py tests/unit/crawler/test_access_orchestrator.py tests/unit/crawler/test_x1080x_fetch_chain.py tests/unit/crawler/test_sehuatang_fetch_chain_logging.py tests/unit/crawler/test_t66y_timeout_kw.py` | 27 passed | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest tests/unit/crawler --maxfail=1` | 67 passed | ✓ |

---

## Session: 2026-03-15 (CF 访问链路统一化 PR-7 实施)

### Phase 4: 渐进实施（PR-7）
- **Status:** complete（PR-7 范围）
- Actions taken:
  - 后端状态聚合增强：
    - `services/crawler/usecases.py::status` 新增 `subs` 与 `queue` 数据块
    - 统计来源：`crawler_subscriptions / crawler_subscription_scans / crawler_jobs / crawler_delivery_tasks`
  - 通用表检查方法：
    - 新增 `CrawlerAdminUsecase._table_exists(...)`
    - `CrawlerAdminUsecase._delivery_tasks_table_exists` 复用该方法
  - 前端状态卡接线：
    - `static/js/crawler.js::updateStatusPanel` 渲染 `stSubs/stQueue`
    - 池/表未就绪场景展示“未就绪”，避免误导为 0

## Test Results (PR-7)
| Test | Command | Actual | Status |
|------|---------|--------|--------|
| python syntax | `./.venv/bin/python -m py_compile services/crawler/usecases.py` | pass | ✓ |
| js syntax | `node --check static/js/crawler.js` | pass | ✓ |
| crawler unit sweep | `./.venv/bin/python -m pytest tests/unit/crawler --maxfail=1` | 67 passed | ✓ |

## Error Log (PR-7)
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-15 | `py_compile` 误传 JS 文件导致 SyntaxError | 1 | 改为仅编译 Python 文件，复测通过 |

---

## Session: 2026-03-23（Top 10 Skills 榜单适配度筛选）

### Phase 1: 项目与榜单映射
- **Status:** complete
- Actions taken:
  - 读取项目根目录结构，确认仓库为大体量 `Python/FastAPI/crawler/tg_bot` 多模块工程。
  - 读取 `pyproject.toml` 与关键目录，确认核心栈为 `Python 3.12 / FastAPI / Pydantic / httpx / pytest`。
  - 结合帖子前 10 项与当前已安装技能，筛查适配度、重叠度与安装收益。

### Phase 2: 适配度评估
- **Status:** complete
- Conclusion:
  - 强适配：`Superpowers`、`Planning with Files`、`Context Engineering Skills`
  - 中等适配：`Anthropic Official Skills`、`Awesome Agent Skills`、`MiniMax Skills`
  - 低适配：`Composio Skills`
  - 不建议当前项目引入：`SuperClaude Framework`、`Vercel Agent Skills`、`Antfu Skills`

## Verification
| Check | Method | Actual | Status |
|------|--------|--------|--------|
| 项目栈识别 | 读取目录结构、`pyproject.toml`、关键模块引用 | 确认是 `Python/FastAPI/crawler/tg_bot` 大仓 | ✓ |
| 技能匹配 | 对照帖子前 10 项的定位与当前项目需求 | 得出按项目适配度重排结果 | ✓ |

## Session: 2026-03-23（子计划 D：PR-8 + PR-9 收口）

### Phase 6: 子计划 D 收口
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_dedup_scan_store_pr8.py`
    - 锁定旧库自动补列并回填
    - 锁定 schema migration 幂等
    - 锁定 `get_stats / get_cleanable_results` 不再扫 `summary_json`
    - 锁定 `save()` 会把显式列一并写入
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/stores/scan_store.py`
    - 建表新增 `duplicate_groups / reclaimable_size`
    - 初始化时执行幂等补列
    - 旧库从 `summary_json` 自动回填显式列
    - `get_stats / get_cleanable_results` 改走显式列
    - 新增 cleanup filter 组合索引
  - 更新文档：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/GOVERNANCE_LEDGER.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/MODULE_STRUCTURE.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/CI_LAYERED_STRATEGY.md`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_governance_phase_d_contract.py`
    - 锁定 Phase D 文档与治理规则同步
  - 复核 dead code / compat 台账：
    - `crawler/plugins/_template.py` 归类为 `keep`
    - `crawler/plugins/__pycache__/sehua.cpython-312.pyc` 归类为 `dead-candidate`，本轮只记台账不硬删

## Test / Command Results（2026-03-23 子计划 D）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scan_store_pr8.py` | 4 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scan_store_pr8.py tests/contract/test_governance_phase_d_contract.py` | 7 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_scan_store.py tests/property/test_user_experience.py` | 11 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_scan_store_pr8.py tests/contract/test_governance_phase_d_contract.py tests/property/test_scan_store.py tests/property/test_user_experience.py` | 14 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1073 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity` | Git 基线异常场景提示 skip untracked scan，无新增问题 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/features/cloud115 douban_hotlist crawler/config.py crawler/pipeline/run_job.py crawler/service.py crawler/subscriptions/loop.py api/webhook.py core/middleware/response_envelope.py application/usecases/share_resolver integrations/share115 notifier/mediahelp/format.py notifier/notifiers/aggregator.py notifier/telegram notifier/worker.py services/tgbot/usecases.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | 0 blocked / 0 recorded | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief --paths services/dedup/stores/scan_store.py services/dedup/api/history.py tests/unit/test_dedup_scan_store_pr8.py tests/contract/test_governance_phase_d_contract.py` | 0 blocked / 0 recorded | ✓ |

## Error Log（2026-03-23 子计划 D）
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-23 | `tests/contract/test_governance_phase_d_contract.py` 初版触发 `ruff I001` | 1 | 去掉多余 future import 并收紧 import block 空行，复检通过 |
| 2026-03-23 | `ruff format --check .` 首轮提示 `scan_store.py` 需格式化 | 1 | 运行 `ruff format services/dedup/stores/scan_store.py` 后复检通过 |

## Session: 2026-03-24（热点收缩 2.0 / PR-16）

### Phase 3: PR-16 share_resolver 真热点继续拆
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
    - 先让 `pre_resolve_support / flow_candidate_helpers / hints_parts / tmdb_lookup_parts / candidate_merge_parts` 缺失时红掉
    - 再锁定旧 facade/live path 真实委托到新模块
  - 新增 share_resolver 承接模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/flow_candidate_helpers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/tmdb_lookup_parts.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/candidate_merge_parts.py`
  - 薄化旧入口：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/flow_candidates.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_core.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/tmdb_lookup_flow.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/candidate_merge.py`
  - 修复 PR-16 收尾回归里暴露的两类问题：
    - `hints_parts._get_tmdb_matcher()` 在 `tmdb_lookup.tmdb()` 和 `tmdb_factory()` 都不可用时，改为带日志地降级到本地轻量 matcher，避免 hint pack 在无 bootstrap registry 的测试环境直接炸掉
    - `tests/property/test_pre_resolve_properties.py` 中顶层测试函数误带 `self`，改为正常 hypothesis 用法
  - 兼容细节回补：
    - `hints_core.py` 继续导出 `clean_hints`，避免 `hints_pack_flow` 旧导入路径断线
    - 清理薄化后残留的 unused imports，保证 `ruff` 与后续 PR review 噪音可控
  - 体量结果（当前阶段热点主文件）：
    - `pre_resolve.py`: `694`
    - `flow_candidates.py`: `12`
    - `hints/hints_core.py`: `121`
    - `tmdb_lookup_flow.py`: `39`
    - `candidate_merge.py`: `195`

## Test / Command Results（2026-03-24 PR-16）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_clean_title_extract_forwarded.py tests/unit/test_single_video_evidence_level.py tests/unit/test_hint_text_raw_and_tv_hint.py` | 6 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_pre_resolve_properties.py` | 11 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_share_resolver_flow_types.py tests/unit/test_share_resolver_e2e_external_id_lock.py tests/unit/test_force_mt_keeps_locked_candidate.py tests/unit/test_external_id_lock_short_circuit.py tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py tests/unit/test_decision_weak_single_logging_and_flags.py tests/unit/test_clean_title_extract_forwarded.py tests/unit/test_single_video_evidence_level.py tests/unit/test_dts51_season_and_force_mt.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/property/test_pre_resolve_properties.py tests/property/test_candidate_merge_properties.py` | 43 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/... tests/unit/test_share_resolver_hotspots_pr16.py tests/property/test_pre_resolve_properties.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q application/usecases/share_resolver tests/unit/test_share_resolver_hotspots_pr16.py tests/property/test_pre_resolve_properties.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths application/usecases/share_resolver application/usecases/share_resolver/hints` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | 0 blocked / 0 recorded | ✓ |

## Error Log（2026-03-24 PR-16）
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-24 | `hints_parts._get_tmdb_matcher()` 在无 bootstrap registry 的测试环境里走到假 fallback，再次抛 `ConfigurationError` | 1 | 改为 `legacy tmdb -> tmdb_factory -> 本地轻量 matcher` 三段降级，并补日志，回归通过 |
| 2026-03-24 | `tests/property/test_pre_resolve_properties.py` 因顶层测试函数错误声明 `self` 触发 `fixture 'self' not found` | 1 | 去掉顶层 `self` 形参，property 测试恢复 |
| 2026-03-24 | 收尾清理时误删 `hints_core.clean_hints` 兼容导出，导致 `hints_pack_flow` ImportError | 1 | 恢复兼容导出并用 `__all__` 锁住，整组回归通过 |

## Session: 2026-03-24（热点收缩 2.0 / PR-17 第一段）

### Phase 3: PR-17 hotlist / notifier 残余热点收口（进行中）
- **Status:** in_progress
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_residual_hotspots_pr17.py`
    - 先让 `parser_subject_ops / parser_hotlist_ops / worker_enqueue_flow / worker_runtime_flow` 缺失时红掉
    - 再锁定 `douban_hotlist.parser` 与 `notifier.worker` 的旧入口真实委托到新模块
  - 新增 notifier 承接模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/worker_enqueue_flow.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/worker_runtime_flow.py`
  - 新增 hotlist parser 承接模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/parser_subject_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/parser_hotlist_ops.py`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/worker.py`
    - `enqueue / persist_queue_entry / finalize_enqueue_result`
    - `load_next_envelope / process_envelope / handle_retry_or_deadletter / acknowledge_envelope / _run_loop`
    - 改为薄 facade，真实委托到 `worker_enqueue_flow / worker_runtime_flow`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/parser.py`
    - 文件降为纯 facade + compat helper re-export
    - 保留 `parser_extract` 依赖的 `_extract_hotlist_title_from_html / _parse_hotlist_items_from_next_data / _parse_hotlist_items_from_html / _extract_api_title / _iter_api_raw_items / _map_api_hotlist_item`
  - 当前体量结果：
    - `douban_hotlist/parser.py`: `833 -> 84`
    - `notifier/worker.py`: `769 -> 704`

## Test / Command Results（2026-03-24 PR-17 第一段）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_residual_hotspots_pr17.py` | 先红后绿 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_residual_hotspots_pr17.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_worker_enqueue_result.py tests/unit/test_hotlist_pr4.py` | 34 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check notifier/worker.py notifier/worker_enqueue_flow.py notifier/worker_runtime_flow.py douban_hotlist/parser.py douban_hotlist/parser_subject_ops.py douban_hotlist/parser_hotlist_ops.py tests/unit/test_residual_hotspots_pr17.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q notifier/worker.py notifier/worker_enqueue_flow.py notifier/worker_runtime_flow.py douban_hotlist/parser.py douban_hotlist/parser_subject_ops.py douban_hotlist/parser_hotlist_ops.py tests/unit/test_residual_hotspots_pr17.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths notifier/worker.py notifier/worker_enqueue_flow.py notifier/worker_runtime_flow.py douban_hotlist/parser.py douban_hotlist/parser_subject_ops.py douban_hotlist/parser_hotlist_ops.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | 0 blocked / 0 recorded | ✓ |

## Error Log（2026-03-24 PR-17 第一段）
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-24 | 新拆出的 parser 模块首轮触发多条 `ruff E501` | 1 | 收紧长日志字符串的分行拼接后复检通过 |

## Session: 2026-03-24（热点收缩 2.0 / PR-17 最终收口）

### Phase 3: PR-17 hotlist / share115 / notifier 残余热点收口（完成）
- **Status:** complete
- Actions taken:
  - 继续薄化 hotlist 剩余大文件：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/store.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/resolver.py`
  - 新增 hotlist 承接模块：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/store_shared.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/store_subscription_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/store_ignore_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/store_seen_auto_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/store_snapshot_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/resolver_context_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/resolver_tmdb_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/douban_hotlist/resolver_subscription_ops.py`
  - 拆开 Emby 封面补全链路：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/service/enrich_covers.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/service/enrich_covers_shared.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/service/enrich_covers_local_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/service/enrich_covers_remote_ops.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/service/enrich_covers_probe_ops.py`
  - `share115` 兼容 facade 进一步变薄：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/share115/share115_resolve.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/integrations/share115/share115_resolve_helpers.py`
    - 恢复 `get_kv_store_async` compat patch 点，避免旧 monkeypatch 测试断线
  - 体量结果：
    - `douban_hotlist/store.py`: `966 -> 158`
    - `douban_hotlist/resolver.py`: `940 -> 317`
    - `notifier/service/enrich_covers.py`: `777 -> 276`
    - `integrations/share115/share115_resolve.py`: `1011 -> 40`

## Test / Command Results（2026-03-24 PR-17 最终收口）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_residual_hotspots_pr17.py tests/unit/test_hotlist_pr4.py tests/unit/test_hotlist_list_degrade.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_emby_backdrop_images_probe.py tests/unit/test_share115_resolve_contract.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check douban_hotlist/store.py douban_hotlist/store_shared.py douban_hotlist/store_subscription_ops.py douban_hotlist/store_ignore_ops.py douban_hotlist/store_seen_auto_ops.py douban_hotlist/store_snapshot_ops.py douban_hotlist/resolver.py douban_hotlist/resolver_context_ops.py douban_hotlist/resolver_tmdb_ops.py douban_hotlist/resolver_subscription_ops.py notifier/service/enrich_covers.py notifier/service/enrich_covers_shared.py notifier/service/enrich_covers_local_ops.py notifier/service/enrich_covers_remote_ops.py notifier/service/enrich_covers_probe_ops.py integrations/share115/share115_resolve.py integrations/share115/share115_resolve_helpers.py tests/unit/test_residual_hotspots_pr17.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q douban_hotlist notifier/service integrations/share115 tests/unit/test_residual_hotspots_pr17.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths douban_hotlist notifier/service/enrich_covers.py notifier/service/enrich_covers_shared.py notifier/service/enrich_covers_local_ops.py notifier/service/enrich_covers_remote_ops.py notifier/service/enrich_covers_probe_ops.py integrations/share115/share115_resolve.py integrations/share115/share115_resolve_helpers.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | `0 blocked / 0 recorded` | ✓ |

## Session: 2026-03-24（热点收缩 2.0 / PR-18 Guardrails 2.0）

### Phase 3: PR-18 guardrail 2.0 锁门
- **Status:** complete
- Actions taken:
  - 继续瘦身 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/usecases.py`
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/status_query_handlers.py`
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/services/crawler/item_query_handlers.py`
    - 旧 helper 导出保留为薄包装，避免 `test_crawler_usecases_pr3.py` 与管理端旧入口断线
    - 行数结果：`1365 -> 1061`
  - 更新 guardrail 锁门载体：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/GOVERNANCE_LEDGER.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/CI_LAYERED_STRATEGY.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/.pre-commit-config.yaml`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/.github/workflows/ci.yml`
  - strict hotspot bundle 新增：
    - `services/crawler/usecases.py`
    - `crawler/service_loops.py`
    - `tg_bot/features/hdhive/action_discovery.py`
    - `tg_bot/infra/telegram_api.py`
    - `services/dedup/services/scanner.py`
    - `integrations/cd2_client.py`
    - `integrations/cloud115/client.py`
  - 新增契约测试：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_hotspot_guardrails_phase2_contract.py`
  - 扩充 PR gate contract step：
    - `tests/contract/test_plan3_alignment_contract.py`
    - `tests/contract/test_governance_guardrails_contract.py`
    - `tests/contract/test_governance_phase_d_contract.py`
    - `tests/contract/test_hotspot_guardrails_phase2_contract.py`

## Test / Command Results（2026-03-24 PR-18）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/unit/test_crawler_service_stage_flow_pr11.py tests/unit/test_hdhive_action_discovery_pr12.py tests/unit/test_telegram_api_pr13.py tests/unit/test_storage_clients_pr14.py tests/unit/test_dedup_scan_store_pr8.py tests/contract/test_plan3_alignment_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_governance_phase_d_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py` | passed（100%） | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .` | `1141 files already formatted` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | `check_layering: OK` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity` | Git 基线异常场景提示跳过大批量未跟踪文件 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/features/cloud115 douban_hotlist crawler/config.py services/crawler/usecases.py crawler/pipeline/run_job.py crawler/service_loops.py crawler/service.py crawler/subscriptions/loop.py tg_bot/features/hdhive/action_discovery.py tg_bot/infra/telegram_api.py services/dedup/services/scanner.py integrations/cd2_client.py integrations/cloud115/client.py api/webhook.py core/middleware/response_envelope.py application/usecases/share_resolver integrations/share115 notifier/mediahelp/format.py notifier/notifiers/aggregator.py notifier/telegram notifier/worker.py services/tgbot/usecases.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --changed-only --brief` | `0 blocked / 0 recorded` | ✓ |

## Error Log（2026-03-24 PR-18）
| Timestamp | Error | Attempt | Resolution |
|-----------|-------|---------|------------|
| 2026-03-24 | `tools.check_modularity --paths services/crawler/usecases.py ...` 初版仍因 `usecases.py` 超 `1200` 行和 `query_queue_status/query_items_page` 复杂度超限而失败 | 1 | 新增 `status_query_handlers.py` / `item_query_handlers.py`，把旧导出改为薄包装，`usecases.py` 压到 `1061` 行后复检通过 |
| 2026-03-24 | `ruff format --check .` 因 `hints_parts.py`、`parser_subject_ops.py`、`services/crawler/usecases.py` 格式不一致而失败 | 1 | 运行 `ruff format` 统一格式后，重新执行全套验证通过 |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-284 ~ PR-289 台账同步）

### Phase 1: share_resolver 内部 canonical cutover 现状复核
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/usecase.py`
    - 已直接依赖 canonical owner：
      - `pre_resolve.py`
      - `tmdb_candidate_flow.py`
      - `hints/hints_core.py`
      - `decision_rules.py`
      - `flow_candidate_helpers.py`
      - `snapshot_scan_flow.py`
    - 已不再通过 `tmdb_lookup / hints / decide / flow_candidates / snapshot` 这些 compat facade 取主编排入口
  - 复核 snapshot 链当前边界：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot_support.py` 已承接缓存、锁、扫描与结果 builder helper 真身
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot_scan_flow.py` 已直连 `snapshot_support`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot.py` 已退为 compat facade + helper re-export
  - 复核 hints 链当前边界：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_support.py` 已承接 hint helper 真身
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_core.py` 已直连 `hints_support`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py` 已恢复为 compat facade，不再承担 helper owner 职责
  - 更新台账文档：
    - `/tmp/progress_replay_root/Users/dala/Desktop/项目/0322/SubNotifyHub/progress.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/findings.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-25-compatibility-debt-pr-e.md`
  - 记录下一刀候选：
    - `hints_support.py` 仍兼具 helper owner 与 `build_hint_pack(...)` compat 入口
    - `decision_rules.py` 仍保留对 `decide.py` 的 runtime fallback 回看
    - `integration.py` 仍是 deprecated 但带真实实现的厚 compat 模块

## Test / Command Results（2026-03-30 CD-011 台账同步）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_usecase_direct_hint_core_pr284.py tests/unit/test_share_resolver_usecase_direct_decision_rules_pr285.py tests/unit/test_share_resolver_usecase_direct_flow_candidate_helpers_pr286.py tests/unit/test_share_resolver_usecase_direct_snapshot_scan_flow_pr287.py tests/unit/test_share_resolver_snapshot_scan_flow_direct_support_pr288.py tests/unit/test_hints_core_direct_support_pr289.py tests/unit/test_hints_core_direct_submodules_pr174.py tests/unit/test_hints_parts_direct_submodules_pr177.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k "helper_modules_exist or hints_core or hints_parts or hints_pack_flow_build_hint_pack_payload_delegates_to_shared_impl"` | 5 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/usecase.py application/usecases/share_resolver/snapshot.py application/usecases/share_resolver/snapshot_support.py application/usecases/share_resolver/snapshot_scan_flow.py application/usecases/share_resolver/hints/hints_core.py application/usecases/share_resolver/hints/hints_parts.py application/usecases/share_resolver/hints/hints_support.py tests/unit/test_share_resolver_usecase_direct_hint_core_pr284.py tests/unit/test_share_resolver_usecase_direct_decision_rules_pr285.py tests/unit/test_share_resolver_usecase_direct_flow_candidate_helpers_pr286.py tests/unit/test_share_resolver_usecase_direct_snapshot_scan_flow_pr287.py tests/unit/test_share_resolver_snapshot_scan_flow_direct_support_pr288.py tests/unit/test_hints_core_direct_support_pr289.py tests/unit/test_hints_core_direct_submodules_pr174.py tests/unit/test_hints_parts_direct_submodules_pr177.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-290 decision_rules tmdb matcher 收口）

### Phase 1: decision_rules 对 decide runtime fallback 收口
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/decision_rules.py`
    - `_tmdb_matcher()` 原先仍保留 `ports_access.tmdb()` 失败后回看 `decide.tmdb()` 的 runtime fallback
    - 这属于 canonical owner 继续认 compat facade 的后门，不符合 `CD-011` 当前主线口径
  - 先按 TDD 翻测试口径：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py`
      - `ports_access` 失败时不再允许 fallback 到 `decide.tmdb()`
      - 新增源码断言：`decision_rules.py` 只能保留 `ports_access` runtime import，不得再 import `decide`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_decide_decision_rules_direct_submodules_pr178.py`
      - 同步把源码断言翻成 `decision_rules` 不得再保留 `decide` runtime import
      - 测试命名收口到“不命中 decide alias”口径
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 热点断言同步为 `decision_rules` 不得再出现 `import_module("application.usecases.share_resolver.decide")`
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/decision_rules.py`
      - 删除 `_decide_module()`
      - `_tmdb_matcher()` 改成只认 canonical `ports_access.tmdb()`
  - 更新下一刀候选：
    - `decision_rules.py` 的 runtime fallback 候选已收口，不再列为待办
    - 当前更像样的剩余候选是 `hints_support.py` mixed owner/facade 与 `integration.py` 厚 compat 真身

## Test / Command Results（2026-03-30 CD-011 PR-290）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py` | 红测按预期暴露 fallback / 源码残留 decide import | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k decide_and_decision_rules_wrappers_use_runtime_module_delegate` | 红测按预期暴露源码仍保留 decide import | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_usecase_direct_decision_rules_pr285.py tests/unit/test_share_resolver_hotspots_pr16.py -k 'decide_and_decision_rules_wrappers_use_runtime_module_delegate or decision_rules'` | 14 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/decision_rules.py tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-291 hints_support helper owner 收口）

### Phase 1: hints_support 从 mixed owner/facade 退回纯 helper owner
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_support.py`
    - 该模块既承接 `_build_hint_pack_impl(...)` helper 真身
    - 又额外挂着 `build_hint_pack(...) -> hints_pack_flow` compat 入口
    - 结构上属于 support 模块继续兼任 facade
  - 先按 TDD 新增与翻新测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_hints_support_helper_owner_pr291.py`
      - 锁死 `hints_support` 不再暴露 `build_hint_pack(...)`
      - 锁死源码不得再 import `hints_pack_flow`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `hints_support.py` 只保留 helper owner 口径
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_support.py`
      - 删除 `_hints_pack_flow_module()`
      - 删除 `build_hint_pack(...)` compat 入口
      - 模块说明改回 canonical helper owner 口径
  - 更新下一刀候选：
    - `hints_support.py` mixed owner/facade 候选已收口
    - 当前更大的 compat 垃圾点优先剩 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`

## Test / Command Results（2026-03-30 CD-011 PR-291）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_support_helper_owner_pr291.py` | 红测按预期暴露 `build_hint_pack(...)` 与 `hints_pack_flow` 残留 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k hints_support_stays_helper_owner_without_facade_entry` | 红测按预期暴露源码仍残留 facade 入口 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_support_helper_owner_pr291.py tests/unit/test_clean_title_extract_forwarded.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_single_video_evidence_level.py` | 8 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_core_direct_support_pr289.py tests/unit/test_hints_core_direct_submodules_pr174.py tests/unit/test_hints_parts_direct_submodules_pr177.py tests/unit/test_share_resolver_hotspots_pr16.py -k 'hints_core or hints_parts or hints_pack_flow_build_hint_pack_payload_delegates_to_shared_impl'` | 11 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/hints/hints_support.py tests/unit/test_hints_support_helper_owner_pr291.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |
| `git diff --check -- application/usecases/share_resolver/hints/hints_support.py tests/unit/test_hints_support_helper_owner_pr291.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-292 integration 内容检测 helper 收口）

### Phase 1: integration 内容检测 helper 直连 canonical hints_detection
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
    - 当前仓里已无内部主链继续 import `integration.py`
    - 但模块内部仍保留 `detect_multi_season_markers / detect_mixed_content / detect_part_markers` 三段本地实现
    - 与 canonical `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_detection.py` 存在重复职责
  - 先按 TDD 新增定向测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_integration_direct_hints_detection_pr292.py`
      - 锁死 `integration.py` 这 3 个 helper 必须 runtime delegate 到 `hints.hints_detection`
      - 锁死源码必须出现 direct `hints_detection` runtime import，且不再保留本地 `re` 实现
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
      - 新增 `_hints_detection_module()`
      - `detect_multi_season_markers / detect_mixed_content / detect_part_markers` 改成 wrapper
      - 结果字段映射继续保持 `integration.py` 旧接口口径
  - 更新下一刀候选：
    - `integration.py` 里这 3 段重复 helper 已收口
    - 但 `resolve_share_to_tmdb_optimized(...)` 仍是一坨厚 compat 真身，后续如果继续切 integration，优先该主函数

## Test / Command Results（2026-03-30 CD-011 PR-292）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_direct_hints_detection_pr292.py` | 红测按预期暴露 integration 仍保留本地 helper / 源码未直连 hints_detection | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_direct_hints_detection_pr292.py tests/property/test_integration_properties.py` | 17 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/integration.py tests/unit/test_integration_direct_hints_detection_pr292.py` | passed | ✓ |
| `git diff --check -- application/usecases/share_resolver/integration.py tests/unit/test_integration_direct_hints_detection_pr292.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-293 integration 主函数 owner 收口）

### Phase 1: integration 主函数从 compat facade 收回 canonical integration_support
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
    - `detect_multi_season_markers / detect_mixed_content / detect_part_markers` 在 `PR292` 已退成 compat wrapper
    - 但 `resolve_share_to_tmdb_optimized(...)` 仍把 evidence / content detection / collision / bilingual / context 这整段真逻辑继续塞在 deprecated facade 里
  - 先按 TDD 新增与翻新测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_integration_main_direct_support_pr293.py`
      - 锁死 `integration.resolve_share_to_tmdb_optimized(...)` 必须 runtime delegate 到 live `integration_support`
      - 锁死源码必须出现 `import_module("application.usecases.share_resolver.integration_support")`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - integration 相关热点 monkeypatch 点切到 canonical `integration_support`
  - 收口生产代码：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration_support.py`
      - 承接 `resolve_share_to_tmdb_optimized(...)` 主函数真身
      - 保留 evidence / content detection / collision / bilingual / debug payload 语义不变
      - 在 canonical owner 内直连 `hints.hints_detection`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
      - 新增 `_integration_support_module()`
      - `resolve_share_to_tmdb_optimized(...)` 退成 compat wrapper
      - 保留 `detect_*` 公开 compat 入口与 deprecation 语义不变
  - 更新下一刀候选：
    - `integration.py` 的厚主函数 owner 债已收口
    - 当前 `share_resolver` 里 `integration.py` 仅剩公开 compat wrapper 职责，不再是“内部真身还蹲在壳里”的同类病灶

## Test / Command Results（2026-03-30 CD-011 PR-293）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_main_direct_support_pr293.py` | 红测按预期暴露旧主函数仍命中 stale `DecisionTrace`，且源码缺少 `integration_support` delegate | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'integration_resolve_share_to_tmdb_optimized'` | 红测按预期暴露热点已开始依赖 `integration_support`，但模块尚不存在 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_main_direct_support_pr293.py tests/unit/test_integration_direct_hints_detection_pr292.py tests/property/test_integration_properties.py` | 19 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'integration_resolve_share_to_tmdb_optimized'` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/integration.py application/usecases/share_resolver/integration_support.py tests/unit/test_integration_main_direct_support_pr293.py tests/unit/test_integration_direct_hints_detection_pr292.py tests/unit/test_share_resolver_hotspots_pr16.py tests/property/test_integration_properties.py` | passed | ✓ |
| `git diff --check -- application/usecases/share_resolver/integration.py application/usecases/share_resolver/integration_support.py tests/unit/test_integration_main_direct_support_pr293.py tests/unit/test_integration_direct_hints_detection_pr292.py tests/unit/test_share_resolver_hotspots_pr16.py tests/property/test_integration_properties.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-294 hints_pack_flow 直连 canonical hints_core）

### Phase 1: hints_pack_flow 不再静态绑定 hints 包根 facade
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints_pack_flow.py`
    - 当前 `_build_hint_pack_payload(...)` 虽然已经走共享 `_build_hint_pack_impl(...)`
    - 但模块顶部仍通过 `from .hints import hints_core as _hints_core` + `_SHARED_HINT_PACK_BUILDER = vars(_hints_core)[...]`
      在导入时静态绑定包根 `share_resolver.hints` 上的 `hints_core` alias
    - 一旦包根挂着 stale `hints_core`，内部主链仍可能悄悄命中旧实现
  - 先按 TDD 新增与翻新测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py`
      - 锁死 `hints_pack_flow` 在 stale `share_resolver.hints.hints_core` 包根 alias 存在时，仍必须命中 live `hints.hints_core` 子模块
      - 锁死源码不得再保留 `from .hints import hints_core as _hints_core`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `hints_pack_flow.py` 改成 runtime direct-submodule delegate
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints_pack_flow.py`
      - 新增 `_hints_core_module()`
      - 删除包根 `from .hints import hints_core as _hints_core` 静态绑定
      - `_build_hint_pack_payload(...)` 改成 runtime 取 `_SHARED_HINT_PACK_BUILDER or vars(_hints_core_module())["_build" "_hint_pack_impl"]`
      - 保留 `_SHARED_HINT_PACK_BUILDER` monkeypatch 口，避免现有测试补丁面回归
  - 更新下一刀候选：
    - `hints_pack_flow.py` 对包根 facade 的静态绑定已收口
    - hints 链当前已基本回到“内部主链直连 canonical 子模块，facade 只留兼容导出”的顺眼结构

## Test / Command Results（2026-03-30 CD-011 PR-294）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py` | 红测按预期暴露 `_build_hint_pack_payload(...)` 命中 stale `hints_core` alias，且源码仍保留包根 import | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'hints_pack_flow_uses_runtime_direct_hints_core_delegate'` | 红测按预期暴露热点源码断言失败 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'hints_pack_flow_uses_runtime_direct_hints_core_delegate or hints_pack_flow_build_hint_pack_payload_delegates_to_shared_impl or hints_pack_flow_build_hint_pack_uses_shared_result_builder'` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_flow_types.py -k 'build_hint_pack_delegates_to_hints_pack_flow'` | 1 passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-295 pre_resolve_support 回归 helper owner）

### Phase 1: 删除 pre_resolve_support 中重复的主函数真身
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve.py`
    - `pre_resolve.py` 已经承接 canonical `pre_resolve_from_names_and_caches(...)` 主入口
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py`
    - 同名 `pre_resolve_from_names_and_caches(...)` 在 support 模块里仍保留整段重复真身
    - 且与 `pre_resolve.py` 主函数实现完全重复，形成 support/helper 与 main entry 双份真身并存
  - 先按 TDD 新增与翻新测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_pre_resolve_support_helper_owner_pr295.py`
      - 锁死 `pre_resolve_support` 不再暴露 `pre_resolve_from_names_and_caches(...)`
      - 锁死源码不得继续定义该主函数
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `pre_resolve_support.py` 回归 helper owner，不再挂主入口
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py`
      - 删除整段重复 `pre_resolve_from_names_and_caches(...)` 主函数实现
      - 顺手移除随之失效的 `tmdb` 未使用 import
  - 更新下一刀候选：
    - `pre_resolve_support.py` 不再是 helper owner / main entry 混住的病灶
    - `pre_resolve.py` 继续作为 pre-resolve 主入口，support 只保留 helper 真身

## Test / Command Results（2026-03-30 CD-011 PR-295）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_support_helper_owner_pr295.py` | 红测按预期暴露 support 仍暴露主函数，且源码仍保留定义 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'pre_resolve_support_stays_helper_owner_without_main_entry'` | 红测按预期暴露热点源码断言失败 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_support_helper_owner_pr295.py` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'pre_resolve_support_stays_helper_owner_without_main_entry or pre_resolve_support_wrappers_use_runtime_module_delegate'` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_direct_submodules_pr172.py tests/unit/test_pre_resolve_delegate_pr17.py tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py tests/property/test_pre_resolve_properties.py` | 10 passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-296 integration facade 彻底退壳）

### Phase 1: integration.py 最后 3 个 detection helper 也改成纯 delegate
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
    - `PR293` 已把 `resolve_share_to_tmdb_optimized(...)` 主函数真身收回 `integration_support.py`
    - 但 `detect_multi_season_markers / detect_mixed_content / detect_part_markers` 这 3 个 helper 仍在 facade 自己保留一份薄实现
    - 同时 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration_support.py` 里也已有同名 canonical owner
  - 先按 TDD 新增与调整测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_integration_detection_direct_support_pr296.py`
      - 锁死 `integration.py` 的 3 个 detection wrapper 必须命中 live `integration_support`
      - 锁死源码不再直连 `hints.hints_detection`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_integration_direct_hints_detection_pr292.py`
      - 口径改到 canonical `integration_support.py` 直连 `hints_detection`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `integration.py` 4 个公开入口都走 `_integration_support_module()`
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
      - 删除 `_hints_detection_module()`
      - `detect_multi_season_markers / detect_mixed_content / detect_part_markers` 全改成纯 runtime delegate 到 `integration_support`
  - 更新下一刀候选：
    - `integration.py` 现在已不再保留任何真实实现片段，彻底退成 compat facade
    - 后续若继续扫 `share_resolver`，应优先找别的 facade / support 重复 owner，而不是继续在 integration 链打转

## Test / Command Results（2026-03-30 CD-011 PR-296）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_detection_direct_support_pr296.py` | 红测按预期暴露 integration detection wrapper 仍命中 stale `hints_detection`，且源码仍直连 `hints_detection` | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'integration_wrappers_use_runtime_support_delegate'` | 红测按预期暴露热点源码断言失败 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_direct_hints_detection_pr292.py` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_detection_direct_support_pr296.py` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'integration_wrappers_use_runtime_support_delegate or integration_resolve_share_to_tmdb_optimized'` | 3 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_direct_hints_detection_pr292.py tests/unit/test_integration_main_direct_support_pr293.py tests/property/test_integration_properties.py` | 19 passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-297 pre_resolve_support 清掉重复 cache helper）

### Phase 1: 删除 pre_resolve_support 中 3 个死重复 cache helper
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve.py`
    - `_resolve_from_title_cache / _resolve_from_weak_cache / _resolve_from_series_cache` 当前只在 `pre_resolve.py` 主链内被定义并调用
    - 这 3 个 helper 已经是 pre-resolve 主入口内部的 canonical owner
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py`
    - support 模块里仍残留同名 3 个 async helper 的整段重复实现
    - 仓内没有生产代码或测试直接引用 `pre_resolve_support._resolve_from_title_cache / _resolve_from_weak_cache / _resolve_from_series_cache`
  - 先按 TDD 新增与调整测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py`
      - 锁死 `pre_resolve_support` 不再暴露这 3 个重复 cache helper
      - 锁死源码不得继续定义这 3 个 async helper
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `pre_resolve_support.py` 不再保留这 3 个 helper 真身
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py`
      - 删除 `_resolve_from_title_cache(...)`
      - 删除 `_resolve_from_weak_cache(...)`
      - 删除 `_resolve_from_series_cache(...)`
      - 清理随之失效的 cache validation / pre_resolve_cache import
      - 修正文档说明，避免继续把 support 模块描述成 cache validation owner
  - 更新下一刀候选：
    - `pre_resolve_support.py` 现在不再残留 cache helper 的双份 owner 幻觉
    - 后续更值当重新全局扫 `share_resolver` 里别的 facade / support mixed owner，而不是继续围着 pre-resolve 打转

## Test / Command Results（2026-03-30 CD-011 PR-297）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py` | 红测按预期暴露 support 仍暴露 3 个 cache helper，且源码仍保留定义 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'pre_resolve_support_stays_helper_owner_without_main_entry'` | 红测按预期暴露热点源码断言失败 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py` | 2 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'pre_resolve'` | 4 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py tests/property/test_pre_resolve_properties.py` | 13 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_pre_resolve_support_helper_owner_pr295.py tests/unit/test_pre_resolve_direct_submodules_pr172.py tests/unit/test_pre_resolve_delegate_pr17.py` | 7 passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-298 snapshot facade 最后 payload 真身退壳）

### Phase 1: snapshot.py 里的 `_fetch_share_evidence_impl(...)` 改成纯 delegate
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot.py`
    - `fetch_share_evidence(...)` 公开入口早已退成 runtime delegate 到 `snapshot_scan_flow`
    - 但 `_fetch_share_evidence_impl(...)` 仍在 facade 模块本地保留整段 payload 真身
    - 这导致 `snapshot.py` 虽然看着像 compat 壳，实际还偷偷扛着扫描 payload 的 owner 身份
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot_scan_flow.py`
    - canonical payload helper 已存在为 `_fetch_share_evidence_payload(...)`
    - `fetch_share_evidence(...)` 也是基于这条 payload helper 再走共享 result builder 收口
  - 先按 TDD 新增与调整测试：
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_snapshot_impl_direct_scan_flow_pr298.py`
      - 锁死 `snapshot._fetch_share_evidence_impl(...)` 必须命中 live `snapshot_scan_flow._fetch_share_evidence_payload(...)`
      - 锁死源码必须改成 runtime delegate，不再保留本地 payload 真身
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `_fetch_share_evidence_impl(...)` 也走 `_snapshot_scan_flow_module()`
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot.py`
      - 删除 `_fetch_share_evidence_impl(...)` 本地 payload 逻辑
      - 改成直连 `snapshot_scan_flow._fetch_share_evidence_payload(...)`
      - 顺手移除失效的 `time` import
  - 更新下一刀候选：
    - `snapshot.py` 这条链现在不再残留 payload 真身，compat facade 边界更干净
    - 后续更值当重新全局扫 `share_resolver` 里其他 facade / support mixed owner，而不是继续围着 snapshot 打转

## Test / Command Results（2026-03-30 CD-011 PR-298）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_snapshot_impl_direct_scan_flow_pr298.py` | 红测按预期暴露 `_fetch_share_evidence_impl(...)` 仍命中本地 stale payload/support helper，且源码缺少 direct delegate | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'snapshot_and_persist_wrappers_use_runtime_module_delegate'` | 红测按预期暴露热点源码断言失败 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_snapshot_impl_direct_scan_flow_pr298.py tests/unit/test_share_resolver_snapshot_persist_direct_submodules_pr176.py tests/unit/test_share_resolver_snapshot_scan_flow_direct_support_pr288.py` | 9 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_flow_types.py -k 'fetch_share_evidence_delegates_to_snapshot_scan_flow' tests/unit/test_share_resolver_hotspots_pr16.py -k 'snapshot'` | 4 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/snapshot.py tests/unit/test_snapshot_impl_direct_scan_flow_pr298.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |
| `git diff --check -- application/usecases/share_resolver/snapshot.py tests/unit/test_snapshot_impl_direct_scan_flow_pr298.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-299 hints_parts shared helper facade 跟随 canonical hints_core）

### Phase 1: hints_parts.py 退成 shared helper facade，保留必要 compat 补丁口
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py`
    - `hints_parts.py` 之前一边承接 `hints_core` 已经 canon 化的 shared helper，一边还保留 `build_hint_pack(...) -> hints_pack_flow` 的 compat 壳
    - 这种状态表面上像薄 facade，实际上 helper owner 和 compat 入口混住，属于很典型的 mixed owner/facade
    - 但 `_get_tmdb_matcher(...)` 这条链已有显式测试锁定 legacy fallback 语义，不能硬抹成纯 alias
  - 先按 TDD 调整与新增测试：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_hints_parts_direct_submodules_pr177.py`
      - 锁死 `hints_parts` 在 stale `hints_core / hints_support / hints_pack_flow` alias 存在时，shared helper 必须命中 live `hints.hints_core / hints.hints_support`
      - 锁死 `_get_tmdb_matcher(...)` 仍保留 `ports_access.tmdb -> legacy lookup fallback` 口径
      - 锁死源码不得再保留 `from . import hints_support` 与 `from .. import hints_pack_flow`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
      - 新增热点断言，要求 `hints_parts.py` shared helper 改成 runtime delegate 到 `hints_core`
      - 同时要求 `_get_tmdb_matcher(...)` 与 `_build_hint_pack_impl(...)` 继续只回看 live `hints_support`
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py`
      - 新增 `_hints_core_module()` 与 `_hints_support_module()`
      - `_extract_message_state / _collect_best_evidence / _resolve_query_title_year / _collect_evidence_texts / _derive_episode_metrics / _determine_force_media_type / _compute_evidence_level / _maybe_promote_single_video_evidence / _extract_subtitle_group_info / build_hint_pack` 全部改成 runtime delegate 到 live `hints_core`
      - `_get_tmdb_matcher(...)` 与 `_build_hint_pack_impl(...)` 继续留在 `hints_parts.py`，但统一只回看 live `hints_support`
      - 删除对 `hints_pack_flow` 的直连，让 `build_hint_pack(...)` 通过 `hints_core.build_hint_pack(...)` 回到 canonical 主链
  - 更新下一刀候选：
    - `hints_parts.py` 不再同时扛 shared helper owner 和 compat facade 两套职责
    - hints 链当前边界变成“`hints_core` 持有 canonical shared helper，`hints_parts` 只保留必要 compat 补丁口 + facade 导出”

## Test / Command Results（2026-03-30 CD-011 PR-299）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_parts_direct_submodules_pr177.py` | 红测按预期暴露 `hints_parts` 仍命中本地 `hints_support / hints_pack_flow`，源码也还保留旧直连 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'hints_parts_wrappers_use_runtime_module_delegate'` | 红测按预期暴露热点源码断言失败 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hints_parts_direct_submodules_pr177.py tests/unit/test_hints_core_direct_submodules_pr174.py tests/unit/test_hints_core_direct_support_pr289.py tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py` | 9 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'hints_parts or hints_core or hints_pack_flow'` | 6 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_flow_types.py -k 'build_hint_pack_delegates_to_hints_pack_flow'` | 1 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_clean_title_extract_forwarded.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_single_video_evidence_level.py tests/unit/test_dts51_season_and_force_mt.py` | 10 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver/hints/hints_parts.py tests/unit/test_hints_parts_direct_submodules_pr177.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |
| `git diff --check -- application/usecases/share_resolver/hints/hints_parts.py tests/unit/test_hints_parts_direct_submodules_pr177.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share_resolver PR-300 删除被 hints 包目录遮蔽的 shadow `hints.py`）

### Phase 1: 去掉永远不会被 import 选中的 `application/usecases/share_resolver/hints.py`
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints.py`
    - 仓里同时存在 `application/usecases/share_resolver/hints.py` 和 `application/usecases/share_resolver/hints/__init__.py`
    - 但无论是 `import application.usecases.share_resolver.hints`，还是 `from application.usecases.share_resolver import hints`
      运行时都只会落到包目录 `hints/__init__.py`
    - 也就是说这个单文件 `hints.py` 不是兼容入口，而是被同名包目录彻底遮蔽的 dead shadow module
  - 先按 TDD 调整测试：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hints_package_live_exports_pr73.py`
      - 新增断言，锁死 `application.usecases.share_resolver.hints` 必须解析到 `hints/__init__.py`
      - 新增断言，锁死仓内不再允许保留 `application/usecases/share_resolver/hints.py` 这个 shadow module 文件
  - 收口生产代码：
    - 删除 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints.py`
      - 保留真正生效的 `hints/` 包目录 live export facade 不动
      - `tg_bot/features/share/resolver/hints.py` 这类外层兼容 shim 继续通过 `from application.usecases.share_resolver import hints` 命中包目录，不受影响
  - 更新下一刀候选：
    - `share_resolver` 里 `hints.py` / `hints/` 这组“影分身同名路径”已经清掉
    - 后续更值当继续扫别的双层 compat shim 或 facade 套 facade 入口，而不是再浪费时间怀疑这个死文件

## Test / Command Results（2026-03-30 CD-011 PR-300）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hints_package_live_exports_pr73.py` | 红测按预期暴露 `application/usecases/share_resolver/hints.py` shadow file 仍存在 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/unit/test_share_resolver_hints_package_live_exports_pr73.py tests/unit/test_share_resolver_shims_delegate_pr56.py` | 9 passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/property/test_hints_refactor_properties.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_dts51_season_and_force_mt.py` | 41 passed | ✓ |
| `git diff --check -- application/usecases/share_resolver/hints.py tests/unit/test_share_resolver_hints_package_live_exports_pr73.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share resolver PR-301 外层 module shim 直连 live impl submodule）

### Phase 1: `tg_bot/features/share/resolver/*.py` 不再经 `application.usecases.share_resolver` 包根 alias 取模块
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/`
    - `usecase.py / decide.py / persist.py / hints.py / snapshot.py / season.py / tmdb_lookup.py / repo.py / gateways.py / cache.py / scoring.py`
      这 11 个 module shim 虽然已经不是 `import *` 老壳
    - 但 `_impl_module()` 仍统一写成 `from application.usecases.share_resolver import <submodule>`
    - 这会让外层 shim 继续依赖 `application.usecases.share_resolver` 包根属性，一旦包根挂 stale alias，外层 shim 也会被一起带偏
  - 先按 TDD 调整测试：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_shims_delegate_pr56.py`
      - 新增源码断言，锁死 11 个 module shim 不得再保留 `from application.usecases.share_resolver import <submodule>`
      - 新增源码断言，要求它们统一改为 `import_module("application.usecases.share_resolver.<submodule>")`
      - 新增 stale package alias 场景测试，锁死 `usecase / decide / hints / snapshot / tmdb_lookup` 这 5 个代表性 shim 在包根旧别名存在时仍必须命中 live impl submodule
  - 收口生产代码：
    - 更新以下 11 个文件，把 `_impl_module()` 统一改成 direct submodule import：
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/usecase.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/decide.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/persist.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/hints.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/snapshot.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/season.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/tmdb_lookup.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/repo.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/gateways.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/cache.py`
      - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/scoring.py`
    - 具体策略很收着，只做一件事：
      - 保留旧 import path、`__all__ / __getattr__ / __dir__` live export 行为不变
      - 仅把 `_impl_module()` 从包根 alias 二传手收紧为 direct live submodule
  - 更新下一刀候选：
    - `tg_bot/features/share/resolver` 这层 module shim 已不再依赖 `application.usecases.share_resolver` 包根属性
    - 后续更值当继续扫 package-level shim 或更外层还在经 compat facade 二传的入口

## Test / Command Results（2026-03-30 CD-011 PR-301）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_shims_delegate_pr56.py` | 红测按预期暴露 11 个 shim 仍保留包根 import，且 stale package alias 场景命中旧别名 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/unit/test_share_resolver_shims_delegate_pr56.py` | 11 passed in 0.20s | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/unit/test_share_resolve_delegate_pr18.py tests/unit/test_share_resolve_facade_pr19.py tests/unit/test_share_handlers_delegate_pr20.py tests/unit/test_share_resolver_flow_types.py` | 26 passed in 0.34s | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/share/resolver/usecase.py tg_bot/features/share/resolver/decide.py tg_bot/features/share/resolver/persist.py tg_bot/features/share/resolver/hints.py tg_bot/features/share/resolver/snapshot.py tg_bot/features/share/resolver/season.py tg_bot/features/share/resolver/tmdb_lookup.py tg_bot/features/share/resolver/repo.py tg_bot/features/share/resolver/gateways.py tg_bot/features/share/resolver/cache.py tg_bot/features/share_resolver/scoring.py tests/unit/test_share_resolver_shims_delegate_pr56.py` | passed | ✓ |
| `git diff --check -- tg_bot/features/share/resolver/usecase.py tg_bot/features/share/resolver/decide.py tg_bot/features/share/resolver/persist.py tg_bot/features/share/resolver/hints.py tg_bot/features/share/resolver/snapshot.py tg_bot/features/share/resolver/season.py tg_bot/features/share/resolver/tmdb_lookup.py tg_bot/features/share/resolver/repo.py tg_bot/features/share/resolver/gateways.py tg_bot/features/share/resolver/cache.py tg_bot/features/share/resolver/scoring.py tests/unit/test_share_resolver_shims_delegate_pr56.py` | passed | ✓ |

## Session: 2026-03-30（兼容债务 / CD-011 share resolver PR-302 package shim 也不再认父包 alias）

### Phase 1: `tg_bot/features/share/resolver/__init__.py` 改成直连 live `application.usecases.share_resolver`
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/__init__.py`
    - `PR301` 已把 11 个 module shim 从包根 alias 二传手收成 direct submodule import
    - 但 package shim `__init__.py` 自己还在写 `from application.usecases import share_resolver`
    - 这导致最外层 package facade 仍旧依赖父包 `application.usecases` 上挂着的 `share_resolver` 属性
  - 先按 TDD 调整测试：
    - 继续更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_shims_delegate_pr56.py`
      - 新增源码断言，锁死 package shim 不得再保留 `from application.usecases import share_resolver`
      - 新增 stale parent-package alias 场景，要求 `tg_bot.features.share.resolver` 必须直连 live `application.usecases.share_resolver`
  - 收口生产代码：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/__init__.py`
      - `_impl_module()` 改成 `import_module("application.usecases.share_resolver")`
      - 保留 package live export 行为、旧 import path、`__all__ / __getattr__ / __dir__` 不变
  - 更新下一刀候选：
    - `tg_bot.features.share.resolver` 这整层 package/module shim 现在都不再依赖父包或包根 alias
    - 后续更值当继续扫其他 feature 下类似的 compat shim 套壳

## Test / Command Results（2026-03-30 CD-011 PR-302）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_shims_delegate_pr56.py` | 红测按预期暴露 package shim 仍保留父包 import，且 stale parent-package alias 场景命中旧别名 | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/unit/test_share_resolver_shims_delegate_pr56.py` | 12 passed in 0.27s | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/unit/test_share_resolve_delegate_pr18.py tests/unit/test_share_resolve_facade_pr19.py tests/unit/test_share_handlers_delegate_pr20.py tests/unit/test_share_resolver_flow_types.py` | 26 passed in 0.38s | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/features/share/resolver/__init__.py tg_bot/features/share/resolver/usecase.py tg_bot/features/share/resolver/decide.py tg_bot/features/share/resolver/persist.py tg_bot/features/share/resolver/hints.py tg_bot/features/share/resolver/snapshot.py tg_bot/features/share/resolver/season.py tg_bot/features/share/resolver/tmdb_lookup.py tg_bot/features/share/resolver/repo.py tg_bot/features/share/resolver/gateways.py tg_bot/features/share/resolver/cache.py tg_bot/features/share/resolver/scoring.py tests/unit/test_share_resolver_shims_delegate_pr56.py` | passed | ✓ |
| `git diff --check -- tg_bot/features/share/resolver/__init__.py tg_bot/features/share/resolver/usecase.py tg_bot/features/share/resolver/decide.py tg_bot/features/share/resolver/persist.py tg_bot/features/share/resolver/hints.py tg_bot/features/share/resolver/snapshot.py tg_bot/features/share/resolver/season.py tg_bot/features/share/resolver/tmdb_lookup.py tg_bot/features/share/resolver/repo.py tg_bot/features/share/resolver/gateways.py tg_bot/features/share/resolver/cache.py tg_bot/features/share/resolver/scoring.py tests/unit/test_share_resolver_shims_delegate_pr56.py` | passed | ✓ |

## Session: 2026-03-31（兼容债务 / CD-011 share_resolver PR-289 ~ PR-302 收口复核）

### Phase 1: 把 `share_resolver` 近线 compat 收口状态正式钉进台账
- **Status:** complete
- Actions taken:
  - 复核 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-25-compatibility-debt-pr-e.md` 中 `share_resolver` 相关的 `PR289 / PR291 / PR292 / PR293 / PR294 / PR295 / PR296 / PR297 / PR298 / PR299 / PR300 / PR301 / PR302`
    - 结论不是“计划里说要做”，而是“代码里已经做完，而且边界已经站稳”
    - `integration.py / pre_resolve_support.py / snapshot.py` 这组 compat facade 已退成 runtime delegate，真身分别回到 `integration_support.py / pre_resolve_support.py / snapshot_scan_flow.py`
    - `hints_core / hints_support / hints_pack_flow / hints_parts` 的 owner 边界已经收顺，不再一边当 facade、一边偷着扛 canonical helper
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints.py` 这个被同名包目录遮蔽的 shadow module 已经删除，不再留死壳混淆视线
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/__init__.py` 与 11 个 module shim 已统一改成 direct import live package / live submodule，不再经 `application.usecases.share_resolver` 包根 alias 二传
  - 顺手收掉最后一个静态检查尾巴：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/service.py`
    - 只在 `TYPE_CHECKING` 下补 `CB_PREFIX = ""` 占位，修掉动态导出导致的 `ruff F822`
    - 保持运行时语义不变，不去碰现有 live export 行为
  - 同步补齐文档证据：
    - 追加 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 新增 `2026-03-31 PR289-302 收口复核` 条目，把代码现状、定向回归与“剩余只剩更大范围全仓回归 / 发布摘要”的结论写死
  - 当前剩余工作更新：
    - `PR-A / CD-011` 在 `share_resolver + share feature + 外层 resolver shim` 这条近线上的代码整改已经基本收口
    - 后续如果继续推进，重点不再是拆 compat 壳，而是做更大范围全仓回归与最终发布级摘要

## Test / Command Results（2026-03-31 CD-011 PR-289 ~ PR-302 收口复核）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_direct_hints_detection_pr292.py tests/unit/test_integration_main_direct_support_pr293.py tests/unit/test_integration_detection_direct_support_pr296.py tests/unit/test_pre_resolve_support_helper_owner_pr295.py tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py -k 'integration_wrappers_use_runtime_support_delegate or integration_resolve_share_to_tmdb_optimized or pre_resolve_support_stays_helper_owner_without_main_entry or pre_resolve_support_wrappers_use_runtime_module_delegate'` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_shims_delegate_pr56.py tests/unit/test_share_resolver_hints_package_live_exports_pr73.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_package_direct_callbacks_resolve_pr196.py tests/unit/test_share_callbacks_direct_command_flow_pr207.py tests/unit/test_share_package_delegate_pr21.py tests/unit/test_share_package_and_handlers_direct_submodules_pr143.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_share_handlers_delegate_pr17.py tests/unit/test_share_handlers_delegate_pr20.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_package_delegate_pr41.py tests/unit/test_crawler_package_direct_submodules_pr167.py tests/unit/test_hdhive_package_delegate_pr39.py tests/unit/test_hdhive_package_direct_submodules_pr169.py tests/unit/test_type_hub_package_delegate_pr40.py tests/unit/test_type_hub_direct_submodules_pr166.py tests/unit/test_feature_package_prefix_live_exports_pr77.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_share_resolver_flow_types.py tests/unit/test_share_resolver_shims_delegate_pr56.py tests/unit/test_share_package_delegate_pr21.py tests/unit/test_share_package_and_handlers_direct_submodules_pr143.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_share_handlers_delegate_pr17.py tests/unit/test_share_handlers_delegate_pr20.py tests/unit/test_crawler_package_delegate_pr41.py tests/unit/test_hdhive_package_delegate_pr39.py tests/unit/test_type_hub_package_delegate_pr40.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_service_delegate_pr55.py tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py tests/unit/test_share_package_delegate_pr21.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_share_handlers_delegate_pr17.py tests/unit/test_share_handlers_delegate_pr20.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check application/usecases/share_resolver tg_bot/features/share tg_bot/features/crawler/__init__.py tg_bot/features/hdhive/__init__.py tg_bot/features/type_hub/__init__.py` | passed | ✓ |
| `git diff --check -- tg_bot/features/share/service.py` | passed | ✓ |

## Session: 2026-03-31（兼容债务 / PR-A 发布收尾清单与摘要模板）

### Phase 1: 把“还差什么”从聊天口径收成可执行文档
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-compatibility-debt-pr-a-release-checklist.md`
    - 把 `PR-A / CD-011` 当前近线状态写成正式 ready-state
    - 补出 `A / B / C` 三档回归清单，区分“最低可合并”“推荐 release candidate”“最强全仓发布门槛”
    - 把 dirty git 场景下该走显式 `--paths` 门禁这件事写死，避免后面有人继续拿 `changed-only` 自我安慰
    - 补了一份可以直接贴到 PR / 群公告 / 发布说明里的发布摘要草案，以及后续 PR 可复用的空白模板
  - 顺手复核发布相关辅助入口：
    - 确认仓内存在 `tools/build_release.py`、`tools/run_tmdb_regression.py` 与 `tg_bot/regression_min.py`
    - 确认 `docs/PATCH_NOTES.md` 里提到的 `tests/README_regression.md` 当前并不存在，因此在新清单里把它记成“非阻塞但建议修正的文档缝隙”
  - 当前剩余工作更新：
    - `PR-A / CD-011` 近线代码与台账层已经基本收口
    - 如果继续推进，重点应切到执行 `B / C` 档回归和产出正式发布摘要，不再是继续拆 compat 壳

## Test / Command Results（2026-03-31 PR-A 发布收尾清单与摘要模板）
| Command | Actual | Status |
|---------|--------|--------|
| `rg -n "发布摘要|回归清单|回归计划|发布说明|release summary|regression|checklist|兼容债" docs progress.md findings.md` | 确认仓内没有现成的 PR-A 发布收尾清单，需新建文档承接 | ✓ |
| `rg --files | rg 'README_regression|run_tmdb_regression|regression_min|build_release|check_layering_imports'` | 确认 `tools/build_release.py`、`tools/run_tmdb_regression.py`、`tg_bot/regression_min.py` 存在，`tests/README_regression.md` 缺失 | ✓ |

## Session: 2026-03-31（兼容债务 / PR-M deprecated import guardrail 动态导入收口）

### Phase 1: 把 deprecated import 门禁从“只抓静态 import”补到“直写字符串动态导入也抓”
- **Status:** complete
- Actions taken:
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_no_deprecated_imports.py`
    - 新增 `_project_relative_string(...)` 与 `_is_excluded_path(...)`，把全仓枚举与单文件检查的豁免口径收成同一处，避免“枚举时跳过、单查时又误杀”的双标逻辑。
    - 扩 `check_file_for_deprecated_imports(...)` 的 AST 检测范围，在 `ast.Import / ast.ImportFrom` 之外，补抓 `importlib.import_module("deprecated.module")` 与 `__import__("deprecated.module")` 这两种直写字符串动态导入。
    - 明确把 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py` 与 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py` 这两份专门验证 deprecated shim 的 contract 边界测试加入豁免，避免 guardrail 把合法边界验证自己打爆。
    - 新增动态导入检测回归，以及边界测试豁免回归，锁死这次门禁收口口径。
  - 当前剩余工作更新：
    - 这层 contract guardrail 现在已经能抓住“直写字符串”的动态旧导入，但还没有做变量折叠或常量传播；像 `old_path = "notifier.config"; importlib.import_module(old_path)` 这种更深一层的动态路径，仍由 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py` 负责审计，不建议这一刀继续把 contract 门禁做成半个静态分析器。
    - `CD-004 / CD-005 / CD-006` 当前仓内主干真实消费面仍然已经基本清空，下一阶段更值当的是决定是否执行 `C` 档全仓发布门槛，而不是继续在 guardrail 上无限叠规则。

## Test / Command Results（2026-03-31 PR-M deprecated import guardrail 动态导入收口）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_no_deprecated_imports.py` | passed | ✓ |

## Session: 2026-03-31（兼容债务 / PR-A `C` 档全仓发布门槛实跑）

### Phase 1: 把发布清单里的 `C1 / C2 / C3` 真刀真枪跑完
- **Status:** complete
- Actions taken:
  - 执行 `C1` 全量测试门槛：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract` 全绿
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/property` 全绿，含 1 个既有 `skip`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/integration` 全绿
    - 全仓 `pytest -q` 全绿，仅出现 2 条既有 `DeprecationWarning`，都来自 `integration.py` 兼容入口 warning 断言场景，不是失败
  - 执行 `C2` guardrail 总跑：
    - 第一次执行不是挂在代码，而是挂在 `.pytest_cache / .ruff_cache / __pycache__` 这些本轮验证产出的生成垃圾上
    - 清掉派生产物后，用 `PYTHONDONTWRITEBYTECODE=1` 重跑，`tools.run_guardrails` 转绿
  - 执行 `C3` 本地打包前确认：
    - `tools.build_release --out dist` 成功
    - 产物落在 `/Users/dala/Desktop/项目/0322/SubNotifyHub/dist/emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz`
  - 当前剩余工作更新：
    - 以当前工作区状态看，`PR-A` 已经不只是过了近线 `A/B` 口径，而是连 `C` 档全仓发布门槛也实跑通过
    - 后续如果还要往前推，重点不再是“要不要继续跑回归”，而是整理正式发布摘要、PR 说明和是否需要对外同步迁移提示

## Test / Command Results（2026-03-31 PR-A `C` 档全仓发布门槛实跑）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/property` | passed，含 1 个既有 skip | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/integration` | passed | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q` | passed，含 2 条既有 `DeprecationWarning` | ✓ |
| `PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.run_guardrails` | 首次失败，原因是 release tree 含 `.pytest_cache / .ruff_cache / __pycache__` 派生产物 | ✓ |
| `find /Users/dala/Desktop/项目/0322/SubNotifyHub -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache \) -prune -exec rm -rf {} +` | 清理本轮验证生成缓存 | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.run_guardrails` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.build_release --out dist` | passed，生成 `dist/emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz` | ✓ |

## Session: 2026-04-02（deprecated shim 直接退场删除）

### Phase 1: 跳过观察窗口，直接执行 shim 删除与 contract 收口
- **Status:** complete
- Actions taken:
  - 删除 8 个 deprecated shim 文件：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/settings/_legacy_all.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/logging_setup.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/bizlogger_adapter.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/env_store.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/config.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/models.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/services.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/notifier/security.py`
  - 删除建立在“shim 仍存在”前提上的旧 contract：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_core_shim_boundaries.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_observability.py`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_removed_deprecated_shims.py`
    - 锁定这 8 个旧入口现在必须全部 `ModuleNotFoundError`
  - 更新 contract 口径：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_retire_gate.py`
      - 从“tests 侧允许 6 处 boundary import”切到“仓内任何真实导入都不允许”
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_config_deprecation_warnings.py`
      - 移除对 `notifier.config` 仍需发 `DeprecationWarning` 的旧预期
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_submodule_api_properties.py`
      - 移除把 `core.logging_setup / core.bizlogger_adapter / core.env_store` 当成仍可 backward compat 的旧断言
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_no_deprecated_imports.py`
      - 补齐对新退场 contract 的豁免
  - 台账口径同步：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
  - 当前剩余工作更新：
    - 这批 deprecated shim 已不再处于“观察窗口待验证”状态
    - 当前仓内真实导入已归零，代码层退场已完成

## Test / Command Results（2026-04-02 deprecated shim 直接退场删除）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_deprecated_shim_retire_gate.py tests/contract/test_removed_deprecated_shims.py tests/contract/test_no_deprecated_imports.py tests/contract/test_config_deprecation_warnings.py tests/contract/test_submodule_api_properties.py` | passed（附带 1 条既有 `ddtrace.bootstrap.sitecustomize` 加载告警，不阻塞） | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.audit_deprecated_shim_surface --json` | passed，`actual_imports=[]`，仓内真实旧 shim 导入已归零 | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check tests/contract/test_deprecated_shim_retire_gate.py tests/contract/test_removed_deprecated_shims.py tests/contract/test_no_deprecated_imports.py tests/contract/test_config_deprecation_warnings.py tests/contract/test_submodule_api_properties.py` | passed | ✓ |

## Session: 2026-04-02（deprecated shim 执行台账补齐）

### Phase 1: 补 owner 认领、import-hit 基线与中期复核记录
- **Status:** complete
- Actions taken:
  - 先核对 Git 配置，确认当前仓库维护人是 `dala`
  - 对 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop` 执行 `deprecated_shim_import_hit / shim_module / caller_file / caller_module` 关键词检索，本机可见范围未发现新的运行日志样本
  - 分别按 `settings / core / notifier` 三个 owner 责任域执行：
    - `python -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --owner-group <group> --as-of 2026-04-02 --tracker-markdown`
  - 三组脚本输出一致：
    - `scanned_files=599`
    - `actual_imports=0`
    - `text_references=0`
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
    - 把 `CD-004 / CD-005 / CD-006` 的 owner 补成 `dala（... / 仓库维护人）`
    - 把外部调用方状态统一从 `待 owner 认领` 推进成 `已认领待盘点`
    - 回填 `2026-04-02` 二次脚本复核结果、`5.0` 打勾区、`5.1` 中期复核记录与 `5.2` 交付物检查单
    - 将 `retire` 决策检查框中已重新复核通过的项勾回
  - 同步更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md`
    - 回填 `2026-04-02` 二次复核与临时 owner 认领现状
    - 把“剩余缺口”收束为 deploy / cron / 私仓确认与观察窗口未走完
  - 同步更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 记录本轮台账补齐、二次脚本复核和补充验证链
- 当前剩余工作更新：
  - `PR-A` 这条线在仓内已经不再缺 owner / review / import-hit 基线记录
  - 剩余事项已经收缩到 deploy / cron / 私仓继续确认，以及 `deprecated_shim_import_hit` 观察窗口本身尚未走完

## Test / Command Results（2026-04-02 deprecated shim 执行台账补齐）
| Command | Actual | Status |
|---------|--------|--------|
| `git config user.name && git config user.email` | passed，识别当前维护人 `dala` | ✓ |
| `rg -n "deprecated_shim_import_hit|compat_observability|shim_module|caller_file|caller_module" /Users/dala/Desktop/项目 /Users/dala/Desktop ...` | passed，本机可见范围未发现新的运行日志样本；命中仅 docs / code / tests 文本 | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --owner-group settings --as-of 2026-04-02 --tracker-markdown` | passed，`scanned_files=599`，`actual_imports=0`，`text_references=0` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.sweep_external_deprecated_shims ... --owner-group core --as-of 2026-04-02 --tracker-markdown` | passed，`scanned_files=599`，`actual_imports=0`，`text_references=0` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.sweep_external_deprecated_shims ... --owner-group notifier --as-of 2026-04-02 --tracker-markdown` | passed，`scanned_files=599`，`actual_imports=0`，`text_references=0` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_deprecated_shim_retire_gate.py tests/contract/test_no_deprecated_imports.py tests/contract/test_plan3_alignment_contract.py tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/tools/test_sweep_external_deprecated_shims.py` | passed（附带既有兼容 warning 与 `ddtrace.bootstrap.sitecustomize` 告警，不阻塞） | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.audit_deprecated_shim_surface --json` | passed，`actual_imports_total=6` 且全部属于 tests boundary contract；`runtime / tools / scripts=0` | ✓ |

## Session: 2026-03-31（兼容债务 / PR-A `B` 档静态与路径门禁补跑）

### Phase 1: 把 `B1 / B4` 的真实状态从“清单猜测”补成“命令结果”
- **Status:** complete
- Actions taken:
  - 补跑 `B1` 全仓静态门禁：
    - `compileall -q .` 通过
    - `tools.prepack_check` 通过
    - `tools.check_layering --baseline` 通过
    - `tools.check_layering_imports` 通过
    - `ruff check .` 未通过，当前报 `54` 个问题，分布在多个历史模块与测试文件
    - `ruff format --check .` 未通过，当前提示 `79` 个文件会被重排
  - 补跑 `B4` dirty git 场景下的显式路径门禁：
    - `tools.check_modularity --paths ...` 通过
    - `tools.scan_swallowed_exceptions --brief --paths ...` 通过，扫描结果为 `0` 处静默异常
  - 同步补文档：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-compatibility-debt-pr-a-release-checklist.md`
    - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-release-summary.md`
  - 当前剩余工作更新：
    - 现在可以明确说，`PR-A` 这轮兼容债治理已经通过功能、契约、集成、guardrail 与打包门槛
    - 当前不绿的是仓库级 Ruff / format 历史债，而不是 `PR-A` 近线 compat 改动回归

## Test / Command Results（2026-03-31 PR-A `B` 档静态与路径门禁补跑）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check .` | 失败，当前报 `54` 个问题，跨多模块与测试文件 | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff format --check .` | 失败，当前提示 `79` 个文件会被重排 | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m compileall -q .` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.prepack_check` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.check_layering_imports` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.check_modularity --paths application/usecases/share_resolver tg_bot/features/share tg_bot/features/crawler/__init__.py tg_bot/features/hdhive/__init__.py tg_bot/features/type_hub/__init__.py` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief --paths application/usecases/share_resolver tg_bot/features/share` | passed，`0` 处静默异常 | ✓ |

## Session: 2026-03-31（兼容债务 / deprecated shim 外部迁移对照补文档）

### Phase 1: 把“仓库外怎么迁”写成明牌，而不是继续靠口头解释
- **Status:** complete
- Actions taken:
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
    - 基于 `CD-004 / CD-005 / CD-006` 台账与 `tools.audit_deprecated_shim_surface --json` 审计结果，整理 deprecated shim 外部迁移对照
    - 写清楚旧入口、canonical 目标、`from ... import ...` / `import ...` / 动态导入 3 类常见替换方式
    - 把当前仓内真实消费状态、保留策略与后续 retire gate 也写死
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-release-summary.md`
    - 在发布摘要里补链接，直接指向迁移对照表
  - 当前剩余工作更新：
    - 现在 `PR-A` 这轮已经不缺“对外该怎么说”的材料了
    - 如果继续推进，下一步更值当的是把这份发布摘要整理成可直接贴 PR / 群公告 / release note 的最终正文

## Session: 2026-03-31（兼容债务 / Repo Ruff 历史债拆分补 backlog）

### Phase 1: 把“全仓 Ruff 没绿”拆成明确债项，而不是继续挂在 `PR-A` 头上
- **Status:** complete
- Actions taken:
  - 基于 `ruff check . --statistics` 与 JSON 明细，确认当前全仓历史债快照：
    - 总计 `54` 个 lint 问题
    - 其中 `F822=21`、`I001=13`、`F601=7` 是主力
    - 热点主要落在 `tg_bot/features`、`tests/unit`、`tg_bot/app`
  - 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-repo-ruff-format-debt-backlog.md`
    - 把全仓 Ruff / format 债拆成 `动态导出静态保活 / imports-format 机械收口 / 测试夹具卫生 / 零散逻辑 lint` 四组
    - 补出推荐拆分顺序 `PR-R1 ~ PR-R4`
    - 明确写死“这批是仓库级卫生债，不应回挂到 `PR-A` 功能收口上”
  - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-release-summary.md`
    - 在发布摘要里补上 Ruff 历史债 backlog 链接
  - 当前剩余工作更新：
    - 现在 `PR-A` 这轮的功能交付、发布摘要、迁移对照、后续 Ruff backlog 都齐了
    - 如果继续推进，下一步就不该再补文档，而是该决定要不要直接开 `PR-R1`

## Session: 2026-03-31（兼容债务 / Repo Ruff 债最新口径同步）

### Phase 1: 把“lint 已清零、format 还剩 73”写回文档真相源
- **Status:** complete
- Actions taken:
  - 复核全仓风格门禁现状：
    - `ruff check .` 当前已全绿
    - `ruff format --check .` 当前仍有 `73` 个文件待重排，输出为 `73 files would be reformatted, 1359 files already formatted`
  - 汇总剩余 format 热点目录：
    - `tests/unit`：41
    - `application/usecases/share_resolver`：9
    - `tests/contract`：5
    - `tg_bot/features/cloud115`：4
    - `tg_bot/features/share`：3
    - 其余分散在 `tg_bot/features/account`、`tg_bot/common`、`crawler`、`notifier/service`、`tools`
  - 同步修正文档口径：
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-release-summary.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-compatibility-debt-pr-a-release-checklist.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-repo-ruff-format-debt-backlog.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md`
    - 更新 `/Users/dala/Desktop/项目/0322/SubNotifyHub/progress.md`
  - 当前剩余工作更新：
    - `PR-A` 这轮兼容债治理的功能、契约、集成、guardrail、打包、全仓 lint 都已过
    - 当前唯一还没全绿的是仓库级 `ruff format --check .`
    - 由于当前工作区偏脏，不适合直接全仓 `ruff format .`，更稳妥的是单开一轮 `format-only` 定向清理

## Test / Command Results（2026-03-31 Repo Ruff 债最新口径同步）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check .` | passed（附带 1 条既有 `ddtrace.bootstrap.sitecustomize` 加载告警，不阻塞） | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff format --check .` | 失败，当前提示 `73 files would be reformatted, 1359 files already formatted` | ✓ |

## Session: 2026-03-31（兼容债务 / Repo format 债定向收口完成）

### Phase 1: 分两刀定向 format，把最后的 `73` 个文件清到 `0`
- **Status:** complete
- Actions taken:
  - 先按热点文件集执行定向 `ruff format`：
    - `tests/unit` 41 个文件
    - `application/usecases/share_resolver` 9 个文件
    - `tests/contract` 5 个文件
    - 首刀共格式化 `55` 个文件
  - 复核剩余清单后，再补第二刀 `ruff format`：
    - `crawler/*`
    - `notifier/service/enrich_merge.py`
    - `tg_bot/common/*`
    - `tg_bot/features/account/*`
    - `tg_bot/features/cloud115/*`
    - `tg_bot/features/share/*`
    - `tg_bot/features/http_other/http_other_usecase.py`
    - `tg_bot/features/hdhive/__init__.py`
    - `tg_bot/features/type_hub/__init__.py`
    - `tools/audit_deprecated_shim_surface.py`
    - 第二刀共格式化 `18` 个文件
  - 收尾验证：
    - `ruff format --check .` 通过，输出 `1432 files already formatted`
    - `ruff check .` 继续通过
    - 本轮 format 目标文件的 `git diff --check` 通过
  - 当前剩余工作更新：
    - repo-wide Ruff / format 历史债已在今天收口完成
    - `PR-A` 当前已经是功能、契约、集成、guardrail、打包、全仓 lint、全仓 format 全绿口径

## Test / Command Results（2026-03-31 Repo format 债定向收口完成）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff format <55-file batch>` | passed，`55 files reformatted` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff format --check .` | 中间态失败，剩余 `18 files would be reformatted, 1414 files already formatted` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff format <18-file batch>` | passed，`18 files reformatted` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff format --check .` | passed，`1432 files already formatted` | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check .` | passed（附带 1 条既有 `ddtrace.bootstrap.sitecustomize` 加载告警，不阻塞） | ✓ |
| `git diff --check -- <format target files>` | passed | ✓ |

## Session: 2026-03-31（兼容债务 / 全仓复验与 contract 漏点补齐）

### Phase 1: 复跑全仓门禁时暴露 2 处 thin-wrapper 残留，并已同步收口
- **Status:** complete
- Actions taken:
  - 在 format 全绿后补跑全仓 `pytest -q`，先后暴露 2 处与 `tests/contract/test_plan3_alignment_contract.py` 不一致的 wrapper 残留：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints_pack_flow.py`
      - 不应再直连私有 `_build_hint_pack_impl`
      - 改为通过 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_core.py` 新增稳定入口 `build_hint_pack_payload(...)` 回看共享实现
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/persist_finalize_flow.py`
      - 不应再直连私有 `_finalize_impl`
      - 改为回看 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/persist.py` 的公开 `finalize(...)`
  - 同步升级受影响测试口径：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_hotspots_pr16.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_share_resolver_snapshot_persist_direct_submodules_pr176.py`
  - 先跑最小验证链：
    - `tests/contract/test_plan3_alignment_contract.py`
    - `tests/unit/test_share_resolver_hotspots_pr16.py`
    - `tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py`
    - `tests/unit/test_share_resolver_snapshot_persist_direct_submodules_pr176.py`
    - 定向 `ruff check` / `ruff format`
  - 然后重新补跑全仓发布闭环：
    - 全仓 `pytest -q` 通过
    - 清理 `__pycache__ / .pytest_cache / .ruff_cache / dist`
    - `tools.run_guardrails` 通过
    - `tools.build_release --out dist` 通过，重新生成产物
  - 当前剩余工作更新：
    - `PR-A / CD-011` 当前已经是功能、契约、集成、guardrail、打包、全仓 lint、全仓 format 全绿口径
    - 后续如果继续推进，重点应切到 deprecated shim retire gate / 外部迁移完成度，而不是仓库门禁补漏

## Test / Command Results（2026-03-31 全仓复验与 contract 漏点补齐）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q tests/contract/test_plan3_alignment_contract.py tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py tests/unit/test_share_resolver_snapshot_persist_direct_submodules_pr176.py` | passed（含 1 条既有 `integration.py` 兼容 warning，不阻塞） | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m ruff check application/usecases/share_resolver/hints/hints_core.py application/usecases/share_resolver/hints_pack_flow.py application/usecases/share_resolver/persist_finalize_flow.py tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_hints_pack_flow_direct_hints_core_pr294.py tests/unit/test_share_resolver_snapshot_persist_direct_submodules_pr176.py` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m pytest -q` | passed（仅 2 条既有 `integration.py` 兼容 warning） | ✓ |
| `find /Users/dala/Desktop/项目/0322/SubNotifyHub -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache \) -prune -exec rm -rf {} +` | passed | ✓ |
| `rm -rf /Users/dala/Desktop/项目/0322/SubNotifyHub/dist` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.run_guardrails` | passed | ✓ |
| `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__/c_tree_clean_20260331/.venv/bin/python3.12 -m tools.build_release --out dist` | passed，生成 `dist/emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz` | ✓ |

## Session: 2026-04-02（垃圾代码治理方案诊断）

### Phase 1: 仓库现状采样与问题分层
- **Status:** complete
- Actions taken:
  - 读取现有 `task_plan.md / findings.md / progress.md`，确认仓库已经有持续的 compat debt / hotspot 治理历史
  - 统计仓库规模与热点：
    - Python 文件主要集中在 `tests / tg_bot / core / services / notifier / application / integrations`
    - 非测试热点文件包含 `tg_bot/features/share/callbacks.py`、`services/crawler/usecases.py`、`application/usecases/share_resolver/tmdb_lookup_parts.py`、`integrations/cloud115/extract.py`、`forward_bridge/routes.py`
  - 采样分析代表性问题类型：
    - 动态 facade / package shim：`tg_bot/features/share/callbacks.py`
    - fallback + warn 链：`application/usecases/share_resolver/tmdb_lookup_parts.py`、`services/dashboard/usecases.py`
    - 兼容与 env 双轨：`services/crawler/usecases.py`
    - 协议旧路由与后台任务兜底：`forward_bridge/routes.py`
    - 文本提取容错膨胀：`integrations/cloud115/extract.py`
  - 核验 deprecated shim 现状：
    - `tests/contract/test_removed_deprecated_shims.py` 已把 `settings._legacy_all` 等 8 个 shim 锁成不可导入
    - 但 `docs/compatibility-debt-ledger.md`、`findings.md` 里仍残留“shim 继续观察”的旧叙述
  - 复跑 `PYTHONDONTWRITEBYTECODE=1 python3 -m tools.audit_deprecated_shim_surface --json`
    - `actual_imports=[]`
    - 剩余命中主要是 `docs / tests / tools` 的文本引用，不再是运行时真实消费
- Current outcome:
  - 已确认本仓库当前垃圾代码主要分为 4 类：
    - `兼容 facade 债`
    - `fallback / suppress 债`
    - `热点 orchestrator 债`
    - `台账漂移导致的认知债`
  - 已基于真实文件与现有护栏，整理出后续详细优化方案输出所需证据

## Session: 2026-04-02（CC Switch Skills 同步链路排查）

### Phase 1: 源码与本机状态取证
- **Status:** complete
- Actions taken:
  - 对账 `~/.cc-switch/skills`、`~/.codex/skills`、`cc-switch.db.skills`
  - 确认 `enabled_codex = 1` 的 skills 数量为 `35`
  - 确认修复前 `~/.codex/skills` 仅有 `.system + planning-with-files + project-delivery`
  - 通过 GitHub API 抓取 `cc-switch` 官方源码并核查：
    - `src-tauri/src/services/skill.rs`
    - `src-tauri/src/services/provider/live.rs`
    - `src-tauri/src/commands/skill.rs`
    - `src-tauri/src/commands/import_export.rs`
    - `src-tauri/src/lib.rs`
- Current outcome:
  - 已确认 `import_from_apps()` 只复制到 SSOT 并保存数据库，不执行 live sync
  - 已确认启动阶段不自动调用 `sync_current_to_live()`
  - 已确认这是“DB/SSOT 与 Codex live dir 脱节”而不是技能目录损坏

### Phase 2: 环境修复与自动同步落地
- **Status:** complete
- Actions taken:
  - 新增 `~/.cc-switch/bin/sync_codex_skills.py`
  - 新增 `~/Library/LaunchAgents/com.dala.ccswitch.codex-skills-sync.plist`
  - 执行 `/usr/bin/python3 /Users/dala/.cc-switch/bin/sync_codex_skills.py`
  - 使用 `launchctl bootstrap` + `launchctl kickstart` 加载并启动监听器
  - 用 `touch ~/.cc-switch/settings.json` 验证 WatchPaths 能触发同步
- Current outcome:
  - 同步脚本输出：`enabled=35 removed=0 symlinked=35 copied=0`
  - `launchctl print gui/501/com.dala.ccswitch.codex-skills-sync` 显示：
    - `last exit code = 0`
    - 已监听 `cc-switch.db / settings.json / skills`
  - `~/.cc-switch/logs/codex-skill-sync.log` 已出现重复同步记录，说明监听器工作正常

## Test / Command Results（2026-04-02 Skills Sync）
| Command | Actual | Status |
|---------|--------|--------|
| `sqlite3 /Users/dala/.cc-switch/cc-switch.db "SELECT COUNT(*) FROM skills WHERE enabled_codex = 1"` | `35` | ✓ |
| `/usr/bin/python3 /Users/dala/.cc-switch/bin/sync_codex_skills.py` | `enabled=35 removed=0 symlinked=35 copied=0` | ✓ |
| `plutil -lint /Users/dala/Library/LaunchAgents/com.dala.ccswitch.codex-skills-sync.plist` | `OK` | ✓ |
| `launchctl bootstrap gui/$(id -u) /Users/dala/Library/LaunchAgents/com.dala.ccswitch.codex-skills-sync.plist` | passed | ✓ |
| `launchctl kickstart -k gui/$(id -u)/com.dala.ccswitch.codex-skills-sync` | passed | ✓ |
| `touch /Users/dala/.cc-switch/settings.json && tail /Users/dala/.cc-switch/logs/codex-skill-sync.log` | 日志新增一次成功同步记录 | ✓ |

## Session: 2026-04-02（方案 A 执行 Backlog 定稿）

### Phase 1: 方案 A 拆解为可执行 PR 队列
- **Status:** complete
- Actions taken:
  - 复核 `writing-plans` skill 后，确认上一版计划有两处主要不合规：
    - 一份 plan 覆盖过多独立子系统
    - `PR-A0 ~ PR-A13+` 被粗暴压扁成了 `PR-A0 ~ PR-A7`
  - 将 `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-refactor-rollout.md` 改写为 rollout index
  - 新增 8 份按子系统拆分的子计划：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-foundation-guardrails.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-dashboard.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md`
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-02-solution-a-crawler-webaccess-boundaries.md`
  - 将 PR 队列恢复并细化为 `PR-A0 ~ PR-A15`
  - 同步更新 `task_plan.md`，把本轮记录改成“规范化修正后的 plan set”
- Current outcome:
  - 当前方案 A 已从“一份过大的大计划”修正成“总索引 + 多份子计划”的结构
  - `PR-A0 ~ PR-A15` 的顺序与分域边界都已经明确
  - 这一步当时尚未完成的 `writing-plans` reviewer / subagent plan 评审，已在后续 Phase 4 补齐并通过

## Session: 2026-04-03（PR-A0 active ledger 真相校准）

### Phase 1: 从 active ledger 主表移除已退场 shim
- **Status:** in_progress
- Actions taken:
  - 在 `tests/contract/test_removed_deprecated_shims.py` 补充 `test_active_ledger_does_not_list_removed_shims_as_active()`，先锁定 active ledger 不得继续列出 `settings/_legacy_all.py`、`core/logging_setup.py`、`notifier/config.py`
  - 确认红灯命中真实问题：`docs/compatibility-debt-ledger.md` 仍把 `CD-004 / CD-005 / CD-006` 留在 active ledger 主表
  - 已从 active ledger 主表与对应“下一步建议 / 暂时别删”旧叙述中移除这批已退场 shim 的活动债务记录
- Current outcome:
  - `PR-A0`：active ledger 主表不再继续把已退场 shim 伪装成“当前仍需治理中的 active debt”
  - 这次只修文档真相源，不触碰 shim 运行时边界

## Session: 2026-04-03（PR-A1 docs consistency contract）

### Phase 1: 锁死 active / archive / removed 文案边界
- **Status:** in_progress
- Actions taken:
  - 新增 `tests/contract/test_docs_compat_ledger_consistency.py`
  - 先看见红灯：active ledger 概览里仍残留 `已退场` 文案，说明主表和 archive 语义还没彻底分开
  - 已把 active ledger 概览改成“当前无 active compat / re-export 债务”口径，并补 `PR-A1` 文档记账
- Current outcome:
  - `PR-A1`：active ledger 主表不再回写 removed / retired 语义
  - 后续只要有人把 `已删除 / 已退场` 或已退场 shim 路径重新塞回主表，contract 就会直接报警

## Session: 2026-04-03（PR-A2 shared degraded semantics）

### Phase 1: 统一 degraded payload / helper / logging 字段
- **Status:** complete
- Actions taken:
  - 在 `core/exceptions/base.py` 新增 `DegradedContext`
  - 在 `core/exceptions/recovery.py` 新增 `build_degraded_context(...)`
  - 在 `core/logging/best_effort.py` 把 `degraded` payload 展开为统一的 `degraded_*` 字段，并保留 `trace_id / req_path / req_method` 与 throttling 行为
  - 新增 `tests/unit/test_degraded_result_logging.py`，按 red-green 锁定 shared degraded semantics 的标准字段、helper 与 logging 行为
- Current outcome:
  - `PR-A2`：shared degraded semantics 已集中到 `core/exceptions` 与 `core/logging`
  - 后续业务域只需复用统一 degraded payload / helper / logging 字段，不再各自手搓 fallback 语义

## Session: 2026-04-03（PR-A3 broad-exception guardrail）

### Phase 1: broad-exception baseline 与边界理由固化
- **Status:** complete
- Actions taken:
  - 新增 `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - 生成 `tools/baselines/broad_exception_paths.txt`，把 `services / application/usecases / web_access/executors` 当前扫描到的 broad catch 热点固化成 committed baseline
  - 为 `services/crawler/usecases.py::query_cd2_health` 与 `web_access/executors/stealth_backends/cloak_backend.py::run` 补充 human reason，明确后续分别由 `PR-A15 / PR-A16` 清理
  - 同步 `findings.md`，说明 shared degraded / best-effort boundary 不在本轮 broad-exception 扫描范围内
- Current outcome:
  - `PR-A3`：broad-exception baseline 已建立，后续每个 cleanup PR 都必须同步删除对应 baseline 条目

## Session: 2026-04-03（PR-A15 crawler boundary cleanup）

### Phase 1: 收窄 `query_cd2_health(...)` 的 broad catch
- **Status:** complete
- Actions taken:
  - 更新 `services/crawler/usecases.py`，将 `query_cd2_health(...)` 的异常集合收窄为 `ExternalServiceError / OSError / ValueError`
  - 更新 `tests/contract/test_no_broad_exception_outside_boundaries.py`，移除 `services/crawler/usecases.py::query_cd2_health` 的 tracked hotspot 理由
  - 更新 `tools/baselines/broad_exception_paths.txt`，删除 crawler 这条旧 allowlist 条目
  - 更新 `tests/unit/test_crawler_usecases_pr3.py`，锁定显式异常仍会 suppress，非白名单异常会继续向上抛出
- Current outcome:
  - `PR-A15`：crawler broad-exception 热点已从 baseline 退场
  - broad-exception 治理主线当前只剩 `web_access/executors/stealth_backends/cloak_backend.py::run` 这条 `PR-A16` 热点

## Session: 2026-04-03（PR-A16 web_access boundary cleanup）

### Phase 1: 收窄 `cloak_backend.py` 的非 boundary broad catch
- **Status:** complete
- Actions taken:
  - 更新 `web_access/executors/stealth_backends/cloak_backend.py`，将 `_maybe_handle_adult_gate(...)` 与 `run(...)` 的异常集合收窄为 `ExternalServiceError / OSError / TimeoutError / ValueError`
  - 更新 `tests/contract/test_no_broad_exception_outside_boundaries.py`，移除 `cloak_backend.py::run` 的 tracked hotspot 理由
  - 更新 `tools/baselines/broad_exception_paths.txt`，删除 web_access 这条旧 allowlist 条目
  - 更新 `tests/unit/web_access/test_cloak_backend_pr3.py`，锁定已知 adult gate 故障会降级，未知运行时异常会继续向上抛出
- Current outcome:
  - `PR-A16`：web_access broad-exception 热点已从 baseline 退场
  - Solution A 这轮 boundary-only broad catch cleanup 已完成闭环

## Session: 2026-04-03（PR-A11 / PR-A12 storage migrations）

### Phase 1: 建立 storage migration registry skeleton
- **Status:** complete
- Actions taken:
  - 新增 `tg_bot/storage/migrations/__init__.py`
    - 建立 `MigrationFn` 与 `MIGRATION_REGISTRY`
    - 先暴露 `share_map / offline / hotlist / failed_updates` 4 个域键
  - 新增 `tests/unit/test_storage_migration_registry.py`
    - 锁定 registry 至少包含上述 4 个 storage migration 域
  - 更新 `tg_bot/storage/schema.py`
    - 引入 registry 骨架，为后续分域迁移拆分预留聚合入口
- Current outcome:
  - `PR-A11`：storage migration 域边界已集中到 `MIGRATION_REGISTRY`
  - `schema.py` 从“所有迁移 owner 的唯一仓库”开始回退为聚合入口

### Phase 2: 抽出 `share_map` migrations
- **Status:** complete
- Actions taken:
  - 新增 `tg_bot/storage/migrations/share_map.py`
    - 收走 `SHARE_MAP_COLUMN_MIGRATIONS`
    - 收走 `SHARE_TMDB_MAP_V2_*`、`SHARE_CONTENT_HASH_BACKFILL_*`
    - 收走 `_backfill_share_content_hash(...) / _rebuild_share_tmdb_map_if_needed(...)`
  - 更新 `tg_bot/storage/schema.py`
    - 改成从 `tg_bot.storage.migrations.share_map` import 并调用 share-map owner
  - 更新 `tests/unit/test_storage_migration_registry.py`
    - 锁定 `schema.py` 必须显式 import `share_map` 子模块，且 `_backfill_share_content_hash` owner 已切到子模块
  - 更新 `tests/unit/test_share_map_compatibility_observability_prc.py`
    - 让 monkeypatch 面改为新的 `share_map` owner 模块
- Current outcome:
  - `PR-A12 Task 2`：share-map 迁移 SQL、content-hash 回填与表重建逻辑已独立成域模块
  - `schema.py` 不再继续直接持有 share-map 迁移实现细节

### Phase 3: 抽出 `offline` migrations
- **Status:** complete
- Actions taken:
  - 更新 `tests/unit/test_storage_migration_registry.py`
    - 先补 `test_schema_module_imports_offline_migrations()`，锁定 `schema.py` 必须 import `tg_bot.storage.migrations.offline`
    - 锁定 `def _migrate_offline_seen_columns` / `def _migrate_pending_offline_dup_columns` 不得继续留在 `schema.py`
    - 锁定 `schema._migrate_offline_seen_columns.__module__` 与 `schema._migrate_pending_offline_dup_columns.__module__` 必须指向 `tg_bot.storage.migrations.offline`
  - 新增 `tg_bot/storage/migrations/offline.py`
    - 收走 `_ensure_legacy_offline_seen_index(...)`
    - 收走 `_migrate_offline_seen_columns(...)`
    - 收走 `_migrate_pending_offline_dup_columns(...)`
    - 保留 `offline_seen.ts` 回填、`pending_offline_dup.key -> k` 兼容与 `time.time()` 补值语义
  - 更新 `tg_bot/storage/migrations/__init__.py`
    - 将 offline 3 个 owner 注册到 `MIGRATION_REGISTRY["offline"]`
  - 更新 `tg_bot/storage/schema.py`
    - 改成只 import + 调用 offline owner，移除本地实现与多余 `time` import
  - 更新 `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`
    - 将 `PR-A11`、`PR-A12 Task 2`、`PR-A12 Task 3` 的 5 步执行循环全部勾为完成
- Current outcome:
  - `PR-A12 Task 3`：offline migration owner 已从 `schema.py` 收口到 `tg_bot/storage/migrations/offline.py`
  - `schema.py` 继续变薄，但离线历史库兼容语义保持不变

### Phase 4: 抽出 `hotlist` migration
- **Status:** complete
- Actions taken:
  - 更新 `tests/unit/test_storage_migration_registry.py`
    - 先补 `test_schema_module_imports_hotlist_migrations()`，锁定 `schema.py` 必须 import `tg_bot.storage.migrations.hotlist`
    - 锁定 `HOTLIST_AUTO_STATE_BACKFILL` 与 `def _migrate_hotlist_auto_state` 不得继续留在 `schema.py`
    - 锁定 `schema._migrate_hotlist_auto_state.__module__` 必须指向 `tg_bot.storage.migrations.hotlist`
  - 新增 `tg_bot/storage/migrations/hotlist.py`
    - 收走 `HOTLIST_AUTO_STATE_BACKFILL`
    - 收走 `_migrate_hotlist_auto_state(...)`
    - 保留 `auto_state_v2` 回填与原有 `biz.warn_once(...)` 降级文案
  - 更新 `tg_bot/storage/migrations/__init__.py`
    - 将 `hotlist` owner 注册到 `MIGRATION_REGISTRY["hotlist"]`
  - 更新 `tg_bot/storage/schema.py`
    - 改成只 import + 调用 hotlist owner，移除本地回填常量与本地实现
  - 更新 `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`
    - 将 `PR-A13 Task 4` 的 5 步执行循环全部勾为完成
- Current outcome:
  - `PR-A13 Task 4`：hotlist migration owner 已从 `schema.py` 收口到 `tg_bot/storage/migrations/hotlist.py`
  - `schema.py` 不再继续承载 hotlist 的回填 SQL 与迁移实现

### Phase 5: 抽出 `failed_updates` migration
- **Status:** complete
- Actions taken:
  - 更新 `tests/unit/test_storage_migration_registry.py`
    - 先补 `test_schema_module_imports_failed_update_migrations()`，锁定 `schema.py` 必须 import `tg_bot.storage.migrations.failed_updates`
    - 锁定 `def _migrate_failed_update_columns` 不得继续留在 `schema.py`
    - 锁定 `schema._migrate_failed_update_columns.__module__` 必须指向 `tg_bot.storage.migrations.failed_updates`
  - 新增 `tg_bot/storage/migrations/failed_updates.py`
    - 收走 `_migrate_failed_update_columns(...)`
    - 保留 `failed_update.trace` 补列逻辑与原有 `biz.warn_once(...)` 文案
  - 更新 `tg_bot/storage/migrations/__init__.py`
    - 将 `failed_updates` owner 注册到 `MIGRATION_REGISTRY["failed_updates"]`
  - 更新 `tg_bot/storage/schema.py`
    - 改成只 import + 调用 failed-update owner，移除本地实现
  - 更新 `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`
    - 将 `PR-A13 Task 5` 的 5 步执行循环全部勾为完成
- Current outcome:
  - `PR-A13 Task 5`：failed-update migration owner 已从 `schema.py` 收口到 `tg_bot/storage/migrations/failed_updates.py`
  - `failed_update.trace` 历史迁移与 warning 文案继续保持原语义

### Phase 6: 薄化 `schema.py` 聚合入口
- **Status:** complete
- Actions taken:
  - 重写 `tests/unit/test_storage_migration_registry.py`
    - 保留 registry 域键断言
    - 新增 registry 必须指向各子模块真实 owner 的断言
    - 新增 `test_schema_module_only_wires_migration_registry()`，锁定 `schema.py` 必须通过 `for migration_group in MIGRATION_REGISTRY.values()` 做统一编排
    - 同时锁定 `schema.py` 不得继续直连 import `share_map / offline / hotlist / failed_updates` 子模块
  - 更新 `tg_bot/storage/schema.py`
    - 移除对子模块 owner 的直接 import
    - 移除 `_SHARE_MAP_MIGRATION_EXPORTS / _OFFLINE_MIGRATION_EXPORTS / _HOTLIST_MIGRATION_EXPORTS / _FAILED_UPDATE_MIGRATION_EXPORTS`
    - 将 `ensure_migration_markers(conn)` 改为统一遍历 `MIGRATION_REGISTRY.values()`
    - 将执行顺序调整为“core tables -> pending_choice 本地列迁移 -> registry migrations -> indexes”，避免旧库在 `last_ts` 索引处先炸
  - 更新 `tests/unit/test_share_map_compatibility_observability_prc.py`
    - share-map 观测测试改为直接调用 `share_map_migrations` 真实 owner，不再依赖 `schema` 过渡导出
  - 更新 `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md`
    - 将 `PR-A13 Task 6` 的 5 步执行循环全部勾为完成
- Current outcome:
  - `PR-A13 Task 6`：`schema.py` 已收口为 storage migration 的薄编排入口
  - `MIGRATION_REGISTRY` 现在成为 `share_map / offline / hotlist / failed_updates` 迁移执行的唯一聚合真相
  - `2026-04-02-solution-a-storage-migrations.md` 的 6 个 task 已全部完成

## Test / Command Results（2026-04-03 PR-A11 / PR-A12 storage migrations）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py tests/unit/test_storage_schema_pr5.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/share_map.py tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m py_compile tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/share_map.py tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py` | passed | ✓ |
| `git diff --check` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_storage_schema_pr5.py` | failed（先红后绿；红灯命中 `schema.py` 尚未 import offline 子模块） / passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/offline.py tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m py_compile tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/offline.py tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `git diff --check` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_webhook_outbox_shadow_migration.py` | failed（先红后绿；红灯命中 `schema.py` 尚未 import hotlist 子模块） / passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/hotlist.py tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m py_compile tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/hotlist.py tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `git diff --check` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_storage_schema_pr5.py tests/unit/test_webhook_outbox_shadow_migration.py` | failed（先红后绿；红灯命中 `schema.py` 尚未 import failed_updates 子模块） / passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/failed_updates.py tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m py_compile tg_bot/storage/schema.py tg_bot/storage/migrations/__init__.py tg_bot/storage/migrations/failed_updates.py tests/unit/test_storage_migration_registry.py` | passed | ✓ |
| `git diff --check` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py` | failed（红灯命中 `schema.py` 仍未改成 registry 循环编排） | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_migration_registry.py tests/unit/test_storage_schema_pr5.py tests/unit/test_share_map_compatibility_observability_prc.py tests/unit/test_webhook_outbox_shadow_migration.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/storage/schema.py tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m py_compile tg_bot/storage/schema.py tests/unit/test_storage_migration_registry.py tests/unit/test_share_map_compatibility_observability_prc.py` | passed | ✓ |
| `git diff --check` | passed | ✓ |

## Session: 2026-04-03（PR-A14 share resolver compat owner cutover）

### Phase 1: 复核 `decide.py` thin delegate 与 `flow_types.py` owner 边界
- **Status:** complete
- Actions taken:
  - 复核 `docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md`
    - 确认 `PR-A14` 计划要求的 4 个 task 里，代码侧目标是 `decide.py` 继续做 thin delegate，`decision_rules.py / flow_types.py` 继续作为 canonical owner
  - 复核源码现状：
    - `application/usecases/share_resolver/decide.py`
    - `application/usecases/share_resolver/decision_rules.py`
    - `application/usecases/share_resolver/flow_types.py`
  - 复核 share-resolver 定向回归：
    - `tests/unit/test_decide_decision_rules_direct_submodules_pr178.py`
    - `tests/unit/test_share_resolver_hotspots_pr16.py`
    - `tests/property/test_pre_resolve_properties.py`
- Current outcome:
  - `PR-A14`：代码边界已满足计划目标，`decide.py` 继续只保留 thin delegate / monkeypatch 面
  - `decision_rules.py` 与 `flow_types.py` 继续承接 share-resolver 的 canonical owner 职责

### Phase 2: 同步 Solution A 台账与计划状态
- **Status:** complete
- Actions taken:
  - 先跑失败检查：
    - `python3 - <<'PY' ... assert 'PR-A14' in text and 'thin delegate' in text ... PY`
    - 红灯确认 `progress.md` 尚未记录 `PR-A14`
  - 更新 `findings.md`
    - 补入 `PR-A14` 收口结论，明确 `decide.py` 只保留 thin delegate / monkeypatch 面
  - 更新 `progress.md`
    - 补入 `PR-A14` 的执行记录与验证结果
  - 更新 `docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md`
    - 将 4 个 task 的 5 步执行循环全部勾为完成
- Current outcome:
  - `PR-A14`：share resolver compat owner 收口事实已同步进 Solution A 的计划与交付台账
  - `2026-04-02-solution-a-share-resolver.md` 现在与仓库实际状态一致，不再是假待办

## Test / Command Results（2026-04-03 PR-A14 share resolver compat owner cutover）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py` | passed（含 `integration.py` 预期 `DeprecationWarning`） | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_pre_resolve_properties.py` | passed | ✓ |
| `python3 - <<'PY' ... assert 'PR-A14' in text and 'thin delegate' in text ... PY` | failed（预期红灯；命中 `progress.md` 漏记） | ✓ |

## Session: 2026-04-03（PR-A7 / PR-A8 forward bridge split）

### Phase 1: 复核 forward bridge 路由、jobs 与 presenter 已完成拆分
- **Status:** complete
- Actions taken:
  - 复核 `docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md`
    - 确认 `PR-A7` 目标是抽出 auth / subscription routes
    - 确认 `PR-A8` 目标是抽出后台 jobs 与 response presenter，并把 `routes.py` 收薄
  - 复核当前分支提交：
    - `dae9e16` `refactor: preserve forward bridge route dependency order`
    - `7ee13b6` `refactor: extract forward bridge background jobs`
    - `1814952` `refactor: extract forward bridge presenter and thin routes`
  - 复跑 forward bridge 定向验证：
    - `tests/unit/test_forward_bridge_route_split.py`
    - `tests/property/test_forward_properties.py`
    - `tests/contract/test_forward_bridge_legacy_attr_boundary.py`
- Current outcome:
  - `PR-A7 / PR-A8`：forward bridge 的路由 owner、后台 jobs 和 presenter 已按计划拆开
  - `forward_bridge/routes.py` 已回退成薄 router 装配入口

## Session: 2026-04-03（PR-A9 / PR-A10 settings runtime split）

### Phase 1: 复核 settings runtime facade 收薄与 owner 切分
- **Status:** complete
- Actions taken:
  - 复核 `docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md`
    - 确认 `PR-A9` 目标是抽出 binding / reload owner
    - 确认 `PR-A10` 目标是抽出 rescue / health owner，并把 `runtime.py` 收成 facade
  - 复核当前分支提交：
    - `6366505` `refactor: split settings runtime binding and reload owners`
    - `37a0eee` `refactor: split settings runtime rescue and health owners`
  - 复跑 settings runtime 定向验证：
    - `tests/unit/test_settings_runtime_split.py`
    - `tests/contract/test_settings_runtime_validity.py`
    - `tests/unit/test_compat_observability.py`
- Current outcome:
  - `PR-A9 / PR-A10`：settings runtime 的 binding / reload / rescue / health owner 已全部切到独立模块
  - `settings/runtime.py` 现在只保留 facade 与运行时公共入口

## Test / Command Results（2026-04-03 PR-A7 ~ PR-A10 plan sync）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_split.py tests/property/test_forward_properties.py tests/contract/test_forward_bridge_legacy_attr_boundary.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_settings_runtime_split.py tests/contract/test_settings_runtime_validity.py tests/unit/test_compat_observability.py` | passed | ✓ |

## Session: 2026-04-03（PR-A4 dashboard loader split）

### Phase 1: 复核 dashboard provider / helper / assembler 已完成拆分
- **Status:** complete
- Actions taken:
  - 复核 `docs/superpowers/plans/2026-04-02-solution-a-dashboard.md`
    - 确认 `PR-A4` 目标是抽出 Emby provider、health/label helper 与 weekly assembler，并把 loader 收成 thin orchestration
  - 复核当前分支提交：
    - `84b7351` `refactor: extract dashboard emby provider`
    - `0829ea2` `refactor: extract dashboard health and label helpers`
    - `ab234b0` `refactor: thin dashboard loader orchestration`
    - `17a42df` `test: lock dashboard loader delegation`
  - 复跑 dashboard 定向验证：
    - `tests/unit/test_dashboard_view_models_pr3.py`
- Current outcome:
  - `PR-A4`：dashboard loader 拆分目标已达成
  - `services/pages/dashboard_service_loader.py` 已回退成薄 orchestrator

## Session: 2026-04-03（PR-A5 / PR-A6 dedup scanner source split）

### Phase 1: 复核 dedup scanner source owner 已完成切分
- **Status:** complete
- Actions taken:
  - 复核 `docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md`
    - 确认 `PR-A5` 目标是抽出 cloud115 / emby adapter
    - 确认 `PR-A6` 目标是抽出 progress、enrich/filter helper 与 selector 外观
  - 复核当前分支提交：
    - `db336c5` `fix: keep dedup scanner sources live end-to-end`
    - `007d485` `fix: keep dedup scan startup on live modules`
  - 复跑 dedup scanner 定向验证：
    - `tests/unit/test_scanner_sources_refactor.py`
    - `tests/property/test_parallel_scan_properties.py`
    - `tests/property/test_incremental_scan.py`
    - `tests/unit/test_dedup_scan_store_pr8.py`
    - `tests/unit/test_dedup_scanner_pr15.py`
- Current outcome:
  - `PR-A5 / PR-A6`：dedup scanner source 拆分目标已达成
  - `scanner_sources.py` 现在只保留 orchestrator / selector 外观，adapter 与 helper owner 已回到子模块

## Test / Command Results（2026-04-03 PR-A4 ~ PR-A6 plan sync）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dashboard_view_models_pr3.py` | passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/property/test_parallel_scan_properties.py tests/property/test_incremental_scan.py tests/unit/test_dedup_scan_store_pr8.py tests/unit/test_dedup_scanner_pr15.py` | passed | ✓ |

## Session: 2026-04-03（deprecated shim 相对导入漏检补修）

### Phase 1: 补齐相对导入 guardrail 并清理 notifier 内部残留旧入口
- **Status:** complete
- Actions taken:
  - 先跑全量 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q`
    - 红灯命中 `tests/contract / tests/integration / tests/property / tests/unit` 共 `19` 个 collection error
    - 根因统一收口为：`notifier.models` 这个已删除 shim 仍被 `notifier` 包内部若干真实运行路径通过 `from .models ...` / `from ..models ...` 相对导入命中
  - 先补红灯用例到 `tests/contract/test_no_deprecated_imports.py`
    - 新增 `test_relative_deprecated_imports_are_detected(...)`
    - 明确锁定 `notifier/hooked_notifier.py` 的 `from .models ...`
    - 明确锁定 `notifier/telegram/telegram_notifier.py` 的 `from ..models ...`
  - 再补 guardrail 根因修复
    - 给 `check_file_for_deprecated_imports(...)` 新增相对导入解析，`ImportFrom(level>0)` 现在会还原成真实模块名再比对 deprecated 黑名单
    - 违规输出现在会额外带上解析后的模块名，避免只看到源码行还得人工猜它到底命中了哪个旧入口
  - 清理 `notifier` 包内部残留旧入口
    - 将 `hooked_notifier.py`、`utils.py`、`metadata/*`、`notifiers/*`、`templates/*`、`telegram/telegram_notifier.py` 里仍指向已删除 `notifier.models` shim 的相对导入，统一切回 `domain.models`
  - 复跑回归
    - `tests/contract/test_no_deprecated_imports.py` 新增相对导入场景转绿
    - 复跑 `tests/contract/test_removed_deprecated_shims.py`、`tests/contract/test_frontend_route_exists.py`、`tests/property/test_mask_sensitive_properties.py`
    - 复跑 `tests/unit/test_delivery_notify_defaults.py`、`tests/unit/test_dispatch_pr5.py`、`tests/unit/test_mediainfo_pr_e3.py`、`tests/unit/test_notifier_pipeline_pr6.py`、`tests/unit/test_step_runner.py`
    - 最后再跑一遍全量 `pytest -q`
- Current outcome:
  - `notifier.models` 这批 post-retire 残留相对导入已从真实运行路径清空
  - `tests/contract/test_no_deprecated_imports.py` 现在不再只会抓字面量旧入口，也能抓住 `from .models` / `from ..models` 这类相对导入命中的 deleted shim
  - deprecated shim 退场这条线从“字面量审计为 0”补到了“全量 `pytest` 也重新跑通”

## Test / Command Results（2026-04-03 deprecated shim 相对导入漏检补修）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q` | failed（预期红灯；`19` 个 collection error，统一命中已删除 `notifier.models` shim 的相对导入残留） / passed（补修后复跑全绿，附带 `integration.py` 既有 `DeprecationWarning` 2 条） | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/contract/test_no_deprecated_imports.py -k 'relative_deprecated_imports_are_detected or dynamic_deprecated_imports_are_detected' -vv` | failed（预期红灯；新增相对导入场景最初未被抓住） / passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py tests/contract/test_removed_deprecated_shims.py tests/contract/test_frontend_route_exists.py tests/property/test_mask_sensitive_properties.py tests/unit/test_delivery_notify_defaults.py tests/unit/test_dispatch_pr5.py tests/unit/test_mediainfo_pr_e3.py tests/unit/test_notifier_pipeline_pr6.py tests/unit/test_step_runner.py` | passed | ✓ |

## Session: 2026-04-03（repo-wide import hygiene follow-up）

### Phase 1: 补齐全仓 `ruff` 暴露的 import hygiene 尾巴
- **Status:** complete
- Actions taken:
  - 在 `deprecated shim` 相对导入补修已经转绿后，继续跑全仓 `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .`
    - 红灯命中 `core/logging/best_effort.py`
    - 红灯命中 `services/dedup/api/scan.py`
    - 红灯命中 `services/dedup/services/scanner.py`
    - 红灯命中 `services/dedup/services/scanner_control.py`
    - 红灯命中 `services/dedup/services/scanner_sources.py`
  - 根因复核：
    - 前 4 个文件都是 import block 顺序未按 `ruff` 期望整理
    - `scanner_sources.py` 额外残留 1 个未使用的 `scanner_progress` import
    - 未发现运行时副作用依赖，只属于 repo-wide import hygiene 尾巴
  - 用 `ruff --fix` 做最小收口
    - 统一整理上述 5 个文件的 import block
    - 删除 `services/dedup/services/scanner_sources.py` 中未使用的 `scanner_progress` import
  - 复跑仓级验证
    - `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .`
    - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q`
- Current outcome:
  - 当前分支已经不只是定向 contract / 定向 pytest 转绿，而是全仓 `ruff` 与全量 `pytest` 都 fresh 通过
  - 这轮 follow-up 清掉的是仓级静态检查尾巴，不涉及新的业务逻辑改动

## Test / Command Results（2026-04-03 repo-wide import hygiene follow-up）
| Command | Actual | Status |
|---------|--------|--------|
| `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` | failed（预期红灯；命中 5 个 import hygiene hotspot，共 6 个问题） / passed | ✓ |
| `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q` | passed（附带 `integration.py` 既有 `DeprecationWarning` 2 条） | ✓ |

## Session: 2026-04-05（Crawler run handler follow-ups 联合计划）

### Phase 1: Skills / 上下文 / worktree 对齐
- **Status:** complete
- Actions taken:
  - 读取并按当前任务使用相关 skills：
    - `using-superpowers`
    - `brainstorming`
    - `planning-with-files`
    - `writing-plans`
    - `subagent-driven-development`
    - `dispatching-parallel-agents`
  - 确认本轮工作目录：
    - `/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2`
  - 确认分支：
    - `codex/hotspot-governance-t1t2`
  - 确认 worktree 干净
  - 读取现有 `task_plan.md / findings.md / progress.md`
  - 读取联合 spec：
    - `docs/superpowers/specs/2026-04-05-crawler-run-handler-followups-design.md`
- Current outcome:
  - 本轮实现前置条件已对齐，可以按既有 approved spec 写联合计划

### Phase 2: 联合 implementation plan 编写与 review loop
- **Status:** complete
- Actions taken:
  - 新建联合计划：
    - `docs/superpowers/plans/2026-04-05-crawler-run-handler-followups.md`
  - 自检计划颗粒度、文件边界、验证命令与 review 顺序
  - 派发只读 reviewer 子代理审查计划与 spec
  - 第一轮 reviewer 指出阻塞问题：
    - `services/cloud115/usecases.py` 的无参 `test_cookie()` 仍被 `admin/routes_config.py:704`、`admin/routes_cloud115.py:20` 调用
    - 计划如果直接把模块级 `test_cookie` 改成强制显式 cookie，会让现有 admin route 兼容策略失焦
  - 按 reviewer 反馈修计划：
    - 明确采用“显式 probe helper + 无参兼容 wrapper”方案
    - 将 `admin/routes_config.py`、`admin/routes_cloud115.py` 列为只读参考文件
    - 在 Task 2 中补写：
      - 显式 cookie 链路不回退 settings 的 service-level regression
      - 无参 wrapper 继续兼容 admin route 的 regression
  - 使用同一 reviewer 做整份计划复审
  - reviewer 结论：`Approved`
  - 关闭已完成 reviewer 子代理，避免闲置
- Current outcome:
  - 联合计划已按 superpowers 标准通过 review
  - 下一步可以正式进入 Task 1 `run_plan_once`

## Test / Command Results（2026-04-05 Crawler run handler follow-ups / planning）
| Command | Actual | Status |
|---------|--------|--------|
| `git status --short --branch` | `## codex/hotspot-governance-t1t2` | ✓ |
| `$(command -v python3 || command -v python) ~/.codex/skills/planning-with-files/scripts/session-catchup.py "$PWD"` | skipped（Codex session catchup 未实现原生解析） | ✓ |

### Phase 3: Task 1 `run_plan_once` 实现、复审与提交
- **Status:** complete
- Actions taken:
  - 派发 implementer 子代理按 TDD 落地 Task 1
  - 第一轮实现完成后，派发 spec reviewer 与 code quality reviewer
  - code quality reviewer 指出 2 个 Important 问题：
    - `crawler.runtime` 局部导入在 `except crawler_runtime.PlanNotFoundError` 场景下可能把原始导入异常盖成 `UnboundLocalError`
    - 404 用例只手工伪造异常，没有锁住真实 `get_plan() -> None` 执行路径
  - 将 review 问题回同一个 implementer 修复
  - 修复后重新跑 spec re-review 与 code quality re-review，二者均通过
  - 主代理 fresh verification 复跑通过后，仅 stage 本刀 4 个代码/测试文件并提交
- Current outcome:
  - `Task 1` 已完成并提交：
    - `2081f4a` `refactor(crawler): 收口 run_plan_once 异常语义边界`
  - 当前进入 `Task 2 test_115`

## Test / Command Results（2026-04-05 Task 1 / run_plan_once）
| Command | Actual | Status |
|---------|--------|--------|
| `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_run_plan_once.py tests/unit/test_crawler_admin_handlers_pr10.py -k 'run_plan_once' -q` | `6 passed` | ✓ |
| `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_runs_endpoints_pr2.py tests/unit/test_crawler_admin_chains_pr123.py -k 'run_once' -q` | `3 passed` | ✓ |
| `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/contract/test_no_broad_exception_outside_boundaries.py -q` | `6 passed` | ✓ |
| `git diff --check` | passed | ✓ |

### Phase 4: Task 2 `test_115` 实现、复审与提交
- **Status:** complete
- Actions taken:
  - 派发 implementer 子代理按 TDD 落地 Task 2
  - 第一轮实现完成后，派发 spec reviewer 与 code quality reviewer
  - code quality reviewer 指出 3 个问题：
    - `asyncio.gather(..., return_exceptions=True)` 在 Python 3.12 下可能把 `CancelledError` 漏成返回值
    - `close()` 失败 warning 被静默 suppress，丢失可观测性
    - service-level 测试只锁 happy path，没有锁住真正变更的失败/取消语义
  - 将 review 问题回同一个 implementer 修复
  - 修复后重新跑 spec re-review 与 code quality re-review，二者均通过
  - 主代理 fresh verification 复跑通过后，仅 stage 本刀 5 个代码/测试文件并提交
- Current outcome:
  - `Task 2` 已完成并提交：
    - `dde18b4` `fix(crawler): 收口 test_115 cookie 解析与 probe 边界`
  - 本轮联合计划中的两刀代码收口已全部完成

## Test / Command Results（2026-04-05 Task 2 / test_115）
| Command | Actual | Status |
|---------|--------|--------|
| `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_115.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_cloud115_usecases_test_cookie.py -k 'test_115 or test_cookie' -q` | `..`（命令退出码 `0`） | ✓ |
| `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_115.py tests/unit/test_cloud115_usecases_test_cookie.py tests/unit/test_cloud115_template_and_usecase_live_prefixes_pr82.py -q` | `..`（命令退出码 `0`） | ✓ |
| `uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/contract/test_no_broad_exception_outside_boundaries.py -q` | `6 passed` | ✓ |
| `git diff --check` | passed | ✓ |
