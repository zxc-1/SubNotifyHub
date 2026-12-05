# 原生媒体后端：热榜、Emby、网盘账号的唯一真相源

状态：用户 2026-12-04 21:15 拍板，直接实施。只改 `codex/native-media-backend` 工作树；涉及的原生迁移 005 起都没进过生产（生产镜像 11-30，库里只有 001–004），用正向迁移 018 改，不动 001–004。

## 1. 热榜：只留 douban_hotlist

现状：

- `douban_hotlist`（生产在用）：按「聊天 + 榜单」订阅豆瓣榜，规则 / 忽略列表 / 快照存在 tg_bot 库，自动建订阅已接原生订阅（`subscription_executor.py`）；前端有 3 个热榜页，TG `/hotlist` 命令也读写它。
- 原生热榜（`hotlist_models.py`、`018_hotlist.sql`、`test_hotlist_automation.py`）：只写了模型、迁移和一份 RED 测试，runtime、路由、调度都没接。

决定：删除原生热榜（已另存 `~/Backups/SubNotifyHub/shelved-native-hotlist-20261204-205517.*`），未登记的 018 编号让给本文的正向迁移。douban_hotlist 补齐原生热榜设计里有、它没有的五项：

| 能力 | 做法 |
| --- | --- |
| TMDB 榜单来源 | 新增内置榜 `tmdb_*`（热门 / 趋势 / 上映 / 高分等），抓取走 TMDB API，条目直接带 TMDB ID 和类型，跳过豆瓣→TMDB 解析；后续规则、忽略、自动建订阅沿用同一条流水线 |
| 每轮新建上限 | 全局设置 `max_create_per_round`（默认不限，保持现有行为），一轮轮询里超出上限的条目留待下轮，记原因 |
| 已在 Emby 就跳过 | 全局开关 `skip_existing_emby`（默认关，保持现有行为），用集成总线 Emby 按 TMDB ID 查库，本地再核对 ProviderIds；Emby 不可达时不建订阅、留待重试，不当成「不存在」 |
| 按 TMDB ID 拉黑 | 全局黑名单（媒体类型 + TMDB ID），对所有聊天和榜单生效；现有按豆瓣条目的忽略列表不变 |
| 运行历史 | 每轮自动建订阅记一条：榜单、开始结束时间、建了几条、各跳过原因计数、错误码；保留最近 200 条 |

生效范围：黑名单和 Emby 检查对所有热榜建订阅生效（自动轮询和「补抓下一页」）；每轮上限只限自动轮询，一轮 = 轮询循环走完全部榜单一遍，被挡下的条目立即可在下一轮处理，不记失败次数。TMDB 榜没有豆瓣标签，标签白名单规则视为不命中、黑名单视为不命中。

存储：tg_bot 库新增 `douban_hotlist_blacklist`、`douban_hotlist_runs` 两张表（`CREATE TABLE IF NOT EXISTS`，只增不改）；全局设置存 `/data/hotlist/automation.json`（和默认规则同目录，同样走数据目录兜底）。现有订阅、规则、忽略列表格式不变。

接口（管理员鉴权）：`GET/PUT /admin/api/hotlist/automation`、`GET/POST /admin/api/hotlist/automation/blacklist`、`DELETE /admin/api/hotlist/automation/blacklist/{media_type}/{tmdb_id}`、`GET /admin/api/hotlist/automation/runs?limit&offset&list_key`。

前端影响：内置榜单列表多出 TMDB 榜（现有页面按 key 渲染即可）；黑名单、上限、Emby 跳过、运行历史是新接口，页面还没有入口，交接清单里列出。

## 2. Emby：只认集成总线

现状：原生 `mw_emby_servers` 支持多台服务器，各自存地址和加密的 `emby_api_key`；删除联动、通知、合并窗口、代理端口挂在每台服务器上；`postprocess` 在原生表有记录时改用原生默认服务器刷新，否则用集成总线。

决定：

- 地址和 Key 只读集成总线 `EMBY_BASE_URL` / `EMBY_API_KEY`，原生不再存 Key；正向迁移删除 `mw_emby_servers.url`、`secret_ref`、`is_default` 和全部 `emby_api_key` 密文。
- 原生只保留这台服务器的行为设置：`enabled`、`notifications`、`events`、`aggregate_seconds`（通知合并窗口）、`delete_strm`、`delete_cloud`、`proxy_port`。删除事件的 3 秒合并窗口仍是固定值。
- 设置按 Emby 自报的服务器 ID 挂载；同一时刻最多一行生效（`retired=0`）。集成总线换到另一台服务器后，下次保存会退役旧行并清掉旧服务器的条目观测，删除联动不会套到新服务器上。
- 接口从 `/api/media/emby/servers[/{id}]` 改成单数 `/api/media/emby/server`：`GET`、`PATCH`（带 `expected_revision`，首次保存为 0）、`POST /verify`、`POST /sync-items`、`POST /deletions/{job_id}/reconcile`；去掉新增和删除服务器。
- `postprocess` 只用集成总线刷新，不再看原生表；Webhook 仍按「原生设置是否已保存」决定由原生还是旧通知处理（行为不变）。

前端影响：Emby 配置页只有一张卡，地址 / Key 显示为「来自集成设置」只读。

## 3. 网盘账号：115 只认 CLOUD115_COOKIE，其他只认秒传凭据库

现状：`mw_cloud_accounts` 每个账号带 `secret_ref`，凭据加密存在原生 `mw_secrets`（`cloud_credential`），可以给 115 另存 Cookie；默认 115 绑定走集成总线 Cookie。

决定：

- 115 凭据只读集成总线 `CLOUD115_COOKIE`；夸克、UC、天翼只读秒传凭据库（`RapidCredentialStore`，netdisk_connections 加密存储）。原生不再写 `cloud_credential`，正向迁移删除这类密文并去掉 `mw_cloud_accounts.secret_ref`，改成 `credential_source`（`settings:CLOUD115_COOKIE` 或 `netdisk:<provider>`）。
- `mw_cloud_accounts` 只留名称、启用、默认目录、账号身份（`mw_bindings.principal_digest`）。新建账号只收 `provider_id`、`name`，用对应来源的凭据探测身份；`PATCH` 不再收 `credentials`。
- 秒传凭据库目前每种网盘一份凭据，所以原生每种网盘最多一个可用账号；同种网盘要多个账号时扩展秒传凭据库，不在原生另存。
- 已有原生账号的迁移：115 账号改指集成总线（身份不符时使用前核验会标记 `identity_changed`）；其他网盘账号改指秒传凭据库同种网盘的凭据，身份同样在使用前核验。

前端影响：网盘账号页不再有凭据输入，改为提示到「秒传 / 集成设置」配置凭据。

## 迁移 018_single_source.sql

1. 重建 `mw_emby_servers`（去掉 url / secret_ref / is_default，加「最多一行生效」唯一索引；多行时保留原默认，其余退役并清掉条目观测）。
2. 重建 `mw_cloud_accounts`（secret_ref → credential_source）。
3. 删除 `emby_api_key`、`cloud_credential` 密文，重建 `mw_secrets` 把这两个用途移出 CHECK。

外键在迁移连接里关闭、提交前整体校验（现有机制）。

## 验证

每项先写失败测试：Emby 地址 / Key 变更立即生效且库里无 Key、单服务器接口、换服务器后删除联动不串、postprocess 不读原生表；网盘账号不落密文、凭据轮换后立即生效、身份不符被拦；热榜五项各自的行为测试和现有热榜测试全绿。
