# 原生媒体前端 P0：公共层 + 任务中心

- 日期：2026-12-04
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md`，第 11 节 6 项已于 12-04 确认。
- 分支 `feat/native-media-frontend-p0`，工作树 `.worktrees/native-media-frontend`，从 `origin/main` 拉。
- 合并条件：后端 B1、B2 落地并重导合同，前端按新合同重新生成类型；CI 全绿；用户点名后 squash。
- 配置页叠栈还剩 #323、#331。已用 `gh pr diff --name-only` 核对，剩下几层只改配置页和后端，和 P0 的文件不重叠，所以不等它们；合完后普通合并 main。

## 约定

- 每个任务先写失败的测试，跑出 RED，再实现到 GREEN，一个任务一个提交。
- bash 里没有 `pnpm`，只有 corepack；git 钩子和 `scripts/vitest-run.mjs` 会直接调 `pnpm`，所以建垫片 `/tmp/snh-pnpm-shim/pnpm`（内容 `exec corepack pnpm "$@"`），命令前加 `PATH=/tmp/snh-pnpm-shim:$PATH`。收尾删除。
- bash 的工作目录每次都会回到主仓，工作树里的命令一律写绝对路径。
- 单测：`cd $WT/frontend && PATH=/tmp/snh-pnpm-shim:$PATH pnpm exec vitest run <文件>`。
- e2e：4173 被占时用独立端口的临时配置，`reuseExistingServer: false`；`VITE_BACKEND_URL` 指向没人监听的端口。

## 对后端接口的假设（后端落地后核对）

- B2：列表响应带 `data.event_cursor`（整数，读列表之前的最大 event_id）。拿不到时退回：不带游标连接，丢弃 `created_at` 早于连接时刻的事件，控制台警告一次。B1 落地后这条退路自然无害。
- B6：先按单值实现，「需要处理」发三次请求；后端支持逗号分隔后改成一次。
- B5：`task_name` 是 kind 原文时，前端用自己的中文名表兜底。
- B7：P0 只用 `features.tasks`。
- `PATCH /config` 是深合并（`services/media_workflows/stores/config.py` 的 `_merge`），字典里的键删不掉。任务超时的按类型覆盖只能改值，「恢复默认」是写回默认值。
- 新发现（记为 B13，P2 之前要后端改）：`TELEGRAM_LOGIN_INVALID` 返回 HTTP 401，会触发前端全局登出。P0 不调 Telegram 接口，不受影响。

## 任务

### T0 准备

- 建工作树和分支，解除对 main 的上游跟踪；`pnpm install --frozen-lockfile`；建 pnpm 垫片。
- 把设计文档和本计划复制进工作树，`git add -f`。
- 完成标准：没改代码时 `pnpm typecheck`、`pnpm test:unit` 通过，作为基线。

### T1 生成类型

- 文件：`scripts/media-contract.mjs`（纯函数：裁剪合同、算摘要、拼文件头）及其 `.d.mts` 声明、`scripts/gen-media-types.mjs`（命令行入口）、`package.json` 的 `gen:media-types`、`src/types/media.generated.ts`、`src/types/media.ts`。
- 脚本读 `MEDIA_CONTRACT` 指定的合同，`paths` 清空，`components.schemas` 原样保留，调 openapi-typescript 的 Node API 生成。文件头写合同 SHA-256、路径数和操作数，不写生成时间，保证重复生成没有差异。
- 合同来源：在 Codex 工作树里只读运行导出器，输出到 `/tmp`；导出失败就用 12-03 的快照。
- RED：`tests/unit/scripts/media-contract.test.ts` 测裁剪结果和文件头格式。
- 完成标准：生成文件小于 500 KB，`pnpm typecheck` 通过。

### T2 ApiClient 加 `detached`（12-05 合并 main 后改用 #323 加的同功能选项 `keepOnLeave`）

- RED：`tests/unit/api/client.test.ts` 加用例，`abortInflight()` 取消普通请求、不取消带 `detached: true` 的请求。
- 实现：`RequestOptions.detached`，带它的请求不登记到 `inflight`。

### T3 写请求层

- 文件：`src/api/media/idempotency.ts`、`src/api/media/request.ts`。
- 意图对象：创建时生成幂等键；发送失败于网络错误、超时、取消时记为「结果未知」，重发用同一个键；请求体一变就换新键。写请求统一带 `keepOnLeave: true`、30 秒超时。
- 不含密钥的结果未知意图记进 `sessionStorage`，刷新后能列出并原样重发；标了 `sensitive` 的只记描述。
- 键：`crypto.randomUUID`，不可用时用 `crypto.getRandomValues` 拼 UUID v4。
- RED：重试同键、改内容换键、超时记为未知且不自动重发、敏感请求不落盘、刷新后能恢复列表、请求头带 `Idempotency-Key`。

### T4 错误码

- 文件：`src/api/errors.ts`（`ApiError` 加可选的 `traceId`，从错误响应的 `trace_id` 取）、`src/api/media/errors.ts`。
- 按 API 规格 §8 把错误码映射成文案和动作；`VALIDATION_ERROR` 的 `details.fields[{loc,type}]` 转成字段路径和中文原因；429 读 `details` 里的重试时间，没有就默认 30 秒；没见过的码显示服务端消息、码和 `trace_id`。
- RED：每类动作至少一条用例；`parseErrorResponse` 带出 `traceId`。

### T5 事件流

- 文件：`src/api/media/sse.ts`（解析器）、`src/api/media/events.ts`（连接、重连、分发）、`src/api/media/revision.ts`（按对象记 revision）。
- 解析器：处理拆开的帧、多行 `data:`、`id:`、`event:`、`retry:`、注释、CRLF。
- 连接：`fetch` 读流；非 200 时读错误体。409 `EVENT_CURSOR_EXPIRED` 广播 `resync`，由订阅方重读列表后给出新游标再连；401 交给全局登出；503 通知能力表刷新。断线带 `after_event_id` 重连，退避 1 秒到 30 秒，尊重 `retry:`；45 秒无字节主动重连。回调按动画帧合并。
- RED：上面每一条都有用例，用假 `fetch` 返回可控的流。

### T6 游标列表

- 文件：`src/api/media/pagination.ts`（`useCursorList`）。
- 筛选一变就重置，旧请求晚到的结果丢弃；`total` 为 null 时只报已加载数。
- RED：加载更多拼接、重置后丢弃旧结果、出错后可重试。

### T7 能力表

- 文件：`src/stores/mediaCapabilities.ts`。
- 登录后加载一次，缓存 60 秒；404、`enabled=false`、网络错误、5xx 都记为原生不可用；提供 `feature('tasks')` 之类的查询。
- RED：各种响应下的状态、缓存期内不重复请求、`refresh()` 强制重读。

### T8 导航

- `TopBar.vue`：原生可用时顶栏是「首页 · 媒体 · 任务 · NSFW · 配置」，「任务」匹配 `/admin/tasks`、`/admin/rapid`；不可用时和现在一样。
- `MediaShell.vue`：按路由分两组。原生可用时，媒体组 P0 只有「榜单 / 重复清理 / 入库监控」（订阅、整理、STRM 等后面几期出现），榜单二级分段改名「已订榜单 / 发现榜单 / 默认规则」；任务组是「任务中心 / 秒传」。不可用时和现在一样。
- `router.ts` 加 `/admin/tasks`（`meta.group: 'tasks'`）；命令面板加「打开任务中心」。
- `tests/e2e/helpers.ts` 的 `authAndMock` 默认把 `**/api/media/**` 回 404，现有用例都走「原生不可用」，也不会穿透到本机后端触发登出。
- RED：`tests/unit/components/top-bar.test.ts` 和新的 MediaShell 单测覆盖两种状态；e2e 加「原生不可用时导航和现在一样」「原生可用时出现新导航」。

### T9 任务展示规则和共享组件

- 文件：`src/features/media/jobPresentation.ts`（状态 → 文案、色调、所属分区；结果条五格的取值；kind 中文名兜底表）、`features/media/components/` 下的 `JobStatus`、`ResultStrip`、`UnknownOutcome`、`RevisionConflict`、`LoadMore`、`ErrorDetail`。202 回执提示用现有 `useToast`，带「查看任务」链接。
- RED：`jobPresentation` 全部状态和没见过的状态；结果条在 `unknown_operations > 0`、`skipped`、Emby `sent` 时的文案。

### T10 任务中心数据层

- 文件：`src/features/tasks/{api.ts,store.ts,types.ts}`。
- 接口：`/task-center`、`/task-center/{engine}`、`/jobs`（created / queue / delayed / history）、`/jobs/{id}`、`/jobs/{id}/events`、取消 / 重试 / 恢复 / 改优先级、`/jobs/cleanup-zombies`、`/health`、`PATCH /queue`、`/deliveries` 列表 / 详情 / 重试、`/config`。
- store：分区（需要处理、按引擎的进行中、排队、延后、历史）；收事件按 revision 合并，`job.finished` 后补读详情，`queue.updated` 刷新健康信息；秒传和去重收到 `/ws` 事件后防抖重读该引擎第一页；`resync` 时全部重读。
- RED：分区归类、旧 revision 被丢弃、`job.finished` 触发补读、`resync` 重读、跨引擎动作带 `expected_version`。

### T11 任务中心页面

- 文件：`src/features/tasks/TaskCenterPage.vue` 和 `components/`（调度条、需要处理、进行中三道、排队、历史、详情抽屉、投递记录）。
- 页面结构按设计 6.1；原生不可用时整页显示原因，不报错。
- e2e：夹具渲染各区；取消请求带 `Idempotency-Key` 和 `expected_revision`；写请求中断后显示「结果未确认」，重试的键和第一次相同；事件流推来 `job.updated` 后任务换到对应分区。

### T12 任务中心·设置

- 文件：`src/features/tasks/components/TaskSettings.vue`。
- 字段：`worker_concurrency`、`retry_max_attempts`、`retry_delays_seconds`、`jobs.default_timeout_seconds`、`jobs.timeout_seconds_by_kind`、`pan115` 下的请求间隔、倍数和转存等待。
- 保存：只提交改过的字段。409 `REVISION_CONFLICT` 时重读配置；服务端没动过这些字段就用新 revision 和新键自动重提，动过就显示冲突、保留草稿。
- RED：只提交改过的字段、冲突时自动重提和显示冲突两条分支。

### T13 首页「媒体后端」卡片

- `ServiceCard` 加 `media` 类型；原生可用时读 `/api/media/health`，显示 `backend_ready`、队列和调度是否暂停、待核实数、调度器上次运行时间，点击进任务中心。MediaHelp 卡片不动。
- RED：dashboard store 在可用、不可用、503 三种情况下的状态。

### T14 夹具和 e2e

- 夹具放 `tests/fixtures/media/*.ts`，类型标注为生成的 schema 类型；`tsconfig.json` 的 `include` 加上 `tests/fixtures/**/*`，这样 `vue-tsc` 会检查夹具。
- e2e：`tests/e2e/tasks.spec.ts`、`tests/e2e/nav-native.spec.ts`；手机项目跑一遍任务中心。

### T15 验证和交付

- `pnpm typecheck`、`pnpm lint`、`pnpm test:unit`（新文件加进 `vitest.config.ts` 的覆盖率白名单，阈值不降）、`pnpm build`、`pnpm test:e2e`。
- 截图：夹具造出已配置状态，桌面和手机各截一张，拼对比图自查。
- 对真后端联调（等 B1、B2）：按设计第 8 节的命令，后端 18051、前端 5183。
- 推分支，开草稿 PR，写明「等后端 B1、B2，暂不合并」；等 CI 跑完汇报。不合并。

## 补齐 P0 设计缺口（12-05 追加）

12-05 对照设计逐条核对，下面这些属于 P0、前端自己能做，但上一轮没做。仍是一个任务一个提交、先 RED 后 GREEN。

- T16 重导合同、重生成类型：在 Codex 工作树只读导出到 `/tmp`，`MEDIA_CONTRACT=… pnpm gen:media-types`，修类型错误。导不出来就跳过并写原因。
- T17 排队序号用后端的 `queue_position`，没有时退回列表位置。
- T18 时间和耗时：相对时间悬停看绝对时间；耗时分「执行」（`active_duration_ms`）和「总计」（`wall_duration_ms`）。
- T19 取消前确认：媒体任务写明「已经保存的文件不会删掉」；秒传、去重各写各的。
- T20 202 回执提示：`created=false` 写「已有任务在跑，已关联」，带「查看任务」；任务中心支持 `?job=` 打开详情。
- T21 刷新后的待核对写请求：启动时恢复，页头提示「有 N 个操作结果未确认」，能原样重发或标记已核对；敏感请求只能去核对。只列上次页面留下的，本页新出的仍由各自的提示处理。
- T22 部分完成：详情里分别列出已完成和失败的步骤；没有步骤时写明后端没给逐项明细。
- T23 秒传、去重失败任务的重试入口：放进「需要处理」，72 小时窗口和媒体任务一致。
- T24 首页媒体后端卡：第二行显示调度器上次运行时间；卡片每 60 秒刷新一次。
- T25 进行中小圆点：顶栏「任务」按 `/health` 的 `job_counts` 或秒传在跑点亮；任务组页头的「任务中心」标签在秒传页也亮。
- T26 429 倒计时：`ApiError` 带上 `Retry-After`；被限流的动作按钮倒计时，到点才能再点。
- T27 对临时库后端联调：Codex 工作树后端起在 18051、前端 5183，按设计第 8 节；只读运行，不改 Codex 工作树。

## 进度

单测命令都是 `cd $WT/frontend && PATH=/tmp/snh-pnpm-shim:$PATH pnpm exec vitest run <文件>`，下面只写文件和结果。「导入失败」指 RED 时被测模块还不存在。

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
| T0 | e91a2050 | 基线全量 159 个文件 1804 通过 | — |
| T1 | 61f9e575 | `scripts/media-contract.test.ts` 导入失败 | 6 通过 |
| T2 | d135151e | `api/client.test.ts` 1 失败 14 通过 | 15 通过 |
| T3 | db0ba9fa | `api/media-request.test.ts` 导入失败 | 10 通过 |
| T4 | 06aa8364 | `api/media-errors.test.ts` 导入失败 | 连同 client、request 36 通过 |
| T5 | 5827107a | `api/media-events.test.ts` 导入失败；`media-sse.test.ts` 没跑出 RED（见下） | events 10、sse 8；`tests/unit/api` 66 通过 |
| T6 | 215ef4fb | `api/media-pagination.test.ts` 导入失败 | 6 通过 |
| T7 | 6ea298ea | `stores/mediaCapabilities.test.ts` 导入失败 | 6 通过 |
| T8 | b325e471 | `media/media-nav.test.ts` 导入失败；`components/top-bar.test.ts` 2 失败 | media + components 93 通过；全量 168 个文件 1873 通过 |
| T9 | a3d51102 | `job-presentation.test.ts`、`shared-components.test.ts` 导入失败 | 10、9 通过 |
| T10 | 16f3883e | `tasks/store.test.ts` 导入失败；`media-sse.test.ts`（`peek`）1 失败 | store 19、sse 9 通过 |
| T11 | dc962c2c、2ed1fa3e | `task-view`、`board-components`、`history-deliveries`、`task-center-page` 导入失败；store 新用例 1 失败；`media-nav` / `media-shell` 2 失败；`top-bar-nav` 1 失败 | tasks 目录 46、history 6、page 7、media 56、components 60；全量 176 个文件 1956 通过 |
| T12 | 5b4af741 | `task-settings` 导入失败、新用例 1 失败；`task-settings-form` 导入失败，之后 6 个全失败（reactive 代理不能 `structuredClone`） | 7、6 通过；media + tasks 128 通过 |
| T13 | 51faad3a | `dashboard/media-backend-card` 导入失败，之后 1 失败；`page-ready` 1 失败 | 6 通过；dashboard 20 通过 |
| T14 | b9449de8 | — | e2e：tasks + nav-native 9 通过，全量 92 通过 |
| T15 | 770babcc、3a97ca50 | 截图自查后补的用例：`job-drawer` 2 失败；`board-components` / `shared-components` / `task-view` 3 失败；`history-deliveries` 去掉类名绑定后 1 失败（变异检查） | 10、28、6 通过 |

T15 收尾（12-05）：`pnpm lint`、`pnpm typecheck` rc=0；`vitest run --coverage` 180 个文件 1985 通过，覆盖率语句 84.29%、分支 75.16%、函数 85.51%、行 86.2%（阈值 60）；`pnpm build` 通过；e2e 用 4183 端口临时配置、`VITE_BACKEND_URL=http://127.0.0.1:9`，chromium + mobile-chrome 92 通过（另 2 个是截图临时用例，已删）。

