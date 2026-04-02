# Deprecated Shim External Consumer Tracker（2026-03-31）

## 1. 用法

- 这份台账只追踪 `CD-004 / CD-005 / CD-006` 的仓外调用方。
- 仓内 retire gate 与 repo audit 已经锁住主干，不需要在这里重复记录仓内测试结果。
- 每次复盘只做三件事：
  - 更新外部调用方状态
  - 更新 `deprecated_shim_import_hit` 观察结果
  - 判断是否满足 `remove-later / remove` 前置条件

### 1.1 状态字典

| 状态 | 什么时候用 | 不该怎么用 |
| --- | --- | --- |
| `待 owner 认领` | 责任域已知，但还没补齐实际认领人 | 不能假装已经开始观察 |
| `已认领待盘点` | 已有 owner，但外部调用方清单还没补齐 | 不能直接写成低风险 |
| `迁移中` | 已确认外部调用方，且有明确迁移时间 | 不能没有计划日期 |
| `待验证` | 调用方声称迁完了，等下一轮 import-hit / 回归验证 | 不能等同于已完成 |
| `可预审` | 观察窗口、迁移确认、发布口径都满足 | 不能跳过 runbook 检查 |
| `已关闭` | retire 评审已过，或明确确认不再存在外部消费 | 需要留最终证据 |

### 1.2 字段填写约定

| 字段 | 没发现外部调用方时怎么写 | 已发现时怎么写 |
| --- | --- | --- |
| `外部调用方` | ``未发现（截至 YYYY-MM-DD）`` | 写系统名、脚本名、仓库名或任务名 |
| `当前状态` | `已认领待盘点` 或 `待验证` | 按状态字典选，不要自造新状态 |
| `计划迁移时间` | ``无需迁移，待观察窗口验证`` | 明确日期，不要只写“本周”“近期” |
| `最新证据` | ``YYYY-MM-DD owner 盘点未发现仓外消费`` | 记录 import-hit、owner 确认或迁移反馈 |
| `备注` | 写清盘点范围 | 写阻塞项、依赖方或风险 |

## 2. 当前仓内基线

| 项目 | 当前状态 | 证据 |
| --- | --- | --- |
| 仓内 retire gate | 已自动化 | [test_deprecated_shim_retire_gate.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_retire_gate.py) |
| 仓内 `runtime / tools / scripts` 真实导入 | `0` | [audit_deprecated_shim_surface.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py) |
| tests 侧 boundary contract 动态导入 | `6` 处 | [test_notifier_shim_boundaries.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py)、[test_settings_legacy_all_boundary.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py) |
| import-hit 观测事件 | 已统一 | [compat_observability.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/core/compat_observability.py) |

### 2.1 本地工作区盘点基线（2026-03-31）

| 范围 | 盘点方式 | 结果 |
| --- | --- | --- |
| `/Users/dala/Desktop/项目`（排除当前仓库与本地备份） | `rg` 扫代码 / 脚本 / 配置文件中的 shim import 与动态导入 | 未发现 `CD-004 / CD-005 / CD-006` 旧入口命中 |
| `/Users/dala/Desktop`（排除当前仓库与本地备份） | `rg` 扫代码 / 脚本 / 配置文件中的 shim import 与动态导入 | 未发现 `CD-004 / CD-005 / CD-006` 旧入口命中 |

这只能说明“本机当前桌面工作区没扫到明显外部消费”，不等于部署机目录、私有仓或其他机器上绝对没有。

补充：同日已实际执行 [tools/sweep_external_deprecated_shims.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/sweep_external_deprecated_shims.py)，对 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop` 做统一复核；在排除当前仓库与本地备份后，共扫描 `588` 个文件，`actual_imports / text_references` 均为 `0`。

补充：`2026-04-02` 又按 `settings / core / notifier` 三个 owner 责任域分别执行 `python -m tools.sweep_external_deprecated_shims ... --owner-group <group> --as-of 2026-04-02 --tracker-markdown` 做二次复核；三组输出一致，累计 `scanned_files=599`，`actual_imports / text_references` 仍为 `0`。同日再对 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop` 做 `deprecated_shim_import_hit / shim_module / caller_file` 关键词检索，本机可见范围未发现新的运行日志样本；当前仍待 deploy / cron / 私仓侧继续确认。

### 2.2 建议首轮排期（起点：2026-03-31）

