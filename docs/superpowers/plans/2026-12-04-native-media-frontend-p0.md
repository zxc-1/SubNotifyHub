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

- B2：列表响应带 `data.event_cursor`（整数，读列表之前的最大 event_id）。拿不到时退回：不带游标连接，丢弃 `created_at` 早于连接时刻的事件，控制台警告一次。B1 落地后这条退路自然无害。（12-05 联调确认 B1、B2 都有了，退路在 c435cbf0 去掉。）
- B6：先按单值实现，「需要处理」发三次请求；后端支持逗号分隔后改成一次。（12-05 联调确认已支持，0f09c996 合成一次。）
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
| T16 | cdab23df | `task-view` 1 失败（秒传卡标题用 `display_name`） | features、api、stores、components 163 个文件 1965 通过 |
| T17 | d8e6c38b | `board-components` 1、`store` 1 失败 | tasks 目录 79 通过 |
| T18 | c1f6a1b7 | tasks 目录 4 个文件 6 失败 | 84 通过 |
| T19 | e839a660 | tasks 目录 3 个文件 4 失败 | 87 通过 |
| T20 | 80642346 | `receipt` 导入失败；`task-center-page` 2、`job-drawer` 1 失败 | receipt 3、page 9；tasks + media 15 个文件 149 通过 |
| T21 | 13ebb773 | `pending-writes-bar` 导入失败 | 连同 media-request 14 通过；挂进外壳后 auth、crawler 三个外壳测试 128 通过；media + api + tasks 24 个文件 230 通过 |
| T22 | d1717ea9 | `job-drawer` 2 失败 | 15 通过 |
| T23 | 36b175e3 | tasks 目录 3 个文件 3 失败 | 94 通过 |
| T24 | 1e040adf | `media-backend-card` 3 失败 | dashboard 23 通过 |
| T25 | 20b58ae9 | 没先跑 RED（见下）；变异检查：拿掉 TopBar、MediaShell 的接线后 `top-bar-nav`、`media-shell` 2 失败 | 还原后 15 通过；media + components 130 通过 |
| T26 | b53b0d98 | 分三轮：`media-errors` 2 失败、`media-cooldown` 导入失败；store、任务卡、设置表单 3 失败；其余 6 个组件 6 失败 | api 81；tasks + media + api 26 个文件 252 通过 |
| T27 · 合并请求 | 0f09c996 | `store` 3 失败 | tasks 102 通过 |
| T27 · 历史搜索 | 8555139d | `history-deliveries` 1 失败 | tasks 103 通过 |
| T27 · 超时键 | c80ec9e7 | `task-settings`、`task-settings-form` 2 失败 | tasks 105 通过 |
| 推送前 · e2e 断言 | 8352d8b4 | 全量 e2e 1 失败（夹具有执行中任务，「任务」多了读屏文字） | nav-native 3、全量 98 通过 |
| T27 · 去掉退路 | c435cbf0 | `media-events` 1 失败（本机时钟快 10 秒时丢了刚发生的事件） | api + tasks + media 26 个文件 255 通过 |
| 真实任务 · 回执提示 | cb1e2138 | `receipt` 3 失败；夹具里的重试回执改成后端真实的 `created=false` 后，`pending-writes-bar`、`job-drawer`、`task-center-page` 3 失败 | tasks + media 17 个文件 176 通过 |
| 真实任务 · 排队序号 | 4ab7f892 | `board-components` 1 失败 | tasks 105 通过 |
| 真实任务 · 误判延后 | c2c25042 | `store` 1 失败 | 26 通过 |
| 真实任务 · 暂停时的排队 | 2e4364b5 | `store` 4 失败（3 个是调度台多了一个列表请求）；`board-components`、`task-center-page` 2 失败 | tasks 109 通过 |
| 真实任务 · 调度条、历史表刷新 | e75d2bfa | `store` 3 失败 | tasks 112 通过 |
| 真实任务 · 抽屉跟着结束 | 3c07b1a1 | `job-drawer` 2 失败 | tasks 114 通过 |
| 真实任务 · 执行中上限 | 8f0631be | 4 个文件 5 失败 | tasks 118 通过 |
| 真实任务 · 受理格颜色 | 17be5a2c | `job-presentation` 1 失败 | tasks + media 190 通过 |
| 真实任务 · 未开始 | 5eb8f518 | `job-presentation` 1 失败 | 191 通过 |
| 真实任务 · 事件状态中文 | 109adaff | `job-drawer` 1 失败 | 192 通过 |
| 真实任务 · 步骤状态 | d5f7c173 | `job-presentation` 2、`job-drawer` 2 失败 | tasks + media 195 通过 |
| 对后端取值 · 来源 | e528553f | `task-view`、`history-deliveries` 各 1 失败 | 197 通过 |
| 对后端取值 · 单位、投递分项、任务类型 | bdb1394d | `job-presentation` 2、`task-view` 1 失败 | 199 通过 |

