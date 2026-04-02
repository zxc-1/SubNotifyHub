# PR-A / CD-011 发布摘要（2026-03-31）

## 1. 结论先说

- `PR-A / CD-011` 这轮兼容债治理已经通过：
  - 近线定向回归
  - 全仓 `contract / property / integration / pytest`
  - guardrail 总跑
  - 本地 release 打包
- 当前仓库级静态风格门禁也已经全绿：
  - `ruff check .` 已全绿
  - `ruff format --check .` 已全绿
- 所以最准确的发布口径是：
  - 如果发布标准看重“功能 / 契约 / 集成 / 打包 / guardrail”，这轮已经具备发布条件
  - 如果发布标准要求“全仓 Ruff / format 也必须全绿”，这轮当前同样已经满足

## 2. 这次主要完成了什么

- `share_resolver` 主链 owner 已回正，`integration.py / snapshot.py / pre_resolve_support.py` 这类 compat facade 已退成 runtime delegate。
- `hints_core / hints_support / hints_pack_flow / hints_parts` 的 helper owner / facade 边界已经收顺，不再一边扛 canonical、一边继续挂 compat 壳。
- 被同名包目录彻底遮蔽的 `application/usecases/share_resolver/hints.py` shadow module 已删除，避免继续制造假入口幻觉。
- `tg_bot/features/share/resolver/__init__.py` 与 11 个 module shim 已统一改成 direct import live package / live submodule，不再经父包或包根 alias 二传。
- 新补了 deprecated import guardrail：
  - 不只抓静态 `import`
  - 也抓直写字符串的 `importlib.import_module("...")` 和 `__import__("...")`
  - 同时豁免专门验证 deprecated shim 的合法 contract 边界测试，避免门禁误伤自己人
- deprecated shim retire gate 也已经自动化：
  - `runtime / tools / scripts` 的真实旧 shim 导入继续锁死为 `0`
  - tests 侧只允许 shim boundary contract 的 `6` 处动态导入留存

## 3. 已完成验证

### A 档

- 近线定向 unit / contract / shim smoke 已完成。

### B 档

- 已通过：
  - `ruff check .`
  - `ruff format --check .`
  - `compileall -q .`
  - `tools.prepack_check`
  - `tools.check_layering --baseline`
  - `tools.check_layering_imports`
  - `tools.check_modularity --paths application/usecases/share_resolver tg_bot/features/share tg_bot/features/crawler/__init__.py tg_bot/features/hdhive/__init__.py tg_bot/features/type_hub/__init__.py`
  - `tools.scan_swallowed_exceptions --brief --paths application/usecases/share_resolver tg_bot/features/share`

### C 档

- 已通过：
  - `pytest -q tests/contract`
  - `pytest -q tests/property`
  - `pytest -q tests/integration`
  - `pytest -q`
  - `tools.run_guardrails`
  - `tools.build_release --out dist`
- 打包产物：
  - `dist/emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz`

## 4. 当前状态

- 全仓测试、契约、property、integration、guardrail、打包、`ruff check .` 与 `ruff format --check .` 都已通过。
- `tools.run_guardrails` 第一次失败是因为本轮验证产生了 `.pytest_cache / .ruff_cache / __pycache__`，清理后已转绿，这不是源码问题。
- 同日稍早的 repo-wide Ruff / format 历史债也已经收口完成；当前已不存在发布前的仓库级静态风格阻塞。
- deprecated shim 的仓内 retire gate 已自动化，不再停留在“后续补门禁”的状态。

## 5. 迁移提示

这轮没有硬删旧入口，但仓内 guardrail 和审计已经进一步收紧。对外部调用方，建议尽快从下面这些旧入口迁出：

| 旧入口 | 建议迁移目标 |
| --- | --- |
| `settings._legacy_all` | `settings.all` / `settings.runtime` |
| `notifier.config` | `settings.all` / `settings.runtime` |
| `notifier.models` | `domain.models` |
| `notifier.services` | `notifier.service.*` |
| `notifier.security` | `core.admin_auth` |
| `core.logging_setup` | `core.logging` |
| `core.bizlogger_adapter` | `core.logging` |
| `core.env_store` | `core.storage` |

更完整的替换示例、模块导入写法和 retire gate 见：

- [2026-03-31-deprecated-shim-migration-map.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md)
- [2026-03-31-deprecated-shim-external-consumer-tracker.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md)
- [2026-03-31-deprecated-shim-observability-runbook.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md)

## 6. 推荐后续动作

1. 如果当前目标是尽快发版：
   - 直接基于当前结果出 PR 说明与发布说明
   - 可以明确写“功能、契约、集成、打包、guardrail 与全仓 Ruff / format 门禁均已通过”
2. 如果当前目标是把发布清单全打绿：
   - 当前已经全绿
   - 后续只需做 PR 合并沟通、发布说明和外部迁移提示收尾
3. 如果当前目标是继续推进 compat 治理：
   - retire gate 已经自动化，不需要再回头草拟仓内门禁
   - 重点转到外部调用方迁移确认与 `deprecated_shim_import_hit` 连续观察窗口
   - 直接按 migration map + tracker + observability runbook 这三件套往下执行，不要再把后续动作写成空气话术
   - 外部盘点优先直接用 `python -m tools.sweep_external_deprecated_shims ... --owner-group <settings|core|notifier> --as-of 2026-03-31 --tracker-markdown` 生成 owner 专属回填表格
   - 建议首轮节奏按 `2026-04-01` 完成 owner 认领、`2026-04-06` 完成首周 review、`2026-04-14` 做 `CD-004` 预审检查

全仓 Ruff / format 历史债的拆分建议见：

- [2026-03-31-repo-ruff-format-debt-backlog.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-repo-ruff-format-debt-backlog.md)
