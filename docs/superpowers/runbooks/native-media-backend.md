# 原生媒体后端运行手册

适用于 SubNotifyHub 的媒体工作流、兼容订阅入口和 STRM 播放。先在授权的隔离 115 目录、独立输出根和指定的测试播放器上跑通再正式使用。当前实测范围和待验项见[验收记录](../../evidence/native-media-backend-acceptance.md)。

## 初始化与备份

服务启动原生运行时（`MEDIA_WORKFLOWS_ENABLED=true`）时自己准备库和密钥，不用先跑命令：

- 库不存在就在 `MEDIA_WORKFLOWS_DB_PATH` 新建，日志记一条「原生媒体库已新建」。
- 库落后于程序时，先在库同目录的 `backups/` 写一批备份（按当前版本校验过的库副本、同目录的 `keyring.json`、带两份文件 SHA-256 和迁移前后版本的 `manifest.json`），再执行待跑的迁移，日志记「原生媒体库已自动升级」和备份目录。已是最新版本时不备份。
- `keyring.json` 不存在且库里没有任何密文时自动生成（权限 0600）。库里已有密文却找不到对应密钥时报 `MEDIA_KEY_MISSING`，不会另造密钥，这时要从备份找回原来的 `keyring.json`。
- 只读的辅助进程（Emby 代理）不建库、不升级，库没准备好时报 `MEDIA_SCHEMA_REQUIRED`。

启动配置由进程读取，修改后重启。默认 `MEDIA_WORKFLOWS_ENABLED=false`、`MEDIA_SUBSCRIPTION_BACKEND=mediahelp`、`MEDIA_WORKFLOWS_DB_PATH=/data/media_workflows/runtime.db`，`MEDIA_STRM_ALLOWED_ROOTS` 默认为空。后台配置默认关闭 Rapid、HDHive 解锁预算、Emby 刷新和通知，搜索来源列表默认为空。新库的 worker 队列和调度器都没有暂停。[启动配置](../../../settings/media_workflows.py) · [运行时配置](../../../services/media_workflows/config.py)

结构以 [001_baseline.sql](../../../services/media_workflows/sql/001_baseline.sql) 为基线：2026-12-06 把开发期的 001–019 合成了这一份，去掉了 MediaHelp 导入表和旧 STRM 接管。以后的结构改动新增 `002_*.sql`，已发布的迁移文件不再改。11-30 等更早镜像建的库带着旧的迁移历史，新程序会报 `MEDIA_SCHEMA_MISMATCH`：停服务，把整个 `/data/media_workflows` 目录另拷一份备份后挪走，再启动，服务会建一个新库。[迁移序列](../../../services/media_workflows/migrations.py) · [启动准备](../../../services/media_workflows/migration_backup.py)

迁移带校验和。库升级以后，旧版本代码读到比自己多的版本记录会拒绝使用这个库。所以升级后要回滚镜像时，停服务后用新版本的 `restore` 换回自动升级前写的那一批：先核对清单、库副本版本、密钥环能解开库里每条凭据，再把当前的库（连同 `-wal`、`-shm`）和密钥环挪进 `backups/replaced-<时间>/`，换上备份，然后启动旧镜像。`backups/` 里有密钥环副本，按密钥同等保密，保留期内不要删。

排障用的命令（从仓库根目录运行，路径换成服务实际可见的库）。`apply` 和服务启动做的事一样，有待跑迁移时拿库同目录 `<库名>.maintenance.lock` 的独占锁，服务开着库时报 `MEDIA_RUNTIME_ACTIVE`；`restore` 也要先停服务。`backup` 从 SQLite 一致快照生成单个文件，目标文件必须尚不存在。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_migrate check --db /data/media_workflows/runtime.db
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_migrate backup --db /data/media_workflows/runtime.db --output /secure-backups/media-20261206/runtime.db
# 回滚镜像前（服务已停）：换回自动升级前写的那一批
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_migrate restore --db /data/media_workflows/runtime.db --backup /data/media_workflows/backups/<批次目录>
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_secrets check --db /data/media_workflows/runtime.db
```

订阅的海报、背景图和年份在每轮运行读到 TMDB 详情时写入。建订阅时 TMDB 答不上来的，用下面的命令补：服务开着也能跑（只拿共享维护锁），和服务一样从环境变量或 `.env` 读 `TMDB_API_KEY`；默认只读一张图都没有的订阅，`--refresh` 全部重读。输出 JSON 汇总，TMDB 答不上来的订阅列在 `failed` 里、退出码 1，它们保持原样。[回填命令](../../../tools/media_workflows_artwork.py)

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_artwork backfill --db /data/media_workflows/runtime.db
```

