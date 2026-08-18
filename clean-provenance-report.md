# Clean provenance stage report

> 这是 provenance 阶段当时的 RED/GREEN 实施记录。后续 remediation 已完成运行时 bootstrap、移除单文件 legacy fallback、接入 STRM catalog/result index 并补齐 restart/retry 状态机；最终状态以 `docs/superpowers/plans/2026-08-17-dedup-crawler-remediation.md` 为准。

## Outcome

本阶段已把 dedup clean 的核心后端合同推进到 provenance-aware plan / executor 形态：

- 新增 `MediaProvenance` 来源事实模型，区分 `owned` / `shared_reference` / `unresolved` / `not_applicable`。
- 新增不可变 `CleanPlan` / `CleanExecutionResult` 模型与 SQLite clean ledger。
- 新增 `CleanPlanService.preview()`，preview 冻结 provenance、远端动作、本地 quarantine 路径和源文件 fingerprint，不执行副作用。
- 新增 `CleanExecutor`，按 `remote succeeded -> local quarantine` 顺序执行；远端失败不会移动 STRM，也不会报告完整成功。
- `/admin/api/dedup/clean/preview` 已从旧 `Cleaner.preview_clean` 改为 `CleanPlanService.preview`，返回 `{plan_id, task_id, items, summary, status, expires_at}` plan 合同。
- `/admin/api/dedup/clean/execute` 已收口为只接收 `{plan_id}`，并调用注入的 `CleanExecutor`。
- `/admin/api/dedup/files/{file_id}/clean` 在 `CleanPlanService` 可用时创建单文件 plan；不可用时保留旧 FileOps 路径作为阶段性兼容。
- 稳定错误码覆盖空/非 object JSON、缺 action、非法 action、缺 plan_id、非法 `local_action`、move target cid 等输入校验。

## Key files changed

### Production

- `services/dedup/models/provenance.py`
- `services/dedup/models/clean_plan.py`
- `services/dedup/models/media.py`
  - 增加 `parent_id`、`provenance`，并扩展 `data_source` 到 `115 | emby | local | unknown`。
  - 该文件原始行尾为 CRLF；为通过仓库 `git diff --check`，本阶段统一为 LF，无 BOM。
- `services/dedup/models/__init__.py`
- `services/dedup/services/provenance_resolver.py`
- `services/dedup/services/clean_plan_service.py`
  - 增加 `get_clean_plan_service()` / `set_clean_plan_service()` 工厂注入点，供 API 测试与后续 bootstrap 接入。
- `services/dedup/services/local_quarantine.py`
- `services/dedup/services/clean_executor.py`
- `services/dedup/stores/clean_plan_store.py`
- `services/dedup/api/clean.py`
- `services/dedup/api/files.py`

### Tests

- `tests/unit/dedup/test_provenance_resolver.py`
- `tests/unit/dedup/test_clean_plan_service.py`
- `tests/unit/dedup/test_clean_executor.py`
- `tests/unit/dedup/test_local_quarantine.py`
- `tests/unit/test_dedup_clean_api.py`
- `tests/unit/test_dedup_files_api.py`
- `tests/unit/test_dedup_clean_task_id.py`
- `tests/unit/test_dedup_models_utils_barrel_r2_contract.py`
- `tests/unit/test_dedup_package_live_exports_pr66.py`
- `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`

## RED evidence

已先写失败测试再实现：

1. provenance / plan 初始 RED：
   - `tests/unit/dedup/test_provenance_resolver.py`
   - `tests/unit/dedup/test_clean_plan_service.py`
   - 初始失败原因为缺少 `services.dedup.services.provenance_resolver` 和 `services.dedup.models.clean_plan`。
2. executor / quarantine 初始 RED：
   - `tests/unit/dedup/test_clean_executor.py`
   - `tests/unit/dedup/test_local_quarantine.py`
   - 初始失败原因为缺少 executor/local move 持久化行为。
3. preview -> execute plan 合同补充 RED：
   - 命令：
     ```bash
     PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_clean_api.py::test_clean_preview_alias_returns_persisted_plan_contract tests/unit/test_dedup_clean_api.py::test_clean_preview_requires_plan_service_without_legacy_fallback tests/unit/test_dedup_clean_api.py::test_preview_plan_id_can_be_executed_without_recomputing_request tests/unit/test_dedup_files_api.py::test_clean_single_file_uses_plan_service_contract_when_available tests/unit/test_dedup_clean_task_id.py::test_clean_preview_alias_propagates_task_id tests/unit/test_dedup_clean_task_id.py::test_clean_preview_alias_strips_task_id_before_store_and_clean_request
     ```
   - RED 结果：`6 failed`，失败点均为 API 尚未暴露/使用 `get_clean_plan_service`。

## GREEN verification

最终验证均在 worktree 根目录执行：`/Users/dala/Desktop/项目/SubNotifyHub/.worktrees/clean-provenance`。

1. preview -> execute plan 合同补充测试：
   ```bash
   PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_clean_api.py::test_clean_preview_alias_returns_persisted_plan_contract tests/unit/test_dedup_clean_api.py::test_clean_preview_requires_plan_service_without_legacy_fallback tests/unit/test_dedup_clean_api.py::test_preview_plan_id_can_be_executed_without_recomputing_request tests/unit/test_dedup_files_api.py::test_clean_single_file_uses_plan_service_contract_when_available tests/unit/test_dedup_clean_task_id.py::test_clean_preview_alias_propagates_task_id tests/unit/test_dedup_clean_task_id.py::test_clean_preview_alias_strips_task_id_before_store_and_clean_request
   ```
   Result: `6 passed`.

2. Clean / files / task_id API 合同：
   ```bash
   PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_clean_api.py tests/unit/test_dedup_files_api.py tests/unit/test_dedup_clean_task_id.py
   ```
   Result: passed.

