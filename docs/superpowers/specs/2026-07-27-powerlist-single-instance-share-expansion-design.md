# PowerList 单实例替换与分享来源扩展设计

日期：2026-07-27

状态：已确认

范围：SubNotifyHub Rapid 来源识别、PowerList/OpenList v4 协议接入、能力展示、Telegram、管理后台、配置页、临时资源清理，以及现有文件列表容器的单实例迁移。

## 1. 决策摘要

采用 PowerList 替换当前 OpenList 容器，不并行部署第二套文件列表服务。

- Compose 服务名、容器名、网络、端口 `5244` 和 SubNotifyHub Base URL 保持不变。
- 文件列表镜像由 OpenList 换为固定 digest 的 PowerList。
- SubNotifyHub 继续使用 OpenList v4 API 合同和现有 `OPENLIST_*` 内部命名，不做破坏性配置迁移。
- 在现有夸克、UC、123、PikPak、阿里来源基础上，补齐百度、天翼、迅雷，并新增光鸭。
- 目标端仍只允许 `115_normal` 和 `115_open`，不新增任何来源网盘作为目标。
- 来源账号统一在 PowerList 中配置。SubNotifyHub 只消费账号存储状态和分享驱动能力，不重复保存百度、天翼、迅雷或光鸭凭据。

“支持全部来源”在本文中专指以下九种来源，不表示支持任意网盘：

1. 夸克
2. UC
3. 百度
4. 123 云盘
5. 天翼云盘
6. 迅雷
7. PikPak
8. 阿里云盘
9. 光鸭网盘

## 2. 与既有设计的关系

本文完整取代 [`2026-07-14-remaining-share-providers-guangya-design.md`](2026-07-14-remaining-share-providers-guangya-design.md) 中由 SubNotifyHub 自己实现百度、天翼、迅雷和光鸭协议客户端、保存本地 provider 凭据及直接清理 provider 文件的方案。

以下既有设计继续有效，但按本文扩展其 provider 边界：

- [`2026-07-14-stock-openlist-share-drivers-design.md`](2026-07-14-stock-openlist-share-drivers-design.md)：继续使用 `StockOpenListShareStorageGateway` 管理临时分享 storage。
- [`2026-07-23-rapid-capability-account-semantics-design.md`](2026-07-23-rapid-capability-account-semantics-design.md)：继续使用 `ready / not_configured / unsupported / legacy` 四态能力模型；百度、天翼和迅雷不再恒为 `unsupported`。
- [`2026-07-26-openlist-to-115-ingest-design.md`](2026-07-26-openlist-to-115-ingest-design.md)：继续执行“解析来源 -> 可选 115 秒传 -> 文件列表服务 copy/move -> 校验 -> 清理”的统一入库流程。

若上述文档与本文在候选项目、驱动可用性、账号依赖或四个新增来源的实现方式上冲突，以本文为准。

## 3. 运行证据与候选比较

### 3.1 当前运行基线

当前机器只有一个文件列表容器：

```text
container: openlist
image: openlistteam/openlist:latest
runtime version: v4.2.3
commit: a92d59d
host port: 5244
data: /Users/dala/Desktop/emby-orbstack/openlist_data -> /opt/openlist/data
compose project: emby-orbstack
```

当前镜像的已解析 digest 为：

```text
openlistteam/openlist@sha256:b1df5cd378dbd0b04f8978afb1e78f2fd19749e9c7a8eedb4d780e9ea6659f8e
```

该 digest 是回滚基线，不能在迁移文档中继续写漂移的 `latest`。

### 3.2 候选结论

| 项目 | 所需分享驱动 | SubNotifyHub API 兼容性 | 结论 |
| --- | --- | --- | --- |
| OpenList v4.2.3/v4.2.4 | 缺 `BaiduShare2`、`189Share`、`ThunderShare`、`GuangYaPanShare` | 最匹配 | 无法覆盖本次来源范围 |
| AList v3.62.0 | 有光鸭账号驱动，但仍缺多个所需分享驱动 | 缺 OpenList v4 `/api/task/{copy|move}` 合同 | 不适合作为替换项 |
| PowerList 1.6.0 源码 | 同时具备四个新增分享驱动和所需账号驱动 | 基于 `github.com/OpenListTeam/OpenList/v4`，保留现用路由和任务结构 | 采用 |

PowerList 已核对的关键驱动名：

```text
BaiduShare2
189Share
ThunderShare
GuangYaPan
GuangYaPanShare
```