本地验收迁移和合同（pytest 为每个用例分配临时目录）：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest tests/unit/media_workflows/test_migrations.py tests/unit/media_workflows/test_migration_backup.py tests/integration/media_workflows/test_runtime_storage_setup.py tests/contract/test_native_media_api_contract.py
```

## 配置和检查

1. 把实际 STRM 挂载路径列在 `MEDIA_STRM_ALLOWED_ROOTS`，并确认服务进程具有对应读写权限。新建 profile 时选定其中的输出根。通过 `GET /api/media/config` 取 revision，再用 `PATCH /api/media/config` 的 `patch.strm.base_url` 配置播放器网络可达的 HTTP(S) 服务地址。从播放器所在网络核对 DNS、TLS、代理转发和 GET、HEAD、Range。统一隐藏播放 URL 查询参数，再采集反代日志。[运行时配置 API](../../../admin/routes_media_system.py) · [STRM API](../../../admin/routes_media_strm.py) · [播放路由](../../../api/media_playback.py)
2. 用 SubNotifyHub 管理员会话访问 `GET /api/media/capabilities`、`GET /api/media/health`。先确认启用状态、`subscription_backend`、`backend_instance_id`、DB、worker 和调度状态，再确认需要的 feature 与 search source 可用。用现有 115 凭据入口配置账号，经 `POST /api/media/bindings/verify` 验证，按 `binding_id` 核对目标目录和库存扫描。启用订阅前确认至少有一个适用且可用的来源，以及目标盘空间策略。[系统 API](../../../admin/routes_media_system.py) · [115 管理 API](../../../admin/routes_media_library.py)
3. 原生模式下，Forward 和 Rex 客户端在各自现有地址通过 `POST /api/v1/login/access-token` 提交本地管理员账号。先在后台更改初始密码。Forward 使用 `X-Forward-Token`，Rex 使用登录返回的 Bearer 会话。Rex 同后端重启可续用会话，切换后端或修改管理员凭据后需重新登录。切换与回滚时核对启动步骤 `rex_bridge: session backend`。若 KV 不可写，先恢复存储并在当前后端重新登录，确认代次已保存后再继续切换。TG 保留原命令和用户门禁。[Forward 登录](../../../forward_bridge/routes_auth.py) · [本地账号门禁](../../../forward_bridge/native_auth.py) · [Rex 会话](../../../rex_bridge/auth.py)
4. HDHive 手工报价使用当前 TG 用户、聊天和 OAuth 账号。取得报价后，原用户在有效期内确认显示的积分上限，再用结果按钮在私聊领取链接。零积分报价仍可能使用免费次数。相同资源和账号与订阅共用解锁回执。切换前在 `GET /api/media/search/re0/account` 及能力接口检查账号与协议状态，新域名仍须联验。[TG 报价与确认](../../../tg_bot/features/hdhive/handlers.py) · [HDHive 账号 API](../../../admin/routes_media_re0.py)

管理端变更端点按 OpenAPI 使用 `Idempotency-Key`、`expected_revision` 和相应请求体。同一逻辑请求重试沿用幂等键，遇到版本冲突先重新读取对象。历史任务用 `GET /api/media/jobs/{job_id}` 及事件和动作回执追踪。

新订阅表单从 `GET /api/media/subscription-defaults` 读取 `revision`、`target`、`policy` 和 `schedule`。管理员可在 TG 目录选择器中保存默认目录，也可向 `PATCH /api/media/config` 提交 `patch.subscription_defaults.target`，同时填写已核验的 `binding_id` 和目录 `root_id`。换账号后重新选择目录。订阅默认搜索词和来源写在同一配置段，保存后展示响应中每个 `warnings[].source` 和 `code`。空来源数组会明确停用该默认策略的搜索。[默认值示例](../../contracts/native-media-backend-v1.examples.json) · [配置与账号换绑回归](../../../tests/integration/media_workflows/test_system_api.py)

原生模式下，TG 的 `/search` 显示 TMDB 结果，`/s` 从单命中或用户确认的候选创建订阅。`/run <tmdb_id>` 运行一条订阅，`/run sub:all` 批量运行。分享保存后查看订阅状态，暂停的订阅先恢复再显式运行。Forward 的普通全季按 `include_specials` 单独显示 S00，取消 S00 会继续订阅普通季。Forward 和 Rex 共用本地登录失败窗口，同一来源和用户名在 5 分钟内失败 10 次后按响应的 `Retry-After` 等待。[已注册的 TG 命令](../../../tests/integration/media_workflows/test_native_tg_flows.py) · [Forward 与 Rex](../../../tests/integration/media_workflows/test_native_entrypoints.py)

使用 Apache 时，下面的访问日志格式在本机 HTTPS 反代通过了播放验证。将它用于实际处理播放请求的虚拟主机，在每一层访问日志中只记录方法、路径、最终状态和响应字节数。代理向应用完整转发播放查询参数。[本机 HTTPS 实测](../../evidence/native-media-backend-acceptance.md#本机播放器与切换预检)

```apache
LogFormat "%m %U %>s %B" media_play
CustomLog "logs/media-play-access.log" media_play
```

从播放器所在网络校验证书，用一份测试 STRM 核对 GET、HEAD 和 Range，比较源文件的同一区间内容。撤销测试 grant 后再次读取，核对 403 和上游请求数。采集日志前同时核对虚拟主机的其他 `CustomLog`、上级代理、错误日志和应用日志，搜索测试查询值及 Referer 标记时仅保留命中数。

原位替换会保留现有 STRM 的属主、属组和 POSIX 访问权限。工作进程无法保留原访问条件时，动作以 `PATH_CONFLICT` 留待处理。全新产物按 0600 创建。在启用 profile 前，用 Emby 的实际运行身份对测试文件执行完整和区间读取，同时核对库刷新回执。[隔离 Linux 共享目录实测](../../evidence/native-media-backend-acceptance.md#实际-emby-读取与刷新)

## 启用原生后端

原生后端在本项目里从零配置，不导入 MediaHelp 的订阅或 STRM，也不接管它生成的 STRM 文件。

1. 设 `MEDIA_WORKFLOWS_ENABLED=true`、`MEDIA_SUBSCRIPTION_BACKEND=native`，配置 `MEDIA_STRM_ALLOWED_ROOTS` 后重启。服务自己建库和密钥（见「初始化与备份」）。
2. 按「配置和检查」配好 115 账号、搜索来源、订阅默认目录、STRM 任务和 Emby、通知，逐条新建订阅和 STRM 任务。旧 STRM 由新的 STRM 任务从 115 重新生成。
3. 在授权的测试目录上跑通一轮订阅、转存、整理、STRM、Emby 入库和通知以后再停用 MediaHelp。
4. 删除 MediaHelp 老接入之前，`MEDIA_SUBSCRIPTION_BACKEND` 还在：要临时退回 MediaHelp，把它改回 `mediahelp` 并重启，原生库和 STRM 原样保留。

## 点115、re0 与 Telegram 搜索

先在 `GET /api/media/config` 读取当前 revision。通过 `PATCH /api/media/config` 修改 `search.dian115` 或 `search.re0` 的 `access_mode`。若需启用来源，将其加入 `search.sources` 并保留其它来源的原有顺序。用 `GET /api/media/search/sources` 核对生效方式和入口。该端点显示本机配置的可用性，每次搜索的站点响应见 `GET /api/media/search-results/{job_id}`。

| `access_mode` | 配置与操作 |
| --- | --- |
| `auto` | 新来源走网页。配置了 `bot_username` 时优先走 Bot。只有历史 SDK 绑定、OAuth 应用字段或站点凭据引用时走原 API。 |
| `web` | 用关键词打开点115 普通发现页或 re0 普通搜索页。服务读取能确认对用户显示的资源卡。登录、验证、会员限制、JavaScript 页面或无法确认样式可见性时，查看该来源的 `error_code` 和 `user_entry_url`。429 回执可包含重试时间。 |
| `telegram_bot` | 在本项目的 Telegram 账号入口完成用户登录。点115 填入经核实提供搜索的 Bot 用户名。re0 默认 `HDHiveBot`。运行时检查 Bot 身份，使用对方公开的 inline 搜索或菜单声明的 `/search`。需要进一步交互时打开结果中的普通 Bot 链接。两站使用 Bot 搜索均无需配置私密频道。 |
| `api` | 使用下述发行条件和该站自己的凭据。已有来源的显式模式、任务的配置版本和账号身份决定本次执行方式。 |

用户在站点或 Bot 中取得分享或磁力后，可在启用了 `manual` 来源的订阅中用 `POST /api/media/subscriptions/{subscription_id}/sources` 添加。提交当前订阅 `expected_revision`、`Idempotency-Key`、`url` 及需要的 `password`，再发起下一次搜索。普通网页和 Bot 搜索只处理用户已能看到的结果，解锁能力为 `false`。[来源与结果 API](../../../admin/routes_media_search.py) · [自选来源 API](../../../admin/routes_media_subscriptions.py)

搜索中断后沿用原 Job 查看进度。已确认的页面、关键词、候选和来源证明保存在本轮密文检查点中。恢复会使用剩余预算，重新尝试尚未确认的页面或关键词。若来源报告账号代次变化，请核验账号后新开一轮。旧检查点只有命中数时会报告 `SEARCH_CHECKPOINT_INCOMPLETE`。re0 官方 API 的资源数与实际返回条数不符时显示 `SEARCH_PAGINATION_UNVERIFIED`。[进程重启回归](../../../tests/integration/media_workflows/test_search_recovery.py) · [各来源能力](../../../tests/integration/media_workflows/test_search_page_positions.py)

### 普通网页会话与自选来源

re0 的普通网页搜索可复用专用 Chrome 会话。在隔离工作树根运行 `WEB_ACCESS_SESSION_ROOT="$PWD/data/web-sessions" PYTHONDONTWRITEBYTECODE=1 .venv/bin/python3.12 -m tools.media_workflows_web_login re0`。如站点要求，在打开的窗口完成验证。命令看到公开搜索结果或明确的空结果后会自动关闭窗口并返回 `ready`。手动关闭窗口可取消。执行订阅的进程使用同一系统用户、图形会话和同一个绝对 `WEB_ACCESS_SESSION_ROOT`。浏览器仍由操作窗口占用时会返回 `SEARCH_WEB_BROWSER_PROFILE_BUSY`。真人验证、登录和付费分别有独立状态。[普通网页回归](../../../tests/integration/media_workflows/test_re0_dynamic_web.py)

自选电影磁力支持用完整文件的 SHA-1 和字节数确认发行版本。在原磁力保留 `xt=urn:btih:…`，以经核实的片名、年份及画质填写 `dn`，同时提供第二个 `xt=urn:sha1:…` 和 `xl=<文件字节数>`。文件摘要取自完整视频，SHA-1 支持 Base32 或 40 位十六进制。离线任务完成和订阅归库两个步骤都会核对云文件，画质取自实际文件名，年份、TMDB 或剧集冲突会阻止归库。此操作适用于已核实具体文件的单片电影来源。[文件回读与重开](../../../tests/integration/media_workflows/test_offline_output_identity.py)

阿里分享地址可保留 `/s/<分享ID>/folder/<目录ID>`。使用完整地址添加订阅来源、列目录和选择文件。Rapid 将目录范围随加密任务保存，重开后继续从该目录复核所选文件。[订阅来源回归](../../../tests/integration/media_workflows/test_subscription_api.py) · [Rapid 文件选集回归](../../../tests/integration/test_netdisk_rapid_fake_server.py)

### 官方 API 与 Telegram 账号的发行条件

- 点115 官方 API 模式需要获批的 SDK、分发许可和测试账号的 API Key。发行维护者用官方 SDK 实现 `Dian115SdkBinding` 的请求及账号身份接口，并以固定名称注册到 `SearchSites.dian115_bindings`。管理员在现有凭据入口保存 Key，并将 `search.dian115.sdk_binding_ref` 指向已注册的名称。当前发行缺少获批 SDK，单独配置 Key 后来源报告 `SEARCH_SDK_REQUIRED`。[点115 适配器](../../../integrations/media_workflows/dian115_search.py) · [来源注册](../../../integrations/media_workflows/search_sites.py)
- re0 / HDHive 官方 API 模式需要官方 OAuth 应用、已注册的回调地址和隔离测试账号。取得新域名的正式合同后，用获准账号核对授权、刷新、账号身份和资源查询，再把核实过的 HTTPS 来源注册到 `HDHiveOpenAPI.verified_base_urls` 构造参数。当前发行的已验证来源集合为空。配置应用后，来源报告 `SEARCH_PROTOCOL_UNVERIFIED`。断开账号撤销本地授权，返回的 `remote_revocation` 显示远端处置结果。[OAuth 客户端](../../../integrations/hdhive/openapi.py) · [运行时装配](../../../services/media_workflows/runtime.py) · [账号路由](../../../admin/routes_media_re0.py)

### Telegram 用户登录与私密频道复验

使用管理员 HTTP API、发行锁中的 Telethon 和 python-socks。以下账号操作的路径前缀为 `/api/media/search/telegram`。配置、会话、登录挑战和订阅分别使用各自当前的版本，写请求带 `Idempotency-Key`。[账号接口](../../../admin/routes_media_telegram.py) · [来源与预览接口](../../../admin/routes_media_search.py)

1. 在已初始化 DB 和密钥环的隔离实例，用 `GET /api/media/config` 取配置 revision，通过 `PATCH /api/media/config` 设置 `patch.search.tg_private.api_id` 和实际需要的代理。再用当前配置 revision 向 `POST /api/media/search/credentials/tg_private` 提交 `secret.api_hash` 及所需的 `secret.proxy_auth`。
2. 用 `GET /session` 读取 `session_revision`，调用 `POST /qr-login` 并显示返回的 `qr_code` 图片。在手机 Telegram 中打开「设置 → 设备 → 连接桌面设备」扫码，每两秒用 `GET /challenges/{challenge_id}` 查询状态。二维码过期后，用新的幂等键重新取码。出现 `password_required` 时收起二维码，在此步骤返回的五分钟期限内通过 `POST /challenges/{challenge_id}/password` 提交两步验证密码。若操作者选择手机号方式，沿用 `POST /login` 和 `POST /confirm`。报告只记录状态和版本。
3. 会话进入 `ready` 后用 `GET /channels` 选取测试账号已能访问的频道，再用 `GET /channel-access?channel_id=…` 核对 `accessible` 与会话版本。在配置的 `search.tg.channels` 中将该频道设为 `access=private`、`enabled=true`，并在 `search.sources` 中启用 `tg_private`。站点 Bot 搜索只需要已登录会话。
4. 选择一条未归档的隔离订阅，可保持暂停。新建测试订阅需要已验证的 115 绑定及目标目录。使其有效来源包含 `tg_private`，保持 worker 可领取，向 `POST /api/media/subscriptions/{subscription_id}/search` 提交当前订阅 revision。轮询 `GET /api/media/search-results/{job_id}` 至 `complete=true`，记录 `job_state`、`effective_sources` 与该源的 `status`、`requests`、`pages`、`hits_count` 和 `error_code`。[订阅校验](../../../application/usecases/media_workflows/subscriptions.py) · [私密来源](../../../services/media_workflows/search/telegram_private.py)
5. 用原数据库及密钥环重启，直接检查 `GET /session` 与频道权限。核对 `state=ready`、`session_revision` 与原会话一致，再用新幂等键运行一次同订阅搜索并核对新 Job 的来源回执。[会话持久化](../../../services/media_workflows/search/telegram_sessions.py)

## 排查

| 现象 | 检查和处置 |
| --- | --- |
| `MEDIA_SCHEMA_REQUIRED` 或 `MEDIA_SCHEMA_MISMATCH` | 核对程序使用的绝对路径。`REQUIRED` 出现在 Emby 代理这类只读进程里，先让服务启动一次建库；`MISMATCH` 多半是更早镜像建的库或镜像回滚后版本对不上，按「初始化与备份」备份后挪走旧库或用 `restore` 换回。 |
| `MEDIA_KEY_MISSING` 或 `MEDIA_KEY_INVALID` | 核对同目录的 keyring、文件权限和备份批次，检查库中密钥引用。 |
| `SEARCH_NOT_CONFIGURED` 或账号不可用 | 查看能力和来源排除原因。核对应用配置、账号代及授权状态，更新配置后重新读取来源状态。 |
| 115 限流、凭据过期或账号变更 | 核对 binding 状态和 revision，以同账号新凭据重新验证。先查 Job 与操作回执中的已派发、已确认和未知状态，再决定可用动作。 |
| 任务停在 `waiting_review`，错误码 `OPERATION_OUTCOME_UNKNOWN` | 已派发的网盘操作没核实到结果。任务会自己再核对：结果不明多久就至少再等多久，从 1 分钟起、最长 1 小时一次，`available_at` 是下次核对时间；子任务核实后父任务马上接着走。它只挡动同一个条目、或在同一目录里用同一个名字的任务，这些任务显示 `waiting_retry` 和 `CLOUD_PATH_BUSY`，别的整理、转存和目录操作照常。去网盘看过后，用 `actions.recheck` 立即再核对；确认没做成时用 `actions.mark_not_applied` 写明核实情况，任务以 `MANUALLY_NOT_APPLIED` 结束并放开位置。万一其实做成了，之后的扫描会在网盘里看到它。本地 STRM 写入和回收站清理结果不明时不挡网盘操作；认不出路径的操作照旧挡住整个账号。[路径与核对回归](../../../tests/integration/media_workflows/test_directory_actions.py) |
| 目标目录里留着 `_mw_staging_…`（订阅转存）或 `_mw_stage_…`（复制整理）文件夹 | 文件移出后这两种暂存目录会自动删掉；留下的看任务结果的 `staging_cleanup`。`kept` 带原因：`STAGING_DIRECTORY_NOT_EMPTY` 是里面还有东西（分享多给了文件、最后一步移动失败），先看清内容再处理；`ACTION_NOT_SUPPORTED` 是网盘驱动删不了托管暂存目录（夸克、UC、天翼的转存）；读不到或网络断开时也留着。转存被取消、超时或接收结果不明时不删；整理任务发出删除后没读回结果会停在 `reconciling`，读回后再结束。空的暂存目录可以手动删。云下载的暂存目录不在这个范围。[暂存目录回归](../../../tests/integration/media_workflows/test_staging_cleanup.py) |
| 阿里来源返回 `NATIVE_AUTH_REQUIRED` | 刷新接口 HTTP 400 / `InvalidParameter.RefreshToken` 表示刷新凭据被拒绝，需通过既有来源登录入口重新连接同账号，再复读分享清单。失败续期不覆盖已有凭据；不把 429 限流或 503 上游故障当成重新登录。先核对已派发任务，避免重建未知结果的转存。[分类与重开验证](../../evidence/native-media-backend-acceptance.md#阿里来源凭据续期实测) |
| 阿里登录成功但分享列出 0 项 | 核对发布页、提取信息、根目录及下一页游标；分享元信息的 `file_count` 不能代替实际文件清单。只有名称、大小和摘要对应的文件可读后才提交。保持原任务的禁普通上传策略；新增来源上传、分享创建须按批准范围执行。 |
| 115 分享分析失败 | `SHARE_SOURCE_EXPIRED` 需换用有效分享，`SHARE_ACCESS_REJECTED` 需核对访问码，`SHARE_ACCESS_REQUIRED` 需核实该账号的访问条件。临时读取失败在 Job 中显示 `waiting_retry`。分享清单可核实后再预览接收。[快照实测](../../evidence/native-media-backend-acceptance.md#真实-115-网盘与播放) |
| 分享清单显示 `partial_success` 和 `truncated=true` | 要继续列完整个分享，用当前 revision 重试原 Job。只需一个已列出的目录时，用同一分享地址和访问码、该目录的 `root_entry_key` 新建分析。待所需清单显示 `succeeded` 和 `complete=true` 后选择文件，单次最多接收 5,000 个。旧任务虽已结束但显示 `complete=false` 时，用新幂等键重新分析。[分页与恢复](../../../tests/integration/media_workflows/test_share_pagination.py) |
| 115 云下载返回 `OFFLINE_LIST_INCOMPLETE` | 读取原获取 Job 和 `offline.add` 操作状态。`prepared` 表示尚未派发该下载，可在列表身份或分页问题修复后通过该 Job 的 `retry` 动作重试。`dispatched` 或 `unknown` 要沿用原操作核对同账号、BTIH 与受管暂存目录。记录 `next_check_ms` 和最后一次进展，等文件身份核验后再认定交付。[真实混合队列](../../evidence/native-media-backend-acceptance.md#真实磁力云下载与重启对账) |
| STRM 403、416、429 或 503 | 分别核对 grant/已提交产物、请求 Range、并发上限、runtime 与上游连接。播放器侧保留状态和脱敏头部。 |
| Emby 刷新返回 204，库中找不到测试 STRM | 按容器里的实际路径和 Emby 的运行身份核对文件可读性，再按路径查库。Emby 4.9.3.0 的库选项 `SampleIgnoreSize` 会筛掉文件名含 `Sample` 的小样片。验收该类样片时可在独立测试库将阈值设为 0，再从条目发起 GET、HEAD 和区间 GET。[隔离实测](../../evidence/native-media-backend-acceptance.md#隔离-emby-从真实-115-样片播放) |
| 115 云下载长时间保持 `waiting_external` | 查原任务的进度、最后进展和 `next_check_ms`。任务沿用入队时的 `offline` 配置，默认从 30 秒开始退避，间隔上限为 300 秒。更长的 `Retry-After` 优先。持续 24 小时无进展会转为待审，管理员可在 `/api/media/config` 配置后续任务的间隔与待审时限。[重启回归](../../../tests/integration/media_workflows/test_offline_reconciliation.py) |
| SSE 断开或 `EVENT_CURSOR_EXPIRED` | 断线使用原 filters 和 `Last-Event-ID` 恢复。游标过期先重载任务和当前事件列表，再建立连接。 |
| outbox `partial_success` 或 `unknown` | 查看各投递分段，只按回执开放的动作重试。对未知分段先核对目标实际收到的通知或刷新。 |
| Emby 刷新回执 | `EMBY_REFRESH_REQUESTED` 表示服务接受了请求，入库结果在 Emby 侧核实。`EMBY_RATE_LIMITED` 按有效的 `Retry-After` 等待。遇到 `EMBY_REFRESH_OUTCOME_UNKNOWN`，先查 Emby 任务历史。缺少原 HTTP 状态的历史通用拒绝回执，以及已丢失原因的旧重试，按 `unknown` 查询。 |

离线维护使用 `tools.media_workflows_maintenance` 的 `status`、`retention-preview`、`retention-apply` 子命令，均传 `--db`。最后一项还需要预览返回的 `--digest`，并要求运行时释放库的维护锁。[保留期 CLI](../../../tools/media_workflows_maintenance.py)

## Claude 前端交接

- 通过各引擎的 `version` 和 `actions` 启用任务中心操作。保留同一操作的 `Idempotency-Key`，网络中断后重试原请求。收到 `OPERATION_OUTCOME_UNKNOWN` 时读取原执行器的状态，核实是否已取消或重试。批量订阅变更要保留原选区、顺序和逐项版本，重放后逐项展示 `updated` 或 `failed`。[任务中心合同](../../../tests/contract/test_media_task_center_contract.py) · [批量订阅回归](../../../tests/integration/media_workflows/test_subscription_api.py)

- 任务列表和详情均可显示 `effects.verified_files`、`effects.committed_artifacts` 和 `effects.unknown_operations`。原样修复时，已登记产物修复成功、云端来源待核验，可以显示为 0 个已核验来源和 1 个已确认产物。遇到待审取消，按 `error.code` 恢复原账号或准备证据，再用最新 revision 及 `actions.cancel` 复核。旧 `cancelled` 记录仍有未决回执时，等同一订阅的活动任务收尾后操作。[任务 API](../specs/2026-11-28-native-media-backend-api.md) · [重开验证](../../../tests/unit/media_workflows/test_job_recovery.py)
- 结果不明的任务有两个人工入口：`actions.recheck` 为真时 `POST /api/media/jobs/{job_id}/recheck`（请求体只有 `expected_revision`），`actions.mark_not_applied` 为真时 `POST /api/media/jobs/{job_id}/mark-not-applied`（`expected_revision` 加必填的 `reason`），都带 `Idempotency-Key`。等核对的任务 `available_at` 是下次自动核对时间。`CLOUD_PATH_BUSY` 表示在等同一位置上另一个任务的核实结果，那边核实或被人工处理后会自己继续。[接口回归](../../../tests/integration/media_workflows/test_job_review_api.py)
- 任务列表及详情的 `postprocess.emby_refresh[]` 和 `postprocess.notify[]` 返回同一个任务的刷新与通知回执。先读任务本身的 `state`，再按回执的 `event_id` 打开投递详情，按其 revision 和 `actions.retry` 发起重试。空数组表示尚无对应回执。[含收尾回执的任务示例](../../contracts/native-media-backend-v1.examples.json)
- 以导出的端点、字段、响应和实例能力作为接入依据，先查 `capabilities` 及各资源返回的 `actions`。从 Job 状态和逐项回执判定结果。HTTP 202 表示受理，业务结果由 Job、计划动作、获取、产物及投递回执给出。合并展示相同的 Job ID，单独呈现 `waiting_review`、`reconciling`、`partial_success` 和错误码。[OpenAPI](../../contracts/native-media-backend-v1.openapi.json) · [请求与响应示例](../../contracts/native-media-backend-v1.examples.json)
- 先读列表，再订阅 SSE：`/jobs`、`/subscriptions`、`/deliveries`、`/task-center` 和 `/health` 返回 `event_cursor`，用它作为 `GET /api/media/events` 的 `after_event_id`，之后记住 event ID 与 filters，通过 `Last-Event-ID` 续订。不带游标的首连从当前末尾开始，不重放旧事件；收到 409 `EVENT_CURSOR_EXPIRED` 时重读列表再连。列表按返回游标翻页，`task-center` 的 media、rapid、dedup 独立翻页；`state` 可逗号分隔多选，未知状态返回 422。`task-definitions/summary` 提供定义数。播放接口只接收已经生成的 URL，错误展示移除查询参数。[事件 API](../../../admin/routes_media_jobs.py) · [任务中心 API](../../../admin/routes_media_task_center.py) · [定义汇总 API](../../../admin/routes_media_plans.py)
- 功能开关读 `capabilities.features` 的固定字段（自动任务、维护、生活事件、STRM 转换、分享播放、通知等），每项看 `available`、`reason`、`actions`；通知另看 `tracked_channels` 和 `unsupported_channels`。自动任务和 TG 指令任务（含运行历史）按 `cursor` / `next_cursor` 翻页，时间字段是 ISO 字符串。[P0 合同测试](../../../tests/integration/media_workflows/test_frontend_p0_contract.py)
- 列表项自带 `progress`（`/jobs` 各视图、`/task-center`、`/task-center/media`），结构与详情一致，进度条不用逐个读详情。历史视图用 `q` 按任务名或任务 ID 搜索，翻页沿用 `next_cursor`。秒传项的 `display_name` 是秒传任务记录的文件名，只有分享链接时为 null。401 只表示后台会话失效，Telegram 登录码错误等登录流程问题返回 409。[P0 合同测试](../../../tests/integration/media_workflows/test_frontend_p0_contract.py)
- 删除和归档一律把读到的 `revision` 放进查询参数 `expected_revision`，不发请求体；分享播放授权撤销和重命名历史清空不带版本。STRM 批量转换和生活事件监控使用资源式路径，Emby 只有一台服务器（`/api/media/emby/server`，地址和 Key 显示为来自集成设置），网盘账号页不收凭据。完整清单见 API 规格的 2026-12-04 增补。[API 规格](../specs/2026-11-28-native-media-backend-api.md#2026-12-04-增补合同前端接入前修整) · [路由风格契约](../../../tests/contract/test_native_media_route_style_contract.py)
- 热榜只有 douban_hotlist 一套。TMDB 内置榜、每轮上限、已在 Emby 跳过、TMDB 黑名单和运行历史在 `/admin/api/hotlist/automation`，页面还没有入口。[单一真相源设计](../specs/2026-12-04-native-media-single-source-design.md)
- 从本版本代码重生成合同的命令如下。产物供前端消费，待验或不可用的能力以实际能力响应及验收记录为准。[合同导出器](../../../tools/export_media_workflows_contract.py)

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.export_media_workflows_contract --output-dir docs/contracts
```

