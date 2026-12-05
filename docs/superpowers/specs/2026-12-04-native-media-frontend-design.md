# 原生媒体后端：前端设计

- 日期：2026-12-04
- 状态：第 11 节的 6 项已于 2026-12-04 确认。P0 实施计划见 `docs/superpowers/plans/2026-12-04-native-media-frontend-p0.md`。
- 后端依据都在 Codex 工作树 `/Users/dala/.codex/worktrees/fdcc/SubNotifyHub`（分支 `codex/native-media-backend`，12-05 已提交，草稿 PR #344）：
  - API 规格 `docs/superpowers/specs/2026-11-28-native-media-backend-api.md`，前端交接看 §1、§8、§9。主仓同名文件是 11-28 原稿，已过时。
  - 运行手册 `docs/superpowers/runbooks/native-media-backend.md` 的「Claude 前端交接」（12-05 从 `docs/runbooks/` 挪过来）。
  - 控件矩阵 `docs/evidence/2026-12-03-{subscription,config-center,directory}-full-surface.md`、`2026-12-03-subscription-tmdb-audit.md`、`2026-12-03-media-maintenance.md`。
  - 合同快照 `docs/contracts/native-media-backend-v1.openapi.json`：12-03 导出，176 条路径、211 个操作。代码里又多了约 11 个接口（life-monitor、strm-conversion 等），需要重导。
- 后端还在改（`docs/superpowers/plans/2026-12-04-backend-complete-reaudit.md`）。本文按已定决定改完之后的接口来写，和现状不同的地方都标了出来。

## 要点

1. 前端从 main 拉分支，只改 `frontend/`。新页面和新导航都按 `GET /api/media/capabilities` 开关：后端没有这组接口时，导航和页面与现在完全一样，所以前端可以先合进 main，后端合入后自然出现。
2. 导航改成「首页 · 媒体 · 任务 · NSFW · 配置」。媒体：订阅、整理、STRM、榜单（原「热榜订阅」）、重复清理、入库监控。任务：任务中心、自动化、秒传。
3. 先做公共层：写请求封装（幂等键、revision、202 回执、错误码）、每个浏览器标签页一条事件流、能力开关、游标分页、生成的类型。这些规则每页都要守，分散在各页写一定会漏。
4. 设置分两处放：集成总线只放「连谁、用什么凭据」；订阅默认值、整理规则和模板、STRM 播放参数、队列和超时，放在各自页面的「设置」标签页。现在的「重复清理」「热榜」就是这么做的。
5. 分 5 期：P0 公共层 + 任务中心，P1 订阅，P2 STRM 和配置面板，P3 整理工作台，P4 自动化和工具。每期一个 PR。
6. 第 3 节列了要后端先改的地方。其中两条挡 P0：事件流在没有游标时会把 7 天内的事件全部重放；列表接口不返回事件游标，前端没法「先读列表，再从对应位置订阅」。

## 1. 范围

做：原生媒体工作流的网页管理界面。覆盖 MediaHelp 1.7.8.57 网页上有、原生后端已经实现的功能：订阅、默认值和 TMDB 智能目录、目录和分享整理、STRM 任务和分享播放、任务队列、自动转存、TG 指令任务、海报刷新和回收站清理，以及配置中心里的连接项。

不做：

- 后端已经排除的：OpenList、FN、企业微信、OpenList STRM、NullBr。
- TG、Forward、Rex 旧入口的适配，归后端 T15。
- MediaHelp 导入界面。11-30 生产已经用命令行导入过，以后要用再加（接口见 API 规格 §7）。
- 后端还没写完的功能（115 生活事件、STRM 批量转换、TG 正则、TG 监听转发、榜单新功能）。界面排在 P4，等接口定了再做。

## 2. 前提

- 三个唯一真相源（12-04 已定）：
  - 榜单只保留 `douban_hotlist`，不要新写的原生热榜。TMDB 榜源、每轮上限、Emby 已有就跳过、TMDB ID 黑名单、运行历史都加到 douban_hotlist 上。
  - Emby 地址和 API Key 只用集成总线的 `EMBY_BASE_URL`、`EMBY_API_KEY`。原生只保留行为设置，去掉多服务器增删改。
  - 网盘凭据：115 用 `CLOUD115_COOKIE`，其他网盘用秒传的加密凭据库。`mw_cloud_accounts` 只存名称、启用、默认目录和身份，凭据只存引用。
- 只有一个管理员。桌面优先，手机上要能用（Playwright 已有 mobile 项目）。
- 不加生产依赖。`openapi-typescript` 已经是 devDependency；事件流自己解析，不引第三方库。
- 守 API 规格 §9 的边界：不推测隐藏状态，不拼网盘直链，不改任务完成条件，不绕过 `expected_revision`。遇到没见过的枚举值先原样显示。

## 3. 要后端先改或配合的