SubNotifyHub 当前使用的接口在 PowerList 中均存在：

```text
GET  /api/admin/storage/list
GET  /api/admin/storage/get
GET  /api/admin/driver/names
POST /api/admin/storage/create
POST /api/admin/storage/delete
POST /api/fs/get
POST /api/fs/list
POST /api/fs/link
POST /api/fs/copy
POST /api/fs/move
POST /api/task/copy/{info|cancel|retry}
POST /api/task/move/{info|cancel|retry}
```

PowerList 的任务响应继续包含 `id`、`state`、`status`、`progress`、`total_bytes` 和 `error`，符合 `OpenListTransferClient` 当前解析合同。PowerList 对 `fsmanage` 有本地修复，因此实施仍需以合同测试验证响应，不能只凭同名路由放行。

### 3.3 固定镜像事实

PowerList 没有可用的 `1.6.0` Docker tag，正式配置固定多架构镜像 digest：

```text
haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8
```

2026-07-27 在当前 `linux/arm64` 环境实际运行该镜像的版本输出为：

```text
Built At: 2026-07-21 05:13:26 +0000
Go Version: go1.26.5 linux/arm64
Author: power721
Commit ID: addd657
Version: v0.0.0
WebVersion: 4.2.3
```

`Commit ID: addd657` 对应 PowerList 源码 tag `1.6.0`。镜像的 `Version: v0.0.0` 不可靠，因此运行时兼容性只由固定 digest、Commit ID、WebVersion 和 API 合同探测共同判断。

## 4. 目标与非目标

### 4.1 目标

1. 九个来源均可由 Telegram、管理后台和 API 识别并提交。
2. 九个来源均进入统一的 115 入库流程，不新增旁路传输编排器。
3. 配置页准确展示分享驱动和账号依赖，不把“账号已挂载”误报为“分享一定可读”。
4. 百度、天翼、迅雷和光鸭通过 PowerList 分享驱动临时挂载，复用 PowerList 内已有账号。
5. SubNotifyHub 创建的临时 storage 具备租约、持久化记录、释放、失败重试和过期回收。
6. 迁移和回滚过程中任一时刻只运行一个文件列表服务容器。
7. 不泄露分享密码、账号 token、Cookie、addition JSON、下载链接或临时路径。

### 4.2 非目标

- 不在 SubNotifyHub 中实现百度、天翼、迅雷或光鸭私有 API 客户端。
- 不在 SubNotifyHub 配置中新增四套账号密钥字段。
- 不自动创建或修改 PowerList 中的持久账号 storage。
- 不 fork 或修改 PowerList 源码。
- 不承诺支持本文九种来源之外的网盘。
- 不新增第二个常驻容器、代理服务或独立数据库。
- 不改变 115 目标选择、目标目录或目标账号配置。
- 不重命名既有 API 字段、环境变量、数据库字段和 Python 类型中的 `openlist` 协议标识。

## 5. 单实例部署架构

替换后的逻辑拓扑为：

```text
Telegram / Admin / API
          |
          v
    SubNotifyHub Rapid
          |
          | OpenList v4 HTTP contract
          v
  one container: openlist
  image: pinned PowerList
          |
          +--> source share/account drivers
          |
          `--> existing 115 Open target storage