| 日期 | 默认动作 | 最低交付 |
| --- | --- | --- |
| `2026-03-31` | 发出 owner 认领 | 明确 `Settings / Core / Notifier owner` 对应认领人 |
| `2026-04-01` | 完成首轮认领 | 填完“首轮 owner 认领模板” |
| `2026-04-06` | 完成首周 review | 填完“import-hit 周报区”与“首周 review 记录模板” |
| `2026-04-13` | 完成第二周 review | 更新新增 caller 来源、迁移计划与风险结论 |
| `2026-04-14` | `CD-004` 预审检查 | 仅在连续 `14` 天零命中时，才考虑 retire 预审 |

`CD-005 / CD-006` 默认继续每周复盘，直到跨过连续 `2` 个小版本观察窗。

### 2.3 按 owner 的本周任务清单

| 责任域 | 本周必须完成 | 证据落点 | 完成标准 |
| --- | --- | --- | --- |
| `Settings owner` | 确认 `settings._legacy_all` 已退场并留档 | 本文档的 `3 / 4 / 5 / 6` | `CD-004` 状态写成 `已关闭`，并补齐删除证据 |
| `Core owner` | 确认 `core.logging_setup / core.bizlogger_adapter / core.env_store` 已退场并留档 | 本文档的 `3 / 4 / 5 / 6` | `CD-005` 三个 shim 均标记 `已关闭`，并补齐删除证据 |
| `Notifier owner` | 确认 `notifier.config / models / services / security` 已退场并留档 | 本文档的 `3 / 4 / 5 / 6` | `CD-006` 四个 shim 均标记 `已关闭`，并补齐删除证据 |

## 3. 兼容债总览