- 对着真后端调「已配置」的页面时，用造数据命令在新的空目录里建临时库。它在进程里走真实的 `/api/media` 路由和任务处理（tests/ 的内存网盘 + 虚构的 TMDB 条目），造出 115 账号、扫描和分析过的目录、8 个 STRM 文件、4 个订阅（已齐；暂停且没来源；补集被拒、部分成功；离线下载停在 37.5%，其中 3 个带海报），以及成功、部分成功、失败、等待重试、等待外部、排队的任务，最后暂停领取和调度。造数据期间断网，有一次联网尝试就算失败；账号的凭据引用不是 `CLOUD115_COOKIE`，起后端以后网盘操作直接回 `CREDENTIAL_UNAVAILABLE`，不读 Cookie；来源是磁力链接；海报在 poster_cache 里本地生成，订阅页不去 TMDB 下载。只能在仓库里跑（用到 tests/）。[造数据命令](../../../tools/media_workflows_seed.py) · [造数据回归](../../../tests/integration/media_workflows/test_seed_dataset.py)

```bash
D=$(mktemp -d /tmp/media-seed.XXXXXX) && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_seed --data-dir "$D/data"
```

- 照输出里的 `start_backend` 起后端（端口取 `--base-url`，默认 18051，STRM 文件里写的也是这个地址），初始管理员密码在数据目录的 `.admin_init_password`；前端用 `VITE_BACKEND_URL=http://127.0.0.1:18051 pnpm dev --port 5183 --strictPort`。暂停领取不挡在途的外部任务：后端会继续跟进那条离线下载，网盘被拒，任务原样等着。恢复领取或调度后，任务用真实的网盘和 TMDB 适配器跑，网盘操作都会被拒；当前 shell 导出了 TMDB、Telegram 等凭据时，目录搜索、推荐这类功能会照常请求这些服务。


