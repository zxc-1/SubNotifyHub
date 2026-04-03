# PR Title

refactor: complete solution a rollout

## Summary

- 完成 Solution A 全量收口，补齐 docs governance、shared degraded semantics、broad-exception guardrail 与对应台账
- 完成 dashboard、dedup scanner、forward bridge、settings runtime、storage migrations、share resolver 的拆分与 facade 收薄
- 完成 crawler / web_access boundary cleanup，移除 `query_cd2_health` 与 `cloak_backend.py::run` 的 broad-exception baseline 热点

## Branch / Commit

- Branch: `codex/solution-a-rollout-finish`
- Core rollout commit: `9799621` `refactor: complete solution a rollout`
- Local delivery follow-up commits:
  - `0f9bc38` `chore: ignore local rollout bundles`
  - `e549d3a` `docs: add local rollout import guide`
  - `d47f766` `docs: trim delivery guide formatting`
  - `f9eb8a4` `docs: refresh local rollout artifacts`
- 当前分支头提交可用 `git rev-parse --short HEAD` 查询

## Test Plan

- [x] `.venv/bin/python -m ruff check core/exceptions/base.py core/exceptions/recovery.py core/logging/best_effort.py services/pages/dashboard_service_loader.py services/pages/dashboard services/dedup/services/scanner_sources.py services/dedup/services/scanner_sources_cloud115.py services/dedup/services/scanner_sources_emby.py forward_bridge/routes.py forward_bridge/routes_auth.py forward_bridge/routes_subscription.py forward_bridge/jobs.py forward_bridge/presenters.py settings/runtime.py settings/runtime_binding.py settings/runtime_reload.py settings/runtime_rescue.py settings/runtime_health.py tg_bot/storage/schema.py tg_bot/storage/migrations application/usecases/share_resolver services/crawler/usecases.py web_access/executors/stealth_backends/cloak_backend.py tests/contract/test_docs_compat_ledger_consistency.py tests/contract/test_removed_deprecated_shims.py tests/unit/test_degraded_result_logging.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_dashboard_service_loader_refactor.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_forward_bridge_route_split.py tests/unit/test_settings_runtime_split.py tests/unit/test_storage_migration_registry.py tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_crawler_usecases_pr3.py tests/unit/web_access/test_stealth_backends.py tests/property/test_pre_resolve_properties.py`
- [x] `.venv/bin/python -m pytest -q tests/contract/test_docs_compat_ledger_consistency.py tests/contract/test_removed_deprecated_shims.py tests/unit/test_degraded_result_logging.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_dashboard_service_loader_refactor.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_forward_bridge_route_split.py tests/unit/test_settings_runtime_split.py tests/unit/test_storage_migration_registry.py tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_crawler_usecases_pr3.py tests/unit/web_access/test_stealth_backends.py tests/property/test_pre_resolve_properties.py`
- [x] `git diff --check`

## Notes

- 当前仓库尚未配置 `origin`，因此本轮未执行远端推送与 PR 创建
- 已额外导出本地 bundle：`.codex-artifacts/solution-a-rollout-finish.bundle`
- 交付附件补充提交：
  - `e549d3a` `docs: add local rollout import guide`
  - `d47f766` `docs: trim delivery guide formatting`