12-05 普通合并 main（#323、#331、#324、#328、#329、#335、#336）：开头说的「文件不重叠」不对，`src/api/client.ts`、`tests/unit/api/client.test.ts`、`tests/e2e/mobile.spec.ts` 冲突。#323 加了和 T2 同功能的 `keepOnLeave`，两边统一用它，`detached` 去掉。T3「切路由不取消」那条用例的假 fetch 不听 abort，选项被合并丢掉也照样通过；改成听 abort 后跑出 RED（1 失败，请求被 `route-change` 取消），换成 `keepOnLeave` 后 GREEN（26 通过，含 client 测试）。

截图自查（桌面 1440×1000、手机 390×844，各页加拼图）改了五处，在 3a97ca50：抽屉显示阶段和进度；没有事件时写「还没有事件」；设置页吸底保存条加玻璃底；投递「结果未知」改琥珀色；秒传、去重卡改用和媒体卡同一种状态标签。左上角 logo 破图是假后端没有图片接口，不是问题。

没按 TDD 走的地方：
- `sse.ts` 解析器、`revision.ts`、TopBar / MediaShell 的接线先写了实现再跑测试，没有 RED。
- `until()` 的测试和实现同一步写；`kindOptions` 没有直接测试。
- `media-system.test.ts` 是给已有代码补的刻画测试。
- 3a97ca50 里的纯样式改动（保存条底色、琥珀色）没有单测，靠截图核对。
- 覆盖率白名单加了新文件，CI 门禁覆盖的范围变大（计划里写了，阈值没降）。

后端缺口（联调前要后端确认或补）：
- 列表视图（`view=created/queue/delayed`）不带 `progress`，调度台卡片的进度只能等事件推送或补读详情。
- `/task-center` 的秒传项没有文件名，卡片标题只能写「夸克转存」这类来源网盘。
- `/jobs` 没有关键词参数，历史表的关键词筛选没做（设计 6.1 写了要有）。
- 12-05 只读核对 Codex 工作树（仍未提交）：`tests/integration/media_workflows/test_frontend_p0_contract.py` 已覆盖 B1（不带游标的首连从当前末尾开始）、B2（`jobs`、`subscriptions`、`deliveries`、`task-center`、`health` 的 `data.event_cursor` 在读列表之前取）、B5、B6（`state=queued,failed` 逗号分隔，未知状态和空值回 422）、B7、B10。后端提交并重导合同后：重生成类型，「需要处理」和「进行中」各合成一次请求；无游标时按 `created_at` 丢弃旧事件的退路比的是服务端时间和本机时钟（留了 5 秒余量），时钟差超过 5 秒会误丢新事件；B2 之后列表都带游标，这条路不会再走到，可以删掉。
