# NSFW 数据导入向导设计

## 背景

用户已有历史 NSFW 数据，主要放在本机 OneDrive 目录：

`/Users/dala/Library/CloudStorage/OneDrive-默认目录/av`

现有数据包括旧版 `nsfw.db` 与多份 CSV。当前仓库已有离线迁移脚本 `tools/migrate_nsfw_sqlite_v2.py`，但它只适合命令行一次性迁移旧 SQLite 到新版 `public.db`，不支持前端 UI 导入，也不支持 CSV。用户期望在前端 UI 中直接导入已有数据；导入语义是：空库可首次导入，已有数据时自动增量导入。

## 已验证数据事实

只读检查发现目录中存在以下主要文件：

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
- 当前本地目标库 `data/crawler/public.db` 已有 `423570` 条文章，来源分布为 `sehuatang=312499`、`x1080x=111071`，看起来已包含最新两份 CSV 的数据；但产品功能仍需实现，便于未来 UI 操作。

## 现有代码依据

相关入口：

- 迁移脚本：`tools/migrate_nsfw_sqlite_v2.py`
- SQLite DDL：`crawler/db/ddl_sqlite.sql`
- Crawler SQLite runtime：`crawler/db/sqlite.py`
- NSFW BFF：`admin/routes_crawler_api.py`
- 前端 API：`frontend/src/features/crawler/api.ts`
- 海报墙：`frontend/src/features/crawler/WallPage.vue`
- 任务页：`frontend/src/features/crawler/TasksPage.vue`
- 可参考配置导入 UI：`frontend/src/features/config/ConfigPage.vue`

新版数据落点：

- `public.article`：海报/种子主体数据。
- `public.article_meta`：旧字段外的扩展 raw 元信息。
- `public.article_flags`：`emby`、收藏、隐藏、手动状态。
- `crawler.db` 中的任务、运行记录、投递队列不属于本导入功能的写入范围。

## 目标

1. 在前端 NSFW 页面提供“导入数据”入口。
2. 支持上传 `nsfw.db` 与 CSV。
3. 支持空库首次导入。
4. 支持已有数据时自动增量导入。
5. 导入前提供 preview 统计，导入前可确认。
6. 导入 apply 前备份当前 `public.db`。
7. 导入只写 `public.article`、`public.article_meta`、`public.article_flags`，不碰任务、运行、投递队列。
8. 解析规则兼容旧 CSV 与新 CSV。

## 非目标

- 不做覆盖式清库导入。
- 不做 OneDrive 服务端 OAuth 或云端 API 集成。
- 不在后端任意扫描用户目录。
- 不导入 `actor-mapping.xml`。
- 不在本功能内处理封面图片本地缓存预热。
- 不改变现有 NSFW 抓取任务配置与投递队列语义。

## 用户体验设计

### 入口

在 `frontend/src/features/crawler/WallPage.vue` 顶部操作区加入“导入”按钮：

`任务 / 刷新 / 导入 / 设置`

海报墙是最适合入口，因为导入完成后用户最直接看到导入结果。任务页后续可复用同一个 modal，但 MVP 只在海报墙加入口。

### 弹窗步骤

新增 `CrawlerImportModal.vue`：

1. 文件选择：支持 `.db`, `.sqlite`, `.sqlite3`, `.csv`。
2. 预检中：显示文件名和解析进度文案。
3. 预检结果：显示统计卡片。
4. 用户点击“确认导入”。
5. 导入中：禁用关闭或提示导入正在执行。
6. 完成：显示新增、更新、跳过、错误数量，并触发海报墙刷新。

### 预检统计

preview 结果至少包含：

- `file_name`
- `file_type`: `sqlite` 或 `csv`
- `source_rows`
- `valid_rows`
- `invalid_rows`
- `insert_rows`
- `update_rows`
- `skip_rows`
- `duplicate_source_magnet_groups`
- `current_article_rows`
- `sources`: 每个来源的行数
- `warnings`: 可继续导入的提示，例如 CSV 缺 `sub_type`
- `errors`: 阻断导入的错误摘要，最多返回前 20 条样例

## 后端 API 设计

路由放在 `admin/routes_crawler_api.py`，前缀沿用 `/admin/crawler/api`。

### `POST /admin/crawler/api/import/preview`

请求：`multipart/form-data`

- `file`: 上传文件，必填。

响应 envelope data：

```json
{
  "file_name": "色花堂_312499_2026-06-04.csv",
  "file_type": "csv",
  "source_rows": 312499,
  "valid_rows": 312499,
  "invalid_rows": 0,
  "insert_rows": 0,
  "update_rows": 312499,
  "skip_rows": 0,
  "duplicate_source_magnet_groups": 3211,
  "current_article_rows": 423570,
  "sources": {"sehuatang": 312499},
  "warnings": ["CSV 缺少 sub_type，将按空值导入"],
  "errors": []
}
```

`preview` 不写业务表。

