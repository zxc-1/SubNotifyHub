# Solution A Refactor Rollout Index

## 作用

这份文件现在是 **rollout index**，不再参与 `writing-plans` 的 executable plan 审查。真正可执行的 implementation plans 只保留在 `docs/superpowers/plans/` 下的活跃计划集。

## 为什么旧版被降级成索引

- 旧版文件只有 PR 列表、推荐顺序和 stop conditions，没有 `## File Map`、`### Task N` 和 5 步执行循环。
- `writing-plans` 的 reviewer 已明确指出：它更像说明页，而不是可执行 plan。
- 因此本文件被移出活跃计划目录，只保留“全局视图”和“活跃/归档计划入口”。

## 共享规格

- 规格文件：`docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`

## 活跃计划集

| PR | 计划文件 | 说明 |
| --- | --- | --- |
| `PR-A0 ~ PR-A1` | `docs/superpowers/plans/2026-04-02-solution-a-docs-governance.md` | 文档台账与 docs contract |
| `PR-A2` | `docs/superpowers/plans/2026-04-02-solution-a-shared-degraded-semantics.md` | degraded 语义基础设施 |
| `PR-A3` | `docs/superpowers/plans/2026-04-02-solution-a-broad-exception-guardrail.md` | broad exception 护栏 |
| `PR-A4` | `docs/superpowers/plans/2026-04-02-solution-a-dashboard.md` | dashboard provider / assembler 拆分 |
| `PR-A5 ~ PR-A6` | `docs/superpowers/plans/2026-04-02-solution-a-dedup-scanner.md` | dedup scanner adapter / progress / enrich / filter |
| `PR-A7 ~ PR-A8` | `docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md` | forward bridge routes / jobs / presenters |
| `PR-A9 ~ PR-A10` | `docs/superpowers/plans/2026-04-02-solution-a-settings-runtime.md` | settings runtime 分域 |
| `PR-A11 ~ PR-A13` | `docs/superpowers/plans/2026-04-02-solution-a-storage-migrations.md` | storage migration registry 与分域迁移 |
| `PR-A14` | `docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md` | share resolver compat owner cleanup |
| `PR-A15` | `docs/superpowers/plans/2026-04-02-solution-a-crawler-boundaries.md` | crawler boundary cleanup |
| `PR-A16` | `docs/superpowers/plans/2026-04-02-solution-a-web-access-boundaries.md` | web_access boundary cleanup |

## 归档计划

- `docs/superpowers/archive/2026-04-02-solution-a-foundation-guardrails.md`
- `docs/superpowers/archive/2026-04-02-solution-a-crawler-webaccess-boundaries.md`

这两份文件只保留为“第一次拆分尝试”的历史记录，不再作为活跃计划使用。

## 推荐执行顺序

1. `PR-A0`
2. `PR-A1`
3. `PR-A2`
4. `PR-A3`
5. `PR-A4`
6. `PR-A5`
7. `PR-A6`
8. `PR-A7`
9. `PR-A8`
10. `PR-A9`
11. `PR-A10`
12. `PR-A11`
13. `PR-A12`
14. `PR-A13`
15. `PR-A14`
16. `PR-A15`
17. `PR-A16`

## 统一门禁

- `pytest -q tests/contract`
- 各域对应的 `tests/unit` / `tests/property`
- `ruff check`
- `python -m py_compile`

## 第一轮评审结论

- 日期：`2026-04-03`
- reviewer：`plan-document-reviewer`
- 结果：`Issues Found`
- 关键问题：
  - rollout 冒充 plan
  - foundation 与 crawler/web_access scope 过大
  - 多个子计划 Step 3 仍然写得过粗
  - review loop 与 execution handoff 缺失

## 第二轮目标

- 只让活跃计划集进入第二轮 reviewer 审查。
- 确认每份 plan 都能让零上下文执行者不靠脑补直接开工。

## 第二轮评审结论

- 日期：`2026-04-03`
- reviewer：`plan-document-reviewer`
- 结果：`Approved`
- 收口动作：
  - `share-resolver` 计划补入 `findings.md / progress.md` 同步 task
  - 修复 `share-resolver` 台账检查文案与目标文案不一致的问题
- 当前状态：
  - 活跃计划集已通过 `writing-plans` review loop
  - 可以直接向人类提供 `Subagent-Driven` / `Inline Execution` 两种执行选项
