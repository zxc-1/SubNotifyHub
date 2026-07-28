# PowerList 旧 OpenList Storage 兼容设计

## 目标

在不发布 Docker Hub 镜像、不增加第二个常驻文件列表服务的前提下，基于 PowerList 固定提交 `addd657fce345041d628a2cc560c5c2fa21613be` 构建本地兼容镜像，并保证现有 `AliyundriveOpen`、`BaiduNetdisk`、`Quark`、`115 Open` 挂载在单实例切换后继续工作。

## 已验证的运行事实

- 上游固定镜像能加载原有 6 个 storage，但会把阿里云盘置为 `failed to refresh ali token:`，把百度网盘置为 `cookie and token mismatch`。
- PowerList 的阿里驱动在原 Open API token 之外强制要求 `account_id` 和 Web `refresh_token2`；旧 OpenList 数据无法推导这两个值。
- PowerList 的百度驱动强制要求 Web Cookie，并以 Cookie 账号 UK 校验 OAuth token；旧 OpenList 数据只有 OAuth token。
- PowerList 启动副本时会刷新 115 token，导致原数据目录中的旧 refresh token 失效。115 已通过只替换 `access_token`、`refresh_token` 两字段恢复，迁移前 6 个 storage 的脱敏快照已精确恢复。
- PowerList 当前 `internal/db.Init` 未迁移 `model.Token`，阿里扩展 token 缓存无法可靠持久化。

## 非目标

- 不绕过 storage 状态检查，不把失败状态伪装成 `work`。
- 不实现百度分享在无 Cookie 情况下的转存；无 Cookie 只保留既有个人盘 OAuth 能力。
- 不实现阿里 Web 账号功能的 token 推导；旧配置只走 Open API 兼容路径。
- 不发布公共镜像，不修改 SubNotifyHub 的默认 Docker 镜像发布流程。
- 不并行运行 PowerList 与 OpenList 常驻容器。

## 方案

### 1. 阿里旧配置 fallback

保留 PowerList 双凭据路径不变。仅当 `account_id <= 0` 或 `refresh_token2` 为空时，跳过 PowerList 的 Web token、VIP、临时目录逻辑，使用 OpenList 原有流程：刷新开放平台 token、查询 drive info、设置 drive ID 和用户级限流器。旧 OpenList addition 使用 `AccessToken`，PowerList 使用 `access_token`；兼容解码在现代键为空时读取旧键，两个键同时存在时现代键优先。带完整 PowerList 凭据的配置继续执行原路径。

### 2. 百度旧配置 fallback

保留 OAuth token 初始化和个人盘读取能力。旧 `AccessToken` 键按与阿里相同的现代键优先规则解码。Cookie 非空时继续执行 PowerList 的 Cookie/UK 校验、bdstoken 获取和临时目录初始化；Cookie 为空时跳过这些 PowerList 扩展。该 fallback 不宣称百度分享转存可用，后续若需要百度分享入库仍必须补同账号 Cookie。

### 3. Token 表迁移

将 `model.Token` 加入 `internal/db.Init` 的 AutoMigrate 列表，确保 PowerList 完整账号模式的 token 缓存表存在。测试使用隔离 SQLite 数据库验证表创建，不接触运行数据。

### 4. 可复现本地构建

兼容修改在独立 checkout `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src` 完成。SubNotifyHub 仓库保存：

- 固定上游提交元数据；
- 可审计的 `git format-patch`；
- 验证上游提交、应用补丁、运行定向测试并构建本地镜像的脚本。

本地镜像 tag 固定为 `subnotifyhub/powerlist-compat:addd657-v1`，构建后记录 image ID。Compose 使用该本地 tag，不推送任何 registry。

## 测试策略

1. Go 单元测试先 RED：阿里旧配置应选择 Open API fallback；百度空 Cookie 应跳过 Cookie 扩展；DB 初始化应创建 `x_tokens`。
2. 最小实现后定向 GREEN，再运行三个相关 package 的完整测试与 `go test ./internal/db ./drivers/aliyundrive_open ./drivers/baidu_netdisk`。
3. Docker 构建后验证版本、提交标签、driver names 和无敏感日志模式。
4. 最终切换前从当前已恢复的 `openlist_data` 创建全新候选副本，禁止复用已被原固定镜像迁移过的副本。
5. 最终只启动一个 `openlist` 容器并运行脱敏 snapshot 对比；6 个 storage 的 `id/driver/mount_path/status` 必须与基线一致。

## 上线与回滚

- 切换前停止入口和 OpenList，使用 SQLite backup API 与 `rsync -a` 创建新候选副本。
- 若兼容镜像任一既有 storage 非预期漂移，立即停止；从候选副本中只回传被轮换的 OAuth token 字段到原库，不复制整段 addition，然后启动固定 OpenList digest。
- 原 `openlist_data` 至少保留 14 天；候选副本、数据库备份和补丁证据在完成发布判定前不得删除。
- `subnotifyhub` 保持本轮开始时的停止状态，除非另有明确部署指令。

## 验收条件

- 本地镜像可从固定提交和补丁重新构建。
- `x_tokens` 存在，三组定向测试通过。
- 单实例容器使用候选数据目录运行。
- 原 6 个 storage 脱敏结构与迁移前完全一致，`115 Open` 唯一且为 `work`。
- PowerList 必需 driver 集合通过合同检查。
- Compose 除镜像和数据挂载外无漂移，原数据目录与固定回滚镜像仍可用。