### `POST /admin/crawler/api/import/apply`

请求：`multipart/form-data`

- `file`: 上传文件，必填。
- `confirm`: `true`，必填，用于避免误触。

响应 envelope data：

```json
{
  "applied": true,
  "source_rows": 312499,
  "insert_rows": 0,
  "update_rows": 312499,
  "skip_rows": 0,
  "invalid_rows": 0,
  "backup_path": "/Users/dala/Desktop/项目/SubNotifyHub/data/crawler/backups/20260706-153000-public.db",
  "sources": {"sehuatang": 312499},
  "warnings": []
}
```

`apply` 内部重新解析文件并重新计算匹配，不信任前端传回的 preview 结果。

## 服务拆分

新增模块：

- `services/crawler/import_models.py`
  - `LegacyNsfwRow`
  - `ImportIssue`
  - `ImportPreview`
  - `ImportApplyResult`
- `services/crawler/import_readers.py`
  - `read_legacy_nsfw_sqlite(path) -> Iterator[LegacyNsfwRow]`
  - `read_legacy_nsfw_csv(path) -> Iterator[LegacyNsfwRow]`
- `services/crawler/import_service.py`
  - `preview_import(pool, upload_path) -> ImportPreview`
  - `apply_import(pool, upload_path, backup_dir) -> ImportApplyResult`

不直接调用 `tools/migrate_nsfw_sqlite_v2.py` 的 apply 流程，因为该脚本是替换式生成 `public.db`，不符合 UI 增量导入语义；但应复用其字段清洗思路：

- `BTIH_RE`
- preview_images 归一化
- 必填字段校验
- 重复统计
- 旧字段到新表字段映射

## 文件处理与安全边界

上传文件处理：

- route 接收 `UploadFile` 后写入受控临时目录，例如 `.tmp/crawler-import/<uuid>/source`。
- 限制扩展名为 `.db`, `.sqlite`, `.sqlite3`, `.csv`。
- MVP 不强制硬编码文件大小上限，因为实际 CSV 已有 150 MB，`nsfw.db` 215 MB；但错误信息必须清晰。
- 解析完成后删除临时上传文件。
- 不接受任意服务端路径，避免 UI 变成文件系统读取器。

备份：

- `apply` 前备份当前 `public.db` 及 sidecar：`public.db-wal`, `public.db-shm`。
- 备份目录建议为当前 public DB 同级：`data/crawler/backups/`，或由服务根据 `pool.public_db_path` 推导。
- 备份失败时阻断导入，不继续写入。

## 解析规则

统一行模型：

| 旧字段 | 新字段/用途 | 必填 |
| --- | --- | --- |
| `tid` | `public.article.tid` | 推荐 |
| `website` | `public.article.source` | 是 |
| `title` | `public.article.title` | 是 |
| `publish_date` | `public.article.publish_date` | 否 |
| `magnet` | `public.article.magnet` | 是 |
| `magnet` | `public.article.magnet_hash` 提取 `btih` | 否 |
| `preview_images` | `public.article.preview_images` | 否 |
| `detail_url` | `public.article.detail_url` | 推荐 |
| `size` | `public.article.size` | 否 |
| `section` | `public.article.section` | 否 |
| `category` | `public.article.category` | 否 |
| `sub_type` | `public.article.sub_type` | 否 |
| `number` | `public.article.number` | 否 |
| `create_time` | `created_at`, `first_seen_at` | 否 |
| `update_time` | `updated_at`, `last_seen_at` | 否 |
| `emby` | `public.article_flags.emby`，仅新插入时使用 | 否 |

CSV 规则：

- 使用 `utf-8-sig` 优先读取；失败再尝试 `utf-8`、`gb18030`。
- 使用 `csv.DictReader`，按列名读取，不依赖字段顺序。
- 缺 `sub_type` 不报错，只追加 warning。
- CSV 字段超大时提高 `csv.field_size_limit`，因为 `preview_images` 可能较长。

## 增量写入规则

### 匹配优先级

对每条有效导入行：

1. 如果 `detail_url` 非空，先按 `public.article.detail_url` 查找。
2. 未命中且 `source + tid` 可用时，按 `source, tid` 查找。
3. 未命中则插入新记录。

### 更新已有记录

已有记录只更新主体字段：

- `tid`
- `source`
- `title`
- `publish_date`
- `magnet`
- `magnet_hash`
- `preview_images`
- `detail_url`
- `size`
- `section`
- `category`
- `sub_type`
- `number`
- `last_seen_at`
- `updated_at`

不覆盖 `article_flags` 中已有的：

- `emby`
- `favorite`
- `hidden`
- `manual_status`

原因：这些字段可能来自用户后续使用、投递状态或手工标记。导入历史数据不应把用户当前状态回滚。

### 插入新记录

新记录写入：

- `public.article`
- `public.article_meta`
- `public.article_flags`

其中 `article_flags.emby` 使用导入行的 `emby` 值，缺失时默认为 `0`。