```

Compose 中继续保留服务名和容器名 `openlist`。SubNotifyHub 的 `NETDISK_RAPID_OPENLIST_BASE_URL`、Token 和端口不变。只修改镜像和容器内数据挂载目标：

```text
before: openlist_data  -> /opt/openlist/data
after:  powerlist_data -> /opt/alist/data
```

现有 `/media` 等非数据目录挂载、Compose 网络、restart policy 和 host 端口全部原样保留。切换前验证副本目录对容器 UID/GID 可读写。不能让 PowerList 直接打开原 `openlist_data`；PowerList 只在完整副本 `powerlist_data` 上运行数据库自动迁移，原目录保持回滚可用。

## 6. Provider 与驱动合同

新增稳定 provider ID `guangya_share`，受信任主机为 `guangyapan.com` 及其子域名。九个来源的最终能力矩阵为：

| Provider | 显示名 | 分享入口 | 必需账号 driver | SubNotifyHub 来源类型 |
| --- | --- | --- | --- | --- |
| `quark_share` | 夸克 | 现有 Quark bridge | `Quark` | `owned_temporary` |
| `uc_share` | UC | 现有 UC bridge | `UC` | `owned_temporary` |
| `baidu_share` | 百度 | `BaiduShare2` | `BaiduNetdisk` | `temporary_readonly_mount` |
| `123_share` | 123 云盘 | `123PanShare` | 无 | `temporary_readonly_mount` |
| `189_share` | 天翼云盘 | `189Share` | `189CloudPC` | `temporary_readonly_mount` |
| `thunder_share` | 迅雷 | `ThunderShare` | `ThunderBrowser` | `temporary_readonly_mount` |
| `pikpak_share` | PikPak | `PikPakShare` | 无 | `temporary_readonly_mount` |
| `aliyun_share` | 阿里云盘 | `AliyundriveShare` | `AliyundriveOpen` | `temporary_readonly_mount` |
| `guangya_share` | 光鸭网盘 | `GuangYaPanShare` | `GuangYaPan` | `temporary_readonly_mount` |

`thunder_share` 的普通文件只要求 `ThunderBrowser`。PowerList 对 `.cas` 文件有额外的 `189CloudPC` 恢复路径，因此整盘 capability 仍只按 `ThunderBrowser` 判定。选中文件后，来源预检按扩展名识别 `.cas`，再检查 `189CloudPC` 是否处于 `work`；缺失时返回 `OPENLIST_PROVIDER_NOT_CONFIGURED` 和明确的天翼账号提示，不能把整个迅雷 provider 恒定标为不可用。

### 6.1 能力判定

PowerList 没有 SubNotifyHub 自定义的 `/api/admin/storage/capabilities` endpoint，因此沿用现有 legacy 推导：

1. `GET /api/admin/driver/names` 判断分享驱动是否注册。
2. `GET /api/admin/storage/list` 判断所需账号 driver 是否存在且 `status=work`。
3. 分享驱动缺失时返回 `unsupported`。
4. 分享驱动存在但账号缺失或非 `work` 时返回 `not_configured`。
5. 两项均满足时返回 `ready`。
6. 123 和 PikPak 只依赖分享驱动，不强制配置无用账号。

四个新增来源均属于 `account_backed_share_driver`，其中：

```text
temporary_storage = 分享驱动已注册
configured        = 账号 driver 处于 work
ready             = temporary_storage && configured
```

账号判定只读取 storage 的 `driver` 和 `status`。SubNotifyHub 不读取四个新增来源的 addition，不复制其 access token、refresh token、Cookie、手机号或验证码。

### 6.2 临时 storage addition

`StockOpenListShareStorageGateway` 增加四个受控构造器。所有 JSON 通过结构化序列化生成，不拼接字符串。

百度：

```json
{
  "root_folder_path": "/",
  "surl": "<share_id>",
  "pwd": "<password-or-empty>"
}
```

天翼：

```json
{
  "root_folder_id": "",
  "share_id": "<share_id>",
  "share_pwd": "<password-or-empty>"
}
```

迅雷：

```json
{
  "root_folder_id": "",
  "share_id": "<share_id>",
  "share_pwd": "<password-or-empty>"
}
```

光鸭：

```json
{
  "root_folder_id": "",
  "share_id": "<share_id>",
  "share_pwd": "<password-or-empty>",
  "device_id": "",
  "page_size": 200,
  "order_by": 0,
  "sort_type": 0
}
```

光鸭的 `device_id` 留空，由 PowerList 生成合法设备 ID。临时 storage 的 mount path、remark、resource ID 和 source identity 只包含 provider 与分享 ID 的 SHA-256 前缀，不包含原始链接、分享 ID 或密码。

## 7. 统一数据流

四个新增来源复用现有动态分享 storage 流程：

```text
分享 URL + 可选提取码
  -> ShareProviderDetector
  -> OpenListCapabilityGateway
  -> StockOpenListShareStorageGateway.create_temporary_storage
  -> DynamicOpenListStorageManager 建立 owner 租约
  -> PowerList 分享驱动 list/get/link
  -> 用户浏览、选择文件或确认目录
  -> ResolvedOpenListSource(temporary_readonly_mount)
  -> 可用时尝试 115 hash rapid
  -> 未成功则 PowerList copy 到 115
  -> 校验 115 目标文件
  -> 释放租约并删除临时 storage
