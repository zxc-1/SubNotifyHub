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
- HDHive 的官方接口授权单独一张卡片，和搜索方式卡片上下排，两张共用一次 `/config` 读取。这一块叫「订阅搜索」，不叫「资源搜索」：P2c 的「资源搜索」面板管全局的搜索来源，同名会混。
- 授权卡片的提醒按 HDHive 实际走的方式说（`re0EffectiveMode`，和后端 `SearchConfig.site_access_mode` 一样）：「自动」又没配 Bot 时，应用 ID、回调地址、密钥填了任何一项就改走官方接口，现在的版本授权不了，等于 HDHive 搜不了，所以应用没配好以前就先提醒。
- Forward：原生模式下拓扑图的上游换成原生媒体后端，不再给 MediaHelp 的连接状态和测试按钮；左侧服务列表的副标题也跟着换。
- 共用组件改了一处：`FieldChoice` 正好四个选项时，手机（≤480 宽）上排成两行两列，否则「官方接口」「Telegram Bot」会折成两行。别的面板的四选项控件也一样变。
- 原生卡片里拼出来的句子用 `spaceCjk` 在中文和英文、数字之间补空格（「原生媒体用的 115 账号」）。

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

T2 计划里的页面级 `/config` 缓存挪到了 T7a（到 HDHive 才有两张卡片共用）；T7 拆成三个提交。

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
| T1 接口层 | 331d1327 | 模块不存在 | 接口层和目录接口 11 通过；变异 31/31（1 个补用例后杀掉） |
| T2 卡片外壳、显示条件 | b120e63e | 卡片模块不存在；开关 v-model 2 失败 / 7 | 7 通过；变异 12/13（1 个补用例后杀掉；去掉「禁用时不发」判断的那个等价：按钮本身 disabled，点不到） |
| T3 Emby | 960a1d5d | 显示规则、卡片模块不存在；面板接线 1 失败 / 2 | 显示规则 + 卡片 24、面板 2 通过；变异 56/56（5 个补用例后杀掉） |
| T4 网盘账号（115） | 2db9434f | 显示规则模块不存在；卡片 4 失败 / 16，删除 1 失败 / 18 | 卡片 + 显示规则 21、面板 6 通过；变异 54/54（6 个补用例后杀掉） |
| T5 秒传面板 | ad30e410 | 面板 2 失败 / 7 | 13 通过；变异 3/3 |
| T6 通知器 | 5b8a3af7 | 模块不存在 | 卡片 14、面板 9 通过；变异 22/22（存活的补用例后杀掉；1 个是多余的判断，删了） |
| T7a 全局配置、分块保存 | cc9bdc06 | 模块不存在；三方合并 1 失败 / 9 | 13 通过；变异 20/20（4 个补用例后杀掉，补的用例查出存完草稿没换成后端存下的值，一起改了） |
| T7b HDHive 搜索方式 | 7b8482fc | 模块不存在；接口层 1 失败 / 7；面板接线 2 失败 | 搜索卡片、面板、HDHive 45 通过；变异 30/30（4 个补用例后杀掉，原因码空值那个在 T9 补用例杀掉） |
| T7c HDHive 官方接口授权 | 013a9fe2 | 模块不存在 | 37 通过，连 HDHive、接口层、面板 74 通过；变异 105/106（9 个补用例后杀掉；去掉回调地址 trim 的那个等价：URL 解析自己去首尾空格） |
| T8 Forward / Rex | e3169a9c | 4 失败 / 4 | 两个 Forward 测试文件 37 通过；变异 10/10 |
| T9 联调、截图查出的问题 | 9059184e（修）、53da3a09（e2e、进度）；CI 查出的折行另一个提交 | 见下 | 见下 |

T9 查出来改的（临时后端联调和截图自查）：