| 兼容债 | shim | canonical | 负责人 | 观察窗口 | 当前仓内状态 | 当前仓外状态 |
| --- | --- | --- | --- | --- | --- | --- |
| `CD-004` | `settings._legacy_all` | `settings.all` / `settings.runtime` | `dala（Settings owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-005` | `core.logging_setup` | `core.logging` | `dala（Core owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-005` | `core.bizlogger_adapter` | `core.logging` | `dala（Core owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-005` | `core.env_store` | `core.storage` | `dala（Core owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-006` | `notifier.config` | `settings.all` / `settings.runtime` | `dala（Notifier owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-006` | `notifier.models` | `domain.models` | `dala（Notifier owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-006` | `notifier.services` | `notifier.service.process` | `dala（Notifier owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |
| `CD-006` | `notifier.security` | `core.admin_auth` | `dala（Notifier owner / 仓库维护人）` | `已跳过（2026-04-02 用户确认）` | shim 文件已删除；仓内真实导入 `0` | `2026-04-02 外部调用方确认完成；同日按用户确认直接退场` |

## 4. 外部调用方追踪表

| 兼容债 | shim | 外部调用方 | 场景 | 当前状态 | 负责人 | 计划迁移时间 | 最新证据 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `CD-004` | `settings._legacy_all` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + deploy / cron / 私仓确认）` | `本机 Desktop 工作区 + deploy / cron / 私仓已确认` | `已关闭` | `dala（Settings owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-005` | `core.logging_setup` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + deploy / 初始化脚本 / 私仓确认）` | `本机 Desktop 工作区 + deploy / 初始化脚本 / 私仓已确认` | `已关闭` | `dala（Core owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-005` | `core.bizlogger_adapter` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + 日志集成脚本 / 私仓确认）` | `本机 Desktop 工作区 + 日志集成脚本 / 私仓已确认` | `已关闭` | `dala（Core owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-005` | `core.env_store` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + 环境变量写盘脚本 / 私仓确认）` | `本机 Desktop 工作区 + 环境变量写盘脚本 / 私仓已确认` | `已关闭` | `dala（Core owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-006` | `notifier.config` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + deploy / 旧配置脚本 / 私仓确认）` | `本机 Desktop 工作区 + deploy / 旧配置脚本 / 私仓已确认` | `已关闭` | `dala（Notifier owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-006` | `notifier.models` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + 模板 / 序列化脚本 / 私仓确认）` | `本机 Desktop 工作区 + 模板 / 序列化脚本 / 私仓已确认` | `已关闭` | `dala（Notifier owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-006` | `notifier.services` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + 处理链脚本 / cron / 私仓确认）` | `本机 Desktop 工作区 + 处理链脚本 / cron / 私仓已确认` | `已关闭` | `dala（Notifier owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |
| `CD-006` | `notifier.security` | `未发现（截至 2026-04-02，已完成 Desktop 工作区 + 口令脚本 / 管理脚本 / 私仓确认）` | `本机 Desktop 工作区 + 口令脚本 / 管理脚本 / 私仓已确认` | `已关闭` | `dala（Notifier owner / 仓库维护人）` | `2026-04-02 已删除` | `2026-04-02 dala 用 tools.sweep_external_deprecated_shims 复核 /Users/dala/Desktop/项目 与 /Users/dala/Desktop，scanned_files=599，actual_imports=0，text_references=0；同日完成外部确认后，按用户明确要求跳过观察窗口，已删除 shim 文件并补跑 retire gate / removed shim contract / audit，actual_imports=0` | `已删除；若仍有漏网外部调用方，将直接暴露为 ModuleNotFoundError` |

### 4.1 首轮 owner 认领模板

| 兼容债 | shim 范围 | 默认责任域 | 当前认领人 | 认领截止 | 首轮动作 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `CD-004` | `settings._legacy_all` | `Settings owner` | `dala` | `2026-04-02（已认领）` | `外部确认已完成；按用户确认跳过观察窗口并完成删除` | `由仓库维护人代管并收口` |
| `CD-005` | `core.logging_setup / core.bizlogger_adapter / core.env_store` | `Core owner` | `dala` | `2026-04-02（已认领）` | `外部确认已完成；按用户确认跳过观察窗口并完成删除` | `由仓库维护人代管并收口` |
| `CD-006` | `notifier.config / models / services / security` | `Notifier owner` | `dala` | `2026-04-02（已认领）` | `外部确认已完成；按用户确认跳过观察窗口并完成删除` | `由仓库维护人代管并收口` |

### 4.2 最新证据填写示例

| 场景 | `最新证据` 推荐写法 |
| --- | --- |
| 暂未发现调用方 | ``2026-04-01 owner 盘点 deploy 仓 / cron / 插件目录，暂未发现仓外消费`` |
| 只看到 import-hit | ``2026-04-06 import-hit: shim=notifier.config caller_file=/opt/jobs/legacy_sync.py caller_line=18`` |
| 已确认调用方 | ``2026-04-06 owner 确认：deploy 仓 cron 仍直接 import core.logging_setup`` |
| 已迁移待验证 | ``2026-04-10 owner 反馈已改到 core.logging，待下轮零命中验证`` |
| 可进入预审 | ``2026-04-14 连续 14 天零命中，外部迁移确认完成，可预审`` |

### 4.3 首轮盘点记录模板

| 责任域 | 本次盘点范围 | 使用命令 | 结果摘要 | 下一步 |
| --- | --- | --- | --- | --- |
| `Settings owner` | `本机 Desktop 工作区 + deploy 仓 / cron / plugin 目录` | ``python -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --owner-group settings --as-of 2026-04-02 --tracker-markdown`` | `2026-04-02：统一脚本复核未发现命中（scanned_files=599）；同日外部范围确认完成并删除 shim` | `已删除，无后续动作` |
| `Core owner` | `本机 Desktop 工作区 + 运维脚本 / 初始化脚本 / 下游集成仓` | ``python -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --owner-group core --as-of 2026-04-02 --tracker-markdown`` | `2026-04-02：统一脚本复核未发现命中（scanned_files=599）；同日外部范围确认完成并删除 shim` | `已删除，无后续动作` |
| `Notifier owner` | `本机 Desktop 工作区 + 旧配置脚本 / 序列化脚本 / 处理链脚本` | ``python -m tools.sweep_external_deprecated_shims /Users/dala/Desktop/项目 /Users/dala/Desktop --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ --owner-group notifier --as-of 2026-04-02 --tracker-markdown`` | `2026-04-02：统一脚本复核未发现命中（scanned_files=599）；同日外部范围确认完成并删除 shim` | `已删除，无后续动作` |

补充说明：`2026-03-31` 已先用显式排除当前仓库与本地备份的本地遍历脚本复核一次，随后再用 [tools/sweep_external_deprecated_shims.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/sweep_external_deprecated_shims.py) 对 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop` 做统一复核；两次结果一致，未发现新增仓外 shim 命中。

如果要扫多个 deploy / cron / 私仓目录，优先直接用 [tools/sweep_external_deprecated_shims.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/sweep_external_deprecated_shims.py) 出统一摘要；如果想直接生成可粘贴进 `4.3 / 5.1` 的表格，直接加 `--tracker-markdown`，别再手抄一堆 `rg` 把排除路径写串了。

## 5. import-hit 周报区