| # | 问题和证据 | 要的改动 | 挡哪期 |
| --- | --- | --- | --- |
| B1 | 没有游标时，事件流从 `event_id > 0` 读起（`services/media_workflows/stores/events.py` 的 `list` 用 `after_event_id or 0`），首次连接会把保留期内 7 天的事件全部推过来 | 没有游标时从当前末尾开始 | P0 |
| B2 | 列表接口不返回事件游标。API 规格要求游标过期后「重新 GET 列表再连接」，但前端不知道该从哪个 event_id 接上 | `/task-center`、`/jobs`、`/subscriptions`、`/health` 等列表响应带 `event_cursor`（读列表之前的最大 event_id） | P0 |
| B3 | 合同快照停在 12-03，落后代码约 11 个接口 | 改接口时重导；加一条契约测试，比对前端生成文件头里记录的合同摘要（见 4.2） | P0 |
| B4 | 生活事件的 `AccountView` 和云账号的 `AccountView` 重名，导出时被改成模块限定名，生成的类型名会随文件位置变 | 改成唯一的模型名 | P0 |
| B5 | `services/media_workflows/jobs/display.py` 只给 11 种任务配了中文名，另外约 14 种（`plan.build`、`plan.execute`、`transfer.execute`、`acquisition.offline`、`resource.unlock`、`directory.action`、`strm.convert`、`subscription.search` 等）的 `task_name` 会显示成原文 | 补全；前端没配到的也退回原文显示 | P0（不改也能用） |
| B6 | `/jobs`、`/task-center` 的 `state` 只收一个值，「需要处理」一栏要查三种状态 | 支持逗号分隔的多个值（秒传的 `status` 已经这样） | P0（不改就发三次请求） |
| B7 | `capabilities.features` 只有 tasks、directory_scan、strm、strm_modes、organization、playback、subscriptions、telegram_commands、acquisition。自动化、维护、生活事件、STRM 转换、分享播放、通知、导入都没有；API 规格 §2 写的通知能力（tracked_channels 等）代码里也没有 | 补齐，前端据此决定导航里显示哪些页 | P0（不改则这些页默认显示，进页后按接口是否 503 判断） |
| B8 | DELETE 传版本有四种写法：必填 JSON body（emby/servers、maintenance-tasks、cloud-accounts 另带 `force`、strm-tasks、整理规则和模板）；body 或查询参数二选一（subscriptions）；只用查询参数（订阅来源）；可选 body（strm-profiles）。分享播放授权、重命名历史、STRM 转换清理不带版本。API 规格 §6 写的是查询参数 | 统一成 `?expected_revision=`，`force` 也放查询参数 | P1（不改就给 `ApiClient` 加一个带 body 的删除方法） |
| B9 | 订阅没有海报字段；catalog 只给 TMDB 相对路径 `poster_path` | 订阅、catalog、分析分组、搜索候选返回 `poster_url`、`backdrop_url`，用 poster_cache 暖成 `/poster_cache/...`，做法同秒传的 `media_enrichment`。确认响应脱敏不会把它换成 `[REDACTED_URL]`（秒传 #314 修过同样的问题） | P1 |
| B10 | 接口风格不一致：strm-conversion 是 RPC 风格（`create-task`、`list-tasks`、`cancel/{id}`）；life-monitor 用 `POST /{action}`；automation-tasks、telegram-command-tasks 用 offset 分页（`total`、`next_offset`）和毫秒时间戳 `*_at_ms`，其他接口是游标分页和 ISO 时间 | 改成资源风格、游标分页、ISO 时间 | P4 |
| B11 | 三个唯一真相源落地后接口会变：去掉 Emby 服务器增删改；cloud-accounts 字段收窄；榜单新功能挂在 douban_hotlist 的接口上 | 按已定方案改完再出合同 | P2、P4 |
| B12（可选） | 对着真后端开发只能看到空状态 | 一个造数据的命令：在临时库里用 FakeDrive 生成订阅、任务、分析、STRM 产物 | 不挡，前端用夹具也能做 |

`examples.json` 只有 17 条示例，不再要求后端补全。前端按生成的类型写夹具（第 8 节），后端一改字段 `vue-tsc` 就报错，比示例文件更早发现漂移。

## 4. 前端架构

### 4.1 目录

沿用现有的 `features/<功能>/{api.ts,types.ts,store.ts,*Page.vue,components/}`。公共层放 `src/api/media/`，生成的类型放 `src/types/`。

```text
frontend/src/
  api/media/
    request.ts            写请求封装：幂等键、revision、202 回执、超时和「结果未知」
    errors.ts             错误码 → 文案和处理动作（API 规格 §8）
    events.ts             事件流读取、重连、按 revision 合并
    pagination.ts         游标列表；offset 接口的临时适配
  types/
    media.generated.ts    生成文件，只含 components.schemas（约 280 KB）
    media.ts              从生成文件取别名，补前端用的判别联合
  stores/mediaCapabilities.ts
  features/media/components/   已有的 MediaShell、MediaPoster、QualityBadges 等，加第 7 节的共享组件
  features/tasks/              任务中心（P0）
  features/subscriptions/      订阅和订阅设置（P1）
  features/strm/               STRM（P2）
  features/organize/           整理工作台（P3）
  features/automation/         自动化（P4）
  features/hotlist/            榜单，沿用现有代码
  features/config/components/panels/   集成总线面板，P2 扩展
```

### 4.2 类型

用 12-03 的合同和 openapi-typescript 7.13.0 实测：

| 生成方式 | 大小 |
| --- | --- |
| 整份合同 | 1,111,235 字节 |
| 去掉非 2xx 响应（每个操作都带 401/403/404/409/422/429/502/503） | 525,281 字节 |
| 只保留 `components.schemas` | 278,863 字节 |

仓库的 `check-added-large-files` 上限是 500 KB，前两种都提交不了。做法：

- 新脚本 `frontend/scripts/gen-media-types.mjs`：读合同（默认 `../docs/contracts/native-media-backend-v1.openapi.json`，可用环境变量换路径），清空 `paths` 后交给 openapi-typescript，输出 `src/types/media.generated.ts`。文件头写合同文件的 SHA-256 和操作数。`package.json` 加 `gen:media-types`。
- 请求函数在各功能的 `api.ts` 里手写（和 `features/rapid/api.ts` 一样），参数和返回值引用生成的 schema 类型。路径字符串只写在 `api.ts` 里，不散落到组件。
- 漂移校验交给后端（B3）：契约测试重导合同、算文件摘要，和生成文件头里的摘要比，不一致就失败并提示运行 `pnpm gen:media-types`。导出器已有确定性测试，摘要稳定。后端进 main 之前，每个前端 PR 提交前手动跑一次脚本。
- 现有的 `frontend/openapi.json`（367 KB）和 `src/types/api.ts`（365 KB）没有代码引用，不在本次范围，不动。

### 4.3 写请求

所有写接口都要 `Idempotency-Key`；更新带 `expected_revision`；任务中心的跨引擎动作带不透明的 `expected_version`。统一封装成 `mediaWrite()`，页面不直接拼这些字段。

