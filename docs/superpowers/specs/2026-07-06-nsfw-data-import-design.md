# NSFW 数据导入向导设计

## 背景

用户已有历史 NSFW 数据，主要位于本机 OneDrive 的 `av` 数据目录，例如：

`$HOME/Library/CloudStorage/OneDrive-默认目录/av`

数据包括旧版 `nsfw.db` 与多份 CSV。当前仓库已有离线迁移脚本 `tools/migrate_nsfw_sqlite_v2.py`，但它只适合命令行一次性迁移旧 SQLite 到新版 `public.db`，不支持前端 UI 导入，也不支持 CSV。用户期望在前端 UI 中直接导入已有数据；导入语义是：空库可首次导入，已有数据时自动增量导入，重复导入同一份文件应尽量幂等。

## 已验证数据事实

只读检查发现 `av` 目录中存在以下主要文件：

| 文件 | 大小 | 行数 | 来源分布 | 字段情况 |
| --- | ---: | ---: | --- | --- |
| `nsfw.db` | 215 MB | 415505 | `sehuatang=307236`, `x1080x=108269` | 旧 `nsfw` 表字段完整 |
| `sehuatang-307236.csv` | 146 MB | 307236 | `sehuatang=307236` | 字段完整 |
| `x1080x-108269.csv` | 52 MB | 108269 | `x1080x=108269` | 字段完整 |
| `色花堂_312499_2026-06-04.csv` | 150 MB | 312499 | `sehuatang=312499` | 缺 `sub_type`，字段顺序不同 |
| `X1080X_111071_2026-06-04.csv` | 54 MB | 111071 | `x1080x=111071` | 缺 `sub_type`，字段顺序不同 |

关键约束：

- `nsfw.db` 表名为 `nsfw`。
- `nsfw.db` 字段：`tid, number, title, publish_date, magnet, preview_images, detail_url, size, section, category, website, create_time, update_time, sub_type, emby`。
- 新 CSV 缺 `sub_type`，但其它核心字段存在。
- 所有已检查文件中 `title`、`magnet`、`website` 均无空值。
- `detail_url` 无重复组。
- `source + tid` 无重复组。
- `source + magnet` 有重复组；现有脚本已允许这种重复，只应统计提示，不应阻断导入。
- 当前本地目标库 `data/crawler/public.db` 已有 `423570` 条文章，来源分布为 `sehuatang=312499`、`x1080x=111071`，看起来已包含最新两份 CSV 的数据；因此同一文件再次导入时应主要进入 `skip_rows`，而不是把几十万行无条件记作 `update_rows`。

## 现有代码依据

相关入口：

- 迁移脚本：`tools/migrate_nsfw_sqlite_v2.py`
- SQLite DDL：`crawler/db/ddl_sqlite.sql`
- Crawler SQLite runtime：`crawler/db/sqlite.py`
- Article identity：`crawler/pipeline/article_identity.py`
- Runtime item upsert：`crawler/pipeline/item_upsert.py`
- NSFW BFF：`admin/routes_crawler_api.py`
- 前端 API：`frontend/src/features/crawler/api.ts`
- 海报墙：`frontend/src/features/crawler/WallPage.vue`
- Store 刷新路径：`frontend/src/features/crawler/store.ts`
- 通用 Modal：`frontend/src/components/Modal.vue`
- 可参考配置导入 UI：`frontend/src/features/config/ConfigPage.vue`

新版数据落点：

- `public.article`：海报/种子主体数据。
- `public.article_meta`：旧字段外的扩展 raw 元信息。
- `public.article_flags`：`emby`、收藏、隐藏、手动状态。
- `crawler.db` 中的任务、运行记录、投递队列不属于本导入功能的写入范围。

## 目标

1. 在前端 NSFW 海报墙提供“导入数据”入口。
2. 支持上传 `nsfw.db` 与 CSV。
3. 支持空库首次导入。
4. 支持已有数据时自动增量导入。
5. 重复导入同一份数据应幂等：相同或较旧记录进入 `skip_rows` / `stale_rows`，不污染 `updated_at`。
6. 导入前提供 preview 统计，导入前可确认。
7. preview 上传一次文件，返回导入会话；apply 使用同一导入会话，不二次上传大文件。
8. 导入 apply 前生成一致性 `public.db` 备份并校验备份可读。
9. 业务代码只直接写 `public.article`、`public.article_meta`、`public.article_flags`，不碰任务、运行、投递队列；`public.article_fts` 由现有 trigger 维护，属于预期副作用。
10. 解析规则兼容旧 CSV 与新 CSV。
11. 实现前按 TDD 写 RED 测试，先看失败再实现。

## 非目标

- 不做覆盖式清库导入。
- 不做 OneDrive 服务端 OAuth 或云端 API 集成。
- 不在后端任意扫描用户目录。
- 不导入 `actor-mapping.xml`。
- 不在本功能内处理封面图片本地缓存预热。
- 不改变现有 NSFW 抓取任务配置与投递队列语义。
- MVP 不支持一次选择多文件聚合导入；用户可连续导入多份 CSV。

## 导入模式决策

MVP 不提供“首次 / 增量 / 覆盖”手动模式选择。用户只选择文件，系统根据目标库现状自动判定：

- 目标库没有匹配记录：按首次导入插入。
- 目标库已有匹配记录：按增量 merge，不清空、不回滚已有有效数据。
- 目标库已有同一批数据：重复导入应主要得到 `skip_rows`，并保持 `updated_at` 不变。
- 目标库已有更新数据、导入文件较旧：导入行进入 `stale_rows` 或 `skip_rows`，不把旧值写回。
- 任一 identity 命中不同 article：进入 `conflict_rows`，默认阻断 apply。

这个决策覆盖“第一次导入，不是增量”的使用场景：空库时自然全量插入；有数据时自然增量，不需要用户提前判断库状态。

## 用户体验设计

### 入口

在 `frontend/src/features/crawler/WallPage.vue` 顶部操作区加入“导入数据”按钮：

`任务 / 刷新 / 导入数据 / 设置`

入口实现约束：

- 使用 `button.btn.btn-secondary[type=button]`，建议 `id="btnImportData"` 或 `data-test="crawler-import-open"`。
- `aria-label="导入 NSFW 数据"`。
- 图标按现有命名约定使用 `Icon name="export"`，或先新增更清晰的 upload/download 图标后再替换。
- 海报墙是 MVP 唯一入口；任务页后续可复用同一个 modal。

### Modal 组件

新增 `frontend/src/features/crawler/components/CrawlerImportModal.vue`。

组件必须复用 `frontend/src/components/Modal.vue`，避免重复实现焦点管理、Escape/backdrop、滚动锁和 dialog 语义：

```vue
<Modal
  :open="open"
  id="crawlerImportModal"
  feature="crawler"
  title="导入数据"
  :dismissible="state !== 'submitting' && state !== 'polling'"
  @close="handleClose"
/>
```

`Modal.vue` 的 `open` 是必填 prop、`close` 事件走 `emit('close')`（已核实 `frontend/src/components/Modal.vue:16,76`）。`CrawlerImportModal` 自身 props 为 `{ open: boolean }`、emit `close`、`imported` 与 `busy-change`，与 crawler 现有 `CrawlerSettingsModal`/`TasksModal` 约定一致；`busy-change` 用于让父级 `WallPage.vue` 注册/解除路由离开保护。`submitting`/`polling` 期间 `dismissible=false`，Escape/backdrop/关闭按钮均不生效。

可访问性要求：

- 文件 input 必须有可见 label。
- 预检/导入状态区使用 `aria-live="polite"`。
- 阻断错误区使用 `role="alert"` 或等价语义。
- `submitting`/`polling` 期间禁止重复确认；关闭按钮、Escape、backdrop 不可关闭。

### Modal 状态机

apply 不再是同步长请求，而是「建后台 job -> 轮询进度 -> 终态」。`applying` 拆成 `submitting`（提交 apply、拿 `job_id`）与 `polling`（轮询 job 进度，展示进度条）。

| 状态 | 可执行动作 | 关闭行为 | 主要 UI |
| --- | --- | --- | --- |
| `idle` | 选择文件 | 可关闭 | 文件选择、格式说明 |
| `previewing` | 可取消预检并 abort 请求 | 可关闭但会 abort preview | “预检中…”、禁用确认 |
| `previewReady` | 确认导入、重新选择文件 | 可关闭 | 展示 insert/update/skip/stale/conflict/warnings |
| `previewBlocked` | 重新选择文件 | 可关闭 | 展示 errors，确认按钮禁用 |
| `previewError` | 重试 preview、重新选择文件 | 可关闭 | 展示请求/解析错误 |
| `submitting` | 无，等待建 job | 不可关闭 | “提交中…”、确认 loading |
| `polling` | 无，等待 job 终态 | 不可关闭 | 进度条：展示 `phase`（等待/读取/备份/写入）+ `progress_rows/total_rows` |
| `done` | 继续导入下一份、关闭 | 可关闭 | 展示结果，父页面强制刷新 |
| `applyError` | 按错误类型展示重试或重新预检 | 可关闭 | 保留可重试错误的 preview/import_id；会话丢失类错误只允许重新选择文件 |

轮询约束：

- `polling` 通过 `setInterval` 定时打 `GET /import/jobs/{job_id}`（参照 `frontend/src/features/dedup/store.ts` 的 `setInterval` 扫描轮询模式）。
- job 状态 `queued` 或 `phase=null` 时显示“已提交，等待导入 worker…”，`total_rows=null` 时进度条使用 indeterminate，不计算百分比。
- job 状态 `succeeded` -> `done`；`failed` -> `applyError`；组件卸载或进入终态必须 `clearInterval`。
- 轮询错误分层处理：`IMPORT_JOB_NOT_FOUND` 是终态错误，停止轮询并提示重新上传预检；`401` 先停止轮询、退出 busy，再沿用 `ApiClient` 未授权处理跳转登录，不能再被本页 `onBeforeRouteLeave` 拦截；由组件卸载/主动取消触发的 `AbortError` 静默；单次 `NetworkError` / `TimeoutError` / `ApiError.status >= 500` 不直接进入 `applyError`，保留 `polling` 并显示“轮询暂时失败，正在重试”。连续传输失败阈值固定为 5 次：第 1-4 次保持 `polling`，第 5 次进入可恢复 `applyError`；任意一次成功 `jobStatus` 响应必须清零连续失败计数。`IMPORT_JOB_NOT_FOUND`、401、非 401 的 4xx 业务错误不计入连续失败计数，按业务错误立即处理。
- 单容器单进程重启会丢 job/session 内存状态；轮询命中 `IMPORT_JOB_NOT_FOUND` 时进入 `applyError` 并提示重新上传预检。导入是文件型 staging + 单事务 commit：重启若发生在 commit 前则业务表未改动，发生在 commit 后则已原子落盘，均无半写；MVP 不承诺跨重启复用原 `import_id`。
- `applyError` 动作按错误类型区分：普通 job failed、备份失败、commit rollback、连续传输失败达到阈值时，可保留 preview + `import_id` 并提供“重试导入”；`IMPORT_JOB_NOT_FOUND`、`IMPORT_PREVIEW_EXPIRED`、session lost / auth lost 不提供“重试导入”，主动作改为“重新选择文件 / 重新预检”。

状态转换：

```text
idle -> previewing -> previewReady -> submitting -> polling -> done
                   -> previewBlocked
                   -> previewError
previewReady -> idle              # 用户重新选择文件
previewBlocked -> idle            # 用户重新选择文件
submitting -> applyError          # 建 job 失败
polling -> applyError -> submitting | idle   # job 失败可重试
```

文件变更必须清空旧 preview、旧错误、旧 `import_id` 和旧 `job_id`。

### 活跃导入导航保护（MVP 采用阻止离开）

