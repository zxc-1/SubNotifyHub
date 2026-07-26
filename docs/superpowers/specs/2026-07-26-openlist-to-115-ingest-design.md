# OpenList 统一入库 115 设计

## 结论

Rapid 功能的产品定位是“网盘分享入库 115”，不是通用网盘文件管理器，也不是以下载后上传为主的 115 上传器。

- OpenList 是统一的来源访问和数据传输平面。
- 115 哈希秒传只是入库前的优先加速路径。
- 秒传不可用或未命中时，由 OpenList 把文件传到 115。
- SubNotifyHub 创建的临时文件、临时目录和临时挂载在任务终态后不得残留。

## 背景与根因

当前生产链路同时存在三套决策：

1. 夸克/UC 任务在进入统一秒传用例前被 `task_runner` 截走，直接进入 OpenList move。
2. 其他 OpenList 来源秒传失败后，可进入 115 SDK 普通上传。
3. 普通 OpenList 路径和只读分享挂载不会进入 OpenList 传输回退。

这使 provider 类型、来源所有权、秒传能力和回退方式在多层重复决策，与“能秒传就秒传，否则由 OpenList 入库 115”的产品目标不一致。

## 目标

1. 所有可处理来源都先收敛为 OpenList 中一个可读的文件路径。
2. 仅当 OpenList 已提供可用的完整哈希材料时尝试 115 秒传。
3. 不为了“试一下能否秒传”而完整读取文件计算 SHA1。
4. 秒传未尝试或任何秒传结果未成功时，进入 OpenList 传输，不进入 115 SDK 普通上传。
5. 只删除 SubNotifyHub 能证明归属于当前任务的临时文件；用户持久路径和只读分享源不被删除。
6. 成功必须以 115 目标文件可见为准，不以获取到直链或 OpenList 返回 HTTP 200 为准。

## 非目标

- 不做任意 OpenList 路径之间的通用复制、移动或同步。
- 不保证 OpenList 无法读取的分享 provider 也能入库。
- 不将 115 分享链接重新纳入 Rapid；115 分享继续由现有 115 同盘接收链路处理。
- 不引入本地大文件缓存。
- 不在未证明所有权时删除源文件。

## 统一来源模型

每个任务在执行前必须得到一个 `ResolvedOpenListSource`，其稳定语义为：

- OpenList 绝对文件路径。
- 文件名和大小。
- OpenList 已提供的哈希元数据。
- 有界的 range read 能力，仅用于 115 preid/sign-check 所需的小范围读取。
- `disposition`，只能是下列三类之一。

### `owned_temporary`

SubNotifyHub 先把分享条目保存到同 provider 账号中的任务临时目录。当前夸克/UC 属于此类。

- 必须有持久化的 `TemporaryResourceRecord` 和当前任务 owner 租约。
- 秒传未成功时调用 OpenList move。
- move 成功后源文件应消失，临时目录应被删除或收敛为可清理状态。

### `temporary_readonly_mount`

OpenList 用分享驱动临时挂载分享链接，没有先在对应网盘账号中保存文件。当前阿里、123、PikPak 属于此类。

- 挂载只是读取窗口，不是中转副本。
- 秒传未成功时调用 OpenList copy，因为分享源不属于当前用户，不应也通常不能删除。
- copy 成功后删除 OpenList 临时 storage 挂载，不会在中转账号留文件。

### `persistent_path`

来源是用户已有的 OpenList 持久挂载路径。

- 默认调用 OpenList copy，入库后保留原文件。
- 仅当路径同时持有 SubNotifyHub 创建的临时资源记录和任务 owner 租约时，才能升格为 `owned_temporary` 并使用 move。

## Provider 能力边界

| Provider | 当前 OpenList 入口 | 回退操作 | 中转清理 |
| --- | --- | --- | --- |
| 夸克/UC | 先保存到已配置账号的任务临时目录 | move | 删除临时文件/目录 |
| 阿里 | `AliyundriveShare` 临时挂载 | copy | 删除临时挂载 |
| 123 | `123PanShare` 临时挂载 | copy | 删除临时挂载 |
| PikPak | `PikPakShare` 临时挂载 | copy | 删除临时挂载 |
| 百度/天翼/迅雷 | 当前没有可用分享驱动或保存桥 | 不执行 | 返回明确能力错误 |
| 显式 OpenList 路径 | 已有挂载路径 | copy；受管临时路径用 move | 只清理受管资源 |

“任何网盘”在本功能中的可验收定义是：任何能被 OpenList 分享驱动直接读取，或能由 SubNotifyHub 保存桥转换为受管 OpenList 临时路径的来源。不使用 provider 名称决定主流程，provider 只负责产生统一来源。

## 统一执行流

### 1. 解析来源

1. 检测分享 provider。
2. 通过分享驱动临时挂载，或通过 provider 保存桥建立任务临时目录。
3. 将选中的每个文件解析为 `ResolvedOpenListSource`。
4. 持久化来源类型、路径、临时资源 ID 和 owner 租约，供重启恢复和幂等清理。

来源解析失败时直接失败，不伪造秒传未命中，不尝试 115 SDK 上传。

### 2. 尝试秒传

仅当 OpenList 元数据已含目标可用的完整 SHA1 且来源支持 preid/sign-check 所需的有界 range read 时尝试 115 秒传。

