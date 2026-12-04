# 订阅搜索来源、Telegram 登录与 115 获取策略修订

日期：2026-11-28。仅后端设计，修订自用户本轮明确要求：移除 NullBr；来源可排序、移除和恢复；加入 re0.me 与点115；默认只找 115 分享及磁力；每条订阅增加是否启用秒传。本文同步约束主设计、T10–T17、API 和 SQL 草案，不表示已经实现功能。

## 1. 最新范围和已核实事实

NullBr 从新系统的适配器、配置、凭据接口、默认值和验收任务中移除。历史源码报告保留它作为附件原有行为的证据，不再作为建设建议；用户反馈其不可用，本轮不再访问该服务。旧导入遇到 nullbr，明确记录 SOURCE_REMOVED 并剔除；剔除后没有可用来源的订阅保持 paused，绝不自动换站点。

| 问题 | 本轮证据 | 原生实现决定 |
| --- | --- | --- |
| 来源能否调整 | 附件 [配置产物](/Users/dala/Desktop/MediaHelp-MediaTidy-源码-2026-11-01/恢复工作区/MediaHelp-reconstructed/src/frontend/apps/web-antd/dist/js/SubscriptionConfig-Bp8fw9a7.js:1) 包含上移/下移交换、splice 删除、push 添加；[后端](/Users/dala/Desktop/MediaHelp-MediaTidy-源码-2026-11-01/恢复工作区/MediaHelp-reconstructed/src/utils/unified_resource_search.py:225) 按 sources 顺序循环 | 顺序是业务配置，必须持久化和可回读，不是仅展示顺序 |
| Telegram 登录是否完整 | [QR 登录入口](/Users/dala/Desktop/MediaHelp-MediaTidy-源码-2026-11-01/恢复工作区/MediaHelp-reconstructed/src/api/telegram_client.py:52)、[后台登录处理](/Users/dala/Desktop/MediaHelp-MediaTidy-源码-2026-11-01/恢复工作区/MediaHelp-reconstructed/src/utils/telegram_client/qr_login.py:34)；另有状态、取消、2FA、登出、频道列表和访问检查 | 前版只有手机号/验证码路径不够；补扫码完整流程，保留手机号路径 |
| 115 云下载是否要从零开发 | [提交与查询客户端](/Users/dala/Desktop/项目/SubNotifyHub/integrations/cloud115/client.py:350)、[SDK 兼容层](/Users/dala/Desktop/项目/SubNotifyHub/integrations/cloud115_transport.py:47)、[磁力解析](/Users/dala/Desktop/项目/SubNotifyHub/integrations/cloud115/extract.py:300) 已存在 | 复用中立客户端和解析，新增持久任务、完成核验与文件归属，不依赖 TG handler |
| 秒传未命中会怎样 | [Rapid 执行器](/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/native/executor.py:345) 在未命中且 ordinary_upload_enabled 时继续上传；[当前组装](/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/runtime_factory.py:189) 为 true | 新订阅默认只授权 hash rapid，任务级限制禁止静默普通上传；旧独立 Rapid 入口行为保留 |
| 点115 的接口 | 本轮读取 [官网公开文档组件](https://m.dian115.com/assets/OpenAPIDocDialog-DncdPyKO.js)，有 list-shares/unlock、115/offline 类型、分页、API Key、开发者 SDK 及 v2 envelope | 独立 API adapter；搜索与可能扣积分的解锁分开，不能把后台普通 GET 当公开 API |
| re0 / HDHive | 用户确认同一来源；项目已有 HDHive 账号/资源解析/解锁，公开客户端有 TMDB 查询和 OAuth；见 [re0 / HDHive 接入核查](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-re0-hdhive-integration-audit.md) | 优先中立复用与 OpenAPI 适配；主页受限不能推出无 API，新域名实际账号合同仍需联验 |

证据摘要及源码/公开文档 SHA256 保存于 [本轮证据](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/evidence/2026-11-28-media-search-policy-evidence.json)。本轮联网仅取公开页面、公开 JS 和 Telethon 官方文档，没有登录、解锁、签到、创建 SDK/API Key 或提交真实云下载。公开 JS 作为静态文本读取，没有执行其中代码。源码事实、用户范围变更和未验证接口分别记录。

## 2. 四个概念必须分开

1. 搜索站点：tg_public、tg_private、pansou、re0、dian115、crawler、manual。来源 ID 不等于网盘类型。
2. 资源类型：share 或 magnet。尚未解锁且类型无法确定时为 unknown，只能展示/待解析。
3. 来源网盘：share 才有 provider_id；magnet 的 provider_id=null，不能为了复用模型把它伪装成 pan115 分享。
4. 获取方式：pan115_receive、pan115_offline、rapid。最后都要得到自己的 115 文件身份，再做整理/STRM。

同一 TG/Pansou/站点可能返回多种资源类型。关闭秒传时仍查询支持混合内容的站点，但只保留 115 分享和磁力；站点支持服务端过滤就传过滤，不支持则本地过滤，不能把磁力在统一 cloud provider 过滤时丢掉。

## 3. 来源排序、停用、移除和每订阅覆盖

订阅内单条自选链接由来源管理接口维护稳定 source_id、凭据引用与核验到期时间；与全局搜索服务列表分别校验。替换或删除仅影响该订阅的后续快照，过期及临时失败均可复验。验链数量、有效数目标、请求间隔随策略入快照。搜索/获取只为逐季范围内、尚缺且符合本 variant 的实际文件继续处理。具体请求和例子见[API 第 6 节](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-native-media-backend-api.md)。

全局真相是 `search.sources` 有序数组，每项 `{id,enabled}`；各站点配置仍在 `search.tg/search.pansou/search.re0/search.dian115`，不混入排序数组。数组顺序就是遍历顺序，禁止转 set、按字符串排序或由响应快慢决定。sources 初始为空，配置完成后启用；建议顺序为 tg_public → dian115 → re0 → pansou → tg_private → crawler → manual，可随时调整，没有写死优先级。

使用现有 `PATCH /api/media/config`，expected_revision 和幂等要求不变，数组整体替换：移动位置即排序，enabled=false 即停用，从数组删除即移除；`GET /search/sources` 同时返回所有已注册适配器和 in_plan/enabled/order/available/reason，可重新添加。移除不卸载代码、不删历史/凭据；凭据撤销是另一显式操作，重新添加也不能自动恢复被撤销凭据。

每订阅 `policy.search_sources=null` 表示继承全局顺序；显式数组表示按该数组覆盖顺序和子集。`[]` 明确表示不搜索，不能用 `value or default` 回填全部来源；可以保存 paused 草稿，active/run 时返回 SEARCH_NOT_CONFIGURED。重复 ID、未知 ID 新写入返回 422；全局已停用/移除的来源不能由订阅覆盖重新开启，已存订阅在下一轮得到 skipped/SOURCE_DISABLED 明细，其余可用来源继续。

全局/订阅顺序和策略在 Job 受理时固定快照。普通排序/停用/移除下一轮生效；若要终止当前轮使用该源，取消本轮；凭据撤销立即生效。写操作返回新 revision、effective_sources 和 warnings，不伪造当前轮已改配置。

协调器按来源串行，每源依计划关键词检索；TG 内部按频道有界并发。每源单独预算，失败或未配置不阻断后续来源。资源质量/媒体匹配是硬门槛，合格候选先按获取方式成本（115 分享、磁力、跨盘秒传），同一路径再按来源顺序、质量偏好和稳定 ID 排序；这个选择规则与“先查询谁”分别记录。不能仅因为前源有原始结果就停止；已有 pending magnet/未知保存必须先对账，不能拿后一来源重复补同集。

最小配置例子：

```json
{
  "expected_revision": 4,
  "patch": {
    "search": {
      "sources": [
        {"id":"tg_public","enabled":true},
        {"id":"dian115","enabled":true},
        {"id":"re0","enabled":false},
        {"id":"pansou","enabled":true},
        {"id":"tg_private","enabled":false},
        {"id":"crawler","enabled":true},
        {"id":"manual","enabled":true}
      ]
    }
  }
}
```

enabled 表示全局来源是否参与搜索。available 按当前访问方式检查本机条件。两站默认使用普通网页，Telegram Bot 模式检查登录会话，官方 API 模式检查相应凭据或绑定。

## 4. 每订阅是否秒传

`policy.enable_rapid` 为布尔值，默认 false。全局 subscription-defaults 也有同名默认值；创建时写入订阅，修改全局默认不会暗中改现存订阅。`policy.source_providers=null` 表示由能力生成允许集合；显式数组作为进一步约束，不能越过 enable_rapid。

| enable_rapid | 有效资源 | 执行器 |
| --- | --- | --- |
| false（默认） | 115 分享 | Pan115ReceiveAdapter，直接保存到自己的 115 |
| false（默认） | 有效磁力 | Pan115OfflineAdapter，提交 115 云下载并追踪完成 |
| false（默认） | 夸克/天翼/其他网盘 | rejected/RAPID_DISABLED_BY_POLICY；不解锁、不准备来源、不进入 Rapid |
| true | 115 分享、磁力 | 仍走以上直接路径，不绕道 Rapid |
| true | 现有 Rapid 支持且凭据/能力齐备的其他网盘 | 通过 Rapid 幂等入口，核验后纳入同一媒体交付流程 |

打开开关表示扩大候选并自动处理合格跨盘资源，不保证所有文件都能秒传。素材可能需要 Range/摘要计算，来源账号可能需要临时保存；这些行为由既有 Rapid 处理并审计。秒传未命中本轮换其他候选或记录 RAPID_MISS，不隐式授权普通上传。

现有普通上传开关是 executor 实例级且默认 true，不能只在新 facade 写一个未消费的参数。T10 给 TransferTaskRecord 增加可空 `allow_ordinary_upload`，持久化、反序列化兼容、重启和 checkpoint 都消费它：旧入口 null 继承既有配置；新媒体任务固定 false；有效值为全局允许 AND 任务未禁止。已有 upload checkpoint 但任务限制 false 应阻止继续并说明冲突，不静默恢复完整上传。不要临时修改共享 executor 的属性，避免并发污染其他任务。

只有配置快照允许时才创建跨盘子 Job，执行前和恢复时再次按该任务快照校验。更改订阅开关下一轮生效；当前任务若需立刻停止须取消。关闭后手工追加跨盘链接可以拒绝保存或以禁用来源保存，但运行时必须 rejected，不能通过 manual 绕过开关。

## 5. Telegram 账号登录与会话后端

T12G 是所要求的账号能力，不再作为可随意省略的尾项。新增 Telethon 及代理依赖仍按实施规则确认安装；当前只设计，不发登录消息。公开网页搜索无需登录；私密频道必须由用户账号会话有权访问。API ID/Hash 属于本项目配置，Bot Token 仅用于既有机器人。当前项目未找到可直接引用的 Telegram 用户会话代理注册表，因此明确新增 `search.tg_private.proxy={enabled:false,scheme:"socks5",host:null,port:null,rdns:true}`，启用时校验 host/port，scheme 首期限定 socks5/http；用户名/密码在 tg_private 的加密 credential_ref 内以 proxy_auth 保存。公开 TG HTTP 和私密 Telethon 均通过注入的网络配置适配，各自验证代理支持，不继承机器人连接对象。配置代理失败明确不可用，不静默转直连；session_ref 由账号服务维护且对配置 PATCH 只读。

主流程：保存 API ID/加密 API Hash 和代理引用 → 创建 QR challenge → 后台等待扫码 → 需要时提交 2FA → 加密保存 StringSession → 查询账号/频道 → 私密频道搜索 → 失效重新登录或主动登出。手机号验证码路径作为另一明确方式，不与 QR challenge 混用。

- 会话状态：unconfigured/disconnected/ready/revoked/error。挑战状态：pending_scan/code_required/password_required/succeeded/expired/cancelled/failed；挑战本身不是长期会话。
- QR 返回 challenge_id、revision、qr_uri（或使用已有 qrcode 生成的图片）、expires_at；token 只返回给发起管理员，Cache-Control:no-store，不进入普通配置 GET、日志、事件和长期幂等回执。
- QR 有效期以 Telegram 返回 expires 为准，不把前版手机号的 5 分钟固定 TTL 用于二维码；刷新需显式新建挑战并使旧挑战失效，最多保留一个活动挑战。状态 GET 只查后台状态，不每次产生新登录请求。
- 2FA 和验证码放 JSON body，禁止复制附件把 password 放 query 参数的写法。密码/验证码提交后丢弃；重放只返回脱敏状态，不保存明文请求；phone_code_hash/待登录会话必须短期加密。
- challenge 绑定 actor、登录方式和 session generation，最多 5 次错误确认；失败限流遵守 Telegram FloodWait，不能自动无限发送验证码。已成功/取消/过期 challenge 不再次消费。
- challenge revision 独立于全局 config revision，避免轮询或扫码进展导致无关配置冲突。账号槽的 generation/session_revision 和 challenge 元数据分别存 purpose=telegram_user_session 密文，用 owner_ref 区分；短事务读密文、校验 revision、更新，网络等待在事务外。后台用 TaskRegistry 管理等待协程；重启将未完成 challenge 标 expired/restart_required，已登录 StringSession 可以恢复。会话写入密文成功后才报告 ready。
- 保留原 ready 会话直到新会话验证身份并持久化成功；替换时暂停使用旧 session 的读取、切换 generation，避免两个客户端并发写同会话。活动私密搜索绑定创建时 generation；账号切换后旧任务明确 SESSION_IDENTITY_CHANGED，不能拿新账号继续旧任务。会话撤销/登出是只针对本项目授权；远端登出超时记录 unknown，停止本地使用并保留加密对账材料，不冒称远端已撤销。
- 频道列表和 channel-access 校验复用同一账号客户端，只列已能访问的频道，不自动加入私密频道。频道 ID/access_hash 等解析材料跟账号 generation 关联，不能假定 StringSession 保存全部实体缓存。

独立接口归属 `/search/telegram`：session、qr-login、challenges/{id}、challenges/{id}/cancel、challenges/{id}/password、login、confirm、logout、channels、channel-access。管理员鉴权、scope、速率限制、request_id 和状态事件覆盖所有路径。2FA 登录实现依据 [Telethon 登录文档](https://docs.telethon.dev/en/stable/basic/signing-in.html) 和 [Session 文档](https://docs.telethon.dev/en/stable/concepts/sessions.html)，新增依赖版本在实际实施时锁定。

## 6. 两个新来源如何接入

两站按 `search.<来源>.access_mode` 选择普通网页、Telegram Bot 或官方 API。普通搜索以可见关键词和资源卡为输入，账号、登录、验证码、等级或付款要求由原站处理。能识别的公开结果单独保留，其余状态及原站入口可在任务结果中回读。配置 `auto` 时优先使用明确提供的 Bot 用户名，其次沿用历史站点 API 凭据、SDK 或 OAuth 配置，新来源使用网页。普通用户流程和原 API 的发行条件见[运行手册](../../runbooks/native-media-backend.md)。

### 6.1 点115 官方 API 模式

本轮读到的官网文档说明：`POST /api/portal/openapi/list-shares` 用 tmdb_id/media_type 或 resource_id 查候选，支持 season、share_kind、page/size/sort 与质量过滤；`POST /api/portal/openapi/unlock` 取得最终链接。返回分享有 created_at、TAG、大小/文件名/季集、已解锁状态等。share_kind=115 表示分享，share_kind=offline 还需检查 offline_type=magnet；可能一项包含多行磁力，要逐条解析及 infohash 去重。

接口使用 v2 加密 envelope；用户 API Key 之外需要已审批开发者应用 SDK，不能用网页会话伪造 SDK identity/package，不能猜测加密常量。旧明文请求/旧 GET 已在文档标记不兼容。实现采用合法取得的 Python SDK，在独立 adapter 内处理其编解码；新增依赖/分发文件按项目规则评估，不执行用户上传的任意插件代码。

搜索 adapter 仅调用 list-shares，返回 locked 或 already_unlocked 候选，不自动 unlock。解析层的 `ResourceAccessPort.resolve` 才能获取链接；只在候选满足媒体和策略、且明确配置预算后执行可能扣积分的 unlock。`search.dian115.unlock` 默认 enabled=false、max_points_per_run=0、max_unlocks_per_run=0。用户后续显式配置即授权相应上限内的自动解锁；成本未知/预算不足进入 waiting_review，不影响其他来源。

解锁是有副作用的操作：source_account_key 是本地持久来源账号绑定，保存在来源凭据密文中，不使用会变化的 Key/secret_ref，也不占用仅支持目标115的 mw_bindings。点115 文档提供 `/me` 查询账号/额度，但当前未核实返回是否含稳定账号 ID：联验时优先用服务器稳定 ID 验证绑定；没有可靠 ID 时轮换 Key 须明确确认同一账号，无法确认则暂停旧解锁对账，不能按昵称或新 Key 自动创建新的扣分身份。按 source_account_key+share_id 建本地稳定 operation key，prepared→dispatched→confirmed/unknown；同一账号并发去重，预算预留（step checkpoint）与回执同事务；这类回执 kind=resource.unlock、binding_id=null，intent 只存来源账号摘要/资源ID/额度，不存凭据。超时先通过已解锁状态/站点支持的查询对账，不盲重试；跨重启未知预留不释放为新额度。站点若不提供足以证明结果的查询，保持 unknown。preview 只发现候选和说明锁定，不能消耗积分；真实 subscription.run 负责经配置允许的解析。

配置包括 base_url=https://m.dian115.com、credential_ref、sdk_binding_ref、unlock 限额；公开能力分别报告 discovered/list_shares_ready/unlock_ready 和原因。虚拟缓存的 SHA1/文件 ID 属于站点/分享证据，不能直接登记成当前用户自己的 115 文件。

### 6.2 re0 / HDHive 官方 API 模式

用户补充身份后已重新查到本项目 `tg_bot/features/hdhive` 和公开 HDHive 客户端，详细证据见 [re0 / HDHive 接入核查](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-re0-hdhive-integration-audit.md)。撤回“协议完全未知、只能从零摸索”的结论；此前匿名主页 403 仍是真实观察，但不代表没有资源 API。

现有模块支持账号密码登录、页面/直接资源解析、签名取链接、确认解锁，主要处理用户给定链接；基址和公共 URL 正则仍限定 hdhive.com。将可共享纯解析抽到中立 integrations/hdhive，native 搜索不 import TG handlers；新增按 TMDB ID 查询的 Re0SearchAdapter。来源规范 ID=re0，hdhive 仅兼容别名，不能作为两个来源重复查询或扣分。

已读取公开客户端中的 GET `/api/open/resources/{movie|tv}/{tmdb_id}`、GET `/api/open/shares/{slug}` 和 POST `/api/open/resources/unlock`；业务鉴权是应用 Secret 的 X-API-Key 加用户 OAuth Bearer Token。授权入口 `/openapi/authorize`，换码/刷新位于 `/api/public/openapi/oauth/token`、`/refresh`。这些是参考实现实际调用，不是本轮成功请求 re0 的记录；当前客户端旧域名、实际分页和磁力能力仍需联验。

配置 `search.re0.base_url=https://re0.me`、protocol=hdhive_openapi_oauth、client_id/redirect_uri/credential_ref、unlock 限额。应用 Secret 加密保存，用户 OAuth 由独立账号服务管理，不能把已有 HDHIVE_ACCOUNTS 密码或网站 Cookie 当成新授权。接口包括 account、authorize、confirm、disconnect；state 一次消费/10分钟/绑定管理员与重定向，token 加密、刷新单飞、账号切换隔离。缺依赖/配置、缺授权、合同未验分别返回真实原因。

解锁经同一 ResourceAccess/UoW，但额度按来源和账号隔离；默认 enabled=false、max_points_per_run=0、max_unlocks_per_run=0。零积分可能消耗免费次数，也受次数上限；preview 不解锁，unknown 先对账，禁止自动切旧协议重扣。原 TG 手动解锁和 native 自动订阅复用稳定 source+account+slug 回执，手动确认形成单资源授权，自动执行按配置预算。

T12C-R 必须完成现有模块边界提取、OAuth/TMDB查询、获准响应 fixture、合同测试和新域名只读联验；不复制参考客户端的宽松 state 校验/盲重试，不引入 CMS 或远程 bot 运行依赖。实际合同未验时仍 unavailable/SEARCH_PROTOCOL_UNVERIFIED，配置或授权缺失分别 not_configured/SEARCH_AUTH_REQUIRED；不能用占位源完成验收。

## 7. 磁力到 115 云下载的完整链

磁力无需来源网盘账号，也不走 Rapid；115 目标凭据沿用现有 Cloud115Client。`magnet:?xt=urn:btih:` 的十六进制/合法 base32 先规范为同一 BTIH；复用现有解析，v1 对没有 BTIH 的仅 btmh/v2 链明确 unsupported，不假定 SDK 支持。URL 的 dn、tracker 不进入身份键；私有 tracker/passkey 等敏感参数不能进日志，提交值按现有客户端已支持格式规范化。

磁力提交前通常无法像分享一样列完整文件。新增 `MagnetCandidate`，只表示内容证据足以启动云下载，不能伪造 SourceCandidate.file_id/expected_sha1。有精确媒体身份、明确集数/合集标签和质量证据的候选可自动进入；证据不足 waiting_review。真正内容核验在下载完成后，BTIH 不是文件 SHA1。

1. 共用 Job 写持久 acquisition 意图，key 为 target_binding+infohash（跨订阅共享）；parent_job_id=null，各等待者持久保存 dependency_job_ids，不因一个订阅取消而级联取消共用下载；持久化期望媒体/季集、预算、目标 staging 所有权、外部回执，声明等待该任务的订阅。
2. 先检查本地同账号活动/已完成操作与真实库存；存在未知任务则挂靠对账。远端已存在同 hash 但无法证实目标归属时 waiting_review，不挪动别的目录或重新提交。
3. 建受管非根 staging 目录；明确传 wp_path_id，不因 `0` 假值丢字段而落入 115 默认目录。提交前写 dispatched；调用现有 add_magnet_task/add_offline_url 一次。
4. 成功受理只进入 waiting_external。独立控制轮询使用 fetch_task_list 的完整分页，按账号+infohash 精确匹配，保留目标目录/时间/状态证据，不用标题匹配；等待释放普通 worker 槽，只让短轮询领取租约。
5. 轮询记录 queued/downloading/remote_complete/failed/verification_required/unknown 等规范状态；状态映射用实际当前响应 fixture 锁定，不能把筛选参数 stat=11 当作任务返回 status。账号验证、配额、空间不足单列原因，不自动解验证码。
6. 远端完成后扫描证明归属的输出目录，得到真实 file_id/parent/size/摘要；重新走媒体/季集/质量匹配。整季磁力可能下载全包，首期不声称只下载缺集；只把整文件均在所选季集范围内、后缀及文件大小满足政策且符合版本硬条件的文件移到媒体目录并映射，跨界物理文件留待审核，其余保留 staging 待人工处理，不自动删。下载成功但不符媒体不是订阅成功。
7. 核验通过的文件再执行 organize→STRM→库存/订阅进度→通知/刷新；一个磁力可以产生多个目标文件和多个 EpisodeKey，只下载一次，不为每集重复提交。共享下载不代表单个云文件可同时存在两个最终目录：同文件/相同交付目录可复用；不同订阅要求冲突目录/命名时返回 TARGET_DESTINATION_CONFLICT 待处理，不能反复移动已交付文件或宣称两边已完成。
8. 超时/断网/响应丢失/远端列表暂时没有任务都不构成再次 add 的依据；先对账，未知持续保留。取消本地订阅默认停止后续整理/交付和新的下载，已提交的远端任务仍跟踪最终事实，不隐式删除云端任务/文件；多个订阅共享的任务不得被单个取消破坏。

默认轮询间隔 30 秒，退避最大 5 分钟（尊重更长限流），24 小时无进展转 waiting_review，均可配置。等待期延长不计下载成功；新的订阅轮次先查未决 acquisition，避免换另一磁力重复下载同集。

为不把单文件 TransferPort 改成混合合同，保留原 SourceCandidate/TransferReceipt；新增 `MagnetCandidate`、`CloudDownloadReceipt`、`CloudDownloadPort`，后者支持 targets 多文件。共享 jobs/receipts/external_tasks 存储与日志，不建立第二套队列。

## 8. 模块、合同、日志和实施归属

| 模块 | 职责 | 依赖边界 |
| --- | --- | --- |
| search/coordinator + site adapters | 规划、顺序、发现、来源回执 | 不转存、不扣积分解锁、不写订阅进度 |
| resource access resolver | 按预算解锁并规范链接 | 通过操作回执/UoW，解析后回归原候选流程 |
| Telegram session service | 登录/会话/频道访问 | 独立于 TG Bot，不依赖订阅状态 |
| acquisition policy | share/magnet/rapid 的准入与路由 | 纯策略；所有入口使用同一规则 |
| Pan115OfflineAdapter | 提交/查询/核验输出归属 | 复用现有 115 客户端，状态由新 jobs 存储 |
| Rapid bridge | 已授权跨盘秒传 | 持久化任务级上传限制，不改全局 executor 属性 |

业务事件必须包含 effective_sources/source_rank/resource_kind/acquisition_mode/enable_rapid/policy_revision/过滤 reason、云下载远端阶段、matched/unmatched 文件数、解锁预算预留/使用和 unknown；沿用 actor/origin/job/operation/trace。禁止记录二维码 token、会话、API Key、提取码、完整磁力 tracker 和响应中的直链。

T10 增加按任务消费 allow_ordinary_upload；T11 保留分享接收，新增 T11B 云下载闭环；T12C 替换为 re0/点115 两站适配和付费解锁边界；T12G 完整 QR/手机号/2FA/代理/会话。T13 增加 enable_rapid 和来源覆盖；T14 路由三条获取路径；T15/T16 转换旧配置、明确剔除 NullBr；T17 同时验收关闭/开启秒传及来源操作。

最低测试矩阵：来源上下移动/移除后零调用/重新添加/空数组/重复 ID/全局停用覆盖/重启顺序；默认不调用 Rapid；打开后只对其他盘调用且无普通上传回退；磁力相同 hash 多入口只提交一次、跨页查任务、提交超时、远端完成但输出未找到、整季包、错片、取消后晚到；QR 过期刷新/2FA/重启/身份切换/日志脱敏；点115 解锁预算与 unknown 不重扣；re0/HDHive 别名归一、OAuth state/刷新/账号切换、旧入口共用解锁去重、新域名未联验不误报可用。
