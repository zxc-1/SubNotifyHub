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
9. 导入只写 `public.article`、`public.article_meta`、`public.article_flags`，不碰任务、运行、投递队列。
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
  id="crawlerImportModal"
  feature="crawler"
  title="导入数据"
  :dismissible="state !== 'applying'"
/>
```

可访问性要求：

- 文件 input 必须有可见 label。
- 预检/导入状态区使用 `aria-live="polite"`。
- 阻断错误区使用 `role="alert"` 或等价语义。
- `applying` 期间禁止重复确认；关闭按钮、Escape、backdrop 不可关闭。

### Modal 状态机

| 状态 | 可执行动作 | 关闭行为 | 主要 UI |
| --- | --- | --- | --- |
| `idle` | 选择文件 | 可关闭 | 文件选择、格式说明 |
| `previewing` | 可取消预检并 abort 请求 | 可关闭但会 abort preview | “预检中…”、禁用确认 |
| `previewReady` | 确认导入、重新选择文件 | 可关闭 | 展示 insert/update/skip/stale/conflict/warnings |
| `previewBlocked` | 重新选择文件 | 可关闭 | 展示 errors，确认按钮禁用 |
| `previewError` | 重试 preview、重新选择文件 | 可关闭 | 展示请求/解析错误 |
| `applying` | 无，等待完成 | 不可关闭 | “导入中…”、确认 loading |
| `done` | 继续导入下一份、关闭 | 可关闭 | 展示结果，父页面强制刷新 |
| `applyError` | 重试 apply、重新选择文件 | 可关闭 | 保留 preview 与 import_id，展示错误 |

状态转换：

```text
idle -> previewing -> previewReady -> applying -> done
                   -> previewBlocked
                   -> previewError
previewReady -> idle            # 用户重新选择文件
previewBlocked -> idle          # 用户重新选择文件
applying -> applyError -> applying | idle
```

文件变更必须清空旧 preview、旧错误和旧 `import_id`。

### 完成后刷新

导入成功后由 `WallPage.vue` 处理 `imported` 事件，并调用强制刷新路径：

```ts
await store.loadPosters(true)
```

不能调用普通 `store.loadPosters()`，否则可能命中 `posters.list()` 的 5 分钟前端缓存。

### 单文件与多文件

MVP 一次导入一个文件。完成页提供“继续导入下一份”按钮，便于用户连续导入 `色花堂_*.csv` 与 `X1080X_*.csv`。

## API 与响应合同

路由放在 `admin/routes_crawler_api.py`，前缀沿用 `/admin/crawler/api`。

所有响应使用项目级 envelope；以下示例均为 `data` 内部结构。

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
  backup_id: string
  backup_name: string
  sources: Record<string, number>
  warnings: ImportIssue[]
}
```

### `POST /admin/crawler/api/import/preview`

请求：`multipart/form-data`

- `file`: 上传文件，必填。

前端 API 必须：

- 创建 `FormData`。
- `form.append('file', file, file.name)`。
- 不手动设置 `Content-Type`。
- 使用导入专用长超时，例如 `IMPORT_TIMEOUT_MS = 15 * 60 * 1000`。
- 直接调用 `api.post(path, formData, { timeoutMs: IMPORT_TIMEOUT_MS })`，或扩展现有 wrapper 支持 `RequestOptions`。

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