MVP 不做全局 import manager；活跃导入只在海报墙 modal 内可见。因此 `submitting` / `polling` 期间必须阻止 SPA 路由切换，避免 `frontend/src/main.ts` 的 `router.beforeEach(() => api.abortInflight('route-change'))` 中断 apply 请求或让后台 job 变成 orphan。

- `CrawlerImportModal.vue` 在进入/离开 `submitting` / `polling` 时 emit `busy-change`；`WallPage.vue` 持有 `isImportBusy = state === 'submitting' || state === 'polling'`，并注册 `onBeforeRouteLeave`；busy 且目标不是认证跳转时返回 `false` 或等价取消导航，并提示“导入进行中，完成后再离开”。
- route leave guard 必须放行强制认证跳转：`to.path === '/login'`、`to.meta.public === true` 或 auth store 已登出时，不得阻止导航；放行前必须停止轮询/清 busy，避免用户卡在已登出但不能去登录页的状态。401 由 `ApiClient` 触发登录跳转时，modal 必须先 emit `busy-change(false)` 或父级先清 `isImportBusy`，再放行 `/login`，不能出现“未授权 -> 想跳登录 -> guard 因 busy 拦截”的死锁。
- 顶部导航和页面内 `/admin/crawler/tasks` 链接无需隐藏，但点击时必须被 route leave guard 拦截；不能只依赖 `Modal.dismissible=false`。
- `submitting` 期间阻止离开可保证 `POST /import/apply` 不因 route-change abort 而丢失 `job_id`；`polling` 期间阻止离开可保证 job 终态成功后仍能清理 poster cache 并 `store.loadPosters(true)`。
- 浏览器刷新/关闭使用 `beforeunload` 做最佳努力提示；若用户强制关闭，后端仍按单事务语义完成或回滚，前端重进后不承诺恢复该 job，需要重新上传预检。

### 完成后刷新

导入成功后由 `WallPage.vue` 处理 `imported` 事件，并调用强制刷新路径：

```ts
await store.loadPosters(true)
```

`loadPosters(refresh=true)` 走 `api.posters.refresh()`（`store.ts:159` 已确认签名），而非普通 `loadPosters()` 的 `api.posters.list()`。导入成功后还必须清理 `/admin/crawler/api/posters` 的 GET 缓存（例如在 crawler API 封装暴露 `posters.clearCache()` 并调用 `ApiClient.clearCache('/admin/crawler/api/posters')`），避免后续普通 `loadPosters()` 在 5 分钟 TTL 内回退到旧列表。

### 单文件与多文件

MVP 一次导入一个文件。完成页提供“继续导入下一份”按钮，便于用户连续导入 `色花堂_*.csv` 与 `X1080X_*.csv`。

## API 与响应合同

路由放在 `admin/routes_crawler_api.py`，前缀沿用 `/admin/crawler/api`。

所有响应使用项目级 envelope；以下示例均为 `data` 内部结构。三个 import endpoint 都必须沿用现有 crawler API 鉴权：函数级加 `_user: str = Depends(get_admin_user)`，或等价 router-level admin dependency；BFF 测试必须覆盖未登录请求。

### 类型约定

```ts
interface ImportIssue {
  row?: number
  code: string
  message: string
  field?: string
  source?: string
  tid?: string | number
}

interface ImportPreview {
  import_id: string
  file_name: string
  file_type: 'sqlite' | 'csv'
  file_size: number
  file_sha256: string
  expires_at: string
  source_rows: number
  valid_rows: number
  invalid_rows: number
  insert_rows: number
  update_rows: number
  skip_rows: number
  stale_rows: number
  conflict_rows: number
  duplicate_identity_rows: number
  duplicate_source_magnet_groups: number
  current_article_rows: number
  sources: Record<string, number>
  warnings: ImportIssue[]
  errors: ImportIssue[]
  truncated_errors: boolean
}

interface ImportApplyResult {
  applied: true
  import_id: string
  source_rows: number
  insert_rows: number
  update_rows: number
  skip_rows: number
  stale_rows: number
  conflict_rows: number
  invalid_rows: number
  duplicate_identity_rows: number
  backup_id: string
  backup_name: string
  sources: Record<string, number>
  warnings: ImportIssue[]
}

interface ImportJob {
  job_id: string
  import_id: string
  // status 表示 job 生命周期；queued/running 为非终态，succeeded/failed 为终态。
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  // phase 只在 status=running 时表达当前执行阶段；queued 时为 null，终态时为 done/failed。
  // reading: 流式读取 + 规范化 + 写 staging + 冲突检测（占耗时大头，行进度来源）
  // backup: 一致性备份 + 校验（committing 前）
  // committing: 单事务从 staging upsert 到 public.article/meta/flags（原子，短）
  phase: 'reading' | 'backup' | 'committing' | 'done' | 'failed' | null
  progress_rows: number
  total_rows: number | null          // reading 早期未知总数时为 null，前端展示不确定进度
  started_at: string | null
  finished_at: string | null
  result: ImportApplyResult | null   // status=succeeded 时非空
  error: ImportIssue | null          // status=failed 时非空
}
```

### `POST /admin/crawler/api/import/preview`

请求：`multipart/form-data`

- `file`: 上传文件，必填。

前端 API 必须（详见「前端 API 合同」节，此处为要点）：

- 走 `XMLHttpRequest` 而非 `ApiClient.post`：`ApiClient` 基于 `fetch`，无上传进度事件，无法为 150-215MB 上传提供进度条。
- 手动构造 `FormData`，`form.append('file', file, file.name)`，不手动设置 `Content-Type`（浏览器自动带 boundary）。
- 监听 `xhr.upload.onprogress` 驱动上传进度条。
- 设置导入专用长超时 `IMPORT_TIMEOUT_MS = 15 * 60 * 1000`，并暴露 abort 能力供 `previewing` 取消。
- 不能在 feature 层裸写不受控 XHR；应在 `ApiClient` 增加受控上传 helper（例如 `uploadFormWithProgress`），复用 base URL、动态 headers、CSRF、401 处理、HTTP 错误解析，只额外暴露 upload progress。
- 该 helper 内部使用 `XMLHttpRequest`：`xhr.withCredentials = true`（same-origin 携带 admin 会话 cookie）、`Accept: application/json`，继承 `ApiClient` 的 `headers()` 动态注入（包括 `X-CSRF-Token`）。
- 手动解析项目 envelope `{ success, data, error }`：成功取 `data`；HTTP/envelope 错误抛 `ApiError`，timeout 抛 `TimeoutError`，abort 抛 `AbortError`，network 抛 `NetworkError`，与 `ApiClient` 语义一致。

响应示例：

```json
{
  "import_id": "imp_20260706_153000_abcd1234",
  "file_name": "色花堂_312499_2026-06-04.csv",
  "file_type": "csv",
  "file_size": 157360000,
  "file_sha256": "sha256-hex",
  "expires_at": "2026-07-06T16:30:00Z",
  "source_rows": 312499,
  "valid_rows": 312499,
  "invalid_rows": 0,
  "insert_rows": 0,
  "update_rows": 0,
  "skip_rows": 312499,
  "stale_rows": 0,
  "conflict_rows": 0,
  "duplicate_identity_rows": 0,
  "duplicate_source_magnet_groups": 3211,
  "current_article_rows": 423570,
  "sources": {"sehuatang": 312499},
  "warnings": [
    {"code": "missing_optional_column", "field": "sub_type", "message": "CSV 缺少 sub_type，将按空值处理且不会覆盖已有值"}
  ],
  "errors": [],
  "truncated_errors": false
}
```

`preview` 写入受控临时导入会话，但不写业务表。

### `POST /admin/crawler/api/import/apply`

请求：`application/json`

```json
{
  "import_id": "imp_20260706_153000_abcd1234",
  "confirm": true
}
```

说明：

- `confirm` 必须为 `true`。
- `apply` 使用 preview 阶段保留的服务端临时文件，不要求浏览器二次上传大文件。
- `apply` 内部重新解析同一临时文件并重新计算匹配，不信任前端传回的 preview 统计。
- `apply` 必须校验 `import_id` 未过期、文件 hash 未变化、导入会话未被使用。
- `apply` **不同步执行导入**：它在后台 import worker 上排队一个 job，立即返回 `job_id`，导入过程由前端轮询 `GET /import/jobs/{job_id}` 观察进度。40 万行导入 + 一致性备份耗时以分钟计，同步请求会因缺少进度反馈且被 Docker 前置 nginx/网关掐断而失败，因此 apply 采用后台 job 模型。

`apply` 立即返回完整 `ImportJob`（job 已排队，尚未执行）：

```json
{
  "job_id": "job_20260706_153000_abcd1234",
  "import_id": "imp_20260706_153000_abcd1234",
  "status": "queued",
  "phase": null,
  "progress_rows": 0,
  "total_rows": null,
  "started_at": null,
  "finished_at": null,
  "result": null,
  "error": null
}
```

### `GET /admin/crawler/api/import/jobs/{job_id}`

前端按固定间隔（建议 1.5s，与 dedup 前端 `setInterval` 轮询习惯一致）轮询此端点，直到 `status` 进入终态（`succeeded` / `failed`）。

响应 `data` 结构（`ImportJob`）：

```json
{
  "job_id": "job_20260706_153000_abcd1234",
  "import_id": "imp_20260706_153000_abcd1234",
  "status": "running",
  "phase": "reading",
  "progress_rows": 158000,
  "total_rows": 312499,
  "started_at": "2026-07-06T15:30:02Z",
  "finished_at": null,
  "result": null,
  "error": null
}
```

- `status`: `queued` | `running` | `succeeded` | `failed`。这是 job 生命周期真相；前端终止轮询只看 `status in {'succeeded','failed'}`。
- `phase`: `reading`（读取源文件、规范化、写 staging、冲突检测）| `backup`（一致性备份 + 校验）| `committing`（单事务从 staging upsert 到业务表）| `done` | `failed` | `null`。这是运行阶段展示字段：`queued` 时为 `null`；`running` 时为 `reading/backup/committing`；`succeeded` 时为 `done`；`failed` 时为 `failed`。前端展示"正在读取 / 正在备份 / 正在写入"依赖 `phase`，不能把 `queued/done/failed` 当作运行阶段轮询条件。
- `progress_rows` / `total_rows`: 主要在 `reading` 阶段有意义（逐行写 staging）；总行数未知前 `total_rows` 为 `null`，前端展示不确定进度。`committing` 是单事务原子提交，耗时短，前端展示"写入中"即可。
- `succeeded` 时 `result` 为下方 `ImportApplyResult`；`failed` 时 `error` 为 `ImportIssue`，`result` 为 `null`。导入是**单事务原子提交**：`committing` 失败自动回滚，业务表不会半写，无需 `committed_rows` / resume / partial 契约。

job 成功后 `result` 结构（`ImportApplyResult`）：

```json
{
  "applied": true,
  "import_id": "imp_20260706_153000_abcd1234",
  "source_rows": 312499,
  "insert_rows": 0,
  "update_rows": 0,
  "skip_rows": 312499,
  "stale_rows": 0,
  "conflict_rows": 0,
  "invalid_rows": 0,
  "duplicate_identity_rows": 0,
  "backup_id": "bak_20260706_153500_public",
  "backup_name": "20260706-153500-public.db",
  "sources": {"sehuatang": 312499},
  "warnings": []
}
```

job 状态存于 import runtime 单例（挂 `app.state`，见"备份、一致性与并发"节）。单容器单进程部署下内存 job 状态即足够，无需跨进程一致性；代价是服务重启会丢 job 记录（风险节已覆盖）。

### 错误码

稳定错误码：