```

这些分享挂载在 SubNotifyHub 的所有权模型中始终是 `temporary_readonly_mount`。即使 PowerList 分享驱动内部为了取得下载链接临时转存文件，SubNotifyHub 也不拥有对应账号文件 ID，因此统一使用 `copy`，不能改成 `move` 或直接调用 provider 删除。

同一 provider 和 share ID 的临时 storage 可按现有资源锁与 owner 租约复用。浏览使用短租约，正式任务提交前续为任务租约，防止传输过程中被清理循环删除。

## 8. 光鸭运行合同

### 8.1 URL 与分享 ID

接受以下形式：

```text
https://www.guangyapan.com/s/<share_id>
https://guangyapan.com/s/<share_id>
```

稳定 provider ID 为 `guangya_share`。分享 ID 由 `/s/` 后最后一个 path segment 提取，并交给 `GuangYaPanShare` 再做格式校验。当前 PowerList 接受的 ID 形状为：

```text
^[A-Za-z0-9]+_[A-Za-z0-9_-]+$
```

### 8.2 PowerList 内部调用链

已核对的实际调用顺序为：

```text
get_share_access_token
  -> get_share_page_files_list
  -> restore_share
  -> get_task_status
  -> resolve restored file
  -> get_res_download_url
  -> delayed delete_file