响应示例：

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
  "backup_id": "bak_20260706_153500_public",
  "backup_name": "20260706-153500-public.db",
  "sources": {"sehuatang": 312499},
  "warnings": []
}
```

### 错误码

稳定错误码：

- `INVALID_IMPORT_FILE`
- `UNSUPPORTED_IMPORT_FILE_TYPE`
- `IMPORT_FILE_TOO_LARGE`
- `IMPORT_DISK_SPACE_LOW`
- `IMPORT_PREVIEW_EXPIRED`
- `IMPORT_IN_PROGRESS`
- `IMPORT_BACKUP_FAILED`
- `IMPORT_BACKUP_INVALID`
- `IMPORT_SCHEMA_MISMATCH`
- `IMPORT_IDENTITY_CONFLICT`
- `IMPORT_CONFIRM_REQUIRED`

## 服务拆分与层级边界

新增模块：

- `services/crawler/import_models.py`
  - `LegacyNsfwRow`
  - `ImportIssue`
  - `ImportPreview`
  - `ImportApplyResult`
  - `ImportSession`
- `services/crawler/import_readers.py`
  - `read_legacy_nsfw_sqlite(path, *, original_filename) -> Iterator[LegacyNsfwRow]`
  - `read_legacy_nsfw_csv(path, *, original_filename) -> Iterator[LegacyNsfwRow]`
- `services/crawler/import_mapper.py`
  - `normalize_legacy_row`
  - `normalize_preview_images`
  - `extract_magnet_hash`
  - `extra_meta_fields`
  - `validate_required_fields`
  - `build_import_identity`
- `services/crawler/import_service.py`
  - `create_preview_session(request, upload_file) -> ImportPreview`
  - `apply_import_session(request, import_id, confirm) -> ImportApplyResult`

BFF 边界：

- `admin/routes_crawler_api.py` 只负责 multipart/JSON 入参、临时文件接收、envelope 形状。
- 业务入口优先挂到 `CrawlerAdminUsecase`：
  - `import_preview(upload_file)`
  - `import_apply(import_id, confirm)`
- route 仍通过 `_uc(request)` 调用，保持现有 crawler BFF “统一走 usecase” 的约束。
- 如实现中确需 route 直接处理上传流，也必须只做文件落盘和 envelope，不直接拼 SQL。

共享逻辑：

- 不直接调用 `tools/migrate_nsfw_sqlite_v2.py` 的 apply 流程，因为该脚本是替换式生成 `public.db`，不符合 UI 增量导入语义。
- 必须抽出共享 mapper/validator，让 CLI 迁移脚本和 UI 导入复用同一套纯逻辑，避免漂移。
- `tools/migrate_nsfw_sqlite_v2.py` 可保持 CLI replace-style 语义，但应调用共享 mapper/validator。
- identity 归一化优先复用或抽取 `crawler.pipeline.article_identity.build_article_identity` 的能力，避免 raw/canonical URL 和 magnet hash 规则漂移。

## 文件处理与导入会话

### 文件接收

- route 接收 `UploadFile` 后写入受控临时目录，例如 `.tmp/crawler-import/<import_id>/source.csv` 或 `source.db`。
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
- preview/apply 前检查磁盘空间，至少预留：上传文件大小 + 当前 `public.db` 大小 + WAL 大小 + 备份/staging 余量。
- 空间不足返回 `IMPORT_DISK_SPACE_LOW`。

### 会话生命周期

- `preview` 成功后返回 `import_id`、`file_sha256`、`expires_at`，保留临时文件。
- `apply` 使用 `import_id`，重新解析服务端同一文件。
- `apply` 成功、取消、过期或失败到不可重试状态后清理临时文件。
- `applyError` 可重试时保留会话到过期时间。
- 启动时或定期清理过期 `.tmp/crawler-import/*`。
- 同一 `import_id` 成功 apply 后标记 used，重复 apply 返回稳定错误。

## 解析规则

统一行模型：

| 旧字段 | 新字段/用途 | 必填 | 空值更新策略 |
| --- | --- | --- | --- |
| `tid` | `public.article.tid` | 推荐 | 空值不覆盖已有值 |
| `website` | `public.article.source` | 是 | 空值阻断 |
| `title` | `public.article.title` | 是 | 空值阻断 |
| `publish_date` | `public.article.publish_date` | 否 | 空值不覆盖已有值 |
| `magnet` | `public.article.magnet` | 是 | 空值阻断 |
| `magnet` | `public.article.magnet_hash` | 否 | 空 hash 不覆盖已有 hash |
| `preview_images` | `public.article.preview_images` | 否 | 规范化后非空列表才更新 |
| `detail_url` | `public.article.detail_url` | 推荐 | 空值不覆盖已有值 |
| `size` | `public.article.size` | 否 | 空值不覆盖已有值 |
| `section` | `public.article.section` | 否 | 空值不覆盖已有值 |
| `category` | `public.article.category` | 否 | 空值不覆盖已有值 |
| `sub_type` | `public.article.sub_type` | 否 | 空值不覆盖已有值 |
| `number` | `public.article.number` | 否 | 空值不覆盖已有值 |
| `create_time` | 新插入行的 `created_at`, `first_seen_at` | 否 | 已有行不回写历史创建时间 |
| `update_time` | 新插入行的 `updated_at`, `last_seen_at` 候选 | 否 | 已有行仅在确需 update 时使用 |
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

前端筛选必须与后端 canonical source 对齐。若海报墙当前存在 `SHT` 选项 value 为 `sht` 的情况，本功能实施时应修正为 `sehuatang`，或集中维护 `source id -> label` 映射并测试 `source='sehuatang'` 时 SHT 筛选能命中。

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
- `duplicate_source_magnet_groups`：源文件内 `(source, magnet)` 重复组，仅提示不阻断。

### 行级判定顺序

每条有效导入行先匹配 identity，再构造安全 merge 结果，最后判定计数：

1. 命中不同 article 或唯一 identity 被其它 article 占用：`conflict_rows`。
2. 未命中任何 article：`insert_rows`。
3. 命中已有 article，但导入值经过空值保护、时间保护、flags 保护后不会改变任何字段：`skip_rows`。
4. 命中已有 article，导入行携带较旧值或只会造成回滚，且这些值被 merge 规则拒绝：`stale_rows`。
5. 命中已有 article，安全 merge 后至少一个允许字段会真实变化：`update_rows`。

禁止把“命中已有 article”直接统计为 `update_rows`。`preview` 和 `apply` 必须使用同一套判定函数；`apply` 重新解析服务端临时文件并重新计算统计，不能信任前端传回的 preview 数字。

### 默认错误策略

MVP 默认：存在阻断错误时不允许 apply。

阻断错误包括：

- 文件类型不支持。
- SQLite 文件缺少 `nsfw` 表。
- CSV/SQLite 缺少必填列。
- 任一行 `title`、`magnet`、`website` 为空。
- identity 冲突。
- 目标 DB schema 缺少关键表。
- 备份失败或备份校验失败。

`previewBlocked` 时展示 errors，禁用确认导入。

### 匹配优先级与 identity 冲突

导入 mapper 先构建规范化 identity：

- canonical detail URL。
- source tid。
- magnet hash。

对每条有效导入行：

1. 如果 canonical `detail_url` 非空，查找 `public.article.detail_url`。
2. 如果 `source + tid` 可用，查找 `public.article(source, tid)`。
3. 如果两个 key 命中不同 article，计入 `conflict_rows`，返回 `IMPORT_IDENTITY_CONFLICT`，默认阻断 apply。
4. 未命中则插入新记录。

更新 identity 字段时必须先查冲突；已有非空 identity 不得被另一个 article 已占用的唯一值覆盖。

### 更新已有记录

已有记录不做无条件覆盖。字段更新规则：

- `title`、`magnet`、`source`：导入有效值与现有值不同且通过 identity 冲突检查时可更新。
- `publish_date`、`magnet_hash`、`preview_images`、`detail_url`、`size`、`section`、`category`、`sub_type`、`number`：默认只补缺或用导入非空有效值更新；空/缺失值不得覆盖已有非空值。
- `preview_images`：导入值规范化后为非空列表才更新；空/缺失保留旧值。
- `created_at` / `first_seen_at`：已有行不得回写历史值。
- `updated_at` / `last_seen_at`：仅在该行实际发生 `update_rows` 时更新；`skip_rows` / `stale_rows` 不更新。

已有 `article_flags` 不覆盖：

- `emby`
- `favorite`
- `hidden`
- `manual_status`

如果已有 article 缺失 flags 行，可以补建默认 flags 行，但不得用导入值覆盖已有 flags。

### 插入新记录

新记录写入：

- `public.article`
- `public.article_meta`
- `public.article_flags`

其中 `article_flags.emby` 使用导入行的 `emby` 值，缺失时默认为 `0`。

### `article_meta.raw`

插入和更新都应 `UPSERT public.article_meta`：

- 旧固定列不重复写入 raw；额外字段才进入 raw。
- 对已有记录，raw 使用 JSON merge，只追加/覆盖导入中非空额外字段，不删除已有 unrelated raw key。
- 可以沿用 runtime 的 `json_patch(COALESCE(existing.raw, '{}'), COALESCE(import.raw, '{}'))` 思路。

## 备份、一致性与并发

### 导入锁

- 增加应用级 import mutex，按 `pool.public_db_path` 粒度序列化。
- 已有导入进行中时，新的 preview 可返回 `IMPORT_IN_PROGRESS` 或允许只读 preview；新的 apply 必须返回 `IMPORT_IN_PROGRESS`。
- apply 流程顺序：获取 lock -> 校验 import session -> 一致性备份 -> 备份校验 -> 导入事务 -> 清理/释放 lock。

### 一致性备份

不能直接把“复制 `public.db` + `-wal` + `-shm`”当作在线安全备份。

备份要求：

- 优先使用 SQLite Online Backup API，或在受控连接上使用等价一致快照能力。
- 备份对象是 `pool.public_db_path` 对应的 public database。
- 备份前后都不得依赖前端可见的绝对路径。
- 备份完成后必须能只读打开并执行基础校验：
  - `PRAGMA integrity_check`
  - `PRAGMA foreign_key_check`
  - 能读取 `article` 表计数
- 校验失败返回 `IMPORT_BACKUP_INVALID`，不进入导入事务。
- apply 响应返回 `backup_id` / `backup_name`，不返回服务器绝对路径。

### Runtime 写入策略

MVP：

- 通过 import lock 拒绝并发 apply。
- 允许 crawler 读。
- 其它 runtime 写入可能等待 SQLite 锁；导入事务应尽量控制在可接受时间内。
- 如果后续发现长事务影响抓取/投递，升级为后台 job + staging + 更细事务边界。

### Staging 建议

实现时优先考虑 staging 表或临时表：

1. preview/apply 先将规范化源数据流式写入 staging。
2. 在 staging 中做去重、identity conflict 检测、insert/update/skip/stale 统计。
3. apply 在事务中基于 staging upsert 到 `public.article/meta/flags`。

这比 Python 逐行查写更容易控制性能、计数和冲突。

## 前端 API 合同

在 `frontend/src/features/crawler/api.ts` 新增：

```ts
export interface ImportIssue { /* 同 API 类型约定 */ }
export interface ImportPreview { /* 同 API 类型约定 */ }
export interface ImportApplyResult { /* 同 API 类型约定 */ }