- 授权卡片接口没核实时，状态行写「用不了：……暂时用不了」，下面的提醒又说一遍，「版本。」后面还多一个空格：原因码说法去掉「暂时用不了」，提醒按实际搜索方式说（RED 2 失败 / 37）。
- 「自动」方式下填了授权应用的任何一项，HDHive 就改走官方接口、搜不了，原来的提醒却说「应用可以先配好」：加 `re0EffectiveMode` 和 `oauthNote`，应用没配好以前也先提醒；「自动」的选项说明写清楚（RED 8 失败 / 60，含下面左侧副标题的 1 个；说明 1 失败 / 11；变异 8/8、8/8、3/3）。
- 什么都做不了时「授权账号」只剩一个空标题：没事可做就不显示（变异 5/5，2 个补用例后杀掉）。
- 115 账号卡片的标题、说明里中文和「115」「Cookie」之间没空格：加 `spaceCjk`（RED 3 失败 / 22；变异 4/4，原因码 4/4）。
- 手机上四个搜索方式把「官方接口」「Telegram Bot」折成两行：四个选项排成两行两列（RED 单测 1 失败 / 14，手机 320 宽 1 失败）。
  - PR 的 CI（Linux）上这个手机测试还是失败：CI 用的 DejaVu Sans 比 macOS 系统字体宽，320 宽时「Telegram Bot」约 97px，格子左右各留 8px 只剩 91px，又折成两行。手机上四个选项的左右内边距改成 2px（格子里 103px）。本地注入 DejaVu 字体复现：改前 `[1, 1, 2, 1]`，改后 320、360 宽都是一行；系统字体下手机测试 24 通过。
- HDHive 两张原生卡片贴在一起（间距 0）：补 12px。HDHive 这一块原来也叫「资源搜索」，和 P2c 的面板撞名：改叫「订阅搜索」，指过去的那句写明「集成总线的「资源搜索」面板」（RED 2 失败 / 22）。
- Forward 原生模式下「共享订阅行为」还写「共用上游账号」（RED 1 失败 / 4）；左侧列表的副标题还写 MediaHelp（变异 4/4，1 个补断言后杀掉）。
- 全量单测时 `page-beforeunload` 第一个用例偶发超时：第一次 import 整个配置页要现编译，算在用例的 5 秒里。改在 `beforeAll` 里先加载一次（钩子 30 秒），这个用例从 2.2 秒降到 13 毫秒。
- e2e：`config-native.spec.ts`（原生后端没部署时配置页不变、可用时各面板多一张卡片、HDHive 改 Telegram Bot 保存交 `search.re0`）3 通过；手机 24 通过（新增原生卡片 320 宽不溢出、四个选项两行两列）。
- 门禁：lint、typecheck、全量单测 + 覆盖率（250 个文件 2788 通过）、build 通过。

## 临时后端联调（12-06）

临时数据目录 + 造数据命令起 18051，vite 5183，登录后逐个面板看真实请求：

- Emby：没配 Emby 地址和 Key，卡片写「先在上面填好 Emby 地址和 API Key 并保存，这里才能保存」，保存、核对都是灰的。
- 115：种子账号点核对回 503，这一行写「读不到上面的 115 Cookie：先配好再试」（种子数据没有 Cookie，预期）。秒传：没有夸克、UC、天翼账号时写明凭据从哪来。
- 通知器：演练模式写明只记日志、不真的发。
- HDHive：搜索方式、授权应用、应用密钥、撤销密钥都存得上；存了密钥以后账号是 `SEARCH_PROTOCOL_UNVERIFIED`，Telegram Bot 方式下提醒「不影响现在的搜索」，改回「自动」后提醒「现在 HDHive 走的是官方接口，搜不了」；清掉应用后提醒填了应用就改走官方接口。
- Forward：说明、上游节点、左侧副标题都是原生媒体后端。
- 控制台没有报错；`/api/media` 只有 115 核对那一个 503。

## 留给后端

- 账号状态先报 `unconfigured`（`SEARCH_AUTH_REQUIRED`）再报 `SEARCH_PROTOCOL_UNVERIFIED`：应用没配全时前端不知道接口没核实，只能按「自动会改走官方接口」提醒。要是视图带一个接口核没核实的字段，可以更早说清。后端计划 D2 落地以后，`ACCESS_MODES` 里官方接口那一项写死的「暂时用不了」要改。
- Emby 原生设置存成 `enabled=false` 以后，Emby 推送一律忽略（`api/webhook.py` 的 `_route_native_emby`），原来的通知也不发了。卡片上写了，但用户可能以为只是关掉原生处理。