- `INVALID_IMPORT_FILE`
- `UNSUPPORTED_IMPORT_FILE_TYPE`
- `IMPORT_FILE_TOO_LARGE`
- `IMPORT_DISK_SPACE_LOW`
- `IMPORT_PREVIEW_EXPIRED`
- `IMPORT_IN_PROGRESS`
- `IMPORT_JOB_NOT_FOUND`
- `IMPORT_BACKUP_FAILED`
- `IMPORT_BACKUP_INVALID`
- `IMPORT_SCHEMA_MISMATCH`
- `IMPORT_IDENTITY_CONFLICT`
- `IMPORT_SOURCE_IDENTITY_CONFLICT`
- `IMPORT_CONFIRM_REQUIRED`
- `IMPORT_RUNTIME_NOT_READY`
- `MISSING_IMPORT_IDENTITY`
- `INVALID_IMPORT_SOURCE`
- `IMPORT_SHUTDOWN_CANCELLED`

## 服务拆分与层级边界

新增模块：

- `services/crawler/import_models.py`
  - `LegacyNsfwRow`
  - `LegacyReadResult`（`rows: Iterator[LegacyNsfwRow]`, `warnings: list[ImportIssue]`）
  - `ImportIssue`
  - `ImportPreview`
  - `ImportApplyResult`
  - `ImportSession`（含状态字段，见「会话状态机」）
  - `ImportJob`（`job_id`, `import_id`, `status`, `phase`, `progress_rows`, `total_rows`, `started_at`, `finished_at`, `result`, `error`）
- `services/crawler/import_readers.py`
  - `read_legacy_nsfw_sqlite(path, *, original_filename) -> LegacyReadResult`
  - `read_legacy_nsfw_csv(path, *, original_filename) -> LegacyReadResult`
  - reader 只负责文件级 sniff/header/schema 校验、按行流式产出 `LegacyNsfwRow`，以及文件级 warning（例如 CSV 缺 `sub_type`）；行级业务校验和阻断错误交给 mapper/service。
- `services/crawler/import_mapper.py`
  - `normalize_legacy_row`
  - `normalize_preview_images`
  - `canonicalize_import_source`
  - `extract_magnet_hash`
  - `extra_meta_fields`
  - `validate_required_fields`
  - `build_import_identity`（返回 `identity_canonical_detail_url`、`stored_detail_url`、`source_tid_candidates`、`magnet_hash`）
- `services/crawler/import_service.py`
  - `create_preview_session(request, upload_file) -> ImportPreview`
  - `submit_apply_job(request, import_id, confirm) -> ImportJob`（校验 session -> 入队后台 job -> 立即返回完整 `queued` 状态 `ImportJob`）
  - `get_import_job(request, job_id) -> ImportJob`（读内存 job store）
  - `_run_import_job(job_id)`（worker 内部执行体：`reading` 写文件型 staging -> `backup` -> `committing` 单事务 upsert -> 终态；不对外暴露）
- `services/crawler/import_runtime.py`
  - `ImportJobStore`（内存 job store，`create/get/update`，`progress` 回调；提供原子 active job gate 或配合 runtime lock 使用）
  - `ImportSessionStore`（进程内 session store；MVP 不承诺跨重启复用 `import_id`）
  - `ImportWorker`（`asyncio.Queue` 单 worker，`start()` / `stop()` / `enqueue(job_id)`，参考 `services/netdisk_rapid/worker.py`）
  - `build_crawler_import_runtime(app)`（lifespan 期构建单例，挂 `app.state.crawler_import`，`await worker.start()`）
- `frontend/src/api/client.ts`
  - 新增受控 XHR 上传 helper（例如 `uploadFormWithProgress`），复用 `ApiClient` 动态 headers、CSRF、401 和错误类型语义。

BFF 边界：

- `admin/routes_crawler_api.py` 只负责 multipart/JSON 入参、鉴权、调用 usecase、`_unwrap_uc()` 与 envelope 形状；不直接写临时文件、不直接调用 reader/mapper、不直接拼 SQL。
- 三个 import endpoint 必须显式加 admin 鉴权：`_user: str = Depends(get_admin_user)`，并纳入 `tests/contract/test_admin_auth_surface_contract.py` 覆盖。
- 领域服务 `services/crawler/import_service.py` 可以返回裸 `ImportPreview` / `ImportJob` / `ImportApplyResult` 模型，但 `CrawlerAdminUsecase` 必须保持现有 BFF usecase response 合同，不能把裸模型直接返回给 route。
- 业务入口优先挂到 `CrawlerAdminUsecase`，返回值均为 `dict[str, Any]`：
  - `import_preview(upload_file) -> dict[str, Any]`，成功为 `_resp_ok(data=jsonable_encoder(ImportPreview))`；usecase 将 `UploadFile` 交给 `import_service.create_preview_session()`，由 service 在受控临时目录中分块落盘并创建 session。
  - `import_apply(import_id, confirm) -> dict[str, Any]`，成功为 `_resp_ok(data=jsonable_encoder(ImportJob))`，入队并返回完整 job，不同步跑导入。
  - `import_job_status(job_id) -> dict[str, Any]`，成功为 `_resp_ok(data=jsonable_encoder(ImportJob))`。
  - 失败统一 `_resp_err(code, message, details=...)`，包括 `IMPORT_RUNTIME_NOT_READY`、`IMPORT_IN_PROGRESS`、`IMPORT_JOB_NOT_FOUND`。
- route 仍通过 `_uc(request)` 调用，保持现有 crawler BFF “统一走 usecase” 的约束：`_unwrap_uc()` 只解 usecase response dict，随后再用项目 envelope 输出；route 不绕过 `_unwrap_uc()` 直接拼成功/错误响应。当前 `admin/routes_crawler_api.py::_unwrap_uc()` 会丢弃 `err["details"]`，新增 import endpoint 前必须修复它保留 `error.details`，并用测试锁定 `_resp_err(..., details=...)` 的 details 能透传到最终 envelope，避免导入错误样例、冲突行号或缺列列表在 route 层丢失。
- 如果后续因框架限制必须让 route 直接处理上传流，必须先改本设计和测试合同；MVP 默认由 usecase/service 处理临时文件落盘，route 不承担文件系统副作用。
- `request.app.state.crawler_import` 缺失时，usecase 返回稳定错误 `IMPORT_RUNTIME_NOT_READY`，不能让 AttributeError 变成 500。

### 生命周期挂载

- import runtime 是单例，在 FastAPI lifespan 期构建并挂到 `app.state.crawler_import`，随应用启动 `await worker.start()`。
- 接线点按现有 `bootstrap/lifecycle_hooks.py` 模式新增明确 startup/shutdown hook，而不是在 route/usecase 中懒创建：
  - `build_bag` 增加 `crawler_import_factory` 或 runtime 字段。
  - startup hook（例如 `_init_crawler_import_runtime`）在 `core_context: wire` / `task_registry` 可用后、`services: start` 前执行。
  - shutdown hook 在 DB pools close 前停止 worker：drain 或取消未开始 job，将运行中 job 标记 failed/retryable，清理过期临时目录。
- `ImportWorker.stop()` / `_run_import_job(job_id)` 必须单独处理 `asyncio.CancelledError`，不能照抄 `services/netdisk_rapid/worker.py` 的 `except Exception` 策略：
  - cancel 时若 job 未 `succeeded`，标记 `failed`，错误码 `IMPORT_SHUTDOWN_CANCELLED`。
  - 对应 session 回到 `failed_retryable` 或 `expired`，不得置 `succeeded_used`。
  - `committing` 内不能直接依赖当前 `crawler/db/sqlite.py` 的 `_SQLiteConn.transaction()` 完成 cancel rollback：该 helper 当前只 `except Exception`，`asyncio.CancelledError` 不会进入它的 rollback 分支。实现必须二选一并先用 RED 测试锁定：要么为 import commit 写显式 `try: BEGIN IMMEDIATE ... except BaseException/CancelledError: rollback; raise` 的事务 wrapper；要么先修复共享 transaction helper 使其在 `CancelledError` 下 rollback 且不吞 cancel。无论选哪条，测试都必须证明 commit 中取消后业务表无半写。
  - `finally` 清理/保留 staging 时按 session 状态执行，且不能在 rollback 完成前删除 staging 或临时源文件，否则同进程重试会丢失输入。
- APP_ROLE 语义：按当前项目交付口径只支持单容器 `APP_ROLE=all`（`core/roles.py` 与 startup preflight 已拒绝 split role），import runtime 只要求在 `APP_ROLE=all` 初始化；不为历史 `api/worker` split 形态设计额外分支。若 runtime 因初始化失败或测试构造缺失，`apply/jobStatus` 返回 `IMPORT_RUNTIME_NOT_READY`，不返回 500。
- usecase / service 通过 `request.app.state.crawler_import` 取 worker、job store 与 session store，不自行新建 worker。

共享逻辑：

- 不直接调用 `tools/migrate_nsfw_sqlite_v2.py` 的 apply 流程，因为该脚本是替换式生成 `public.db`，不符合 UI 增量导入语义。
- 必须抽出共享 mapper/validator，让 CLI 迁移脚本和 UI 导入复用同一套纯逻辑，避免漂移。
- `tools/migrate_nsfw_sqlite_v2.py` 可保持 CLI replace-style 语义，但应调用共享 mapper/validator。
- identity 归一化优先复用或抽取 `crawler.pipeline.article_identity` 的能力；新增导入 helper 必须覆盖 raw/canonical URL、x1080x tid alias 和 magnet hash 规则，避免与 runtime 漂移。

## 文件处理与导入会话

### 文件接收

- route 接收 `UploadFile` 后只传给 `CrawlerAdminUsecase.import_preview()`；由 usecase/service 分块流式写入受控临时目录并创建 import session。新增配置 `CRAWLER_IMPORT_TMP_DIR`（或等价设置），默认值为 `Path(pool.public_db_path).parent / 'imports'`，确保 upload/staging/backup 与 `public.db` 默认位于同一持久卷；`.tmp/crawler-import` 只作为开发环境示例，不作为容器生产默认。
- 临时文件必须保留安全化后的扩展名，或在会话元数据中记录 `original_filename` 与 `file_type`。
- 限制扩展名为 `.db`, `.sqlite`, `.sqlite3`, `.csv`。
- 扩展名只作为第一层过滤；必须进行内容 sniff：
  - SQLite：检查 magic header `SQLite format 3\0`，再只读打开并检查 `nsfw` 表。
  - CSV：读取 header，校验必填列。
- MIME 不可信，不作为判定依据。

### 大小与磁盘空间

- 提供配置化上限，例如 `NSFW_IMPORT_MAX_BYTES`，默认覆盖当前真实文件量级，建议 `1GiB`。
- 不能使用低于真实数据的固定小上限。
- 写入临时文件必须分块流式复制，按 `Content-Length` 与实际写入字节双重校验。
- 超过上限立即停止、删除临时文件并返回 `IMPORT_FILE_TOO_LARGE`。
- preview/apply 前检查磁盘空间，至少预留：上传文件大小 + 当前 `public.db` 大小 + WAL 大小 + 备份/staging 余量；若 temp/staging/backup 不在同一 filesystem，必须分别检查对应挂载点。
- 空间不足返回 `IMPORT_DISK_SPACE_LOW`。

### 会话状态机

import session 的显式状态，避免"重试被判 used / 文件已清理 / 重复入队"的歧义：

```text
previewed --apply--> queued --worker--> running --commit ok--> succeeded_used
                                              \--失败--> failed_retryable
previewed / failed_retryable --超时--> expired
```

- `previewed`：`preview` 成功，返回 `import_id`、`file_sha256`、`expires_at`，保留临时文件。仅此状态与 `failed_retryable` 可发起 `apply`。
- `queued` / `running`：已入队 / worker 执行中。此状态再次 `apply` 同一 session 返回 `IMPORT_IN_PROGRESS`，不重复入队。
- `succeeded_used`：commit 成功，session 标记 used。再次 `apply` 返回稳定错误（会话已使用）。**只有 commit 成功才置 used**，失败绝不置 used。
- `failed_retryable`：job 失败（备份失败、commit rollback、worker 异常等）。**保留临时文件**，允许重试；重试复用同一临时文件与 `import_id`，但**创建新的 `job_id`**，旧 job 记录保留供查错。
- `expired`：超过 `expires_at`。清理临时文件，`apply` 返回 `IMPORT_PREVIEW_EXPIRED`。