const IMPORT_TIMEOUT_MS = 15 * 60 * 1000

imports: {
  preview(file: File): Promise<ImportPreview>
  apply(input: { import_id: string; confirm: true }): Promise<ImportApplyResult>
}
```

实现约束：

- `preview(file)` 构造 `FormData`，追加 `file`。
- `preview(file)` 不手动设置 `Content-Type`。
- `preview(file)` 使用 `timeoutMs: IMPORT_TIMEOUT_MS`。
- `apply(...)` 使用 JSON body `{ import_id, confirm: true }`。
- `apply(...)` 使用 `timeoutMs: IMPORT_TIMEOUT_MS`。
- 两个方法返回值是已 unwrap 的 `data`，不是完整 `{ success, data, error }` envelope。
- 字段命名保持后端 snake_case，避免 camelCase/snake_case 混用。

## 前端改动范围

- `frontend/src/features/crawler/api.ts`
  - 增加 import 相关类型与 `imports.preview/apply`。
- `frontend/src/features/crawler/WallPage.vue`
  - 增加导入按钮和 modal 状态。
  - 导入成功后调用 `store.loadPosters(true)`。
- `frontend/src/features/crawler/components/CrawlerImportModal.vue`
  - 新增导入向导组件。
  - 使用通用 `Modal`。
- `frontend/src/features/crawler/store.ts`
  - 如需要，暴露强制刷新或复用现有 `loadPosters(true)`。
- `frontend/src/features/crawler/crawler.css` 或 scoped style
  - 仅新增 modal 内统计布局样式，不重构现有样式。

## 后端改动范围

- `admin/routes_crawler_api.py`
  - 新增 import preview/apply 路由。
  - 路由保持 BFF 薄层，业务经 `_uc(request)`。
- `services/crawler/usecases.py`
  - 增加 `import_preview` / `import_apply` usecase 方法。
- `services/crawler/import_models.py`
- `services/crawler/import_readers.py`
- `services/crawler/import_mapper.py`
- `services/crawler/import_service.py`
- `tools/migrate_nsfw_sqlite_v2.py`
  - 保留 CLI 语义；如抽共享 mapper，迁移脚本应改用共享逻辑。

不修改：

- `crawler/db/ddl_sqlite.sql`，现有 schema 已满足。
- `crawler.db` 任务/队列表结构。

## 验证计划

### 后端 RED 测试

先写并确认失败：

- `tests/unit/crawler/test_nsfw_import_readers.py`
  - SQLite reader 能读取旧 `nsfw` 表。
  - CSV reader 支持字段乱序。
  - CSV 缺 `sub_type` 返回 warning 而非失败。
  - 扩展名伪造或 header 不匹配返回 `INVALID_IMPORT_FILE`。
- `tests/unit/crawler/test_nsfw_import_mapper.py`
  - CSV 缺 `sub_type` 不清空已有 `sub_type`。
  - 缺 `preview_images` / `number` 不清空已有值。
  - mapper 复用 canonical identity，支持 raw/canonical detail URL。
- `tests/unit/crawler/test_nsfw_import_service.py`
  - 空库 preview 全部为 insert。
  - 已导入相同 CSV 再导入主要为 skip，不改 `updated_at`。
  - 当前库较新，导入旧 `nsfw.db` 不回滚主体字段/时间字段。
  - 已有 `detail_url` preview 为 update/skip，取决于字段差异。
  - 已有 `source+tid` preview 为 update/skip，取决于字段差异。
  - `detail_url` 与 `source+tid` 分别命中不同 article 时 preview 阻断。
  - apply 更新主体字段但保留已有 flags。
  - apply 插入新记录并写入新 flags/meta。
  - apply 对已有 article merge raw，旧 raw key 保留。
  - apply 前生成一致性备份，备份可只读打开并通过 integrity check。
  - 两个并发 apply：一个成功，一个返回 `IMPORT_IN_PROGRESS`。
  - 大文件超过上限、磁盘空间不足、过期 import_id、已使用 import_id 均返回稳定错误。
- `tests/integration/test_admin_crawler_api_import.py`
  - BFF preview 接收 multipart。
  - BFF apply 要求 `confirm=true`。
  - BFF apply 使用 `import_id` 而不是二次上传文件。
  - 错误文件返回项目 envelope。

推荐命令：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_nsfw_import_readers.py tests/unit/crawler/test_nsfw_import_mapper.py tests/unit/crawler/test_nsfw_import_service.py tests/integration/test_admin_crawler_api_import.py
```