截至 2026-11-30，本次工作树最新候选是 `subnotifyhub-native-candidate:20261130-search-inventory`，1,447个运行源码与工作树一致，Linux T17与Rapid合并回归为2,557 passed / 1 skipped。部署状态和完整回执见验收记录。现有 Cloudflare Tunnel 只指向 Emby 和 MediaHelp，正式切换前需在获准范围配置原生播放入口，并验证实际 GET/HEAD/Range 与日志查询参数策略。[候选验收](../../evidence/native-media-backend-acceptance.md#最新候选与普通网页进展2026-11-30) · [部署反代预检](../../evidence/2026-11-29-production-proxy-preflight.json)

当前候选另完成完整应用默认/native 两种模式的断网启动，readyz为200并报告外部能力降级。（11-29 的旧 STRM 原位接管预演已随 12-06 去掉接管功能作废。）[当前候选启动回执](../../evidence/2026-11-30-native-candidate-startup.json)


## 点115普通网页登录与持久会话

原生动态搜索使用 `native-search:dian115` 会话。登录入口复用相同的 `web_access` 策略、浏览器和profile算法。先等待该来源的在途搜索结束，再有序关闭持有该profile的应用进程。确认该进程已退出后启动登录命令。profile锁由正常退出释放，保留现有profile目录用于后续读取。

在运行后端的同一主机、同一操作系统用户、同一环境执行以下命令。`WEB_ACCESS_SESSION_ROOT` 必须与应用进程相同，locale、timezone、proxy 与 UA 等会话配置也须一致。在新开的窗口完成登录后回终端按 Enter。CLI 关闭窗口，再用同一 profile 打开点115 的「个人中心」。账号面板可见时返回 `ready`，跳回登录页时返回 `SEARCH_AUTH_REQUIRED`，真人验证页返回 `SEARCH_WEB_CHALLENGE`。真实资源搜索另以订阅预览回执核验。

```bash
WEB_ACCESS_SESSION_ROOT='/Users/dala/Library/Application Support/SubNotifyHub/web-sessions' PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_web_login dian115 --timeout 600
```

上面的宿主路径适用于在macOS运行的验收实例。容器部署的审阅配置使用 `/data/media_workflows/web_sessions`，位于既有持久卷。登录程序和应用必须共同使用该目录，使用appuser身份（UID1000）并在同一容器运行环境提供可交互显示会话。当前生产容器的显示接入尚未验证，切换前需完成此项。宿主macOS登录的profile应继续由该macOS环境使用。

登录命令仅打开站点和检验会话，具体登录输入由操作者在窗口完成。取消、超时与关闭失败均记录失败状态。会话成功关闭后再恢复应用和来源搜索，并验证已解锁资源的“查看”及应用重启后的读取。部署时把profile视为凭据材料，目录仅对运行身份可访问，备份与回滚时一并保留。


## Emby 代理显式进程

配置中心的服务器 `proxy_port` 为独立代理进程的监听端口。默认主服务不自动绑定该端口；保存端口后运行视图会显示未运行或需要重启。显式命令如下，数据库应与需要服务的媒体实例一致：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_emby_proxy --server-id <server_id> --db /data/media_workflows/runtime.db --host 127.0.0.1
```

代理固定到指定服务器并记录实例心跳和配置指纹。Emby 客户端使用各自授权；只有真实 Item 对应当前有效的受管播放授权时才分流原生播放。普通请求、Range/HEAD 和 WebSocket 继续访问该 Emby。修改监听配置后重启该显式进程。主机端口映射和真实客户端验证在部署阶段处理，本次开发未启动监听。

最新配置与流程消费者见 [完整配置核查](../../evidence/2026-12-03-config-center-full-surface.md)。旧页面的运行按钮并不意味着该工作树改动已部署；正式库迁移、服务切换和真实写入仍需按部署操作授权执行。