临时文件清理规则（与状态解耦，避免误删可重试文件）：

- 仅 `succeeded_used` 与 `expired` 清理临时文件。
- `failed_retryable` 保留文件直到 `expires_at`（在此之前可重试）。
- `apply` 每次入队前重新校验 `import_id` 存在、未过期、`file_sha256` 未变化、当前 session 状态允许 apply。
- 启动时或定期清理 `CRAWLER_IMPORT_TMP_DIR` 下过期 / 已 used 的 session 目录。MVP session store 为进程内状态；服务重启后原 `import_id` 不承诺可复用，前端收到 `IMPORT_JOB_NOT_FOUND` 时提示重新上传预检。

job 记录保留规则（避免终态竞态）：

- `ImportJobStore` 不得在 job 进入 `succeeded` / `failed` 后立即删除记录；否则前端下一次轮询可能把正常终态误判为 `IMPORT_JOB_NOT_FOUND`。
- 终态 job 至少保留到 `expires_at` 或独立短 TTL（建议不短于 10 分钟，且必须覆盖前端 1-2s 轮询间隔与网络抖动）；同一进程内 `GET /import/jobs/{job_id}` 在 TTL 内必须继续返回终态 `ImportJob.result` / `ImportJob.error`。
- 只有服务重启、TTL 过期或显式清理后，未知 `job_id` 才返回 `IMPORT_JOB_NOT_FOUND`。

## 解析规则

统一行模型：

| 旧字段 | 新字段/用途 | 必填 | 空值更新策略 |
| --- | --- | --- | --- |
| `tid` | `public.article.tid` / `source_tid_candidates` | 推荐 | 空值不覆盖已有值；x1080x 需兼容 `thread_tid` 与 `thread_tid * 10000` |
| `website` | `public.article.source` | 是 | 空值阻断 |
| `title` | `public.article.title` | 是 | 空值阻断 |
| `publish_date` | `public.article.publish_date` | 否 | 空值不覆盖已有值 |
| `magnet` | `public.article.magnet` | 是 | 空值阻断 |
| `magnet` | `public.article.magnet_hash` | 否 | 空 hash 不覆盖已有 hash |
| `preview_images` | `public.article.preview_images` | 否 | 规范化后非空列表才更新 |
| `detail_url` | `stored_detail_url` + `identity_canonical_detail_url` | 推荐 | 已有非空 `public.article.detail_url` 不因 canonical 化而覆盖；缺失时才补 `stored_detail_url` |
| `size` | `public.article.size` | 否 | 空值不覆盖已有值 |
| `section` | `public.article.section` | 否 | 空值不覆盖已有值 |
| `category` | `public.article.category` | 否 | 空值不覆盖已有值 |
| `sub_type` | `public.article.sub_type` | 否 | 空值不覆盖已有值 |
| `number` | `public.article.number` | 否 | 空值不覆盖已有值 |
| `create_time` | 新插入行的 `created_at`, `first_seen_at` | 否 | 已有行不回写历史创建时间 |
| `update_time` | `incoming_version` 候选，新插入行的 `updated_at`, `last_seen_at` 候选 | 否 | 已有行仅在确需 update 且不回滚时使用 |
| `emby` | 新插入行的 `public.article_flags.emby` | 否 | 已有 flags 不覆盖 |

CSV 规则：

- 使用 `utf-8-sig` 优先读取；失败再尝试 `utf-8`、`gb18030`。
- 使用 `csv.DictReader`，按列名读取，不依赖字段顺序。
- 缺 `sub_type` 不报错，只追加 warning，且不会清空已有 `sub_type`。
- CSV 字段超大时提高 `csv.field_size_limit`，因为 `preview_images` 可能较长。

## Source canonicalization

当前历史数据使用 `sehuatang` / `x1080x`。导入后端保持 canonical source 为历史/数据库真实值：

- `sehuatang`
- `x1080x`
- `t66y`

导入 mapper 对 `website` 的后端规范化是必需项，不能只在前端过滤器里处理：

- 先 `strip().lower()`。
- 已知 alias 统一映射到 canonical：`sht -> sehuatang`、`x1080 -> x1080x`、`1080x -> x1080x`、`x1080x -> x1080x`。
- 未知 source 默认阻断，行级错误码 `INVALID_IMPORT_SOURCE`；不写入新的字面 source，也不让 `(source, tid)` 在未知命名空间里误建唯一键。未来如需支持新站点，先扩展 allowlist、identity parser 与测试。
- source 规范化必须发生在 `build_import_identity` 前，否则 `_KNOWN_TID_SOURCES` 无法稳定抽取 tid，`source + tid` 匹配也会被大小写/alias 绕开。

前端 source 策略必须集中维护映射，不再让各组件散落硬编码：

- 业务/canonical id：`sehuatang`, `x1080x`, `t66y`。
- UI label：`sehuatang -> SHT`, `x1080x -> X1080X`, `t66y -> T66Y`。
- 海报墙过滤使用 canonical id，`SHT` 选项 value 必须改为 `sehuatang`，并测试 `source='sehuatang'` 能命中。
- dashboard / stats / chart 若仍需要兼容旧 UI alias `sht`，必须通过集中 mapping 做 `sht <-> sehuatang`，不要在 `WallPage.vue`、`TasksDashboard.vue`、`AreaChart.vue`、`store.ts` 各自硬编码。
- `stats.sectionStock`、`dash.dbSource` 的默认 source 行为必须在测试里锁定为 canonical 或明确 alias；推荐统一 canonical，BFF 内部可兼容旧 alias。
- 同一个集中模块还必须导出 `sourceLabel()` / `formatSources()` 供用户可见展示使用，至少覆盖 `PosterCard.vue`、`PosterMetaList.vue`、`TasksTable.vue`，避免导入后过滤项显示 `SHT`、卡片/详情仍裸显示 `sehuatang`。

## 增量写入规则

### 计数口径

- `source_rows`：源文件物理数据行数。
- `valid_rows`：通过必填与基础格式校验的行数。
- `invalid_rows`：行级必填/格式错误数。
- `insert_rows`：目标库不存在、将插入的有效行数。
- `update_rows`：目标库存在且导入行确实会改变允许更新字段的行数。
- `skip_rows`：目标库存在，且按 merge 规则没有任何字段变化的行数。
- `stale_rows`：目标库存在，导入行较旧或不应回滚当前值的行数。
- `conflict_rows`：identity 冲突，需要人工处理或阻断的行数。
- `duplicate_identity_rows`：源文件内部同一稳定 identity 的重复行；规范化 payload 完全等价时计入 duplicate skipped，不参与业务 update；payload 不等价时同时计入 `conflict_rows` 并阻断。
- `duplicate_source_magnet_groups`：源文件内 `(source, magnet)` 重复组，仅提示不阻断。

### 行级判定顺序

每条有效导入行先匹配 identity，再构造安全 merge 结果，最后判定计数：

1. 先在源文件/staging 内按稳定 identity 去重：同一 `identity_canonical_detail_url`、同一 raw `stored_detail_url`、同一 `source + source_tid_candidates` 指向同一 identity 时，规范化 payload 完全等价的后续行计入 `duplicate_identity_rows` 并跳过业务写入；payload 不等价的重复行计入 `conflict_rows`，错误码 `IMPORT_SOURCE_IDENTITY_CONFLICT`，默认阻断 apply。
2. 命中不同 article 或唯一 identity 被其它 article 占用：`conflict_rows`。
3. 未命中任何 article：`insert_rows`。
4. 命中已有 article，但导入值经过空值保护、时间保护、flags 保护后不会改变任何字段：`skip_rows`。
5. 命中已有 article，导入行携带较旧值或只会造成回滚，且这些值被 merge 规则拒绝：`stale_rows`。
6. 命中已有 article，安全 merge 后至少一个允许字段会真实变化：`update_rows`。

禁止把“命中已有 article”直接统计为 `update_rows`。`preview` 和 `apply` 必须使用同一套判定函数；`apply` 重新解析服务端临时文件并重新计算统计，不能信任前端传回的 preview 数字。

### 默认错误策略

MVP 默认：存在阻断错误时不允许 apply。

阻断错误包括：

- 文件类型不支持。
- SQLite 文件缺少 `nsfw` 表。
- CSV/SQLite 缺少必填列。
- 任一行 `title`、`magnet`、`website` 为空。
- 任一行 `website` 规范化后不在 allowlist 中。错误码 `INVALID_IMPORT_SOURCE`。
- 任一有效行缺少稳定 identity：既无可用 `identity_canonical_detail_url`，也无可用 raw `stored_detail_url`，也无 `source + source_tid_candidates`。错误码 `MISSING_IMPORT_IDENTITY`。
- identity 冲突。
- 源文件内部同一稳定 identity 对应不等价 payload。错误码 `IMPORT_SOURCE_IDENTITY_CONFLICT`。
- 目标 DB schema 缺少关键表。
- 备份失败或备份校验失败。

`previewBlocked` 时展示 errors，禁用确认导入。

### 匹配优先级与 identity 冲突

导入 mapper 先构建规范化 identity，并明确区分“匹配用 canonical 值”和“存储/展示用原始值”：

- `identity_canonical_detail_url`：仅用于匹配和冲突检测，不直接代表要写回 `public.article.detail_url` 的值。
- `stored_detail_url` / `legacy_detail_url`：来源文件里的原始 URL，用于展示和兼容历史迁移；已有 article 的非空 `detail_url` 默认保留，不因 canonical 化而覆盖。
- `source_tid_candidates`：用于匹配的 tid 候选集合。对 x1080x 必须兼容历史放大值：`thread_tid`、`thread_tid * 10000`、导入行自带 legacy tid，以及可整除时的 `legacy_tid / 10000`。
- `magnet_hash`：仅统计/辅助字段，不作默认匹配 key。

x1080x 的 `identity_canonical_detail_url` 生成有专门约束：当来源行 `tid=thread_tid * 10000`、`detail_url` 中包含真实 `thread_tid` 时，canonical URL 必须优先使用 URL 中的真实 thread id，不能把 legacy 放大 tid 作为 `external_id` 直接传给现有 `canonical_detail_url(..., external_id=row.tid)`。同一行的 `source_tid_candidates` 仍必须同时包含真实 thread id 与放大 tid，用于兼容历史库。

**magnet_hash 不作 upsert identity（已核实的真实约束）**：已验证数据显示 `source + magnet` 存在重复组（同一 magnet 对应多条不同 article），若用 magnet_hash 作匹配 key 会把本属于不同 article 的行误合并。因此 MVP 只用 `identity_canonical_detail_url`、原始 `stored_detail_url` 回退、`source + source_tid_candidates` 作匹配 key；magnet_hash 仅用于写入 `public.article.magnet_hash` 字段与 `duplicate_source_magnet_groups` 统计。如未来确需 magnet fallback，必须限定“同 source 内 magnet_hash 唯一”前提并补冲突测试，否则不启用。

**detail_url canonical/raw 硬约束**：当前本地 `public.db` 大量 `public.article.detail_url` 来自 `tools/migrate_nsfw_sqlite_v2.py`，是 raw/legacy URL；runtime 新写入可能使用 canonical URL，同时把原始 URL 放进 meta。导入不能假设库内 `detail_url` 全是 canonical。因此：