T15 收尾（12-05）：`pnpm lint`、`pnpm typecheck` rc=0；`vitest run --coverage` 180 个文件 1985 通过，覆盖率语句 84.29%、分支 75.16%、函数 85.51%、行 86.2%（阈值 60）；`pnpm build` 通过；e2e 用 4183 端口临时配置、`VITE_BACKEND_URL=http://127.0.0.1:9`，chromium + mobile-chrome 92 通过（另 2 个是截图临时用例，已删）。

12-05 普通合并 main（#323、#331、#324、#328、#329、#335、#336）：开头说的「文件不重叠」不对，`src/api/client.ts`、`tests/unit/api/client.test.ts`、`tests/e2e/mobile.spec.ts` 冲突。#323 加了和 T2 同功能的 `keepOnLeave`，两边统一用它，`detached` 去掉。T3「切路由不取消」那条用例的假 fetch 不听 abort，选项被合并丢掉也照样通过；改成听 abort 后跑出 RED（1 失败，请求被 `route-change` 取消），换成 `keepOnLeave` 后 GREEN（26 通过，含 client 测试）。

截图自查（桌面 1440×1000、手机 390×844，各页加拼图）改了五处，在 3a97ca50：抽屉显示阶段和进度；没有事件时写「还没有事件」；设置页吸底保存条加玻璃底；投递「结果未知」改琥珀色；秒传、去重卡改用和媒体卡同一种状态标签。左上角 logo 破图是假后端没有图片接口，不是问题。

T27 联调（12-05）：后端是 Codex 工作树的未提交代码，起在 18051、用临时库；前端从本工作树起 Vite 在 5183。没往 Codex 工作树写东西（按文件修改时间核对过，期间改动的文件都是 Codex 线程自己在改）。
- 接口：登录和首次强制改密、能力表、`/health`、`/config`、`/task-center/{rapid,dedup}`、`/jobs` 四个视图、多状态和未知状态 422、`q`、`/deliveries`、`PATCH /queue`（暂停、同键重放、旧 revision 回 409、恢复）、`cleanup-zombies`、事件流。列表都带 `event_cursor`（B2）；库里有 15 条事件时 `after_event_id=0` 能全部读到，不带游标一条也不重放（B1）。
- 界面（Playwright 脚本，不进 CI）：首页卡片、调度台、暂停和恢复领取、清理确认、历史搜索、投递记录、设置都正常，没有 4xx、5xx 和页面报错；只剩离开首页、整页跳转时浏览器自己取消的请求。
- 造不出真实任务：维护任务不选目标时运行回 422，临时库里也没有网盘账号。任务卡、详情、取消、重试的流程这一轮只有夹具验证（第二轮用假 Emby 造出来了，见下）。
- 联调发现并修了：B6 已可用，调度台列表请求从 9 个减到 4 个（0f09c996）；`/jobs` 有了 `q`，历史表加搜索（8555139d）；设置里 `kind.mode` 形式的超时键显示成英文（c80ec9e7）；设计第 8 节的命令里列表变量要写 JSON（334e93d5）；无游标退路去掉（c435cbf0）。