### 前端 RED 测试

先写并确认失败：

- `frontend/tests/unit/features/crawler/api.test.ts`
  - `imports.preview(file)` 传给 `ApiClient.post` 的 body 是 `FormData`。
  - `preview` FormData 包含 `file`。
  - `preview` 使用 `IMPORT_TIMEOUT_MS`。
  - `imports.apply({ import_id, confirm: true })` 发送 JSON body 且带长 timeout。
  - `success:false` envelope 抛 `ApiError`。
- `frontend/tests/unit/features/crawler/crawler-import-modal.test.ts`
  - `idle` 文件选择后进入 `previewing`。
  - preview 成功进入 `previewReady` 并展示 insert/update/skip/stale/conflict/warnings。
  - preview 返回 errors 进入 `previewBlocked`，确认按钮禁用。
  - `applying` 期间关闭/Escape/backdrop 不生效，确认按钮 loading。
  - apply 失败保留 preview，可重试。
  - 重新选择文件会清空旧 preview 和旧 import_id。
- `frontend/tests/unit/features/crawler/wall-page.test.ts`
  - 显示“导入数据”按钮。
  - 点击按钮打开 modal。
  - modal 成功后调用 `store.loadPosters(true)`。
  - SHT 筛选能命中 `source='sehuatang'`。
