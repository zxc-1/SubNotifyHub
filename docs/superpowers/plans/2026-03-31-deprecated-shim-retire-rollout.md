# Deprecated Shim Retire Rollout（2026-03-31）

## 1. 目标

- 这份计划只服务 `CD-004 / CD-005 / CD-006`：
  - `settings._legacy_all`
  - `core.logging_setup / core.bizlogger_adapter / core.env_store`
  - `notifier.config / notifier.models / notifier.services / notifier.security`
- 初始目标不是“立刻删 shim”，而是把后续 retire 判断做成可执行动作：
  - 谁负责确认外部调用方
  - 看哪些观测字段
  - 观察多久
  - 什么条件达成后才允许从 `keep` / `remove-later` 往下推进

## 2. 当前基线

- 仓内 retire gate 已自动化：
  - [tests/contract/test_deprecated_shim_retire_gate.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_retire_gate.py)
- 仓内审计基线已明确：
  - [tools/audit_deprecated_shim_surface.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py)
  - `2026-04-02` 退场后当前 `actual_imports` 已为 `0`
  - `runtime / tools / scripts` 为 `0`
  - `2026-04-03` 补修说明：此前 audit / guardrail 只覆盖字面量旧入口，没有覆盖 `notifier` 包内 `from .models` / `from ..models` 这类相对导入；现已补齐相对导入解析，并将残留运行时导入统一切回 `domain.models`，全量 `pytest -q` 已重新通过
- shim import 观测已统一：
  - [core/compat_observability.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/core/compat_observability.py)
  - 统一事件名：`deprecated_shim_import_hit`
  - 关键字段：`shim_module`、`canonical_target`、`caller_module`、`caller_file`、`caller_line`
- 本机工作区附加盘点基线（`2026-03-31`）：
  - `/Users/dala/Desktop/项目` 排除当前仓库与本地备份后，未发现 shim 命中
  - `/Users/dala/Desktop` 排除当前仓库与本地备份后，未发现 shim 命中
  - 已用 `python -m tools.sweep_external_deprecated_shims ... --json` 统一复核，累计扫描 `588` 个文件，`actual_imports / text_references` 均为 `0`
- external consumer tracker 已从纯占位推进到“外部确认完成 + 已直接退场”的已关闭状态
- `2026-04-02` 再按 `settings / core / notifier` 三个责任域分别执行 `python -m tools.sweep_external_deprecated_shims ... --owner-group <group> --as-of 2026-04-02 --tracker-markdown` 做二次复核：
  - 三组输出一致，`scanned_files=599`
  - `actual_imports / text_references` 仍为 `0`
  - 本机可见范围未检出新的 `deprecated_shim_import_hit` 运行日志样本
  - tracker 已补齐 `dala` 的临时 owner 认领、首轮 import-hit 留档、`2026-04-02` 中期复核记录，以及直接退场后的 `已关闭` 状态回填

换句话说，仓内旧路已经锁住了，外部确认也已经完成；且 `2026-04-02` 已按仓库维护人明确指令跳过观察窗口，直接删除 8 个 deprecated shim。`2026-04-03` 又补修了 delete 之后才暴露出来的相对导入漏检口子，现在后续主要剩历史台账留痕与防回归门禁维护。

### 2.1 建议首轮排期（起点：2026-03-31）

| 日期 | 建议动作 | 说明 |
| --- | --- | --- |
| `2026-03-31` | 发出 owner 认领 | 在 tracker 里补齐 `Settings / Core / Notifier owner` 对应认领人 |
| `2026-04-01` | 完成首轮认领 | 至少把认领人、认领截止、首轮动作填完，别再留白 |
| `2026-04-06` | 首周 review | 回看第一周 `deprecated_shim_import_hit`，补周报区与 review 模板 |
| `2026-04-13` | 第二周 review | 继续核对新增 caller 来源与迁移计划，判断 `CD-004` 是否接近 `14` 天观察窗 |
| `2026-04-14` | `CD-004` 预审窗口 | 仅当连续 `14` 天为 `0` 且外部迁移确认完成时，才允许讨论下一步 retire 评审 |

`CD-005 / CD-006` 不给拍脑袋的固定下线日期，默认从 `2026-03-31` 起每周复盘，直到跨过连续 `2` 个小版本观察窗。

## 3. 执行分阶段

### Phase R1：外部调用方盘点

- 负责人：
  - `CD-004`：Settings owner
  - `CD-005`：Core owner
  - `CD-006`：Notifier owner
- 启动顺序：
  - 先在 external consumer tracker 的“首轮 owner 认领模板”里补齐认领人、认领截止和首轮动作
  - 再按 observability runbook 拉最近一轮 `deprecated_shim_import_hit`
  - 最后再把命中来源回填到 tracker 的外部调用方追踪表
- 盘点对象：
  - 仓库外脚本
  - 部署侧自定义脚本 / cron
  - 插件或二次开发包
  - 团队内部其他仓库的直接导入
- 需要沉淀的结果：
  - 调用方名称
  - 当前使用的旧入口
  - 预期迁移目标
  - 负责人
  - 计划迁移时间