12-05 推送前全量验证（c435cbf0）：`pnpm lint`、`pnpm typecheck` rc=0；`vitest run --coverage` 187 个文件 2117 通过，覆盖率语句 85.32%、分支 76.68%、函数 87.23%、行 87.17%；`pnpm build` 通过；e2e 用 4183 端口临时配置、`VITE_BACKEND_URL=http://127.0.0.1:9`，98 通过。

真实任务联调（12-05 第二轮）：后端还是 Codex 工作树（起服务时 HEAD 是 908233ad），临时库，18051。假 Emby 是 `/tmp` 里的本机脚本，监听 18093，能切成正常、慢、失败、核实对不上四种。前端 Vite 5183，浏览器只放行本机请求。同时执行设成 1。造的任务是 MediaHelp 导入预览（不连外部）和维护任务「刷新海报」（连假 Emby）。没往 Codex 工作树写东西：期间新出的文件都是后端线程跑门禁、合并 main 留下的（`.mypy_cache`、`.hypothesis`、`__pycache__`、`artifacts/junit-*`），联调后端带 `PYTHONDONTWRITEBYTECODE=1`，数据都在临时目录。
- 走了一遍：暂停领取时新建任务、改优先级、取消排队中的任务、恢复领取、执行中、失败、重试成功、取消执行中的任务、核实对不上进待人工确认、取消待人工确认的任务。
- 先查出 10 个前端问题，一个问题一个提交，都先 RED 后 GREEN（上表「真实任务」前 10 行，原因写在各自的提交说明里）。最要紧的两个：暂停领取时排队区是空的（`view=queue` 只给此刻能领取的），这些任务没法取消、没法改优先级；详情抽屉里的任务完成或取消后一直写「排队中」「取消中」（任务移出调度台，等不到更大的 revision）。
- 修完用脚本复验 16 项全部通过：暂停时排队区列出 3 个任务并写明已暂停；新建的不进延后；改完优先级序号是 1、2、3；取消、重试的提示是「已取消」「已重新排队」；取消后调度条排队数 3 → 2，历史表出现已取消；执行中写「1 / 1」；失败的「受理」格标红；重试成功后 0.5 秒内抽屉写完成，事件时间线到「任务结束：完成」；取消执行中的任务 20.2 秒后抽屉写已取消；操作事件写「已发出」「结果待核实」；待人工确认的任务能取消完。没有 4xx、5xx 和页面报错；两条 `ERR_ABORTED` 是抽屉连着重读两次，前一次被后一次取消（`superseded`），不是失败。
- 和设计不一样的地方：设计 6.1 写排队显示 `queue_position`，改成按显示顺序标序号（4ab7f892）；202 回执的 `created` 只对新建任务有意义（cb1e2138）。设计文档这两处已同步改。
- 推送前全量验证（109adaff）：`pnpm lint`、`pnpm typecheck` rc=0；`pnpm test:unit -- --coverage` 187 个文件 2135 通过，覆盖率语句 85.42%、分支 77.3%、函数 87.17%、行 87.3%；e2e 默认配置（4173 端口空着）、`VITE_BACKEND_URL=http://127.0.0.1:9`，98 通过。推上去以后 CI（ac2133fc）全绿。
- 接着拿后端代码逐个对前端的取值表（合同里这些字段都是 `string`，类型检查查不出），又查出 3 处，都先 RED 后 GREEN：步骤状态是后端自己的一套（做完是 `confirmed`），真实后端上完成的导入预览详情写着「legacy_preview confirmed」，部分完成时做完的步骤会被归进「没完成」（d5f7c173，修完在真后端上写「完成」）；任务来源 TG 是 `tg` 不是 `telegram`，历史表选「TG Bot」永远是空的，Rex、热榜、系统也没有（e528553f）；进度单位 `requests` / `pages`、投递分项 `rejected_before_send`、任务类型 `playback.rotate` 缺中文（bdb1394d）。任务状态、事件类型、事件级别、操作回执状态对得上。
- 再次全量验证（bdb1394d）：`pnpm lint`、`pnpm typecheck` rc=0；`pnpm test:unit -- --coverage` 187 个文件 2142 通过，覆盖率语句 85.45%、分支 77.3%、函数 87.28%、行 87.33%；e2e 98 通过。

