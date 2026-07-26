# Rapid 任务改用 OpenList 移动的设计

> **部分失效（2026-07-26）**：本文中「115 分享作为来源」的部分已被
> `docs/superpowers/plans/2026-07-26-remove-115-rapid-receive.md` 取代。115 分享不再是秒传来源
> （含显式 `/rapid`），`same_provider_receive` 已无生产者，仅保留枚举值供历史记录可读。
> 另：下方来源路由表中「阿里分享 → 原生哈希秒传」与实现不符，阿里实际走 OpenList
> `AliyundriveShare` stock 分享驱动 + 账号 refresh_token 注入，无 native probe。
> 本文其余部分（OpenList 移动流程、任务状态机、进度）仍然有效。

## 背景

当前 Rapid 链路把 OpenList 只当作“下载源”，把 115 只当作“独立目标”。非阿里来源拿不到可用的 115 秒传材料时，仍会先完整读取文件计算 SHA1，秒传未命中后等待确认，确认后又重跑哈希和上传流程。这造成源文件被重复读取，也让“确认后才开始传输”的用户认知失真。

已核对当前运行环境：

- OpenList 版本为 `v4.2.3`。
- 来源网盘和 `115 Open` 均挂载在同一 OpenList 实例中。
- 当前唯一可用的 115 挂载路径为 `/115网盘`。
- `/api/fs/move` 以及 `/api/task/move/info|undone|done|cancel|retry` 可用，任务返回 `id`、`state`、`status`、`progress`、`total_bytes` 和 `error`。

## 决策

对 **SubNotifyHub 为当前任务创建的、可写的临时来源文件**，改为在用户确认后调用 OpenList 跨存储移动。SubNotifyHub 不再为这类任务下载正文、计算全文 SHA1 或调用 115 上传兜底。

选择“移动”而不是“复制”，因为夸克/UC 桥接会先把分享文件保存到 `SubNotifyHub-Rapid-*` 临时目录；传输成功后这份临时数据应当移走，不应再留一份副本。

## 范围和安全边界

### 允许移动

源路径必须同时满足：

1. 来自已持久化的 `TemporaryResourceRecord`。
2. `resource_type == "provider_saved_share"`。
3. 任务的源路径位于该记录的 `mount_path` 之下。
4. 当前任务持有该临时资源的 owner 租约。
5. 目标路径位于已发现的 115 OpenList 挂载之下。

当前这个范围覆盖夸克/UC 单文件与选中文件流程，也覆盖当前失败任务使用的夸克临时目录。

### 禁止移动

以下源不调用 OpenList move：

- 用户自己已有的 OpenList 路径。
- 任务之外的夸克/UC 文件或目录。
- `AliyundriveShare`、`123PanShare`、`PikPakShare` 这类只读分享挂载中的原始分享文件。OpenList 跨存储 move 会在目标写入后尝试删除源文件，因此不得对这些路径调用。
- 无法证明归属关系的路径，即使名称包含 `SubNotifyHub-Rapid-`也不放行。

不符合所有权条件时，返回明确的 `OPENLIST_MOVE_SOURCE_NOT_OWNED`，不静默改走复制、本地缓存、流式哈希或 115 上传。

## 来源路由

| 来源 | 处理方式 |
| --- | --- |
| 115 分享 | 保留现有 115 同盘接收 |
| 阿里分享 | 保留现有原生哈希秒传；未命中时返回真实结果，本期不移动只读分享源 |
| 夸克/UC 任务临时转存 | 确认后直接 OpenList move，不计算全文哈希 |
| 123/PikPak 只读分享挂载 | 本期明确不支持 move，不尝试删原始分享 |
| 任意 OpenList 持久路径 | 保持现有 API 契约，但不自动进入 move 模式 |

## 目标路径解析

1. 通过 OpenList `storage/list` 发现启用的 115 驱动挂载。
2. 恰好一个候选时使用它；没有候选返回 `OPENLIST_MOVE_TARGET_NOT_CONFIGURED`，多个候选返回 `OPENLIST_MOVE_TARGET_AMBIGUOUS`，不猜测。
3. `target_cid == "0"` 映射到挂载根目录。
4. 通过 TG 目录选择器保存的自定义目录，把 `CLOUD115_TARGET_WP_PATH_NAME` 中的面包屑名称映射为挂载下的相对路径。
5. 单次 `dir=<cid>` 没有名称面包屑时，通过现有 115 账号客户端解析 CID 的完整目录路径。
6. 调用 move 之前必须用 OpenList `fs/get` 验证目标目录存在且位于 115 挂载内。解析失败时不回退到根目录。

## 任务数据和状态

新增内部转移模式 `openlist_move`和用户可见状态 `moving`。对外返回仍保持现有 Rapid 任务结构，不暴露 OpenList 技术详情。

为每个移动任务持久化一条执行记录：