### `article_meta.raw`

旧固定列不重复写入 raw；额外字段才进入 raw。这样与现有 `tools/migrate_nsfw_sqlite_v2.py` 保持一致，避免 raw 中堆重复数据。

## 事务与性能

数据量级约 40 万行。设计要求：

- `preview` 分批读取源文件，批量查询目标库已存在 key。
- `apply` 使用一个导入事务，或者按批事务写入并记录失败行。MVP 推荐单事务，保证失败回滚，数据量在 SQLite 可接受范围内。
- 对 `detail_url` 和 `source+tid` 已有唯一索引，可利用现有索引。
- 不逐行创建连接；使用当前 crawler SQLite pool 的连接事务。

## 错误处理

阻断错误：

- 不支持的文件扩展名。
- SQLite 文件缺少 `nsfw` 表。
- SQLite/CSV 缺少必填列。
- 行中 `title`、`magnet`、`website` 为空。
- 当前 `public.db` 备份失败。
- 目标 DB schema 缺少关键表。

非阻断 warning：

- CSV 缺 `sub_type`。
- 部分行缺 `number`。
- 部分行缺 `preview_images`。
- 存在 `source + magnet` 重复组。

## 前端改动范围

- `frontend/src/features/crawler/api.ts`
  - 增加 `imports.preview(file)` 与 `imports.apply(file)`。
- `frontend/src/features/crawler/WallPage.vue`
  - 增加导入按钮和 modal 状态。
- `frontend/src/features/crawler/components/CrawlerImportModal.vue`
  - 新增导入向导组件。
- `frontend/src/features/crawler/crawler.css` 或 scoped style
  - 仅新增 modal 内统计布局样式，不重构现有样式。

## 后端改动范围

- `admin/routes_crawler_api.py`
  - 新增 import preview/apply 路由。
- `services/crawler/import_models.py`
- `services/crawler/import_readers.py`
- `services/crawler/import_service.py`

不修改：

- `crawler/db/ddl_sqlite.sql`，现有 schema 已满足。
- `crawler.db` 任务/队列表结构。
- `tools/migrate_nsfw_sqlite_v2.py` 的 CLI 语义，除非后续计划中决定抽共享 helper；MVP 可以先在 service 侧复用等价逻辑，测试锁定行为一致。

## 验证计划

### 后端定向测试

新增/扩展测试：

- `tests/unit/crawler/test_nsfw_import_readers.py`
  - SQLite reader 能读取旧 `nsfw` 表。
  - CSV reader 支持字段乱序。
  - CSV 缺 `sub_type` 返回 warning 而非失败。
- `tests/unit/crawler/test_nsfw_import_service.py`
  - 空库 preview 全部为 insert。
  - 已有 `detail_url` preview 为 update。
  - 已有 `source+tid` preview 为 update。
  - apply 更新主体字段但保留已有 flags。
  - apply 插入新记录并写入新 flags/meta。
  - apply 前备份 public DB。
- `tests/integration/test_admin_crawler_api_import.py`
  - BFF preview 接收 multipart。
  - BFF apply 要求 confirm。
  - 错误文件返回 envelope error。

推荐命令：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_nsfw_import_readers.py tests/unit/crawler/test_nsfw_import_service.py tests/integration/test_admin_crawler_api_import.py
```

### 前端测试

- `frontend/tests/e2e/crawler.spec.ts`
  - mock preview/apply，断言海报墙显示“导入”按钮。
  - 选择文件后展示 preview 统计。
  - 确认导入后调用 apply 并刷新列表。

如现有前端单测体系更适合组件测试，可补 `CrawlerImportModal` 的 vitest 测试。

## 实施计划概览

1. TDD：先写 reader 测试，锁定 SQLite/CSV 兼容行为。
2. 实现 `import_models` 与 `import_readers`。
3. TDD：写 preview 统计测试。
4. 实现 `preview_import`。
5. TDD：写 apply 增量导入与 flags 保留测试。
6. 实现 `apply_import` 与 public DB 备份。
7. TDD：写 BFF multipart 测试。
8. 增加 `/import/preview` 与 `/import/apply` 路由。
9. 增加前端 API 封装。
10. 增加 `CrawlerImportModal.vue` 与海报墙入口。
11. 跑后端定向 pytest、前端定向测试、`ruff check` 相关文件。
12. 清理 `.tmp/crawler-import` 测试遗留与 Python/pytest 缓存。

## 风险与缓解

- 大文件上传耗时：MVP 保持同步请求，后续如实际超时再升级为后台 job + WebSocket 进度。
- CSV 体积大：解析器必须流式读取，不能一次性读完整文件到内存。
- 误覆盖用户状态：更新已有记录时不覆盖 `article_flags`。
- schema 漂移：测试通过真实 `crawler/db/ddl_sqlite.sql` 初始化 SQLite。
- 导入中服务重启：单事务可避免半写；备份可支持手工回滚。