- 一次用户意图一个键：点一次按钮或提交一次表单生成一个键，记在这次意图上。网络错误、超时、被取消时，状态记为「结果未知」，界面给「再试一次」，重发用同一个键，后端会返回第一次的结果。请求内容一变就换新键，否则后端回 409 `IDEMPOTENCY_CONFLICT`。
- 键用 `crypto.randomUUID()`。用 `http://局域网IP:8000` 打开时不是安全上下文，这个函数不存在，退回用 `crypto.getRandomValues` 拼 UUID v4。长度 36，后端上限是 256（分析接口是 200）。
- 不含密钥的写请求把键、方法、路径和请求体记进 `sessionStorage`（关标签页就清掉），刷新后页头提示「有 N 个操作结果未确认」，可以原样重发。带密码、验证码、分享链接的请求只记一句描述，刷新后只能提示去任务中心核对。
- 现在 `main.ts` 每次切路由都调 `api.abortInflight()`，写请求发出后被取消，用户就不知道成没成。`RequestOptions.keepOnLeave`（#323 加的）让 `abortInflight` 跳过这个请求，媒体写请求一律带上。写请求超时改成 30 秒，超时按「结果未知」处理，不自动重发。
- revision 跟着对象走：api 函数收整个对象（含 `revision`），不收裸 ID，调用处漏不了。回 409 `REVISION_CONFLICT` 时重新读对象，保留用户正在改的草稿，提示「已被其他操作修改」并列出服务端变了的字段，由用户决定覆盖还是放弃。订阅会被 TG、Forward、Rex、榜单同时改，这个提示会常见。
- 202 只表示受理，返回 `{job_id, state, attempt_no, revision, created}`。「立即运行」这类新建任务的请求回 `created=false` 表示同一任务已经在跑，提示「已有任务在跑，已关联」，不说「已开始」。重试、恢复、取消、改优先级改的是原任务，`created` 恒为 false，按动作各写各的（12-05 对真后端核对）。做没做完只看任务状态。
- 错误按 `ApiError.code` 查 `errors.ts` 的表（API 规格 §8），给文案和动作：
  - `VALIDATION_ERROR`：按 `details` 里的字段路径标到对应表单项。
  - `REVISION_CONFLICT`、`IDEMPOTENCY_CONFLICT`：重新读取，见上。
  - `SUBSCRIPTION_EXISTS`、`JOB_ALREADY_ACTIVE`：跳到 `existing_id` 指的对象。
  - `PLAN_STALE`、`PLAN_CONFLICT`、`PATH_CONFLICT`、`SCAN_INCOMPLETE`、`SCAN_SCOPE_MISMATCH`、`SOURCE_CHANGED`：引导重新预览或重新扫描，不提供「强制执行」。
  - `*_OUTCOME_UNKNOWN`：显示已知证据，不提供重发。
  - `MEDIA_WORKFLOWS_DISABLED` 这类 503：整页显示不可用原因，同时刷新能力表。
  - 429：按 `Retry-After` 倒计时，到点才能再点。
  - 没见过的码：显示服务端消息、错误码和可复制的 `trace_id`。

### 4.4 实时更新

`GET /api/media/events` 是 SSE。每个浏览器标签页只开一条、不带过滤条件，做成模块级单例（同现有的 `useWebSocket`），各页按 `event_type`、`job_id`、`subscription_id` 在前端分发。

- 用 `fetch` 读流，不用 `EventSource`。`EventSource` 拿不到 HTTP 状态和响应体，分不出 409 `EVENT_CURSOR_EXPIRED`、401 和 503，而这三种处理不同。解析按 SSE 规范：空行分帧，处理 `id:`、`event:`、多行 `data:`、`retry:` 和 `: keepalive` 注释；一帧被拆在两次读取之间时要能拼回来。
- 游标：记住最后一个 `event_id`，断线后用 `after_event_id` 接上，退避从 1 秒起、最长 30 秒。45 秒没收到任何字节（三个心跳周期）就主动重连。
- 首次连接和游标过期：先读列表，列表响应带 `event_cursor`（B2），再从这个游标订阅。读列表和订阅之间的事件会重复，靠 revision 去重。B1、B2 没改之前 P0 不合并：现在首次连接会把 7 天的事件全部重放。
- 409 `EVENT_CURSOR_EXPIRED`：广播 `resync`，各 store 重读列表，再按新游标连接。401 走现有的登出流程。503 刷新能力表。
- 合并：事件 payload 只有部分字段（state、progress、message、revision）。store 按对象记 revision，只接受更大的；收到 `job.finished` 后再 GET 一次任务详情，拿 `result`、`effects`、`postprocess`。STRM 大批量运行时进度事件很密，回调按动画帧合并后再更新界面。
- 降级：连续三次连不上，就只对当前屏幕上进行中的任务每 2 秒轮询一次，到终态就停（API 规格 §3）。
- 只在已登录且 `capabilities.enabled` 时连接，登出时断开。
- 秒传和去重的实时数据仍走现有 `/ws` 频道，任务中心两边都订阅。

### 4.5 能力开关

- `stores/mediaCapabilities.ts`：登录后读一次 `/capabilities`，缓存 60 秒；收到 503 类错误码或 `resync` 时刷新。接口 404（后端没有原生路由）或 `enabled=false` 时记为原生不可用，导航保持现状。
- 分三层：页面（feature 可用才出现在导航里）、区块、按钮。对象上的按钮只看对象自己的 `actions`（例如任务的 `actions.cancel`），新建类按钮看 `features.*.available`。页面能进但某个动作不可用时，按钮置灰并写出原因（`reason` 码转成文案），不悄悄藏掉。
- `subscription_backend=mediahelp` 时订阅页只读，顶部说明「订阅仍由 MediaHelp 管理」。

### 4.6 列表和表单

- 游标列表 `useCursorList(fetchPage)`：`items`、`nextCursor`、`loadMore()`、`reset()`。底部「加载更多」，滚到底自动加载（同海报墙 `WallPage.vue` 的 IntersectionObserver）。`total` 为 null 时写「已加载 N 条」，不写「共 N 条」。筛选条件一变就重置游标。
- 草稿：编辑时复制一份服务端对象，脏检查只看用户改过的字段，保存走 `mediaWrite`，冲突处理见 4.3。
- `null` 和 `[]` 意思不同，不能互相转换。例如订阅的 `search_sources`：`null` 跟随全局，`[]` 不搜索，非空数组是自定义顺序。表单用三态控件「跟随默认 / 自定义 / 不搜索」。`policy` 的各分组设 `null` 表示切回全局默认。
- 字节数：界面用 GiB、MiB 输入，按 2³⁰、2²⁰ 精确换算，悬停显示原始字节数。
- Cron：预设加原始表达式。下次运行时间以保存后后端返回的 `next_run_at` 为准，前端不自己算，免得和后端的解析规则不一致。
- 密钥：只显示「已配置」和「替换 / 撤销」，从不回显（`secret_status`）。