- 不启动全文流式哈希。
- 不使用 hybrid full-hash 作为生产路径。
- 秒传成功后校验目标结果，然后进入清理。
- 缺少材料、目标未命中、秒传交通未配置、鉴权失败或限流都是“秒传未成功”；只要 OpenList 来源和 115 目标挂载可用，就继续 OpenList 传输。

### 3. OpenList 传输

1. 解析并验证唯一可写的 OpenList 115 目标挂载和目标目录。
2. `owned_temporary` 提交 OpenList move。
3. `temporary_readonly_mount` 和 `persistent_path` 提交 OpenList copy。
4. 请求必须使用 `overwrite=false` 和 `skip_existing=false`，不覆盖、不跳过后宣称成功。
5. 立即持久化 OpenList task ID、操作类型、源路径和目标路径。
6. 轮询 OpenList 任务状态并同步字节进度。
7. OpenList 任务成功后，必须再校验 115 目标文件可见。move 还必须校验受管源文件已消失。

OpenList 传输失败是最终失败，不得被先前的 `TARGET_RAPID_MISS` 或材料错误覆盖。

### 4. 清理

- 秒传成功：删除受管临时文件/目录，或删除临时 storage 挂载。
- move 成功：释放 owner 租约并删除已空临时目录。
- copy 成功：删除临时 storage 挂载；持久路径不做源删除。
- 已证明 115 入库成功后，清理失败不改写交付结果；资源记录保留为待清理，由清理循环重试。

## 确认与用户交互

- 单文件提交即表示同意入库，不再因“秒传失败需传输”进入第二个确认点。
- 多文件和整目录保留提交前的数量/总大小确认，确认后每个文件执行同一条统一流程。
- 用户只看到“检查秒传”、“OpenList 传输中”、“已入库”或可操作错误。
- 用户界面不暴露 OpenList task ID、临时路径、挂载凭证或 API 原始错误。

## 状态、幂等与恢复

- 新任务的生产成功模式只有 `target_hash_rapid`、`openlist_move` 和 `openlist_copy`。
- `same_provider_receive`、`rapid_then_upload`、`hybrid_hash_then_rapid` 等历史枚举值保留解码兼容，但新任务不再产生。
- OpenList task ID 已存在时只恢复跟踪，不重复提交 copy/move。
- 用户重试 OpenList 失败任务时优先调用 OpenList task retry，不创建第二个传输任务。
- 进程重启后使用已持久化的来源处置类型、资源 ID 和 OpenList task ID 恢复，不重新保存分享条目。
- 取消时先取消 OpenList 任务；只有确认进入取消终态后才释放或清理受管来源。

## 错误边界

- 来源不可解析：返回对应 OpenList/provider 能力错误。
- 115 秒传不成功：记录为加速尝试，继续 OpenList 传输。
- OpenList 115 目标未配置或多个候选：失败并明确提示，不猜测目标。
- 目标同名文件已存在但无法证明属于当前任务：失败，不覆盖，不当作幂等成功。
- OpenList copy/move 失败：使用稳定错误码返回失败，原始错误经脱敏后仅记录。
- 临时源丢失且目标不存在：失败，不静默重新保存或下载。

## 代码边界

1. provider adapter/bridge 只负责产生 `ResolvedOpenListSource`，不决定秒传、copy 或 move。
2. 一个统一 orchestrator 严格按“解析源 -> 可选秒传 -> OpenList 传输 -> 校验 -> 清理”执行。
3. OpenList copy/move 共用任务提交、轮询、进度、取消、重试和恢复逻辑，只在请求端点和成功后源校验上区分。
4. 115 SDK 普通上传、direct-link 伪回退和 hybrid full-hash 从新任务生产图中移除。
5. 持久化字段和历史枚举按需保留读兼容，不为了代码外观破坏旧 `runtime.db` 解码。

## 验收标准

### 定向单元测试

1. 有可用 SHA1 的来源先调用 115 秒传；秒传成功时 OpenList copy/move 调用次数为 0。
2. 没有 SHA1 的来源不读取全文，直接进入 OpenList 传输。
3. 115 秒传 miss、鉴权失败、限流和未配置时，只要 OpenList 条件可用就进入传输。
4. `owned_temporary` 仅调用 move，`temporary_readonly_mount`/`persistent_path` 仅调用 copy。
5. 只有持有资源记录和 owner 租约的路径能进入 move。
6. 新任务不调用 full-hash reader、115 SDK 普通上传或 direct-link-only 回退。
7. OpenList 传输失败时最终错误为 OpenList 错误，不是先前的秒传 miss。
8. copy 成功不要求只读/持久源消失；move 成功必须校验受管源消失。

### 生命周期与集成测试

1. fake OpenList 覆盖 copy 和 move 的 `pending -> running -> succeeded/failed/cancelled` 生命周期。
2. 进程重启会恢复同一 OpenList task ID，不重复传输。
3. 重试、取消、目标冲突、源丢失和清理失败都有定向回归。
4. 夸克/UC 流程完成后，115 文件存在且 provider 账号中的任务临时目录不存在。
5. 阿里/123/PikPak 流程完成后，115 文件存在且 SubNotifyHub 临时 OpenList storage 不存在。
6. 任务详情和通知不泄露 token、cookie、share password、OpenList task ID 或临时路径。

### 验证命令

实施时按从小到大的顺序运行：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_usecase.py tests/unit/netdisk_rapid/test_openlist_move_executor.py
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py tests/contract/test_netdisk_rapid_openlist_contract.py tests/contract/test_netdisk_rapid_upload_fallback_contract.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/netdisk_rapid tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py
npm run clean
git diff --check
```