- 导入 mapper 必须用共享 identity helper 计算 `identity_canonical_detail_url`，用于匹配 runtime 新数据。
- canonical 未命中时，必须用 `stored_detail_url` / 原始 URL 再查一次 `public.article.detail_url`，用于匹配迁移旧数据；这不是可选优化，是幂等导入必需项。
- 命中已有 article 后，已有非空 `public.article.detail_url` 不得仅因 canonical/raw 差异被更新；URL canonical backfill 不属于本 MVP。
- 新插入记录优先保存 `stored_detail_url`（原始 URL）；无原始 URL 时才保存 canonical URL。`identity_canonical_detail_url` 与 `legacy_detail_url` 只在新插入记录时写入 `article_meta.raw.article_identity`。
- 对已有 article，`article_meta.raw.article_identity` 属于派生 identity cache / backfill metadata：导入时不得因为现有 raw 缺少该 key 而回填，也不得把缺失回填计为 meta raw 语义变化。只有当已有 raw 已存在 `article_identity` 且本次发生真实允许的 identity 字段更新时，才允许随同更新；纯 identity cache backfill 必须另做显式 backfill 工具，不混入重复导入语义。

对每条有效导入行：

1. 如果 `identity_canonical_detail_url` 非空，查找 `public.article.detail_url`。
2. 如果 `stored_detail_url` 非空且不同于 canonical，查找 `public.article.detail_url` 作为 legacy 回退。
3. 如果 `source + source_tid_candidates` 可用，查找 `public.article(source, tid)`，其中 tid 候选包含 x1080x 历史 alias。
4. 如果任意两个匹配 key 命中不同 article，计入 `conflict_rows`，返回 `IMPORT_IDENTITY_CONFLICT`，默认阻断 apply。
5. 如果没有任何可用稳定 identity（canonical URL、raw `stored_detail_url`、`source + tid` 均不可用），计入 `invalid_rows`，错误码 `MISSING_IMPORT_IDENTITY`，默认阻断 apply。
6. 未命中则插入新记录。

commit 阶段必须在获得 public DB 写事务后，基于 staging 重新校验上述 identity 命中和唯一键占用；`reading` 阶段的分类只能作为 preview/预估，最终 apply result 以锁内重算为准，避免 crawler 并发写入造成竞态。

更新 identity 字段时必须先查冲突；已有非空 identity 不得被另一个 article 已占用的唯一值覆盖。

### 更新已有记录

已有记录不做无条件覆盖。所有字段 diff 必须由共享判定函数计算，preview/apply 共用同一套逻辑。

时间/版本规则：

- `incoming_version = parse(update_time) || parse(create_time) || null`。
- `existing_version = parse(public.article.updated_at)`。
- 当 `incoming_version < existing_version`：不得覆盖已有非空字段；只允许补目标为空字段。若导入行只携带会被拒绝的回滚变化，计入 `stale_rows`，且不更新 `updated_at/last_seen_at`。
- 当 `incoming_version >= existing_version` 或 incoming 无版本：允许按字段白名单更新，但仍受空值保护、identity 冲突检查、flags 保护和 detail_url raw/canonical 规则约束。
- 补空字段属于真实变化，计入 `update_rows`；被拒绝的回滚变化不触碰 `updated_at`。

字段更新规则：

- `title`、`magnet`、`source`：导入有效值与现有值不同、未被 stale 规则拒绝且通过 identity 冲突检查时可更新。
- `publish_date`、`magnet_hash`、`preview_images`、`size`、`section`、`category`、`sub_type`、`number`：默认只补缺或用导入非空有效值更新；空/缺失值不得覆盖已有非空值；较旧导入不得回滚已有非空值。
- `detail_url`：已有非空值默认不覆盖，尤其不能因 canonical/raw 差异触发 update；仅当目标为空时补 `stored_detail_url`，无原始 URL 时才补 canonical。
- `preview_images`：导入值规范化后为非空列表才更新；空/缺失保留旧值。
- `created_at` / `first_seen_at`：已有行不得回写历史值。
- `updated_at` / `last_seen_at`：仅在该行实际发生主体字段或 meta raw 语义变化时更新；`skip_rows` / `stale_rows` 不更新。

已有 `article_flags` 不覆盖：

- `emby`
- `favorite`
- `hidden`
- `manual_status`

如果已有 article 缺失 flags 行，这属于补缺不是覆盖：应使用导入行 `emby` 初始化，缺失时才默认为 `0`；已有 flags 行则不得用导入值覆盖。

### 插入新记录

新记录写入：

- `public.article`
- `public.article_meta`
- `public.article_flags`

其中 `article_flags.emby` 使用导入行的 `emby` 值，缺失时默认为 `0`。

### `article_meta.raw`

插入和更新都应 `UPSERT public.article_meta`，但必须保持幂等：

- 旧固定列不重复写入 raw；额外字段才进入 raw。
- 对已有记录，raw 使用 JSON merge，只追加/覆盖导入中非空额外字段，不删除已有 unrelated raw key。
- 对已有记录，缺失的 `raw.article_identity` 不属于导入 raw diff：不能因为当前历史库 `raw='{}'` 而给几十万行回填 identity cache；该 key 的 backfill 若需要必须是单独显式操作，并单独报告/确认影响行数。
- 对已有记录，如果 `raw.article_identity` 已存在，只有在该行还有其它允许字段真实变化，且新 identity cache 与当前主体 identity 一致时，才可随同更新；它不能作为唯一变化原因。
- 只有 merged raw 与 existing raw 语义上不同的时候，才更新 `raw` 和 `article_meta.updated_at`。
- 空 import raw `{}` 或全部为空额外字段时，对已有 meta 行必须 no-op。
- preview/apply 的 diff 判定包含 meta raw 的语义 diff，但不能把纯 `updated_at` 刷新算作 update。
- 可以复用 runtime 的 `json_patch(COALESCE(existing.raw, '{}'), COALESCE(import.raw, '{}'))` 思路，但不能无条件刷新 `updated_at`。

## 后台 job、备份、一致性与并发

### 后台 job 模型

apply 不再同步执行大导入，而是建后台 job 并立即返回完整 `ImportJob`，前端轮询 `GET /import/jobs/{job_id}` 反映进度。复用 `services/netdisk_rapid` 的现成骨架，但 import runtime 必须显式处理 session、staging 和 shutdown。

- 参考 `services/netdisk_rapid/worker.py` 的 `asyncio.Queue` 单 worker + `worker.start()` / `worker.stop()` + `enqueue_task(task_id)` 结构。
- 参考 `services/netdisk_rapid/runtime_factory.py` 在 lifespan 期构建单例 runtime、挂到 `app.state`（如 `app.state.crawler_import`）、`await worker.start()` 的挂载方式。
- job 状态存内存 job store。MVP 不承诺 job 状态跨进程/跨重启恢复；服务重启后前端轮询拿到 `IMPORT_JOB_NOT_FOUND`，提示用户重新上传预检。同一进程内终态 job 不能立即清理，必须按「job 记录保留规则」在 TTL 内继续可查。
- job 生命周期与阶段分开记录：`status` 按 `queued` → `running` → `succeeded|failed` 推进；`phase` 在 `running` 期间按 `reading`（流式规范化写入文件型 staging，`progress_rows` 递增）→ `backup`（一致性备份 + 校验）→ `committing`（单事务从 staging upsert 到业务表）推进，终态时落为 `done` 或 `failed`。
- 耗时大头在 `reading`，进度条主要来自此阶段；`backup` 和 `committing` 展示阶段文案即可。

### 导入锁

- 单 worker 只能保证执行顺序，不能保证 submit 阶段拒绝第二个 apply；import runtime 必须提供原子 apply gate（例如 `ImportRuntime.apply_lock: asyncio.Lock` 或 `ImportJobStore.try_create_job_if_no_active(...)`）。
- `submit_apply_job()` 必须在同一把 gate 内完成：检查是否存在 `queued` / `running` job；校验 session 为 `previewed` 或 `failed_retryable`；将 session 标记为 `queued`；创建 `ImportJob(status='queued')`；入队 worker；入队失败时回滚 job/session 或标记 failed。
- 已有 job 未进终态时，新的 apply 必须立即返回 `IMPORT_IN_PROGRESS`，不能排队多个 import job；新的 preview 允许只读执行。
- 导入 gate 只保证 import job 串行，不阻止 crawler runtime 并发写入；因此 commit 阶段必须在 public DB 写事务内重新校验 identity、冲突和最终 insert/update/skip/stale 统计。
- job 内部流程顺序：校验 import session -> `reading` 写文件型 staging -> `backup` 一致性备份与校验 -> `committing` 事务内重算 identity/统计并 upsert -> 标记 done/failed -> 清理临时文件与 staging。

### 一致性备份

不能直接把“复制 `public.db` + `-wal` + `-shm`”当作在线安全备份。

MVP 选择**弱恢复点策略**：备份是进入 `committing` 前的一个一致性快照，用于灾难兜底；它不是精确的 import-only rollback。因为备份完成到 import 获得写锁之间，crawler runtime 仍可能提交其它写入，人工恢复该备份可能覆盖这些并发写入。正常导入失败依赖 `committing` 单事务 rollback，不依赖人工恢复。

备份要求：

- 优先使用 SQLite Online Backup API，或在受控连接上使用等价一致快照能力。
- 备份对象是 `pool.public_db_path` 对应的 public database。
- 备份前后都不得依赖前端可见的绝对路径。
- 备份完成后必须只读校验真实备份文件，不能在当前 `SQLitePool` 的 `:memory:` main 上裸跑 PRAGMA。推荐直接把备份文件作为 main 只读打开：`sqlite3.connect("file:<backup_path>?mode=ro", uri=True)`，再执行基础校验：
  - `PRAGMA integrity_check`
  - `PRAGMA foreign_key_check`
  - 能读取 `article` 表计数
- 如果实现选择 attach 校验，则必须 schema-qualified：`ATTACH DATABASE ? AS backup`、`PRAGMA backup.integrity_check`、`PRAGMA backup.foreign_key_check`、`SELECT COUNT(*) FROM backup.article`。
- 校验失败返回 `IMPORT_BACKUP_INVALID`，不进入 `committing`。
- apply result 返回 `backup_id` / `backup_name`，不返回服务器绝对路径。
- UI/文档提示：`backup_id` 是安全快照，不是自动回滚按钮；人工恢复前应理解可能覆盖备份后的其它 runtime 写入。

### Runtime 写入策略

MVP：

- 并发 import apply 的拒绝发生在 submit 阶段的原子 apply gate，而不是依赖 worker 执行到队列后才串行；已有未终态 import job 时立即返回 `IMPORT_IN_PROGRESS`。
- 允许 crawler 读写继续运行；导入 commit 前在事务内重算，以处理竞态。
- 单容器单进程与抓取/投递共用同一 `public.db`；`phase=committing` 的单事务 `BEGIN IMMEDIATE` 会挡住其它 runtime 写入。为控制持锁时间，耗时最大的读取+规范化+初步冲突检测+预估计数放在 `phase=reading` 的文件型 staging 阶段完成（不持 public.db 写锁）。
- `phase=committing` 在获得写锁后重新计算最终分类，然后用 `INSERT ... SELECT` 从 staging 批量 upsert，成功 commit 或失败整体 rollback；不采用分批提交，以换取原子性与“失败即回滚、无半写”。
- `public.article` 的 insert/update 会触发 `public.article_fts` trigger，这是预期副作用；性能评估和测试要包含 FTS 更新成本。

### Staging（MVP 必需）

现有 `SQLitePool` 每次 acquire 都打开新连接，`TEMP TABLE` 不能跨 helper/连接可靠复用。因此 MVP 采用**文件型 staging DB**：