### 4.7 状态怎么显示

| 任务状态 | 文案 | 归到 |
| --- | --- | --- |
| `queued`、`waiting_retry` | 排队中、等待重试 | 排队 |
| `running`、`waiting_external`、`reconciling`、`cancel_requested` | 进行中、等待转存、核实中、取消中 | 进行中 |
| `waiting_review`、`failed`、`partial_success` | 待人工确认、失败、部分完成 | 需要处理 |
| `succeeded`、`cancelled` | 完成、已取消 | 已结束 |
| 没见过的值 | 原样显示，灰色 | 需要处理 |

五类结果分开显示（API 规格 §9），做成一个公共的「结果条」：

| 环节 | 数据 | 说明 |
| --- | --- | --- |
| 受理 | 202 回执、`state` | 只说明进了队列 |
| 保存 | `effects.verified_files` | 拿到自己 115 的 file_id 才算 |
| STRM | `effects.committed_artifacts` | 含核对后复用的产物 |
| 刷新 | `postprocess.emby_refresh[]` | `sent` 写「已请求刷新」，不写「已入库」 |
| 通知 | `postprocess.notify[]` | `skipped` 写「未实际发送」；通知失败不影响前四格 |

- `effects.unknown_operations > 0`：琥珀色「N 项结果待核实」，说明后端正在核对，不给重试按钮。
- `partial_success`：同时列出成功项和失败项。
- 取消不会删掉已保存的文件，取消确认框里写明。
- 时间显示相对时间，悬停看绝对时间；耗时分「执行」（`active_duration_ms`）和「总计」（`wall_duration_ms`）。

## 5. 导航

后端可用时：

| 顶栏 | 二级标签 | 路由 |
| --- | --- | --- |
| 首页 | | `/dashboard` |
| 媒体 | 订阅、整理、STRM、榜单、重复清理、入库监控 | `/admin/subscriptions`、`/admin/organize`、`/admin/strm`、`/admin/hotlist`、`/admin/dedup`、`/admin/dedup/monitor` |
| 任务 | 任务中心、自动化、秒传 | `/admin/tasks`、`/admin/automation`、`/admin/rapid` |
| NSFW | | `/admin/crawler` |
| 配置 | | `/admin/config` |

- 现有路由不改，书签照用。顶栏「媒体」默认进订阅。后端不可用时导航和现在一样（「媒体管理」四个标签）。
- 「热榜订阅」改名「榜单」；二级分段「我的订阅 / 发现榜单 / 新订阅默认规则」改成「已订榜单 / 发现榜单 / 默认规则」，免得和原生「订阅」混在一起。榜单建出来的订阅在订阅页带「来自榜单」标记（看 `created_origin`）。
- 「任务」标签上的进行中小圆点用 `/health` 的 `job_counts`；秒传沿用现有的 `useMediaActivity`。
- 命令面板加：新建订阅、扫描目录、运行全部订阅、打开任务中心。
- 两个仓库的后端都没有占用这些 `/admin/...` 路径，前端路由由 SPA 兜底返回。
- 首页加一张「媒体后端」卡片：`backend_ready`、队列和调度是否暂停、待核实数、调度器上次运行时间。MediaHelp 卡片保留，7.4 万份分享 STRM 还靠它播放。

## 6. 页面

每页按自己的功能设计主体，不套同一个模板。整体保留现在的暗色玻璃和强调色光感，设置类页面收敛一些。手机上各区竖排，海报墙两列，季集矩阵横向滚动。

MediaHelp 网页功能的新位置：

| MediaHelp | 新位置 |
| --- | --- |
| 订阅管理、订阅编辑 | 订阅 |
| 订阅默认配置、TMDB 智能目录 | 订阅·设置 |
| 网盘目录分析、分享分析、重命名工具 | 整理 |
| STRM 任务、分享播放 | STRM |
| 任务队列 | 任务中心 |
| 自动转存、TG 指令任务、Emby 海报、网盘回收站 | 自动化 |
| 配置中心·系统（Emby、TMDB、Pansou、STRM 参数） | 集成总线的 Emby、TMDB、资源搜索面板；STRM·设置 |
| 配置中心·通知与资源频道 | 集成总线的通知器、资源搜索面板 |
| 配置中心·任务默认与模板 | 任务中心·设置；整理·设置 |
| 配置中心·分享播放与整理 | STRM·设置；整理·设置 |
| 配置中心·Telegram、季集映射 | 集成总线的 Telegram 用户账号面板；整理·设置 |
| 网盘账号（115、天翼） | 集成总线的 115 网盘、秒传面板 |
| 热榜 | 榜单 |

### 6.1 任务中心 `/admin/tasks`（P0）

主体是一张调度台，从上到下按「要不要我管」排列：

1. 调度条：worker 占用、最早排队时间、过期租约数、待核实数（`/health`）；「暂停领取」「暂停定时」两个开关（`PATCH /queue`，带 `/health` 返回的 `queue_revision`）；更多菜单里放「清理僵尸任务」（`POST /jobs/cleanup-zombies`，要确认）。
2. 需要处理：待人工确认、失败、部分完成，以及带待核实项的核实中任务。每张卡只给一个推荐动作，例如待人工确认的分析任务给「去整理页确认」。
3. 进行中：按引擎分三道（媒体 / 秒传 / 去重），每张卡显示阶段和进度（`progress.phase`、`processed / total`、`unit`）。
4. 排队：紧凑列表，按 `view=queue` 的顺序显示序号，可以改优先级（`PATCH /jobs/{id}/priority`，只对排队中和等待重试）。延后的任务（`view=delayed`）折叠在下面。序号不用 `queue_position`：它只是读列表那一刻的值，改完优先级会和别的任务重号。`view=queue` 只给此刻能领取的，暂停领取时是空的，所以另外按状态读排队中和等待重试的任务，暂停时在排队区写明要恢复领取后才会开始（12-05 对真后端核对）。
5. 历史：`view=history` 的表格，按类型、状态、来源、关键词筛选。