没按 TDD 走的地方：
- `sse.ts` 解析器、`revision.ts`、TopBar / MediaShell 的接线先写了实现再跑测试，没有 RED。
- `until()` 的测试和实现同一步写；`kindOptions` 没有直接测试。
- `media-system.test.ts` 是给已有代码补的刻画测试。
- 3a97ca50 里的纯样式改动（保存条底色、琥珀色）没有单测，靠截图核对。
- 覆盖率白名单加了新文件，CI 门禁覆盖的范围变大（计划里写了，阈值没降）。
- T25：`media-job-activity` 等测试先写了，但没先跑 RED 就写了实现；事后用变异检查补证（表里那行）。
- T25（20b58ae9）之后没跑全量 e2e，到推送前全量验证才发现 `nav-native` 的断言没跟上（8352d8b4 修）。

后端缺口（12-05 联调后的状态）：
- 列表视图不带 `progress`：已补。Codex 工作树的 `stores/jobs.py` 给每个列表项填了 `progress`，调度台卡片本来就按它显示，前端不用改；临时库没有任务，还没见过真实数据。
- `/task-center` 的秒传项没有文件名：已补。后端加了 `display_name`（G2），T16 用上了。
- `/jobs` 没有关键词参数：已补。后端加了 `q`，8555139d 用上了。
- B1、B2、B6 都已在联调里确认（见上）。合同按 Codex 工作树的未提交代码重导过两次（SHA-256 2b6a655e → 735c7399，第二次只多了 `q`）。后端提交后再导一次，比对文件头的 SHA-256，不一样就重生成类型。
- 不在 P0：等待人工确认的任务里，`analysis_ref` 和「去整理页确认」要等 P3 的整理页。

后端缺口（12-05 真实任务联调查出，前端改不了，交给后端线程）：
1. 失败的维护任务 `error` 是 null，原因只在 `result.failed[].code`（例如 `UPSTREAM_ERROR`）里，「需要处理」的卡片只能写「失败」。
2. 任务结束以后 `steps[]` 还是 `running`（成功、失败、取消都这样），详情里的步骤一直写「进行中」。
3. `progress.phase` 和步骤的 `key` 是内部标识（`maintenance:<job_id>:<hash>`、`maintenance_targets`），没有给人看的名字。
4. MediaHelp 导入预览的 `task_name` 都是「旧数据导入预览」，几个并排时分不出是哪个旧实例。
5. 给人看的英文：`services/media_workflows/stores/jobs.py` 第 45～50 行的 `_ERROR_DEFAULTS`（例如 `OPERATION_OUTCOME_UNKNOWN` 的 "A dispatched operation must be reconciled"）、第 834 行重试事件的 "New execution attempt queued"。
6. 建议：`/health` 直接给同时执行上限。现在 `worker.active` 是 worker 循环数，比同时执行数多一个（留给取消、核实），前端只好另读 `/config`（8f0631be）。12-06 已改：后端 #344 加了 `worker.capacity`（`runner.max_execution`），调度条改读它，不再另读 `/config`。
7. 取消待人工确认的任务时核实又失败，任务退回待人工确认，`cancel_requested_at` 还留着、复核完会取消；但 JobView 不带这个标记，界面没法告诉用户「已请求取消」。
8. 没有计数的步骤和阶段也报 `processed=0`（`total` 为空，`checkpoint_in` 的默认值），完成的导入预览详情写「已处理 0」「完成 0」，看着像什么都没做；没有计数时应该给 null。
