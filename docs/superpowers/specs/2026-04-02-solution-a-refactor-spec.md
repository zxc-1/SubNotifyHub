# Solution A Refactor Spec

## 背景

方案 A 针对当前仓库里最典型的“屎山成因”做治理：compat 壳继续冒充 owner、兜底日志和 broad catch 到处冒、God module 把 protocol / orchestration / adapter / presenter 揉在一起，导致后续每次补功能都只能继续往屎堆上糊。

这次规格不要求“一口气推倒重来”，而是要求把后续重构切成可以独立落地、独立回归、独立回滚的小 PR，并且每个 PR 都有明确的 owner 文件、失败测试、最小实现和固定验证命令。

## 目标

1. 将旧版过度压缩的 `PR-A0 ~ PR-A7` 重新拆回可执行粒度。
2. 把独立子系统拆成各自 plan，避免一个 plan 同时覆盖多个互不相干的域。
3. 为每个 plan 提供零上下文执行者也能照做的任务分解。
4. 不回退仓库现有 strict-alignment、compat contract、guardrail 与 observability 成果。

## 约束

- 每个 PR 只允许覆盖一个主域；共享基础设施只允许跟单一主域同行。
- 所有计划都要走 TDD 路线：先红测，再最小实现，再回归，再提交。
- 所有涉及 compat / fallback / alias / broad catch 的改动，必须同步更新 `findings.md` 与 `progress.md`。
- 非 boundary 层不允许新增裸 `except Exception`。
- 不允许无证据删除 compat 入口；没有观测和 contract 的对象只能先收口 owner，不能直接硬删。

## 活跃计划集

| PR | 计划文件 | 子域 | 交付物 |
| --- | --- | --- | --- |
| `PR-A0` | `docs/superpowers/plans/2026-04-02-solution-a-docs-governance.md` | active ledger 真相校准 | active ledger 不再把已退场 shim 记成 active |
| `PR-A1` | `docs/superpowers/plans/2026-04-02-solution-a-docs-governance.md` | docs consistency contract | active / archive 边界被 contract 锁死 |
| `PR-A2` | `docs/superpowers/plans/2026-04-02-solution-a-shared-degraded-semantics.md` | shared degraded 语义 | `DegradedContext`、恢复语义和 best-effort 日志统一 |
| `PR-A3` | `docs/superpowers/plans/2026-04-02-solution-a-broad-exception-guardrail.md` | broad-exception 护栏 | service/usecase 层 broad catch contract |
| `PR-A4` | `docs/superpowers/plans/2026-04-02-solution-a-dashboard.md` | dashboard 拆分 | loader 仅保留 orchestration |
| `PR-A5` | `docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md` | dedup source adapter | `cloud115` / `emby` source 分离 |
| `PR-A6` | `docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md` | dedup progress/enrich/filter | orchestrator 进一步瘦身 |
| `PR-A7` | `docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md` | auth / subscription routes | `routes.py` 只保留 router 装配 |
| `PR-A8` | `docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md` | jobs / presenter | route 文件不再直接持有后台任务和响应塑形 |
| `PR-A9` | `docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md` | binding / reload | `runtime.py` 回退为 facade |
| `PR-A10` | `docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md` | rescue / health | safe-mode 与 health 逻辑拆出 |
| `PR-A11` | `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md` | migration registry | schema registry 成型 |
| `PR-A12` | `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md` | share_map / offline | 高命中迁移先拆组 |
| `PR-A13` | `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md` | hotlist / failed_updates | storage migration 分域完成 |
| `PR-A14` | `docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md` | share resolver compat owner | `decide.py` 继续薄化 |
| `PR-A15` | `docs/superpowers/plans/2026-04-02-solution-a-crawler-boundaries.md` | crawler boundary cleanup | crawler 域 broad catch 收口到显式异常 / degraded |
| `PR-A16` | `docs/superpowers/plans/2026-04-02-solution-a-web-access-boundaries.md` | web_access boundary cleanup | stealth backend 非 boundary broad catch 收口 |

## 非目标

- 本轮不做 UI 改版、不引入新业务能力、不替换既有数据库、不批量移除外部兼容入口。
- 本轮不重做已完成的 `PR-10 ~ PR-18` 历史治理成果，只在其上继续削热点。

## 验收标准

1. 活跃 plan 全部带 `## File Map`、`### Task N`、5 步循环、定向命令、提交命令。
2. 活跃 plan 全部带 `## Review Loop` 与 `## Execution Handoff`。
3. 每个 plan 的文件边界、目标模块和验证命令足够让零上下文工程师独立执行。
4. rollout index 只做索引，不再冒充 executable plan。