点任一任务打开右侧详情：标题（`task_name`、类型、状态）、结果条、步骤时间线（`steps[]`）、`effects`、刷新和通知回执（每条有计数和分段，可重试的按回执自己的 revision 调 `POST /deliveries/{id}/retry`）、事件日志（`GET /jobs/{id}/events` 分页，可按级别筛选）、上下文（来源、操作人、可复制的 `trace_id`）、动作按钮（取消、重试、恢复、改优先级，全看 `actions`）。「恢复」要填原因，分析类任务可以选新的 `analysis_ref`。

- 秒传和去重任务只显示摘要。取消和重试走 `/task-center/{engine}/{task_id}/{action}`，带 `expected_version`；详情链到秒传页和重复清理页，不在这里重做。
- 「投递记录」标签：`GET /deliveries`，按状态、类型筛选。只有发送前就被拒（`rejected_before_send`）且可重试的项能重试；结果未知（`DELIVERY_OUTCOME_UNKNOWN`）只显示证据。订阅的管理通知（`job_id` 为空、带 `subscription_id`）也在这里。
- 「设置」标签：各类任务超时（`jobs.timeout_seconds_by_kind`）、网盘请求间隔和倍数、转存等待倍数和上限，都写 `PATCH /config`。
- 对应 MediaHelp：任务队列和任务历史。

### 6.2 订阅 `/admin/subscriptions`（P1）

列表主体是海报墙。每张卡：海报（B9）、名称（`display_name` 优先）、年份和类型、状态（启用 / 暂停 / 归档 / 已完成）、进度环（已保存 `verified` / 想要 `wanted`，另标 STRM 数和待核实数；`wanted` 为 null 时写「总集数未知」）、下次运行、上次结果（`no_update`、`search_incomplete` 等）、当前任务的实时状态、来源标记（手动 / TG / Forward / 榜单）。

- 筛选：名称（同时搜 title 和 display_name）、状态、类型、账号、是否完成。
- 批量：勾选后暂停、恢复、归档（`POST /subscriptions/batch-{action}`，每项带自己的 revision，一次最多 200 项，逐项显示结果）。「运行全部启用的订阅」用 `POST /subscriptions/batch-runs`，结果抽屉分页读 `batch-runs/{id}/items`，逐项显示新建 / 复用 / 跳过 / 失败。

详情 `/admin/subscriptions/:id`：

- 顶部：背景图、海报、元数据，动作「立即运行 / 暂停 / 恢复 / 搜索预览 / 重找 / 编辑 / 归档」。已有一轮在跑时「立即运行」返回原回执，提示「已关联进行中的一轮」。恢复不会顺带运行一次，要写明。
- 剧集的主体是季 × 集矩阵（`GET /subscriptions/{id}/items`）：一格一集，颜色区分已保存、已有 STRM、待核实、缺失、不在选集范围；点格子看这一集的文件和质量。电影的主体是版本列表（文件、质量标签、大小）。
- 标签页：
  - 运行记录：`/subscriptions/{id}/runs` 和对应任务。
  - 自选来源：增删改、停用、重验，显示 `validation_state`、`checked_at`、`next_check_at`；链接只显示脱敏后的 `masked_ref`；磁力按 infohash 去重。
  - 搜索预览：`POST /subscriptions/{id}/search` 得到任务，跑完后读 `/search-results/{job_id}` 和候选分页。任务没到终态时候选接口回 409 `SEARCH_RESULT_NOT_READY`，等终态再读。显示每个来源的结果和原因、每个候选的 `decision` 和 `reason_code`、质量分量 `rank_components`。只读展示，前端不自己算分。预览不转存、不解锁。
  - 编辑：表单同新建的第 3 步。不叫「设置」，避免和订阅页顶层的「设置」标签页（默认值）重名。
- 重找：选全部或指定季集（`POST /subscriptions/{id}/refetch`），说明「新文件核验成功后才清理旧版本」。
- 归档：有任务在跑时回 409，要先取消。先 `POST cleanup/previews` 列出每个账号将删除的云文件和 STRM，确认后 `cleanup/confirm`。默认保留文件。

新建用抽屉，分三步：

1. 找作品：TMDB 搜索（`/catalog/search`），或浏览热门（`/subscriptions/discover/{popular-movies|popular-tv|trending-mixed}`）。
2. 选范围：剧集读 `/catalog/tv/{id}` 的季列表，多选季（含 S00），每季可设最小集、最大集和排除集。电影跳过这一步。
3. 存哪、怎么找：账号和目录（默认取 `/subscription-defaults`）；质量、文件、来源、验链、空间各组选「跟随默认」或「自定义」；STRM 配置；定时；是否立即运行。提交拿到 201 和可选的 `initial_job`，跳到详情页。重复订阅回 409 `SUBSCRIPTION_EXISTS`，直接给出已有订阅的链接。

「设置」标签页 `/admin/subscriptions/settings` 是收敛的表单页，分块：

- 默认目标：默认账号、每个账号的默认目录（目录选择器；保存时要同时提交 `binding_id` 和 `root_id`）。
- 默认定时：Cron 和时区。
- 搜索：新订阅默认用的来源顺序和启停（`subscription_defaults.search_sources`），验链预算（最多尝试、最多有效、间隔，间隔可以是 0.5 秒）。全局有哪些来源、是否启用在集成总线的「资源搜索」面板，这里写明「全局停用的来源在这里打开也不会用」。保存后把响应里的 `warnings[]` 逐条显示（`source` 和 `code`）。
- 文件：后缀（全选、清空、常用；列表来自 `/subscriptions/video-extensions`），大小范围。
- 质量：分辨率、HDR、编码的优先顺序（可上下移动），排除项，六个评分开关，每个账号的「自动替换低质量版本」。
- 空间：剩余空间检查和最小剩余容量。
- 整理：季目录格式（五种）、首播年或当季年。
- 清理：删除文件总开关，全局或按账号，每个账号删不删云文件、删不删 STRM，多少天没更新自动删除（留空表示关闭）。
- TMDB 智能目录：规则列表（名称、路径、优先级、媒体类型）；每条规则的电影和剧集模板（18 个预设或自定义模板）、大小范围、条件（类型、原语言、制片地区、起源地区、年份、标题关键词、TMDB 关键词，各自分包含和排除）。读写 `GET/PUT /organization/legacy-rules`，字典来自 `/organization/reference/{dictionary}`，导入导出走 `/organization/import` 和 `/organization/export?format=mediahelp`。这块表单大，放 P1 的第二个 PR。
- 保存走 `PATCH /config` 的 `patch.subscription_defaults`。「恢复默认」是前端生成默认表单后再保存，后端没有单独的重置接口。