- `frontend/tests/e2e/crawler.spec.ts`
  - mock preview/apply，断言请求路径和 method。
  - preview 请求是 multipart。
  - apply 发生在点击“确认导入”之后。
  - preview 返回 errors 时不会发起 apply。
  - apply 成功后触发强制刷新并更新列表。
  - 连续导入两份 CSV 的 UX 可完成。

## 实施计划概览

1. RED：后端 reader/mapper 测试。
2. GREEN：实现共享 reader/mapper。
3. RED：后端 preview service 测试。
4. GREEN：实现 preview session、文件 sniff、大小/空间校验、统计口径。
5. RED：后端 apply service 测试。
6. GREEN：实现 import lock、一致性备份、identity conflict、incremental merge、raw merge、flags 保留。
7. RED：BFF multipart/JSON/envelope 测试。
8. GREEN：接入 `CrawlerAdminUsecase` 与 routes。
9. RED：前端 API 单测。
10. GREEN：实现 `imports.preview/apply`。
11. RED：`CrawlerImportModal` 状态机测试。
12. GREEN：实现 modal。
13. RED：`WallPage` 导入入口/强制刷新/source filter 测试。
14. GREEN：接入海报墙。
15. 跑后端定向 pytest、前端定向 unit/e2e、`ruff check` 相关文件。
16. 清理 `.tmp/crawler-import`、Python/pytest/Vite 缓存。