- 当前进度（截至 `2026-04-02`）：
  - 本机 `Desktop / 项目` 与 `Desktop` 工作区已完成两轮附加盘点，当前未发现仓外 shim 命中
  - `dala` 已临时认领 `Settings / Core / Notifier owner` 三组责任域，tracker 的 `4.0 / 4.1 / 4.3 / 5.0 / 5.1` 已补到可继续交接的状态
  - 首轮 `deprecated_shim_import_hit` 本机可见范围检索已留档，当前未见新的 caller 样本
  - deploy / cron / 私仓范围已完成外部确认，当前未发现继续依赖这些 shim 的外部调用方
  - `2026-04-02` 已按仓库维护人明确指令跳过观察窗口，并完成 shim 删除与 contract 收口

### Phase R2：import-hit 观察窗口

- `2026-04-02` 更新：
  - 本阶段已被仓库维护人明确豁免
  - 不再要求继续等待 `deprecated_shim_import_hit` 的时间窗证据，直接进入退场执行

- 观察对象：
  - 所有 `deprecated_shim_import_hit`
- 必看字段：
  - `shim_module`：到底谁还在命中旧 shim
  - `caller_module / caller_file / caller_line`：具体调用源是谁
  - `canonical_target`：应该迁到哪
- 建议做法：
  - 如果线上已有日志平台，直接按 `事件 = deprecated_shim_import_hit` 建检索
  - 如果没有集中日志，至少保留应用日志 grep 方案，按 `deprecated_shim_import_hit` 和 `shim_module` 做周期盘点
- 建议节奏：
  - 每周固定复盘一次
  - 每次复盘输出“命中总数 + 调用方列表 + 是否已建迁移单”

### Phase R3：迁移确认

- 对每个仍命中的外部调用方，至少确认三件事：
  - 是否还在活跃使用
  - 是否已经知道 canonical 替代入口
  - 是否有明确迁移时间点
- 如果调用方长期无人认领：
  - 不要脑补“应该没人用了”
  - 保守处理，继续留在 `keep` / `remove-later`

### Phase R4：retire 决策

- 只有同时满足下面条件，才进入“可以讨论 remove-later / remove”的决策会：
  1. retire gate contract 持续通过
  2. 仓内 `runtime / tools / scripts` 真实导入持续为 `0`
  3. `deprecated_shim_import_hit` 在约定观察窗口内持续为 `0`，或由仓库维护人明确批准跳过观察窗口
  4. 外部调用方迁移确认已完成
  5. 发布说明和迁移对照已同步

## 4. 推荐观察窗口

| 兼容债 | 观察窗口 | 理由 |
| --- | --- | --- |
| `CD-004` | 连续 `14` 天 | Settings 入口通常命中面更集中，适合按天窗观察 |
| `CD-005` | 连续 `2` 个小版本 | Core re-export 更容易被脚本或集成偷着用，按版本窗更稳妥 |
| `CD-006` | 连续 `2` 个小版本 | Notifier 顶层 shim 对外暴露面更广，按版本窗更保守 |

## 5. 每周复盘模板

```md
## Deprecated Shim Weekly Review

- 周期：
- 审核人：

### Hit Summary
- `settings._legacy_all`：
- `core.logging_setup / core.bizlogger_adapter / core.env_store`：
- `notifier.config / models / services / security`：

### New External Consumers
- 调用方：
- shim：
- canonical：
- 负责人：
- 预计迁移时间：

### Decision
- 继续观察 / 催迁移 / 暂不推进 retire
```

优先直接使用 external consumer tracker 里的“import-hit 周报区”和“首周 review 记录模板”，别再另起一份临时表格把 owner 绕晕。

### 5.1 首轮交付物

首轮 review 至少要看到下面这些东西，不然不算真正开始执行：

- tracker 里三组 owner 都已认领
- 至少一轮 `deprecated_shim_import_hit` 检索结果
- 每个 shim 组至少有一条“当前外部调用方状态”记录
- 第一周 review 结论已经写回 tracker

截至 `2026-04-02`，这 4 项都已经补齐，并已在仓库维护人明确批准下跳过观察窗口直接完成删除。

### 5.2 按 owner 划分的首轮完成定义

- `Settings owner`
  - 至少完成 `settings._legacy_all` 的 1 次外部仓库 / 脚本目录盘点
  - `CD-004` 对应行已补齐状态、证据和下周动作
- `Core owner`
  - 至少完成 `core.logging_setup / core.bizlogger_adapter / core.env_store` 的 1 次合并盘点
  - `CD-005` 对应行已补齐状态、证据和下周动作
- `Notifier owner`
  - 至少完成 `notifier.config / models / services / security` 的 1 次合并盘点
  - `CD-006` 对应行已补齐状态、证据和下周动作

## 6. 交付物清单

- 迁移对照：
  - [2026-03-31-deprecated-shim-migration-map.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md)
- 外部调用方 tracker：
  - [2026-03-31-deprecated-shim-external-consumer-tracker.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md)
- observability runbook：
  - [2026-03-31-deprecated-shim-observability-runbook.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md)
- 仓内 retire gate：
  - [test_deprecated_shim_retire_gate.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_retire_gate.py)
- 仓级审计：
  - [audit_deprecated_shim_surface.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py)
- import-hit 观测：
  - [compat_observability.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/core/compat_observability.py)

## 7. 一句话结论

- 外部确认和仓内审计都已经完成。
- `2026-04-02` 已按仓库维护人明确指令跳过观察窗口并删除 8 个 deprecated shim；retire gate 现已升级为“仓内任何真实导入都不允许再出现”。