对应 MediaHelp：订阅管理、订阅编辑、订阅默认配置和 TMDB 智能目录。

### 6.3 STRM `/admin/strm`（P2）

主体是映射拓扑：每个 STRM 任务（`/strm-tasks`）画成一行，左边账号，中间云盘目录，右边本地输出目录，连线表示映射，每条映射有自己的开关。行上显示定时、上次运行和结果、产物数，动作有「全量 / 增量 / 修复」和「编辑」。

- 任务和 profile 的关系：每个任务按映射各自管一个 profile（`application/usecases/media_workflows/strm_tasks.py`）。界面以任务为主；不属于任何任务的 profile（例如订阅 `strm_profile_id` 引用的）放在下方「其他生成配置」。
- 新建和编辑任务：账号；映射列表，云盘目录用目录选择器，输出目录只能在 `MEDIA_STRM_ALLOWED_ROOTS` 之内（越界后端回 422 `PATH_OUTSIDE_ALLOWED_ROOT`，界面不显示服务器上的真实路径）；播放地址、定时、超时、收尾的 Emby 刷新和通知。后缀和最小文件大小用 STRM·设置里的默认值。
- profile 有产物后，账号、云盘根、输出根、模式和模板都改不了（409 `PROFILE_REQUIRES_NEW`），表单里这几项置灰，写明「要换就新建」。改了播放地址要提示「运行一次修复才会重写旧文件」。
- 运行前可以预览（`/strm-profiles/{id}/preview`，只读）。organized 模式需要已确认的分析版本，没有就提示去整理页确认。
- 产物：按 profile 分页列出 `/artifacts`（状态、相对路径、播放授权是否有效），可以轮换授权（`playback-grants/rotate`）。生产有 8.8 万份 STRM，只做分页加搜索，不一次拉全。
- 「分享播放」标签：授权列表、最近接收、清理（`/share-playback/*`）。
- 「设置」标签：默认播放地址、302 或代理、简洁文件名、最小文件大小；自定义 URL 参数（`/config-tools/strm-url-params`）；分享播放目录、同时播放时复制、最近接收的定时清理。
- 对应 MediaHelp：STRM 任务、分享播放。STRM 批量转换和 115 生活事件放 P4，等接口改成资源风格（B10）。

### 6.4 整理 `/admin/organize`（P3）

主体是一条流水线：选来源 → 扫描 → 识别 → 审核 → 计划与执行。左侧是步骤，右侧是当前步骤的工作区。打开页面时读 `/analyses/latest`、`/share-analyses/latest`，可以接着上次做。

1. 选来源：自有盘（账号 + 目录），或分享链接（链接、访问码、可选子目录）。
2. 扫描：自有盘 `POST /scans` 得到快照；分享直接 `POST /share-analyses`。快照不完整（`SCAN_INCOMPLETE`，分享是 `truncated=true`）时停在这一步，提示缩小目录或继续读取，不往下走。
3. 识别：`POST /analyses`，原样或 TMDB 模式。
4. 审核，这一页的主体：左栏是作品分组（海报、标题、季、版本数、来源目录，按已识别 / 待确认 / 忽略和整理状态筛选），右栏是文件表（匹配证据、季集、质量分量）。
   - 单条纠正：改 TMDB（弹出 TMDB 搜索）、改季集、改成手动 / 待确认 / 忽略；也可以只按名称改成电影或剧集，没有 TMDB ID 时保存为待确认。
   - 批量：按勾选、按分组或按筛选条件三选一，最多 5000 个文件，超过就要求缩小范围（后端不会截断）。
   - 顶部统计：已识别 / 待确认 / 忽略、独立集数、版本文件数、总大小，各分辨率、HDR、编码的数量和容量。
   - 审核完 `POST /analyses/{id}/confirm`。还有待确认文件时，这些文件不会进入自动生成。
5. 计划与执行：选目标目录、整理方式（不动 / 移动 / 复制）、命名规则和模板，`POST /organization-plans` 生成计划。按目标目录树显示「原位置 → 新位置」，冲突标红。执行要带计划的 `revision` 和 `digest`（`POST /plans/{id}/execute`），逐项显示结果。分享走 `receive-plans`，先接收到自有盘再整理。
6. 分支：已确认的分析可以直接生成 organized STRM，链到 STRM 页的预览。

- 计划过期（`PLAN_STALE`）、源文件变了（`SOURCE_CHANGED`）时只给「重新生成计划」。
- 「设置」标签：默认整理方式、移动后清理源目录、命名模板库（启停、设为默认、预览、变量说明，`/organization/templates/*`）、季集映射（`/config-tools/season-mappings` 的导入导出）、Bot 自动整理开关和动作。
- 工具：批量命名（`/rename-tools` 的生成、预览、历史），放 P4。目录选择器里可以新建、改名、删除目录（`/directory-actions`，先预览再确认）。
- 对应 MediaHelp：网盘目录分析、分享分析、重命名工具、整理配置、季集映射。

### 6.5 自动化 `/admin/automation`（P4）

主体是日程视图：横轴是未来 24 小时或 7 天，每个定时任务的下次运行画成一个点，扎堆的时间段一眼能看出来。下面按类型列出定义：

- 自动转存和定时整理（`/automation-tasks`）：监控分享链接，有新文件就转存（按后缀、文件名、子目录筛选），接收核验后才生成 STRM。
- TG 指令任务（`/telegram-command-tasks`）：定时给机器人发指令；等人工处理的运行在这里处理（`/runs/{job_id}/resolve`）。
- 维护任务（`/maintenance-tasks`）：海报刷新（生成封面并上传到 Emby 媒体库）、回收站清理（选账号；115 回收站密码在 115 网盘面板里设）。
- 订阅和 STRM 任务的定时也画在日程上，但点开跳回各自页面编辑，不在这里改。

每个定义有开关、Cron、上次结果和历史抽屉（`/{id}/history`）。停用的任务仍可「立即运行」，归档后历史保留。

### 6.6 配置（P2）

集成总线 `/admin/config` 只放连接和凭据，尽量扩展现有面板，不另开配置中心：