## 风险与缓解

- 大文件上传耗时：preview 上传一次，apply 用 `import_id`，前端使用专用长 timeout；后续如仍影响体验，再升级后台 job + WebSocket 进度。
- CSV 体积大：解析器必须流式读取，不能一次性读完整文件到内存。
- 误覆盖用户状态：更新已有记录时不覆盖 `article_flags`；空/缺失字段不覆盖已有非空主体字段。
- 数据回滚风险：使用一致性 SQLite 备份并校验，不直接依赖 sidecar 文件复制。
- 并发导入：使用 import lock；并发 apply 返回 `IMPORT_IN_PROGRESS`。
- identity 冲突：preview 阶段阻断并展示样例，不让 apply 中途撞唯一索引。
- schema 漂移：测试通过真实 `crawler/db/ddl_sqlite.sql` 初始化 SQLite。
- 导入中服务重启：import session 有 TTL；临时文件启动时清理；apply 使用事务保证业务表不半写。

## 子代理 review 反馈吸收清单

本轮设计已按三个并行 reviewer 的反馈调整：

- 需求/数据：明确空库即首次插入、有数据即增量 merge；重复导入同一文件应为 `skip_rows`，不是“命中即 update”。
- 后端/SQLite：补充空值不覆盖、`sub_type` 缺失不清空、flags 不覆盖、raw JSON merge、identity 冲突、import lock、SQLite online backup 与备份校验。
- 前端/测试：补充 `FormData` 上传、`import_id + confirm=true` apply、导入长 timeout、复用 `Modal.vue`、modal 状态机、导入成功强制 `store.loadPosters(true)`、`sehuatang` source 筛选 RED 测试。
- 质量门禁：实施计划按 RED -> GREEN 拆分；实现阶段不得先改生产代码，必须先写失败测试并确认失败原因正确。
