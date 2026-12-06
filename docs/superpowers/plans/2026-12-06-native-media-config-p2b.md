# 原生媒体前端 P2b：集成总线已有面板加原生卡片

- 日期：2026-12-06
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md` 第 6.6 节、第 9 节 P2。P2a（STRM 页，#357）已合。6.6 的内容太多，再拆一次：P2b 是已有面板（Emby、115、秒传、HDHive、通知器、Forward / Rex）加原生卡片；两个新面板（Telegram 用户账号、资源搜索）放 P2c。
- 分支 `feat/native-media-integrations-p2b`，工作树 `.worktrees/native-media-subscriptions`（复用），从 main c806682e（含 #357）开。
- 用户 12-06 说前端计划的 PR 不用点名，验证完自己合并、接着做。

## 约定

- 同 P2a：一个任务一个提交，先 RED 后 GREEN，变异测试；取值先 `git grep` 后端；夹具用后端真实取值。
- 原生卡片只在 `capabilities` 可用时出现。后端没有原生接口（404）或 `enabled=false` 时，配置页和现在完全一样（e2e 守）。
- 卡片各自保存、各自的版本号（设计 6.6）：底部保存条只管 `.env` 字段，原生卡片不进「未保存改动」。几张卡片共用 `/config` 版本号时，读一次放在页面级的缓存里，哪张存了都换成新版本；409 时重读，草稿做三方合并（同 STRM 设置）。
- 只格式化本 PR 新建的文件和本来就干净的文件。

## 接口

- Emby `/emby/server`：`GET` → `EmbyServerView`（server_id 没保存过是 null、revision 没保存过是 0、url 和 configured 来自集成设置、enabled、notifications、events[7 种]、aggregate_seconds 0–3600、delete_strm、delete_cloud、proxy_port、proxy_running、restart_required）；`PATCH`（`EmbyServerSettings`，expected_revision 没保存过填 0；保存时后端用集成设置里的地址和 Key 读 Emby 的服务器 ID，连不上就失败；换了服务器会停用旧绑定、清掉旧观测）；`POST /verify` {expected_revision ≥ 1}（核对现在连的还是绑定的那台，变了回 `ACCOUNT_IDENTITY_CHANGED`）；`POST /sync-items` {expected_revision}（同步读 Emby 全部条目，记下哪些是本项目生成的 STRM；停用时回 `INVALID_STATE`；返回 scanned、observed）。`/health` 的 `emby_sync`：active、last_tick_at、error_code、results[]。
  - 回调怎么走（`api/webhook.py` 的 `_route_native_emby`）：没保存过设置时照旧走原来的通知；保存过以后由这里决定：停用时回调一律忽略（不发通知、不同步删除），开着时只对勾选的事件发通知，删除事件按「同步删除」处理。
  - 剧集合并：`aggregate_seconds` 是同一部剧多集入库合成一条通知的等待秒数，0 是不合并（`notifier/notifiers/aggregator.py`）。
- 网盘账号 `/cloud-accounts`：`GET`（整表）→ `CloudAccountView`（binding_id、provider_id pan115|quark|uc|cloud189、name、credential_source、default_root_id、enabled、revision、state、credential_revision、is_default）；`POST` {provider_id, name}（201；用这个网盘唯一的凭据来源核对身份：115 是 `CLOUD115_COOKIE`，其他是秒传凭据库；同一身份已有账号回 `ACCOUNT_ALREADY_EXISTS`）；`PATCH /{id}` {expected_revision, name?, default_root_id?, enabled?}（不能填 null；重新启用要核对身份，变了回 `ACCOUNT_IDENTITY_CHANGED`；停用后不再是默认账号）；`POST /{id}/verify`、`/set-default` {expected_revision}（默认账号要已启用且核对过）；`GET /{id}/usage` → items[{kind subscription|strm_profile|automation|share_playback, id, name}]；`DELETE /{id}?expected_revision=&force=`（还有在用的回 `ACCOUNT_IN_USE`，details 是 usage）。
- 回收站密码 `/maintenance/recycle-passwords/{binding_id}`：`GET` → {binding_id, configured, revision}；`PUT` {expected_revision（没设过是 0）, password|null}（只收已核对的 115 账号；null 是清掉）。
- 通知 `/config-tools/notifications/status` → {telegram: {enabled, configured, state disabled|dry_run|unconfigured|ready}}（读集成设置里的 NOTIFIER_TYPES、TG_BOT_TOKEN、TG_CHAT_ID、NOTIFIER_DRY_RUN）；`POST /config-tools/notifications/test` {channel: all|telegram} → 202 {event_id, revision, state: pending}，结果看 `GET /deliveries/{event_id}`。
- HDHive OAuth `/search/re0`：`GET /account` → {state unconfigured|disconnected|authorizing|ready|reauth_required|error, account_revision, account_generation, masked_identity, scopes, expires_at, reason}；`POST /authorize` {expected_revision = account_revision} → 202 {challenge_id, challenge_revision, authorization_url, expires_at}；`POST /confirm` {challenge_id, code, state, expected_revision = challenge_revision}；`POST /disconnect` {expected_revision}。应用配置在 `/config` 的 `search.re0`（client_id、redirect_uri、access_mode、bot_username、unlock{enabled,max_points_per_run,max_unlocks_per_run}），应用密钥走 `POST /search/credentials/re0` {expected_revision（config 版本）, secret:{app_secret}}，撤销 `POST /search/credentials/re0/revoke` {expected_revision, secret_ref = 现在的 credential_ref}；`/config` 的 `secret_status.re0` 是有没有配。
  - 现在的发行版没有登记任何核实过的 HDHive 接口地址（`HDHiveOpenAPI.verified_base_urls` 是空的），配好应用后账号状态是 `error` / `SEARCH_PROTOCOL_UNVERIFIED`，授权走不通（后端计划 D2 待定）。界面照实写，不假装能用。
- Forward / Rex：`capabilities.subscription_backend` 是 `native` 时，客户端用本地管理员账号登录（运行手册「配置和检查」第 3 条），不再连 MediaHelp。

## 不在这期

- Telegram 用户账号、资源搜索两个新面板（P2c）。点 115、Pansou、TG 频道、搜索来源顺序都在资源搜索面板。
- Emby 代理端口（`proxy_port`）：代理要单独起进程且只听 127.0.0.1（后端计划 D1 要改成随主服务起），等 D1 再放。
- Emby 删除复核（`/deletions/{job_id}/reconcile`）：是某个删除任务等人复核时的动作，跟任务中心走。
- `POST /bindings/verify`：只核对默认 115 绑定，不建账号；账号卡片用 `/cloud-accounts/{id}/verify`（同样会在身份变了时回 409 并保留旧绑定），订阅和 STRM 选的是账号。

## 和设计不一样的地方

- 秒传面板设计写「不变」：夸克、UC、天翼的原生账号没有别的地方能建（订阅、STRM 的目标账号都从 `/cloud-accounts` 选），所以秒传面板加同一张账号卡片，只列这三家；凭据照旧在秒传里配。
- HDHive 的搜索方式（`access_mode`、Bot 用户名）放在 HDHive 卡片里，和 OAuth 放一起；资源搜索面板（P2c）里 HDHive 一行链过来。点 115 没有自己的面板，搜索方式放资源搜索面板。
- 账号默认目录：订阅设置（P1b）已经有一份，115 / 秒传卡片的每个账号行也能改（同一个接口），两处改的是同一个值。

## 任务

- T1 接口层 `api/media/integrations.ts` 和夹具。
- T2 公共：原生卡片外壳（标题、「原生」标记、状态、自己的保存和错误）、页面级 `/config` 缓存和三方合并、只在能力可用时显示、原因码文案。
- T3 Emby：原生行为卡片（接管回调、通知、事件、剧集合并、同步删除）、核对服务器、立即同步、同步状态。
- T4 网盘账号卡片：列表、添加、改名、停用 / 启用、设为默认、核对身份、默认目录、用途、删除（在用时列出用途再确认）、115 的回收站密码。放进 115 面板（只列 115）。
- T5 秒传面板放同一张卡片（只列夸克、UC、天翼）。
- T6 通知器：原生通知状态和测试推送（202 后查投递结果）。
- T7 HDHive：资源搜索授权卡片（搜索方式、Bot 用户名、OAuth 应用和密钥、授权 → 粘回回调地址 → 已连接、断开、解锁预算），写明和签到账号不是一回事。
- T8 Forward / Rex：原生模式下的说明，MediaHelp 分区折叠。
- T9 e2e（404 时配置页不变、各卡片冒烟）、手机、门禁、截图、临时后端联调、PR、CI、合并。

## 进度

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