| 面板 | 加什么 |
| --- | --- |
| Emby | 原生行为：媒体库事件、剧集合并和合并窗口、删除媒体时同步删云文件和 STRM；同步状态（`/health` 的 `emby_sync`）。地址和 Key 仍在原处 |
| 115 网盘 | 原生绑定验证（`POST /bindings/verify`；账号身份变了会回 409 并保留旧绑定）；账号默认目录；回收站密码 |
| 秒传 | 不变。夸克、UC、天翼的凭据仍在这里（已定决定） |
| HDHive | 保留现有签到账号；加「资源搜索授权」：re0 OAuth（授权 → 填回 code → 已连接，可断开）和解锁预算。写明两者不同：配了签到账号不代表 OAuth 已就绪 |
| 通知器 | 原生通知状态（disabled / dry_run / unconfigured / ready）和「测试推送」 |
| Forward / Rex | 原生模式下说明「客户端改用本地管理员登录，不再连 MediaHelp」，MediaHelp 字段折叠起来 |
| Telegram 用户账号（新） | API ID 和 API Hash、代理和代理检测、扫码或手机号登录、两步验证、会话状态、退出、可访问的频道。和 Bot 分开 |
| 资源搜索（新） | 全局来源顺序和启停（`search.sources`）；TG 频道表（增删、排序、批量启停、导入导出）；Pansou 地址和检测；点115 的访问方式、凭据和解锁预算 |

- 原生配置走 `PATCH /config`，有 revision，保存即生效；现有面板的字段写 `.env`，其中一部分要重启。两种保存方式混在同一个底部保存条里，用户分不清哪些已经生效，所以原生部分在面板里做成独立的卡片，卡片自带「保存」和版本号，冲突只影响这张卡。
- 各工作流自己的策略不放这里：订阅默认值在订阅·设置，整理和命名在整理·设置，STRM 播放参数在 STRM·设置，任务超时、网盘请求间隔和转存等待在任务中心·设置。

### 6.7 榜单和首页

- 榜单沿用现有页面，只改名称（第 5 节）。P4 按后端接口加上 TMDB 榜源、每轮上限、Emby 已有就跳过、黑名单和运行历史。
- 首页见第 5 节。

## 7. 共享组件

放在 `features/media/components/`，由第一个用到的阶段来做：

| 组件 | 用途 | 最早 |
| --- | --- | --- |
| `JobStatus` | 任务状态标签和进度（阶段、已处理 / 总数、单位） | P0 |
| `ResultStrip` | 受理 / 保存 / STRM / 刷新 / 通知五格结果 | P0 |
| `ReceiptToast` | 202 回执提示，带「查看任务」 | P0 |
| `UnknownOutcome` | 结果未确认的提示和「用同一个键再试」 | P0 |
| `RevisionConflict` | 版本冲突提示，列出服务端变了的字段 | P0 |
| `LoadMore` | 游标列表底部的加载更多和自动加载 | P0 |
| `ErrorDetail` | 错误码、消息、可复制的 trace_id | P0 |
| `CloudDirPicker` | 账号 + 面包屑 + 子目录分页，带新建、改名、删除（先预览再确认）。从秒传的 `Rapid115TargetPicker` 抽出界面，数据源换成 `/directories` | P1 |
| `CronField` | 预设 + 原始表达式，显示后端返回的下次运行时间 | P1 |
| `TriState` | 跟随默认 / 自定义 / 关闭 | P1 |
| `OrderedToggleList` | 可排序、可逐项启停的列表（搜索来源、质量顺序） | P1 |
| `ByteSize` | GiB / MiB 输入，精确换算 | P1 |
| `SeasonEpisodePicker` | 多选季，每季最小集、最大集、排除集 | P1 |
| `TmdbPicker` | TMDB 搜索弹层 | P1 |
| `QualityPolicy` | 质量顺序、排除项、评分开关；也能只读显示 `rank_components` | P1 |

已有的 `MediaPoster`、`QualityBadges`、`LocationBadge`、`Drawer`、`Modal`、`ConfirmDialog`、`EmptyState`、`AsyncState` 直接用。

## 8. 测试与验收

- 单测（vitest）重点：
  - 写请求：网络错误后重试用同一个键；请求内容变了就换新键；切路由不取消带 `keepOnLeave` 的请求；超时记为结果未知，不自动重发。
  - 事件流解析：一帧拆成两次读取、多行 data、注释心跳、`retry:`；409、401、503 三种握手失败；旧 revision 的事件被丢弃；按动画帧合并。
  - 错误码映射、状态归类、结果条每格的取值、字节换算、`null` 和 `[]` 不互转。
- 夹具：`tests/fixtures/media/*.ts`，每个夹具标注成生成的 schema 类型，后端一改字段 `vue-tsc` 就报错。单测和 Playwright 共用。
- e2e（Playwright，接口全部用 `page.route` 模拟）：
  - 每页冒烟：用「已配置」状态的夹具渲染。
  - 关键流程：新建订阅成功、重复订阅（409 带链接）；保存时版本冲突；写请求中途断开后显示「结果未确认」，重试请求的 `Idempotency-Key` 和第一次相同（断言请求头）；事件流用一次返回多帧的 `text/event-stream` 响应模拟，连接结束后客户端带 `after_event_id` 重连。
  - 回归：`/api/media/capabilities` 返回 404 时导航和现在一样。这条保证前端先合进 main 不影响现有界面。
- 对真后端联调（手动，不进 CI）：Codex 工作树的后端起在 18051、用临时库，前端 Vite 起在 5183，不占日常开发用的 18001 和 5173。临时数据目录里没有真实凭据，只要当前 shell 没导出相关环境变量，就不会碰网盘、Emby 和 Telegram；能力表会显示「未配置」，正好用来看空状态和错误处理，已配置状态看夹具，或者用 B12 的造数据命令（`tools.media_workflows_seed`，见运行手册「Claude 前端交接」）建一份带数据的临时库。初始管理员密码写在数据目录的 `.admin_init_password`。

  ```bash
  D=$(mktemp -d) && mkdir -p $D/strm && cd /Users/dala/.codex/worktrees/fdcc/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_migrate apply --db $D/runtime.db && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_secrets init --db $D/runtime.db && DATA_FALLBACK_ROOT=$D MEDIA_WORKFLOWS_ENABLED=true MEDIA_SUBSCRIPTION_BACKEND=native MEDIA_WORKFLOWS_DB_PATH=$D/runtime.db MEDIA_STRM_ALLOWED_ROOTS="[\"$D/strm\"]" TG_BOT_INBOUND_ENABLED=false PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m uvicorn app:app --host 127.0.0.1 --port 18051
  ```

  列表类的环境变量（如 `MEDIA_STRM_ALLOWED_ROOTS`）要写成 JSON 数组。写成普通路径时配置加载失败，后端进入救援模式（`APP_ROLE=api`），启动预检随即拒绝启动。首次登录会要求改密码。

  前端还没合进 main 时，在前端工作树（`.worktrees/native-media-frontend/frontend`）里起：

  ```bash
  cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/native-media-frontend/frontend && VITE_BACKEND_URL=http://127.0.0.1:18051 pnpm dev --port 5183 --strictPort
  ```