```

账号请求使用 `Authorization: Bearer`、`Did`、`Dt: 4` 以及光鸭 Origin/Referer。以上认证信息全部留在 PowerList 的 `GuangYaPan` storage 内，不进入 SubNotifyHub。

`GuangYaPan` 账号可在 PowerList 中通过 refresh token 或短信/验证码流程登录。SubNotifyHub 只显示“光鸭账号已就绪/未配置”，不承载短信、captcha 或 token 刷新界面。

### 8.3 已知限制

当前 PowerList `GuangYaPanShare.resolveRestoredFile` 没有使用已存在的 task-id 文件查询结果，而是在账号临时目录中按文件名和大小筛选，并选择最新匹配项。并发处理同名同大小文件存在误关联风险。

首版需要对 `guangya_share` 的完整来源解析到 PowerList copy 完成阶段施加进程内单并发门，避免 SubNotifyHub 自身制造同名竞态。该限制不防护其他客户端同时操作同一 PowerList 光鸭临时目录，因此发布验收必须使用隔离账号临时目录，并把外部并发列为剩余风险。

该限制由独立的 provider execution gate 实现：只为 `guangya_share` 配置容量 1，其他 provider 不受影响；任务在来源解析前获取，在 115 校验和受管来源释放后归还，并通过 `finally` 保证失败、取消和异常路径不会永久占用。恢复中的光鸭任务也必须经过同一 gate。

## 9. 清理与所有权

清理分为两层，不能混淆：

### 9.1 SubNotifyHub 负责

- 记录每个临时 PowerList storage 的数字 storage ID、哈希 mount path、provider、过期时间和 cleanup 状态。
- 成功或取消后释放任务 owner。
- 无活跃 owner 时删除临时 storage。
- 删除失败标记 `failed` 并由清理循环重试。
- 上游 storage 已不存在时按幂等成功处理。
- 115 已验证入库后，挂载清理失败不改写交付成功，只显示“清理待重试”。

### 9.2 PowerList 负责

- 百度、迅雷和光鸭分享驱动在账号专用临时目录中保存文件，取得链接后延迟删除。
- 百度、迅雷和光鸭账号 driver 初始化时会清扫各自专用临时目录。
- 天翼优先取分享直链；需要 `SHARE_SAVE` 时使用账号临时目录并延迟删除。当前没有证明其具备等价的启动清扫，因此进程在延迟删除前退出可能留下残留。

SubNotifyHub 不通过 `/api/fs/remove` 扫描或删除上述账号临时目录，因为它拿不到稳定的任务级所有权证明。部署验收必须检查四个账号的专用临时目录；天翼重启残留作为已知运行风险记录，不以可能误删用户文件的自动清扫掩盖。

## 10. API、Telegram 与管理界面

### 10.1 API

- 现有 endpoint 和 envelope 不变。
- `provider_registry` 新增 `guangya_share`。
- `GET /api/netdisk-rapid/capabilities` 固定按 registry 顺序返回九个 provider。
- 继续使用 `openlist_*` 请求字段和配置字段，避免客户端迁移。
- provider、label、status 和脱敏 message 可返回；账号 addition、Token、Cookie、密码和临时路径不可返回。

### 10.2 配置页

- 服务标题显示为“PowerList（OpenList v4 兼容）”。
- Base URL 与 Token 字段保持原 ID 和存储键。
- 能力矩阵显示九个来源及 `ready / not_configured / unsupported / legacy`。
- `not_configured` message 指明缺少的账号 driver；`unsupported` message 指明缺少的分享 driver。
- 不新增四套账号密钥输入框，账号配置继续在 PowerList 管理后台完成。

### 10.3 管理后台

- 四个新增来源具备与 123/PikPak/阿里相同的分享浏览、目录钻取、文件选择、整目录确认和任务提交能力。
- 任务详情继续显示“检查秒传”、“PowerList 传输中”、“已入库”和清理状态，不暴露内部 task ID 或临时挂载路径。
- 既有数据库和 API 中的 transfer mode 仍为 `openlist_copy`，不因产品名变化重写历史枚举。

### 10.4 Telegram

- 支持列表更新为九个来源。
- 光鸭链接进入现有选择器，支持提取码、目录钻取、文件选择和整目录提交。
- 缺账号时提供“去配置检查”按钮；链接或提取码无效时要求重新发送；限流或临时网络错误才提供重试。
- 115 秒传未命中不发失败通知，自动继续 PowerList copy。

## 11. 错误合同

| 场景 | 稳定行为 |
| --- | --- |
| host 不在固定 registry | `SOURCE_UNSUPPORTED_PROVIDER` |
| URL 无法提取分享 ID | `SOURCE_SHARE_PARSE_FAILED` |
| 分享 driver 未注册 | capability `unsupported`，任务返回 `OPENLIST_PROVIDER_NOT_CONFIGURED` |
| 必需账号 storage 缺失或非 `work` | capability `not_configured`，任务返回 `OPENLIST_PROVIDER_NOT_CONFIGURED` |
| PowerList Token 无效 | `OPENLIST_AUTH_FAILED` |
| 临时 storage 创建或初始化失败 | `OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED`，同时回滚已取得的 storage ID |
| 分享失效、提取码错误或无文件 | 使用来源访问/空分享错误，不进入 115 |
| 上游限流或临时网络失败 | 保留可重试任务，不伪造配置错误 |
| 115 hash rapid 未命中 | 记录加速尝试并继续 `openlist_copy` |
| PowerList copy 失败 | 以传输错误结束，不能被先前 rapid miss 覆盖 |
| 115 已入库但挂载清理失败 | 交付保持成功，资源标记待清理并重试 |

PowerList 原始错误必须经过现有脱敏器。不得通过不受控的自由文本把 Cookie、Bearer token、分享密码、addition 或完整 HTML body返回前端或 Telegram。

内部错误码继续使用 `OPENLIST_*` 前缀，因为它表示协议边界而不是容器品牌。用户可见文案使用“PowerList”或“文件列表服务”。

## 12. 单实例迁移与回滚

迁移需要维护窗口，严格按以下顺序执行：

1. 记录当前 OpenList 镜像 digest、容器配置、数据目录和 storage 状态，不读取或导出明文密钥。
2. 停止当前 `openlist` 服务。
3. 完整复制 `openlist_data` 为新的 `powerlist_data`，保留所有权、权限和时间戳，并验证容器 UID/GID 的读写权限。
4. 将 Compose 镜像改为固定 PowerList digest。
5. 将 host `powerlist_data` 挂载到容器 `/opt/alist/data`。
6. 使用相同服务名、网络和 `5244` 端口启动 PowerList。
7. 先执行迁移与接口 smoke，再恢复 SubNotifyHub Rapid 任务入口。
8. 全部验收通过后保留原 `openlist_data` 一个明确回滚周期，不立即删除。

任何关键验收失败时：

1. 停止 PowerList。
2. 恢复 OpenList 固定回滚 digest。
3. 恢复 `openlist_data -> /opt/openlist/data`。
4. 启动原服务并验证原 storage。
5. 不允许原 OpenList 打开已被 PowerList 迁移的 `powerlist_data`。

迁移和回滚任一时刻只运行一个文件列表容器。可以保留两个 host 数据目录，但不能让两套服务同时写同一数据库或占用同一端口。

## 13. 测试策略

实现遵循 RED -> GREEN。测试不连接真实账号，不在 fixture 中保存真实 token、Cookie、手机号或验证码。

### 13.1 后端单元与合同测试

1. `provider_registry`：九个 provider 的名称、顺序、显示名和 host；`guangyapan.com` 及子域名命中 `guangya_share`。
2. `ShareProviderDetector`：四个新增来源的 share ID、query code、提取码和非法 URL。
3. `StockOpenListShareStorageGateway`：四种 driver 名、addition JSON、哈希 mount path、密码空值和 storage ID 清理。
4. `OpenListCapabilityGateway`：分享 driver 缺失、账号缺失、账号非 `work` 和全部就绪；来源预检另测迅雷 `.cas` 的 `189CloudPC` 条件依赖。
5. `DynamicOpenListStorageManager`：创建、复用、租约续期、正式任务持有、释放、过期回收和清理失败重试。
6. `OpenListTransferClient`：PowerList `copy/move` 提交、任务状态整数映射、取消、重试、错误和响应脏值。
7. Admin API contract：能力接口恰好返回九个 provider，错误 envelope 不泄密。
8. Telegram：九盘支持列表、光鸭选择流程、未配置提示、无效分享、限流重试和成功通知。
9. provider execution gate：同一进程内两个光鸭任务不会同时进入 PowerList link/copy 阶段，失败、取消和恢复均会正确释放或重新获取；其他 provider 不被串行化。

### 13.2 前端测试

1. 配置页渲染九个 capability chip。
2. 四种状态和后端 message 显示正确。
3. PowerList 标题变化不修改 Base URL/Token 的 field ID 和 API payload。
4. 任务列表、详情和错误翻译覆盖光鸭及四个新增来源。
5. 类型检查、定向 Vitest 和现有 Rapid E2E 通过。

### 13.3 PowerList 合同 smoke

在数据副本上验证：

1. 管理 Token 可用。
2. 原有 storage 数量、driver、mount path 和 `status` 未丢失。
3. 唯一 `115 Open` 目标仍为 `work`。
4. `/api/admin/driver/names` 包含本设计所列分享和账号 driver。
5. `/api/fs/list`、`/api/fs/get` 和 `/api/fs/link` 响应可被当前客户端解析。
6. 测试文件的 `/api/fs/copy` 返回单个 task；`info/cancel/retry` 合同匹配。
7. API 或运行日志不出现未脱敏凭据。

### 13.4 真实来源发布验收

使用隔离的小文件分享和已配置账号，逐一验证百度、天翼、迅雷和光鸭：

```text
识别链接
-> 浏览根目录和子目录
-> 选择单文件
-> 尝试 115 秒传
-> 未命中时 PowerList copy
-> 115 目标文件可见且大小正确
-> 临时分享 storage 已删除
-> provider 账号专用临时目录在延迟窗口后无本次文件
```

目录分享还需验证多文件确认、取消和重启恢复。光鸭需额外验证同名同大小文件串行执行；天翼需额外执行“延迟删除前重启”的残留审计。

## 14. 验收标准

1. 运行环境只保留一个 `openlist` 服务容器，实际镜像为固定 PowerList digest。
2. SubNotifyHub 原 Base URL、Token 和 `openlist_*` API 字段无需迁移。
3. 原有 storage 和 115 目标在 PowerList 数据副本中正常工作。
4. 能力接口、配置页和 Telegram 均准确展示九个来源。
5. 百度、天翼、迅雷和光鸭各完成一次真实端到端入库。
6. 四个新增来源缺账号时明确显示 `not_configured`，缺分享 driver 时显示 `unsupported`。
7. 115 秒传未命中会自动进入 PowerList copy，不被展示为最终失败。
8. 成功、失败、取消和重启恢复均不遗留 SubNotifyHub 临时 storage。
9. PowerList 内部 provider 临时文件按驱动约定清理；无法证明所有权时 SubNotifyHub 不主动删除账号文件。
10. 任一关键迁移或合同检查失败时可恢复原 OpenList digest 和原数据目录。

## 15. 剩余风险

- PowerList 的维护规模和真实网盘集成测试覆盖低于 OpenList；固定 digest 只能防止漂移，不能消除驱动质量风险。
- PowerList 当前 WebVersion 为 4.2.3，落后于已发布的 OpenList 4.2.4；后续升级必须重新跑全部合同和真实来源验收。
- 分享驱动使用一小时链接缓存，缓存链接与内部临时文件删除时机可能不一致；长时间重试必须通过真实验收确认。
- 光鸭按文件名和大小定位转存结果，外部并发仍可能造成误关联。
- 天翼延迟清理在进程提前退出时可能残留，当前不通过无所有权证明的自动删除规避。
- PowerList 镜像版本字符串为 `v0.0.0`，不能据此判断兼容性；运维必须继续固定 digest 并记录 Commit ID。
- 数据库结构整体继承 OpenList v4，但 PowerList 仍可能添加表或字段；只能迁移数据副本，不能原地打开唯一回滚数据。
