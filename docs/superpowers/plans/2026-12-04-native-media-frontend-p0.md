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

### T2 ApiClient 加 `detached`

- RED：`tests/unit/api/client.test.ts` 加用例，`abortInflight()` 取消普通请求、不取消带 `detached: true` 的请求。
- 实现：`RequestOptions.detached`，带它的请求不登记到 `inflight`。

### T3 写请求层

- 文件：`src/api/media/idempotency.ts`、`src/api/media/request.ts`。
- 意图对象：创建时生成幂等键；发送失败于网络错误、超时、取消时记为「结果未知」，重发用同一个键；请求体一变就换新键。写请求统一带 `detached: true`、30 秒超时。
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

## 进度

（每完成一个任务在这里记一行：任务、提交、RED 和 GREEN 的命令与结果。）