1. `phase=reading`：在 import session 目录创建 `staging.db`，流式读取源文件并规范化写入 staging；此阶段不持 `public.db` 写锁，逐行推进 `job.progress_rows/total_rows`。
2. 在 staging 中做源文件去重、稳定 identity 缺失校验、初步 identity conflict 检测、insert/update/skip/stale 预估统计。
3. `phase=backup`：对 `public.db` 做 online backup 并校验。
4. `phase=committing`：打开 public DB 连接，`ATTACH` staging 文件，在单个事务内重算当前库 identity 命中、冲突和最终统计，再从 staging `INSERT ... SELECT` upsert 到 `public.article/meta/flags`；成功 commit 或失败 rollback。
5. 终态后清理 staging 文件；重启时清理过期 session/staging 目录。

文件型 staging 必须定义固定 attach schema 名（例如 `import_stage`）、staging DDL 和清理规则；禁止依赖 `pool.execute/fetch` helper 保持 TEMP 表状态。

最小 staging schema（示意字段名，实际类型按 SQLite 实现）：

```sql
CREATE TABLE rows (
  row_no INTEGER PRIMARY KEY,
  source TEXT NOT NULL,
  legacy_tid TEXT,
  identity_canonical_detail_url TEXT,
  stored_detail_url TEXT,
  magnet_hash TEXT,
  incoming_version TEXT,
  normalized_body_json TEXT NOT NULL,
  meta_raw_json TEXT NOT NULL DEFAULT '{}',
  payload_fingerprint TEXT NOT NULL,
  is_valid INTEGER NOT NULL DEFAULT 1,
  issue_code TEXT
);

CREATE TABLE row_tid_candidates (
  row_no INTEGER NOT NULL,
  source TEXT NOT NULL,
  tid_candidate INTEGER NOT NULL
);

CREATE TABLE row_issues (
  row_no INTEGER,
  code TEXT NOT NULL,
  message TEXT NOT NULL,
  field TEXT
);
```

必须建立的 staging 索引：

- `idx_stage_canonical_url(identity_canonical_detail_url) WHERE identity_canonical_detail_url IS NOT NULL AND identity_canonical_detail_url <> ''`
- `idx_stage_stored_url(stored_detail_url) WHERE stored_detail_url IS NOT NULL AND stored_detail_url <> ''`
- `idx_stage_tid(source, tid_candidate)` on `row_tid_candidates`；`tid_candidate` 必须是规范化后的 INTEGER，与 `public.article.tid` 类型一致，避免大批量 join 时依赖 SQLite 隐式类型转换。
- `idx_stage_valid(is_valid)`
- `idx_stage_payload(payload_fingerprint)` 用于同源文件稳定 identity 重复行的等价性判断

commit 阶段必须在同一个 `pool.acquire()` 返回的连接内完成：`ATTACH DATABASE ? AS import_stage` -> `BEGIN IMMEDIATE` -> 用 SQL join staging 索引与 `public.article` 的 canonical/raw URL、`source+tid` 唯一 identity 重算分类 -> 批量 `INSERT ... SELECT` / `UPDATE ... FROM` 或等价 SQL -> `COMMIT` / rollback -> `DETACH import_stage`。禁止在获得 public DB 写锁后逐行 Python 查询 40 万行。commit 事务的 rollback 契约必须覆盖 `Exception` 与 `asyncio.CancelledError`；若复用 `_SQLiteConn.transaction()`，必须先修复并测试该 helper 的 cancel rollback，否则 import commit 使用自己的受控事务 wrapper。

## 前端 API 合同

在 `frontend/src/features/crawler/api.ts` 新增：

```ts
export interface ImportIssue { /* 同 API 类型约定 */ }
export interface ImportPreview { /* 同 API 类型约定 */ }
export interface ImportJob { /* 同 API 类型约定 */ }

const IMPORT_TIMEOUT_MS = 15 * 60 * 1000

imports: {
  // 大文件上传：底层走 ApiClient 受控 XHR helper，保留 CSRF/401/错误类型语义并暴露上传进度。
  preview(
    file: File,
    options?: { onProgress?: (loaded: number, total: number | null) => void; signal?: AbortSignal },
  ): Promise<ImportPreview>
  // apply 只提交 import_id + confirm，立即返回完整 ImportJob，不二次上传文件。
  apply(input: { import_id: string; confirm: true }): Promise<ImportJob>
  // 轮询 job 状态，前端用 setInterval 定时调用直到 status 进终态。
  jobStatus(jobId: string): Promise<ImportJob>
}
```

实现约束：

- `preview(file)` 底层必须使用 `ApiClient` 新增的受控 XHR 上传 helper（例如 `uploadFormWithProgress`），不能在 feature 层裸写 XHR：
  - 现有 `fetch` 无上传进度事件；XHR 只作为 helper 内部实现。
  - helper 复用 `ApiClient` 的 base URL、动态 `headers()`、`X-CSRF-Token`、`onUnauthorized`、HTTP 错误解析和 cache/inflight 约定。
  - XHR 手动构造 `FormData` 追加 `file`，不手动设置 `Content-Type`（浏览器自动带 boundary）。
  - XHR 设置 `withCredentials = true`、`Accept: application/json`，并设置长超时 `IMPORT_TIMEOUT_MS`。
  - `options.signal` 或返回的内部 abort 机制必须能取消上传；Modal close、组件卸载、重新选择文件时都要 abort 未完成 preview。
  - 错误类型保持与 `ApiClient` 一致：HTTP/envelope 错误为 `ApiError`，timeout 为 `TimeoutError`，abort 为 `AbortError`，network 为 `NetworkError`。abort 是用户取消时的正常路径，不进入 `previewError`。
- `apply(...)` 是短请求（仅入队），可走现有 `api.post` JSON body `{ import_id, confirm: true }`，返回完整 queued `ImportJob`，无需长 timeout。
- `jobStatus(jobId)` 走 `api.get`，前端用 `setInterval`（参考 `frontend/src/features/dedup/store.ts` 的 `_scanPoll` 轮询模式）每 1-2s 拉取一次，`status` 进终态或组件卸载即 `clearInterval`。
- `jobStatus` 单次传输错误不等于 job 失败：`NetworkError` / `TimeoutError` / 5xx 保持 polling 并重试；`IMPORT_JOB_NOT_FOUND` 才按重启/过期进入 `applyError`。
- 所有方法返回值是已 unwrap 的 `data`，不是完整 envelope。
- 字段命名保持后端 snake_case，避免 camelCase/snake_case 混用。
- 导入成功后必须清理 poster GET cache，再调用或配合 `store.loadPosters(true)`，避免后续普通 `loadPosters()` 命中旧缓存。

## 前端改动范围

- `frontend/src/api/client.ts`
  - 增加受控 XHR upload helper，复用动态 headers/CSRF/401/错误类型语义，支持 upload progress、timeout、AbortSignal。
- `frontend/src/features/crawler/api.ts`
  - 增加 import 相关类型与 `imports.preview/apply/jobStatus`。
  - 增加 `posters.clearCache()` 或等价方法清理 `/admin/crawler/api/posters` GET cache。
  - 集中维护 source canonical/alias 映射，避免 `sht`/`sehuatang` 散落硬编码。
- `frontend/src/features/crawler/WallPage.vue`
  - 增加导入按钮和 modal 状态。
  - 导入成功后清理 poster cache 并调用 `store.loadPosters(true)`。
  - `submitting` / `polling` 期间注册 route leave guard，阻止普通导航导致 apply/job 轮询 orphan；401/auth 跳转必须先清 busy 再放行 `/login`。
  - SHT filter value 改为 canonical `sehuatang`，或通过集中 mapping 转换。
- `frontend/src/features/crawler/components/CrawlerImportModal.vue`
  - 新增导入向导组件。
  - 使用通用 `Modal`。
  - `done`、`failed`、`IMPORT_JOB_NOT_FOUND`、关闭、组件卸载均停止轮询；previewing 关闭/卸载 abort 上传。
- `frontend/src/features/crawler/store.ts`
  - 如需要，暴露强制刷新或复用现有 `loadPosters(true)`；确保刷新后不会回退到旧 GET cache。
  - 明确 `dash.dbSource` / `sectionStock` 的 source alias 策略。
- `frontend/src/features/crawler/components/TasksDashboard.vue`、`frontend/src/features/crawler/charts/AreaChart.vue`
  - 如仍使用 `sht`，改为集中 source mapping，或切换到 canonical `sehuatang`。
- `frontend/src/features/crawler/components/PosterCard.vue`、`frontend/src/features/crawler/components/PosterMetaList.vue`、`frontend/src/features/crawler/components/TasksTable.vue`
  - 用户可见 source 展示改用集中 `sourceLabel()` / `formatSources()`，不裸渲染 raw source；`PosterCard` 的可访问名称/`aria-label` 若包含来源，也必须使用同一 label，避免视觉文本已改但 screen reader 仍读 raw `sehuatang`。
- `frontend/src/features/crawler/crawler.css` 或 scoped style
  - 仅新增 modal 内统计布局样式，不重构现有样式。

## 后端改动范围

- `admin/routes_crawler_api.py`
  - 新增 import preview/apply/job-status 路由。
  - 三个路由必须加 `_user: str = Depends(get_admin_user)` 或等价 router-level admin dependency。
  - 路由保持 BFF 薄层，业务经 `_uc(request)`。
- `services/crawler/usecases.py`
  - 增加 `import_preview` / `import_apply` / `import_job_status` usecase 方法。
  - 缺 import runtime 时返回 `IMPORT_RUNTIME_NOT_READY`。
- `services/crawler/import_models.py`
- `services/crawler/import_readers.py`
- `services/crawler/import_mapper.py`
- `services/crawler/import_service.py`
- `services/crawler/import_job_models.py`（`ImportJob`、`ImportJobStatus`、`ImportJobPhase`）
- `services/crawler/import_worker.py`（`asyncio.Queue` 单 worker + 内存 job store）
- `services/crawler/import_runtime.py`（构建并挂载 `app.state.crawler_import` 单例 runtime、session store、文件型 staging 目录管理）
- `bootstrap/lifecycle_hooks.py` 或当前实际 lifespan 接线点：
  - startup 构建 import runtime 并 `await worker.start()`。
  - shutdown 在 DB pools close 前停止 worker、标记运行中 job、清理过期 import session/staging。
- `tools/migrate_nsfw_sqlite_v2.py`
  - 保留 CLI 语义；如抽共享 mapper，迁移脚本应改用共享逻辑。

不修改：

- `crawler/db/ddl_sqlite.sql`，现有 schema 已满足；但必须承认 `article_fts` trigger 是导入 article 时的预期副作用。
- `crawler.db` 任务/队列表结构。

## 验证计划

### 后端 RED 测试

先写并确认失败：

- `tests/unit/crawler/test_nsfw_import_readers.py`
  - SQLite reader 能读取旧 `nsfw` 表。
  - CSV reader 支持字段乱序。
  - CSV 缺 `sub_type` 返回 `LegacyReadResult.warnings` warning 而非失败，且 `rows` 仍可流式迭代。
  - 扩展名伪造或 header 不匹配返回 `INVALID_IMPORT_FILE`。
- `tests/unit/crawler/test_nsfw_import_mapper.py`
  - CSV 缺 `sub_type` 不清空已有 `sub_type`。
  - 缺 `preview_images` / `number` 不清空已有值。
  - `website` 先 `strip().lower()` 再按 alias 归一化：`SHT/sht -> sehuatang`、`X1080X/x1080/1080x -> x1080x`；未知 source 返回 `INVALID_IMPORT_SOURCE`。
  - mapper 拆分 `identity_canonical_detail_url` 与 `stored_detail_url`。
  - raw/legacy URL 重复导入命中已有记录并保持 `stored_detail_url` 不变。
  - x1080x `thread_tid` 与 `thread_tid * 10000` 两种输入都生成可匹配的 `source_tid_candidates`。
  - x1080x 输入 `tid=10406690000` 且 `detail_url` 含 `tid=1040669` 时，`identity_canonical_detail_url` 必须使用 `1040669`，不能生成放大 tid URL；`source_tid_candidates` 同时包含 `1040669` 和 `10406690000`。
  - 缺 `tid` 且缺可用 `detail_url` 的行返回 `MISSING_IMPORT_IDENTITY`。