- SubNotifyHub `task_id`
- OpenList `move_task_id`
- 已校验的源路径和目标目录
- 源 `resource_id`
- OpenList 任务状态、进度、总字节数与已脱敏错误
- 创建和更新时间

持久化记录用于进程重启后恢复跟踪，不用 URL、文件名或临时目录名拼凑幂等键。

## 数据流

### 首次运行

1. 检测来源 provider。
2. 115 分享走同盘接收，阿里走原生秒传。
3. 夸克/UC 只读探测文件名和大小，不读取文件正文。
4. 需要确认时进入 `awaiting_confirmation`，`pending_reason="openlist_move"`。此时不调用 OpenList move。
5. 无需确认或已确认时，把分享条目保存到 SubNotifyHub 专属临时目录，持久化归属和租约。
6. 解析并验证 OpenList 115 目标路径。
7. 以 `overwrite=false`、`skip_existing=false` 调用 `/api/fs/move`，立即持久化返回的 OpenList task ID。
8. 进入 `moving`，轮询任务信息并更新字节进度。
9. OpenList 任务成功且目标文件可见后，将 Rapid 任务标记为 `success`，释放租约并删除已空的临时目录。

### 确认后恢复

`confirm` 只设置 `openlist_move_confirmed=true` 并重新入队。重跑时直接进入临时转存和 move 分支，不再调用材料解析器、全文哈希、115 秒传或上传兜底。

### 重启、重试和幂等

- 已存在 `move_task_id` 时只恢复跟踪，不重复提交 move。
- OpenList 已报成功且目标存在时，本地直接收敛为成功。
- OpenList 任务失败且源临时文件仍存在时，用户“重试”调用 OpenList task retry，不创建第二个 move 任务。
- 目标同名文件已存在但无法证明属于该任务时，返回 `OPENLIST_MOVE_TARGET_EXISTS`，不覆盖、不跳过并宣称成功。
- 临时源已丢失且目标不存在时，返回 `OPENLIST_MOVE_SOURCE_MISSING`，不静默回源重新下载。

## 进度和取消

- 轮询周期默认 1 秒。
- OpenList `total_bytes > 0` 时使用它，否则使用探测到的文件大小。
- `progress_bytes = round(total_bytes * progress / 100)`，并限制在 `[0, total_bytes]`。
- 只在状态、进度或错误真正变化时写库，复用现有 task-change 回调向 WebSocket/SSE 推送，避免无意义刷新。
- 取消时，如果 OpenList 任务已创建，先调用 move task cancel；只有确认进入取消终态后才清理任务临时源。

前端和 TG 只显示“等待确认”、“移动中”、“已完成”或人类可读错误，不显示 OpenList task ID、API 路径或内部状态码。

## 错误处理

- OpenList HTTP/鉴权错误映射为稳定的 `OPENLIST_MOVE_*` 错误码，原始信息脱敏后仅记录到服务日志。
- OpenList 接口返回 200 只表示任务已创建，不得立即宣称成功。
- `done` 中的 failed/canceled 必须反映到 Rapid 任务；只有 succeeded 且目标可见才成功。
- 移动失败不再被 `TARGET_RAPID_MISS` 覆盖。
- 任务成功后的空目录清理失败不改写已完成的交付结果；临时资源记录保留为待清理，由既有清理循环重试。

## 测试和验收

### 单元与契约测试

1. OpenList move 请求严格发送 `src_dir`、`dst_dir`、`names`、`overwrite=false`、`skip_existing=false`。
2. 归属校验仅放行持有临时资源记录和租约的子路径。
3. 夸克/UC 移动分支不调用 range reader、材料解析器、秒传 target 或 uploader。
4. 首轮需确认时 move 调用次数为 0；确认后为 1；重复恢复不再增加。
5. OpenList 进度能更新 Rapid 任务的 `progress_bytes` 和 `total_bytes`。
6. 进程重启会恢复跟踪原 move task，不重复提交。
7. 目标冲突、源丢失、非任务所有路径、OpenList 失败和取消都有定向回归。
8. 任务详情不泄露 OpenList task ID 或 API 错误原文。

### 集成验收

用 fake OpenList 还原 `pending -> running -> succeeded/failed` 任务生命周期，验证确认、进度、恢复、取消和幂等。本地真实 smoke test 只使用 SubNotifyHub 创建的小型临时文件和专用目标目录，验证：

- SubNotifyHub 没有发起文件正文 GET。
- OpenList 只创建一个 move task。
- 进度从 OpenList 任务同步到 Rapid 任务。
- 目标文件存在，任务临时源消失，临时目录被清理。

## 不在本期范围

- 不对任意 OpenList 持久路径提供破坏性移动开关。
- 不对只读分享挂载伪装成“可移动”。
- 不新增本地大文件缓存。
- 不保留非阿里来源的“下载后计算 SHA1”回退。
- 不在本期扩展为通用 OpenList 文件管理器。