- 控件核对：P1～P4 每期对照文首列出的控件矩阵逐项打勾，矩阵里有、界面上没有的要写明原因。
- 视觉：每页做好后用夹具造出已配置状态，桌面和手机各截一张，拼成对比图自查再交付。和现有页面比，结构要变，光感要留。
- 已知的坑：
  - 没 mock 的 `/api` 请求会穿过代理拿到 401，把会话登出；跑 e2e 前把 `VITE_BACKEND_URL` 指向一个没人监听的端口。
  - 4173 上残留的预览服务会让 e2e 测到旧构建，先杀掉。
  - 全局 reduced-motion 只压时长不清延迟，带 delay 的入场动画会停在起始帧。
  - Vue 模板里中文之间手动换行会渲染出多余空格。

## 9. 分期

| 期 | 内容 | 依赖后端 | 验收 |
| --- | --- | --- | --- |
| P0 | 公共层（4.2～4.7）、按能力开关的新导航、任务中心（含投递记录和设置）、首页媒体后端卡片 | B1、B2 必须；B3～B7 前端可以先兜底 | 单测；e2e 冒烟和「404 时导航不变」；对临时库后端联调 |
| P1a | 订阅列表、详情、新建、编辑、自选来源、搜索预览、批量、重找、归档清理；`CloudDirPicker` | B8、B9 | 同上，加订阅关键流程的 e2e |
| P1b | 订阅·设置（默认值全部字段、TMDB 智能目录） | 同 P1a | 对照 `2026-12-03-subscription-full-surface.md` 和 `2026-12-03-subscription-tmdb-audit.md` 逐控件核对 |
| P2 | STRM 页；集成总线各面板的扩展和两个新面板 | B11 的 Emby、云账号部分 | 对照 `2026-12-03-config-center-full-surface.md` |
| P3 | 整理工作台和整理·设置 | 无新增 | 对照 `2026-12-03-directory-full-surface.md` |
| P4 | 自动化、批量命名、STRM 批量转换、115 生活事件、榜单新功能 | B10、B11 的榜单部分 | 对照 `2026-12-03-media-maintenance.md` 和后端对应设计 |

- 每期一个 PR（P1 拆两个），每次从最新的 main 拉新分支；squash 合并后不复用分支。合并要你点名。
- 配置页叠栈（#290→#331）今天正在逐层合并。P0 等它合完再拉分支，避开 #323 对配置页的改动。
- 前端合进 main 后仍是隐藏状态。要在生产看到，后端也得合进 main 并出镜像：现在生产跑的是 Codex 工作树构建的本地镜像，main 上的前端进不去。

## 10. 风险和待定问题

1. 后端还在改，接口会变。生成类型和带类型的夹具能在编译时发现字段变化；每期开工前先确认这一期用到的接口已经稳定。
2. 后端代码零提交，生产镜像来自 Codex 工作树。工作树丢了后端就只剩镜像；前端做完也要等后端进 main 才能上线。建议后端尽早开分支提交。
3. 去重页遇到原生 STRM 会显示难看的标题：`features/dedup` 从 MediaHelp 播放地址的 `fileName=` 取标题，原生 STRM 的地址是 `/media/play/{artifact_id}`，标题会退回成整条地址，地址里还可能带播放授权参数。这属于去重模块，要在原生 STRM 占多数之前单独改，建议后端按产物元数据给标题。
4. 目录规则有两个写接口：TMDB 智能目录表单（`/organization/legacy-rules`）和原生规则（`/organization/rules`）。后端只在原生规则没被单独改过时才给旧格式导出，两个都放到界面上会互相打架。本设计只放 TMDB 智能目录表单；原生规则只在生成整理计划时只读列出供选择，不做增删改。需要后端确认这样够用。
5. 事件流经过 Cloudflare Tunnel 会不会被缓冲，要在部署验收时用真实地址测一次。局域网 HTTP/1.1 下每个标签页占一条长连接，开很多标签页会挤占浏览器每个域名 6 条连接的上限；真出现了，就只让可见的标签页连接。
6. HDHive 有两套账号：签到用的网页账号和资源搜索用的 OAuth。面板里分两块写清楚，否则容易以为配了签到账号就能搜。
7. 数据量大：生产有 8.8 万份 STRM。所有列表都分页，不提供「全选全部再批量操作」，批量只针对勾选项；订阅批量一次最多 200 项，整理批量最多 5000 个文件。
8. 7.4 万份分享 STRM 还靠 MediaHelp 播放。界面上不能暗示 MediaHelp 可以停掉，首页的 MediaHelp 卡片保留。

## 11. 需要你确认

1. 导航：顶栏拆成「媒体」「任务」两个入口；「热榜订阅」改名「榜单」，二级分段跟着改名。
2. 设置归属：集成总线只放连接和凭据（新增「Telegram 用户账号」「资源搜索」两个面板）；各工作流的策略放各自页面的「设置」标签页。
3. 顺序：P0 先做；B1、B2 改好之前 P0 不合并。原定等配置页叠栈合完再开工，12-04 核对后剩下的 #323、#331 不碰 P0 的文件，改为先开工，合完再合并 main。
4. 类型：只生成 schemas（约 280 KB）提交进仓库，请求函数手写，漂移由后端契约测试校验。
5. 暗发布：后端没上线时界面保持现状，前端可以先合进 main。
6. 不做：MediaHelp 导入界面；原生目录规则的增删改（只做 TMDB 智能目录表单）。