- `tests/unit/crawler/test_nsfw_import_service.py`
  - 空库 preview 全部为 insert。
  - 已导入相同 CSV 再导入主要为 skip，不改 `article.updated_at` / `article_meta.updated_at`。
  - existing article/meta 为当前历史库形态 `raw='{}'` 时，导入同一 legacy 行即使可推导 `article_identity` 也仍为 `skip_rows`，不回填 raw、不改 `article_meta.updated_at`。
  - 当前库较新，导入旧 `nsfw.db` 不回滚主体字段/时间字段；只补空字段时才 update。
  - 已有 raw `detail_url` 与导入 canonical identity 命中时，`detail_url` 不被 canonical 覆盖。
  - x1080x existing `tid=thread_tid*10000`、import `tid=thread_tid` 或反向输入都命中同一 article，不 insert、不 conflict。
  - `detail_url` 与 `source+tid` 分别命中不同 article 时 preview 阻断。
  - 源文件内重复 `detail_url`、重复 x1080x alias tid、重复 `source+tid` 且 payload 不等价时计入 `IMPORT_SOURCE_IDENTITY_CONFLICT` 并阻断；payload 等价时计入 `duplicate_identity_rows`，不触发 update。
  - apply 更新主体字段但保留已有 flags；已有 flags 不覆盖。
  - existing article 缺 flags 行且 import `emby=1` 时，补建 flags 且 `emby=1`。
  - apply 插入新记录并写入新 flags/meta。
  - apply 对已有 article merge raw，旧 raw key 保留；raw 无语义变化时不更新 `article_meta.updated_at`。
  - commit 阶段锁内重算：staging 后、commit 前另一连接插入相同 identity 时，不重复插入且最终统计正确。
  - `article_fts` 由 trigger 正常维护：导入 insert/update 后 FTS 可查或一致性检查通过。
- `tests/unit/crawler/test_nsfw_import_job.py`
  - apply 入队后台 job 并立即返回完整 queued `ImportJob`，字段包含 `phase/progress_rows/total_rows/result/error`。
  - job 生命周期推进 `status: queued -> running -> succeeded`，且 running 期间 `phase: reading -> backup -> committing`，成功终态 `phase=done`；失败终态 `status=failed, phase=failed`。
  - 文件型 staging 可跨连接 attach 读取；测试覆盖不能依赖 TEMP 表跨连接存在；staging DDL 包含 `rows`、`row_tid_candidates`、`row_issues` 与必要索引，commit 不逐行 Python 查询。
  - `backup` 阶段生成一致性备份并通过只读备份文件的 integrity/foreign_key check；备份失败、缺 `article` 表、FK 异常或校验失败时 job failed，不进入 `committing`，不能因裸 `:memory:` main PRAGMA 误判通过。
  - `committing` 单事务失败整体 rollback：业务表无半写，job failed，session 未标 used，可在同进程内重试。
  - 原子 apply gate：两个不同 `import_id` 并发 apply 恰好一个返回 queued job、另一个返回 `IMPORT_IN_PROGRESS`；同一 `import_id` 双击/并发 apply 不创建两个 `job_id`。
  - 单 worker 串行执行，但 queue 内不允许堆积多个 active/pending import job。
  - job 进入 `succeeded` / `failed` 后不会立即从 `ImportJobStore` 删除；同一进程内终态后再次 `jobStatus(job_id)` 仍返回 `result/error`，直到 TTL 过期或显式清理。
  - shutdown/cancel during `reading` / `backup` / `committing`：显式处理 `asyncio.CancelledError`，job failed，session `failed_retryable` 或 `expired`，commit 中取消必须 rollback、业务表无半写；测试必须覆盖当前 `_SQLiteConn.transaction()` 只捕获 `Exception` 的事实，验证 import commit 采用的 wrapper 或修复后的 helper 能在 cancel 时 rollback。
  - 大文件超过上限、磁盘空间不足、过期 import_id、已使用 import_id 均返回稳定错误。
  - 缺 runtime 返回 `IMPORT_RUNTIME_NOT_READY`。
  - 模拟服务重启后 job/session 丢失：`jobStatus` 返回 `IMPORT_JOB_NOT_FOUND`，原 `import_id` 不承诺可重试，需重新上传预检。
- `tests/integration/test_admin_crawler_api_import.py`
  - BFF preview 接收 multipart。
  - preview/apply/jobStatus 未登录请求返回项目既有未授权形态；auth surface contract 覆盖新增路由。
  - `CrawlerAdminUsecase.import_*` 返回 `_resp_ok/_resp_err` dict，经 route `_unwrap_uc()` 后输出项目 envelope；`IMPORT_RUNTIME_NOT_READY` 等错误不变成 500，也不返回裸模型导致 `INVALID_RESPONSE`；`_resp_err(details=...)` 中的缺列、冲突样例、行号必须透传到最终 envelope。
  - `_unwrap_uc()` 必须保留 `error.details` 到最终 envelope；测试先覆盖当前丢 details 的行为为 RED，再修 route helper。
  - BFF apply 要求 `confirm=true`，返回完整 queued `ImportJob` 而非同步结果。
  - BFF apply 使用 `import_id` 而不是二次上传文件。
  - `GET /import/jobs/{job_id}` 返回 `ImportJob`：running 时带 phase/progress，succeeded 时带 `result`，failed 时带 `error`。
  - 未知 `job_id` 返回 `IMPORT_JOB_NOT_FOUND`。
  - 错误文件返回项目 envelope。