3. Full related pytest set:
   ```bash
   PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m pytest -q tests/unit/dedup/test_provenance_resolver.py tests/unit/dedup/test_clean_plan_service.py tests/unit/dedup/test_clean_executor.py tests/unit/dedup/test_local_quarantine.py tests/unit/test_dedup_clean_api.py tests/unit/test_dedup_files_api.py tests/unit/test_dedup_clean_task_id.py tests/unit/test_dedup_models_utils_barrel_r2_contract.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py tests/unit/test_dedup_package_live_exports_pr66.py
   ```
   Result: passed.

4. Ruff lint:
   ```bash
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m ruff check --no-cache services/dedup/models/provenance.py services/dedup/models/clean_plan.py services/dedup/models/media.py services/dedup/models/__init__.py services/dedup/services/provenance_resolver.py services/dedup/services/clean_plan_service.py services/dedup/services/local_quarantine.py services/dedup/services/clean_executor.py services/dedup/stores/clean_plan_store.py services/dedup/api/clean.py services/dedup/api/files.py tests/unit/dedup/test_provenance_resolver.py tests/unit/dedup/test_clean_plan_service.py tests/unit/dedup/test_clean_executor.py tests/unit/dedup/test_local_quarantine.py tests/unit/test_dedup_clean_api.py tests/unit/test_dedup_files_api.py tests/unit/test_dedup_clean_task_id.py tests/unit/test_dedup_models_utils_barrel_r2_contract.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py tests/unit/test_dedup_package_live_exports_pr66.py
   ```
   Result: `All checks passed!`

5. Ruff format check:
   ```bash
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m ruff format --check --no-cache services/dedup/models/provenance.py services/dedup/models/clean_plan.py services/dedup/models/media.py services/dedup/models/__init__.py services/dedup/services/provenance_resolver.py services/dedup/services/clean_plan_service.py services/dedup/services/local_quarantine.py services/dedup/services/clean_executor.py services/dedup/stores/clean_plan_store.py services/dedup/api/clean.py services/dedup/api/files.py tests/unit/dedup/test_provenance_resolver.py tests/unit/dedup/test_clean_plan_service.py tests/unit/dedup/test_clean_executor.py tests/unit/dedup/test_local_quarantine.py tests/unit/test_dedup_clean_api.py tests/unit/test_dedup_files_api.py tests/unit/test_dedup_clean_task_id.py tests/unit/test_dedup_models_utils_barrel_r2_contract.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py tests/unit/test_dedup_package_live_exports_pr66.py
   ```
   Result: `21 files already formatted`.

6. Whitespace check:
   ```bash
   git diff --check -- services/dedup/models/provenance.py services/dedup/models/clean_plan.py services/dedup/models/media.py services/dedup/models/__init__.py services/dedup/services/provenance_resolver.py services/dedup/services/clean_plan_service.py services/dedup/services/local_quarantine.py services/dedup/services/clean_executor.py services/dedup/stores/clean_plan_store.py services/dedup/api/clean.py services/dedup/api/files.py tests/unit/dedup/test_provenance_resolver.py tests/unit/dedup/test_clean_plan_service.py tests/unit/dedup/test_clean_executor.py tests/unit/dedup/test_local_quarantine.py tests/unit/test_dedup_clean_api.py tests/unit/test_dedup_files_api.py tests/unit/test_dedup_clean_task_id.py tests/unit/test_dedup_models_utils_barrel_r2_contract.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py tests/unit/test_dedup_package_live_exports_pr66.py
   ```
   Result: passed, no output.

7. Cleanup:
   ```bash
   npm run clean
   ```
   Result: `[OK] transients is clean`.

## API contract notes

- `POST /admin/api/dedup/clean/preview`
  - Required: JSON object with `file_ids` and explicit `action`.
  - Optional: `target_dir`, `local_action`, `task_id`.
  - Returns plan data, not legacy dry-run counters.
  - If `CleanPlanService` is not injected, returns `503 dedup.clean.plan_service_unavailable` instead of silently falling back to old cleaner.

- `POST /admin/api/dedup/clean/execute`
  - Required: `{ "plan_id": "..." }`.
  - Missing old-style `{file_ids, action}` returns `400 dedup.clean.plan_required`.
  - Uses injected `CleanExecutor`; terminal plan re-execute is handled by persisted result.

- `POST /admin/api/dedup/files/{file_id}/clean`
  - Requires JSON object and explicit `action`.
  - When `CleanPlanService` is available, builds `CleanPlanRequest(file_ids=(file_id,), ...)` and returns the same plan shape as batch preview.
  - When `CleanPlanService` is not available, legacy FileOps path remains for stage compatibility.

## Remaining gaps / risks

- Runtime bootstrap is not yet wired to construct and inject real `CleanPlanService` / `CleanExecutor` dependencies. Until that is done, `/clean/preview` returns `dedup.clean.plan_service_unavailable` in an unconfigured runtime.
- `/files/{file_id}/clean` still has a legacy fallback when plan service is absent; this is intentional for this stage but should be removed once bootstrap is complete.
- Full restart reconcile is not complete: `remote_state=unknown` / `reconcile_file_action()` behavior from the plan remains future work.
- `StrmCatalogStore` persistent migration and 115 inventory exact-ownership enrichment were not implemented in this bounded slice.
- Frontend plan preview modal/store integration was explicitly out of the current write boundary and remains pending.
- Integration tests under `tests/integration/` from Task 6 were not added in this stage.
- `services/dedup/models/media.py` line endings were normalized from CRLF to LF to satisfy both `ruff format --check` and `git diff --check`; this increases the displayed diff size for that file but does not change runtime behavior beyond the provenance fields.
