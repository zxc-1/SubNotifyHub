# Deprecated Shim Observability Runbook（2026-03-31）

## 1. 这份 runbook 干什么

- 这份文档只服务 `deprecated_shim_import_hit` 这类观测事件。
- 目标不是解释“为什么要做 compat 治理”，而是回答更现实的问题：
  - 日志里到底看什么
  - 怎么 grep
  - 怎么做 JSON 检索
  - 命中了之后怎么更新 tracker
  - 什么情况算“继续观察”，什么情况该催迁移

## 2. 事件结构

事件由 [compat_observability.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/core/compat_observability.py) 发出，核心字段如下：

| 字段 | 含义 | 用途 |
| --- | --- | --- |
| `事件` | 固定为 `deprecated_shim_import_hit` | 统一检索入口 |
| `shim_module` | 被导入的旧 shim | 看命中的是哪条兼容债 |
| `canonical_target` | 建议迁移到的 canonical 入口 | 对外沟通时直接抄这个字段 |
| `caller_module` | 调用方模块名 | 快速判断是应用、脚本还是插件 |
| `caller_file` | 调用方文件路径 | 精确定位来源 |
| `caller_line` | 调用方行号 | 精确定位来源 |
| `key` | `deprecated-shim-import:<shim>:<file>:<line>` | 去重与聚合时可直接用 |

## 3. 先看什么

每次复盘先回答这 4 个问题：

1. 这周有没有新的 `shim_module` 命中？
2. 命中来源是不是新的 `caller_file`？
3. 命中的来源是不是仓外调用方，而不是测试或临时脚本？
4. 这个来源有没有 owner、迁移目标和计划时间？

如果第 4 条答不上来，别装作已经“在观察”，那其实叫没人接锅。

## 4. 本地 grep 方案

适合文本日志或控制台日志。

### 4.1 查所有 compat shim 命中

```bash
rg -n "deprecated_shim_import_hit|兼容 shim 导入命中" /path/to/logs
```

### 4.2 只看某个 shim

```bash
rg -n "settings\\._legacy_all|deprecated-shim-import:settings\\._legacy_all" /path/to/logs
rg -n "core\\.logging_setup|deprecated-shim-import:core\\.logging_setup" /path/to/logs
rg -n "core\\.bizlogger_adapter|deprecated-shim-import:core\\.bizlogger_adapter" /path/to/logs
rg -n "core\\.env_store|deprecated-shim-import:core\\.env_store" /path/to/logs
rg -n "notifier\\.config|deprecated-shim-import:notifier\\.config" /path/to/logs
rg -n "notifier\\.models|deprecated-shim-import:notifier\\.models" /path/to/logs
rg -n "notifier\\.services|deprecated-shim-import:notifier\\.services" /path/to/logs
rg -n "notifier\\.security|deprecated-shim-import:notifier\\.security" /path/to/logs
```

### 4.3 抓调用来源字段

```bash
rg -n "caller_module|caller_file|caller_line|shim_module|canonical_target" /path/to/logs
```

## 5. JSON 日志检索方案

如果日志是 JSON 行，可以直接用 `jq`。

### 5.1 查所有 compat shim 命中

```bash
jq -c 'select(.事件 == "deprecated_shim_import_hit")' app.log
```

### 5.2 只看某个 shim 的命中

```bash
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "settings._legacy_all")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "core.logging_setup")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "core.bizlogger_adapter")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "core.env_store")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "notifier.config")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "notifier.models")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "notifier.services")' app.log
jq -c 'select(.事件 == "deprecated_shim_import_hit" and .shim_module == "notifier.security")' app.log
```

### 5.3 聚合统计每个 shim 的命中数

```bash
jq -r 'select(.事件 == "deprecated_shim_import_hit") | .shim_module' app.log | sort | uniq -c
```

### 5.4 聚合到调用文件

```bash
jq -r 'select(.事件 == "deprecated_shim_import_hit") | [.shim_module, .caller_file, (.caller_line|tostring)] | @tsv' app.log | sort | uniq -c
```

## 6. 命中后怎么处理

### 场景 A：命中的是已知外部调用方

- 更新 tracker：
  - 外部调用方
  - 当前状态
  - 最新证据
  - 计划迁移时间
- 如果已有人接：
  - 继续观察
- 如果已超时没迁：
  - 直接催迁移，不要再记成“继续观察”

### 场景 B：命中的是未知来源

- 先补 `caller_file / caller_module` 到 tracker
- 立刻分派 owner 去认领来源
- 在来源没认领前，不允许把状态写成“低风险”

### 场景 C：观察窗口内命中为 0

- 不要直接宣布可以删 shim
- 还要回看：
  - retire gate contract 是否持续通过
  - tracker 里是否仍有 `待盘点 / 待补 / 待 owner 认领`
  - 发布说明与 migration map 是否最新
- 如果暂时没发现外部调用方：
  - `外部调用方` 不要留空，直接按 tracker 字段约定写 ``未发现（截至 YYYY-MM-DD）``
  - `最新证据` 写清盘点范围，不要只写“无”

## 7. 每周操作顺序

1. 查 `deprecated_shim_import_hit` 总量
2. 按 `shim_module` 聚合
3. 按 `caller_file` 聚合
4. 更新 [external consumer tracker](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md)
5. 在周报区写本周结论
6. 判断是：
   - `继续观察`
   - `催迁移`
   - `可进入 retire 评审`

### 7.1 首轮启动顺序

如果这条线刚交到新 owner 手里，别上来就空喊“继续观察”，先按下面这个顺序做：

1. 在 [external consumer tracker](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md) 的“首轮 owner 认领模板”里补齐认领人、认领截止和首轮动作。
2. 按第 `4` 节或第 `5` 节先把最近一轮 `deprecated_shim_import_hit` 拉出来，确认有没有新的 `shim_module / caller_file`。
3. 把命中来源回填到 tracker 的“外部调用方追踪表”和“import-hit 周报区”。
4. 只有 owner、来源、迁移时间都明牌了，才允许写“继续观察”或“可进入 retire 评审”。

### 7.2 没发现外部调用方时怎么落表

如果首轮盘点下来确实没发现仓外调用方，也别把表留成一排 `待补`：

1. `外部调用方` 写 ``未发现（截至 YYYY-MM-DD）``。
2. `当前状态` 写 `待验证`，表示等观察窗口继续确认。
3. `计划迁移时间` 写 ``无需迁移，待观察窗口验证``。
4. `最新证据` 写清盘点范围，例如 deploy 仓、cron、插件目录或相关下游仓库。

## 8. 推荐结论口径

### 还不能 retire

```md
本周期 `deprecated_shim_import_hit` 仍有命中，且外部调用方迁移确认未完成，继续保持 `keep / remove-later`，不推进 retire。
```

### 可以进入 retire 评审

```md
本周期 `deprecated_shim_import_hit` 继续为 `0`，retire gate contract 持续通过，外部调用方迁移确认已完成，可进入下一轮 remove-later / remove 评审。
```

## 9. 关联文档

- rollout plan：
  - [2026-03-31-deprecated-shim-retire-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md)
- external tracker：
  - [2026-03-31-deprecated-shim-external-consumer-tracker.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md)
- migration map：
  - [2026-03-31-deprecated-shim-migration-map.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md)
- copy pack：
  - [2026-03-31-pr-a-copy-pack.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md)

## 10. 一句话结论

- 看到命中别慌，先查字段、再填 tracker、最后才讨论 retire，别上来就喊“应该能删了”。
