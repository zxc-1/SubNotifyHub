# TG Rapid 可读终态通知设计

## 背景

Rapid 单任务完成后当前会发送：

```text
✅ 已入库 115
来源：openlist
目标：-
任务：netdisk-rapid-<完整 UUID>
```

这条消息暴露了内部 provider 和 task ID，却没有说明用户最关心的文件名与保存位置。单文件选择链路调用 `schedule_rapid_task_terminal_notification_for_id()` 时只传 task ID，已有的目标目录标签被丢弃，因此还会出现与“已入库 115”矛盾的 `目标：-`。

## 目标

1. 单任务成功通知优先展示文件名、115 保存位置和真实分享来源。
2. 失败、取消及其他单任务终态使用相同的可读字段顺序。
3. 未知字段整行省略，不显示 `-`、内部 provider 或完整 task ID。
4. task ID 继续用于 watcher、日志和 Telegram callback，不改变重试能力。
5. 所有动态文本继续经过现有 Rapid 脱敏函数。

## 非目标

- 不修改批量任务与多任务汇总通知。
- 不修改任务创建回执、历史确认提示、任务列表或重试/取消操作回执。
- 不修改 Admin Rapid 任务列表、数据库 schema 或 Rapid API schema。
- 不增加 Telegram 深链、详情按钮或新的生产依赖。
- 不把 OpenList 传输方式伪装成原始分享平台。

## 消息格式

成功且三个字段都可用时：

```text
✅ 入库完成
文件：Movie.2026.mkv
保存到：115 默认目录
来源：夸克
```

来源未知时省略来源行：

```text
✅ 入库完成
文件：Movie.2026.mkv
保存到：115 默认目录
```

失败时保留可读原因和现有自助按钮，但正文不显示 task ID 或内部错误码：

```text
❌ 入库失败
文件：Movie.2026.mkv
保存到：115 默认目录
来源：夸克
原因：目标目录不可写
```

取消时使用明确结果，不显示原始状态枚举：

```text
⚠️ 入库已取消
文件：Movie.2026.mkv
保存到：115 默认目录
来源：夸克
```

`cleaned` 与 `success` 都按成功展示；`skipped` 使用“未执行入库”的终态标题。任何可读字段无法可靠取得时，整行省略，禁止用 `-` 占位。

失败原因优先使用脱敏后的 `error_message`，缺失时使用现有通用失败提示。`error_code` 继续用于选择自助按钮和写入日志，不进入默认通知正文。

## 字段解析

在 `tg_bot/features/rapid/service.py` 内收口三个纯展示解析函数，formatter 只消费解析后的可选字符串。

### 文件名

按以下顺序取第一个可靠值：

1. 提交时通知上下文携带的 `file_name`。
2. 任务的 `pending_name`。
3. 非 URL、路径型 `source_path` 的 basename。
4. 无可靠值时返回 `None`，不回退到 task ID、分享 ID 或 URL 尾段。

直接单文件探测链路已经持有 listing entry name，可在创建 watcher 时放入 `RapidTaskNotificationContext.file_name`。单文件选择链路的任务 `source_path` 是具体 OpenList 文件路径，可从终态任务恢复 basename。

### 保存位置

按以下顺序解析：

1. `RapidTaskNotificationContext.target_label`。
2. 终态任务的 `target_cid == "0"` 时固定显示 `115 默认目录`。
3. 正数 `target_cid` 调用现有 `resolve_target_dir()` 生成单次指定目录标签，并校验解析结果仍是同一 CID。
4. 无可靠值时省略该行。

单文件选择链路创建 watcher 时必须把当前 `target.label` 传入，修复截图中的信息丢失；按 task ID 重挂的 watcher 则使用任务 `target_cid` 恢复。

### 真实来源

按以下顺序解析：

1. 提交上下文中的原始分享 provider。
2. 终态任务中仍属于 `SUPPORTED_SHARE_PROVIDERS` 的 provider。
3. 通过 `ShareProviderSpec.display_name` 输出中文名称。
4. `openlist`、未知 provider 或无法证明原始来源时省略，不把传输通道当来源平台。

单文件选择链路可从 `job.url` 重新使用现有 provider 检测器，并随 target label 一起传给 watcher。

## 数据流

1. 直接单文件提交把原始 provider、目标标签和探测得到的文件名写入通知上下文。
2. 选择器单文件提交把原始 provider 与目标标签写入通知上下文；文件名由 watcher 读取终态任务后恢复。
3. retry/confirm 等只按 task ID 重挂的 watcher 从任务字段恢复文件名和目标；真实来源无法证明时省略。
4. watcher 读取终态任务，解析可读字段，按状态生成正文。
5. formatter 结果整体经 `redact_rapid_text()`；失败键盘继续用隐藏的 task ID 生成 callback data。

## 错误与降级

- 路径是 URL、空值或只有内部标识时不生成文件行。
- provider 解析失败时不显示原始枚举，也不影响终态通知发送。
- 目标标签恢复失败时省略保存位置，不回退为 CID 或 `-`。
- 动态字段包含 Token、Cookie 或 URL 时仍由现有脱敏器处理。
- 通知格式化不得影响任务状态、远端文件或 watcher 生命周期。

## 测试

- 成功通知显示文件名、保存位置和中文来源，不包含 `任务：`、完整 task ID、`目标：-` 或 `来源：openlist`。
- `cleaned` 与 `success` 使用同一成功语义。
- 失败通知保留原因与重试键盘，但隐藏 task ID 和内部错误码。
- 取消与 skipped 使用可读标题，不显示原始状态枚举。
- 单文件选择 watcher 保留 `target.label` 与原始 provider。
- 只按 task ID 重挂时能从 `source_path/target_cid` 恢复可读字段。
- URL 来源、未知 provider 和缺失字段按行省略。
- 现有敏感字段脱敏测试继续通过。