| 周期 | shim | hit 总数 | 最新 caller_module | 最新 caller_file | 处理结论 | 负责人 |
| --- | --- | --- | --- | --- | --- | --- |
| `2026-03-31 ~ 2026-04-06` | `settings._legacy_all` | `0（本机 + deploy / cron / 私仓已确认）` | `未发现` | `未发现` | `2026-04-02 外部确认完成；按用户确认跳过观察窗口后已删除` | `dala（Settings owner / 仓库维护人）` |
| `2026-03-31 ~ 2026-04-06` | `core.logging_setup / core.bizlogger_adapter / core.env_store` | `0（本机 + 外部范围已确认）` | `未发现` | `未发现` | `2026-04-02 外部确认完成；按用户确认跳过观察窗口后已删除` | `dala（Core owner / 仓库维护人）` |
| `2026-03-31 ~ 2026-04-06` | `notifier.config / models / services / security` | `0（本机 + 外部范围已确认）` | `未发现` | `未发现` | `2026-04-02 外部确认完成；按用户确认跳过观察窗口后已删除` | `dala（Notifier owner / 仓库维护人）` |

### 5.0 本周任务完成打勾区

- [x] 已完成 `/Users/dala/Desktop/项目` 与 `/Users/dala/Desktop` 的本机工作区基线盘点，并写回 tracker
- [x] `Settings owner` 已完成认领
- [x] `Core owner` 已完成认领
- [x] `Notifier owner` 已完成认领
- [x] `Settings / Core / Notifier owner` 对应的 deploy / cron / 集成仓 / 私仓余量盘点已完成确认
- [x] `deprecated shim` 文件已按用户确认完成删除，相关 contract 已切到退场态

### 5.1 首周 review 记录模板

| 周期 | owner | 新增 caller_file / caller_module | 未迁移调用方 | 下周动作 | 风险级别 |
| --- | --- | --- | --- | --- | --- |
| `2026-03-31（基线预填）` | `仓库维护人（待转交 owner）` | `本机 Desktop 工作区盘点未发现新增 caller` | `deploy / cron / 私仓范围仍未确认` | `补 owner 认领；按 runbook 拉首周 import-hit；继续盘 deploy / cron / 外部私仓` | `中` |
| `2026-04-02（中期复核）` | `dala（临时汇总复核）` | `未发现新增 caller；统一脚本复核 actual_imports=0，text_references=0；本机可见范围未见新的 import-hit 样本` | `未发现；deploy / cron / 私仓范围已确认完成` | `继续观察 import-hit；在 2026-04-06 前补齐首周结论` | `中` |
| `2026-04-02（退场执行）` | `dala（仓库维护人）` | `已删除 8 个 shim 文件；retire gate / removed shim contract / audit 全通过，actual_imports=0` | `未发现` | `无；仅保留历史台账` | `低` |

### 5.2 首轮交付物检查单

- [x] `Settings / Core / Notifier owner` 已完成认领
- [x] 首轮 `deprecated_shim_import_hit` 检索结果已留档
- [x] 外部调用方追踪表至少补齐一轮来源判断
- [x] 首周 review 记录已写回台账

### 5.3 推荐状态流转

`待 owner 认领 -> 已认领待盘点 -> 迁移中 -> 待验证 -> 可预审 -> 已关闭`

本次 `2026-04-02` 已按仓库维护人明确指令跳过观察窗口，直接从 `待验证` 收口到 `已关闭`。

如果中途又出现新 caller 来源，直接回退到 `已认领待盘点` 或 `迁移中`，别硬装已经收口。

### 5.4 首轮盘点最低要求

- [x] 至少完成 1 次外部仓库 / 脚本目录的盘点基线搜索
- [x] “首轮盘点记录模板”已留痕
- [x] 每个责任域都有 `结果摘要`
- [x] 没发现命中时，也已经按字段约定写成 `未发现（截至 YYYY-MM-DD）`

## 6. retire 决策检查框

- [x] retire gate contract 持续通过
- [x] 仓内 `runtime / tools / scripts` 真实导入持续为 `0`
- [x] 观察窗口已由仓库维护人明确批准跳过（`2026-04-02`）
- [x] 外部调用方迁移确认完成
- [x] 发布说明与迁移对照已同步

## 7. 关联文档

- rollout plan：
  - [2026-03-31-deprecated-shim-retire-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md)
- migration map：
  - [2026-03-31-deprecated-shim-migration-map.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md)
- evidence：
  - [compatibility-debt-evidence-pr-a.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md)
- observability runbook：
  - [2026-03-31-deprecated-shim-observability-runbook.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md)

## 8. 一句话说明

- 这份表不是给人参观的，是给 owner 真填数据、真追迁移用的。