推荐命令：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_nsfw_import_readers.py tests/unit/crawler/test_nsfw_import_mapper.py tests/unit/crawler/test_nsfw_import_service.py tests/unit/crawler/test_nsfw_import_job.py tests/integration/test_admin_crawler_api_import.py tests/contract/test_admin_auth_surface_contract.py
```

### 前端 RED 测试

先写并确认失败：

- `frontend/tests/unit/api/client-upload.test.ts`
  - `uploadFormWithProgress` 走 XHR、发送 `FormData`、不手动设置 `Content-Type`。
  - 自动带动态 headers：`X-CSRF-Token`、`Accept: application/json`、`withCredentials=true`。
  - HTTP 401 触发与 `ApiClient` 一致的 unauthorized 处理。
  - timeout / abort / network / envelope error 分别映射到现有错误类。
- `frontend/tests/unit/features/crawler/api.test.ts`
  - `imports.preview(file, { onProgress, signal })` 调用受控 upload helper，包含 `file`，使用 `IMPORT_TIMEOUT_MS`。
  - `preview` abort 后抛 `AbortError`，调用方可识别为取消。
  - `imports.apply({ import_id, confirm: true })` 走 `api.post` JSON body，返回完整 queued `ImportJob`。
  - `imports.jobStatus(jobId)` 走 `api.get`，返回 `ImportJob`。
  - 导入成功路径会清理 `/admin/crawler/api/posters` GET cache，或调用封装的 `posters.clearCache()`。
- `frontend/tests/unit/features/crawler/crawler-import-modal.test.ts`
  - `idle` 文件选择后进入 `previewing`。
  - preview 成功进入 `previewReady` 并展示 insert/update/skip/stale/conflict/warnings。
  - preview 返回 errors 进入 `previewBlocked`，确认按钮禁用。
  - previewing 时 close / Escape / backdrop / component unmount 会 abort 上传；abort 不进入 `previewError`。
  - 确认导入后进入 `submitting` 拿完整 `job_id`，再进入 `polling` 展示 `phase` 与 `progress_rows/total_rows`。
  - queued / `phase=null` 时展示“等待导入 worker”类文案，`total_rows=null` 时进度条为 indeterminate，不渲染 `null` 或计算百分比。
  - `submitting` / `polling` 期间关闭/Escape/backdrop 不生效，确认按钮 loading。
  - job 终态 `succeeded` 进入 `done` 并展示 `result` 统计；`failed` 进入 `applyError` 展示 `error`。
  - 轮询命中 401 时停止轮询、emit `busy-change(false)`，并交给 `ApiClient` 未授权处理跳转登录；父页面 route guard 不得阻止 `/login`。
  - 轮询单次 `NetworkError` / `TimeoutError` / 5xx 保持 `polling` 并继续重试，显示可见重试提示；连续第 5 次传输失败才进入可恢复 `applyError`，任意一次成功响应会清零连续失败计数；`IMPORT_JOB_NOT_FOUND` 才立即停止轮询并进入 `applyError`。
  - `done`、`failed`、`IMPORT_JOB_NOT_FOUND`、关闭、组件卸载均 `clearInterval`，fake timers 推进后不再调用 `jobStatus`。
  - 轮询命中 `IMPORT_JOB_NOT_FOUND`（重启丢状态）进入 `applyError`，提示重新上传预检，不显示“重试导入”主动作。
  - apply 失败保留 preview，可在同进程同 session 未过期时重试。
  - 重新选择文件会清空旧 preview、旧 `import_id` 和旧 `job_id`。
- `frontend/tests/unit/features/crawler/wall-page.test.ts`
  - 显示“导入数据”按钮。
  - 点击按钮打开 modal。
  - modal 成功后清理 poster cache 并调用 `store.loadPosters(true)`。
  - 先缓存旧 `posters.list()`，导入成功后再普通 `loadPosters()` 不回退旧列表。
  - `submitting` / `polling` 期间 route leave guard 阻止普通离开海报墙，避免 `api.abortInflight('route-change')` 造成 orphan job；`done/applyError/idle` 允许离开；401/auth 登出跳转 `/login` 必须放行且不会残留 busy。
  - SHT 筛选能命中 `source='sehuatang'`。
- `frontend/tests/unit/features/crawler/source-mapping.test.ts`
  - `sht <-> sehuatang` 集中 mapping 行为稳定。
  - `dash.dbSource` / `sectionStock` 默认 source 策略按设计锁定。
  - `sourceLabel()` / `formatSources()` 覆盖 `PosterCard`、`PosterMetaList`、`TasksTable` 的用户可见来源展示；若 `PosterCard` 的 `aria-label` 拼接来源，也断言它使用 label 后的来源。
- `frontend/tests/e2e/crawler.spec.ts`
  - mock preview/apply/jobStatus，断言请求路径和 method。
  - preview 请求是 multipart，带 CSRF/Accept，不手动设置 Content-Type。
  - apply 发生在点击“确认导入”之后，且返回完整 queued job。
  - apply 后前端轮询 `GET /import/jobs/{job_id}`，job 从 `running` 到 `succeeded` 期间展示进度。
  - `submitting` / `polling` 期间尝试点击顶部导航或任务页链接被阻止，并显示“导入进行中”提示。
  - preview 返回 errors 时不会发起 apply。
  - job `succeeded` 后停止轮询、清理缓存、触发 `store.loadPosters(true)` 强制刷新并更新列表。
  - 连续导入两份 CSV 的 UX 可完成。

## 实施计划概览

1. RED：后端 reader/mapper 测试（含 source alias/unknown source、raw/canonical URL、x1080x tid alias 与 canonical URL、缺 identity）。
2. GREEN：实现共享 reader/mapper/identity helper。
3. RED：后端 preview service 测试（统计、源文件内稳定 identity 重复、stale merge、raw/meta/flags 语义、`article_identity` 不回填）。
4. GREEN：实现 preview session、文件 sniff、大小/空间校验、统计口径。
5. RED：后端 apply 核心测试（文件型 staging DDL/索引、commit 锁内重算、一致性备份只读校验、identity conflict、raw/flags 保留、FTS 副作用）。
6. GREEN：实现上述 apply 核心逻辑（可同步调用，便于隔离测试）。
7. RED：后端 import job worker/runtime/lifespan 测试（完整 ImportJob、phase、progress、原子 apply gate、runtime missing、CancelledError shutdown、job not found）。
8. GREEN：实现 import job runtime（参照 `services/netdisk_rapid` 的 worker + task_store），apply 入队返回 job，`jobStatus` 读内存状态。
9. RED：BFF 测试（auth、preview multipart、usecase response dict/_unwrap_uc、apply 返回完整 job、jobs/{job_id} 轮询端点、confirm=true 校验、envelope 错误）。
10. GREEN：接入 `CrawlerAdminUsecase` 与 routes（preview / apply / jobs）和 lifecycle hooks。
11. RED：前端 ApiClient upload helper 单测（CSRF/401/进度/abort/错误类型）。
12. GREEN：实现受控 XHR upload helper。
13. RED：前端 crawler API 单测（preview options/signal、apply完整 job、jobStatus、poster cache clear）。
14. GREEN：实现 `imports.preview/apply/jobStatus` 与 poster cache 清理。
15. RED：`CrawlerImportModal` 状态机测试（含 abort、submitting/polling、queued 文案、非终态传输错误重试、轮询 stop、job not found 重新上传提示）。
16. GREEN：实现 modal（复用 `Modal.vue` + setInterval 轮询）。
17. RED：`WallPage` 导入入口/缓存清理/`loadPosters(true)` 强制刷新/活跃导入 route guard/source mapping 展示测试。
18. GREEN：接入海报墙并集中 source mapping / sourceLabel 展示。
19. 跑后端定向 pytest、前端定向 unit/e2e、`ruff check` 相关文件。
20. 清理 import 临时目录、Python/pytest/Vite 缓存。

## 风险与缓解

- 大文件上传耗时：preview 通过 ApiClient 受控 XHR helper 上传并显示上传进度；apply 立即建后台 job 返回完整 `ImportJob`，前端轮询进度，不用同步长请求硬扛。
- XHR 绕过 fetch 风险：不在 feature 层裸写 XHR，统一通过 ApiClient helper 复用 CSRF、动态 headers、401 和错误类型。
- SPA 导航导致 orphan job：MVP 在 `submitting` / `polling` 期间阻止 route leave，避免 route-change abort apply 或卸载轮询后后台 job 成功但不清缓存；浏览器强制关闭只做 beforeunload 最佳努力。
- 轮询传输抖动：单次 `NetworkError` / `TimeoutError` / 5xx 不代表 job 失败，前端继续轮询并提示重试；只有业务终态错误或连续失败阈值才进入可恢复错误态。
- CSV 体积大：解析器必须流式读取，不能一次性读完整文件到内存。
- 误覆盖用户状态：更新已有记录时不覆盖已有 `article_flags`；缺 flags 行用导入 `emby` 初始化；空/缺失字段不覆盖已有非空主体字段。
- raw/canonical URL 混用导致重复导入不 skip：`identity_canonical_detail_url` 只用于匹配；`stored_detail_url` 保留 raw/legacy 展示值；已有非空 `detail_url` 不因 canonical 化被覆盖；legacy URL fallback 匹配是必需项。
- x1080x tid 历史形态：匹配必须兼容 `thread_tid` 与 `thread_tid * 10000`，canonical URL 生成优先使用 URL 中真实 thread id，避免放大 tid 污染 URL。
- source alias 漂移：导入 mapper 对 `website` 做后端 canonicalize，未知 source 默认阻断；前端请求参数、过滤、dashboard、卡片/详情/任务展示全部走集中 mapping。
- 缺稳定 identity：没有可用 canonical/raw detail_url 且没有 source tid candidate 的行计入 `invalid_rows`，错误码 `MISSING_IMPORT_IDENTITY`，默认阻断 apply，避免无限重复 insert。
- 源文件内部稳定 identity 重复：等价重复行计入 `duplicate_identity_rows` 并跳过，不等价重复行计入 `IMPORT_SOURCE_IDENTITY_CONFLICT` 并阻断，避免同一批次内行顺序决定最终值。
- 数据回滚风险：使用 `incoming_version` / `existing_version` merge 矩阵；较旧导入不得覆盖已有非空字段，只能补空；被拒绝的回滚变化计 `stale_rows` 且不触碰 `updated_at`。
- meta 幂等风险：`article_meta.raw` 无语义变化时 no-op，不刷新 `article_meta.updated_at`；已有记录缺失 `raw.article_identity` 不在导入中回填，避免重复导入把当前历史库几十万行误计为 update。
- 数据回滚/恢复风险：apply 是文件型 staging + commit 锁内重算 + 单事务原子提交，`committing` 失败自动 rollback，业务表不半写；`backup_id` 是弱恢复点安全快照，不是自动 import-only rollback。
- 备份误校验风险：备份校验必须只读打开备份文件或 schema-qualified attach 校验，不能在 SQLitePool 的 `:memory:` main 上裸跑 PRAGMA。
- 并发导入：单 worker 串行执行 import 之外，还必须有原子 apply gate；job 未进终态时新的 apply 返回 `IMPORT_IN_PROGRESS`，不能排队多个 import job。
- 终态 job 误判丢失：同一进程内 `succeeded/failed` job 不能立即清理，必须保留到 TTL 覆盖前端最后一次轮询；只有服务重启、TTL 过期或显式清理后才返回 `IMPORT_JOB_NOT_FOUND`。
- shutdown/cancel：`asyncio.CancelledError` 不会被 `except Exception` 捕获，worker 必须显式处理并把 job/session 落到 failed/retryable，commit 中取消依赖事务 rollback。
- crawler 并发写入：reading 阶段统计只是预估；committing 阶段在 public DB 写事务内重算 identity/冲突/最终统计。
- schema/FTS 漂移：测试通过真实 `crawler/db/ddl_sqlite.sql` 初始化 SQLite，并验证 `article_fts` trigger 副作用正常。
- 导入事务期阻塞抓取/投递：耗时最大的读取/规范化/初步冲突检测放在 `reading` 的文件型 staging 阶段；`committing` 用一次短事务持锁，但 FTS trigger 成本需要计入性能预估。
- 服务重启：MVP job/session store 为进程内；重启后前端轮询拿到 `IMPORT_JOB_NOT_FOUND`，提示重新上传预检。临时文件与 staging 启动时清理过期目录；不承诺跨重启复用 `import_id`。
- poster cache 回退：导入成功后必须清理 `/admin/crawler/api/posters` GET cache，再强制刷新，避免后续普通 `loadPosters()` 回退旧列表。

## 子代理 review 反馈吸收清单

本轮设计已按并行 reviewer 的反馈调整：

- 需求/数据：明确空库即首次插入、有数据即增量 merge；重复导入同一文件应为 `skip_rows`，不是“命中即 update”。
- 数据/identity：拆分 `identity_canonical_detail_url` 与 `stored_detail_url`，legacy URL fallback 改为必需；补 x1080x `tid * 10000` alias；补 `MISSING_IMPORT_IDENTITY`；补 stale version merge 矩阵；meta raw 无变化 no-op；缺 flags 行用导入 `emby` 初始化。
- 后端/SQLite：补 admin auth、runtime missing 错误、明确 lifecycle hook、文件型 staging、commit 锁内重算、弱恢复点备份语义、FTS trigger 副作用、临时目录配置化。
- 前端/测试：补 ApiClient 受控 XHR helper、CSRF/dynamic headers/401、AbortSignal 与错误类型、完整 queued `ImportJob`、poster cache 清理、轮询全终态清理、source mapping 覆盖。
- 质量门禁：实施计划按 RED -> GREEN 拆分；实现阶段不得先改生产代码，必须先写失败测试并确认失败原因正确。

第二轮子代理 review 的 P1/P2 已继续吸收：

- BFF/usecase：明确 `CrawlerAdminUsecase.import_*` 返回 `_resp_ok/_resp_err` usecase response dict，route 继续 `_unwrap_uc()` + envelope，不返回裸 `ImportPreview` / `ImportJob`。
- 并发/job：补原子 apply gate，说明单 worker 不等于 submit 阶段拒绝并发；补同/不同 `import_id` 并发 apply 测试。
- shutdown：补 `asyncio.CancelledError` 显式处理、job failed、session failed_retryable/expired 与 commit rollback 测试。
- staging/backup：补文件型 staging 最小 DDL/索引、锁内 SQL join 重算、禁止写锁内逐行 Python 查询；备份校验必须只读打开备份文件或 schema-qualified attach。
- 数据幂等：明确已有 article 不因缺少 `raw.article_identity` 被导入回填，避免当前历史库重复导入变成几十万行 update。
- identity/source：补 x1080x canonical URL 使用 URL 中真实 thread id；补后端 `website` source alias canonicalize 与未知 source 阻断；补源文件内部稳定 identity 重复的等价跳过/不等价阻断合同。
- 前端生命周期：MVP 采用 active import route leave guard，`submitting/polling` 阻止 SPA 导航；补 queued/phase null 文案、轮询传输错误重试、sourceLabel 展示覆盖。

第三轮回归 review 的 P1/P2 已继续吸收：

- 后端/job：明确当前 `_SQLiteConn.transaction()` 只捕获 `Exception`，不能自动覆盖 `asyncio.CancelledError` rollback；import commit 必须使用可捕获 cancel 的受控事务 wrapper，或先修复共享 transaction helper，并用 RED 测试证明 cancel 后无半写。
- BFF/envelope：补 `_resp_err(details=...)` 透传测试，避免缺列、冲突样例和行号在 `_unwrap_uc()` / envelope 边界丢失。
- 前端/auth：补 401 登录跳转必须先停止轮询、清 busy 并放行 `/login`，避免 active import route guard 与 `ApiClient` 未授权跳转互锁。
- 前端/轮询：补连续传输失败阈值固定为 5 次、成功响应清零计数；`IMPORT_JOB_NOT_FOUND` 不显示“重试导入”，只引导重新上传预检。
- 数据/identity：补 `MISSING_IMPORT_IDENTITY` 口径包含 raw `stored_detail_url`，即 canonical URL、raw URL、`source+tid` 三类稳定 identity 均不可用才阻断。
- 可访问性/source：补 `PosterCard` 若在 `aria-label` 拼接来源，也必须走集中 `sourceLabel()` / `formatSources()`，不只修视觉文本。

第四轮只读 review 的 P1/P2 已继续吸收：

- Reader 合同：新增 `LegacyReadResult(rows, warnings)`，让 CSV 缺 `sub_type` 等文件级 warning 有稳定承载，不再把 reader 签名写成裸 `Iterator[LegacyNsfwRow]`。
- Job 状态：拆清 `ImportJob.status` 与 `phase`，`status` 负责生命周期和终止轮询，`phase` 只负责执行阶段/展示文案，避免把 `queued/done/failed` 混成 running phase。
- BFF 上传边界：明确 route 不做临时文件落盘，`UploadFile` 交给 usecase/service 分块写入受控临时目录；如要改成 route 落盘，必须先改设计和测试合同。
- Staging 类型：`row_tid_candidates.tid_candidate` 改为 INTEGER，与 `public.article.tid` 类型一致，避免 commit join 依赖 SQLite 隐式转换。

第五轮只读 review 的 P2 已继续吸收：

- Job 保留：补同一进程内终态 `ImportJob` 的 TTL 保留规则与测试合同，避免前端最后一次轮询把正常 `succeeded/failed` 误判成 `IMPORT_JOB_NOT_FOUND`。
- BFF/envelope：明确当前 `_unwrap_uc()` 会丢 `error.details`，新增 import route 前必须修 helper 并用 RED 测试证明 details 透传。
- APP_ROLE：按当前项目交付事实收敛为单容器 `APP_ROLE=all` 初始化 import runtime，不再为历史 `api/worker` split role 设计额外分支。
