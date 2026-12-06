# 原生媒体前端 P1b：订阅设置、TMDB 智能目录、订阅海报

- 日期：2026-12-06
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md` 第 6.2 节「设置」、第 9 节 P1b 一行。控件对照后端的 `docs/evidence/2026-12-03-subscription-full-surface.md`、`2026-12-03-subscription-tmdb-audit.md`（在 Codex 工作树，只读）。
- 分支 `feat/native-media-subscriptions-p1b`，工作树 `.worktrees/native-media-subscriptions`（P1a 合并后复用），从 main 9ebd5e79（含 #344、#337、#351、#352）开。
- 用户 12-06 让我合并 #351、#352 后接着做剩下的前端计划；本 PR 合并仍要用户点名。

## 约定

- 同 P1a：一个任务一个提交，先 RED 后 GREEN，RED 写在进度表；取值先在 Codex 工作树 `git grep` 后端；夹具用后端真实取值。
- 只格式化本 PR 新建的文件和本来就干净的文件。
- 合同 SHA-256 ac4008e8（#351 合并后的 main）。

## 接口

- 设置读写：`GET /config` 拿 `revision` 和 `values`（`MediaConfig`）；`PATCH /config` `{expected_revision, patch}` 深合并（`services/media_workflows/stores/config.py` 的 `_merge`）：字典逐键合并，列表整个替换；`subscription_defaults.cleanup.accounts`、`upgrade_accounts` 整个替换；`subscription_defaults.target` 要同时给 `binding_id`、`root_id`，后端会核验目录。改了 `search_sources` / `search_keywords` 时响应带 `warnings[]`（`source`、`code`）。
- 设置涉及的字段：顶层 `cron`、`timezone`；`subscription_defaults` 的 `target`、`search_sources`、`search_keywords`、`validation_budget`（覆盖全局 `search.validation`）、`enable_rapid`、`source_providers`、`file_filter`、`quality`、`space_guard`、`cleanup`（`archive_cloud`、`archive_strm`、`mode`、`accounts`、`upgrade_cloud`、`upgrade_strm`、`upgrade_accounts`、`inactive_days`）；`organization` 的 `season_directory_format`（五种）、`year_strategy`。
- 每个账号的默认目录：`PATCH /cloud-accounts/{binding_id}` `{expected_revision, default_root_id}`。
- TMDB 智能目录：`GET /organization/legacy-rules`（`revision`、`tmdbDirectoryConfig`：目录名 → `LegacyDirectory`）、`PUT /organization/legacy-rules`（同上带 `expected_revision`，回 `ImportView`）；`GET /organization/reference`（条件字段、标题样式、模板 ID、季目录格式）；`GET /organization/reference/{movie-genres|tv-genres|countries|languages}`；导入 `POST /organization/import`（`document` 是原生或 MediaHelp 格式），导出 `GET /organization/export?format=mediahelp`。
- `LegacyDirectory`：`media_types`、`path`、`priority`（≥1，小的优先）、`conditions`（字段 → 逗号分隔，`!` 开头是排除；`release_year` 写成 `2000-2010`）、`title_style`（`simple` / `with_year` / `with_year_tmdbid` 或自定义）、`rename_template` / `rename_templates{movie,tv}`（18 个预设或自建模板 ID）、`min_file_size_gb` / `max_file_size_gb`。没给的字段和显式 null 不一样，保存时原样带回没改的字段。

## 任务

- T1 订阅海报（B9）：订阅卡片、详情顶部用 `poster_url` / `backdrop_url`，作品搜索和热门优先用 `poster_url`；没有时保持现在的占位和 TMDB 路径。
- T2 接口层：`api/media/organization.ts`（参考、字典、旧格式规则读写、导入、导出）；`api/media/directories.ts` 加账号改默认目录的写意图。
- T3 设置草稿 `features/subscriptions/settings/settingsDraft.ts`：从 `MediaConfig` 取草稿，算改过的字段、拼补丁（按深合并规则），409 后判断冲突，校验（范围照后端），「恢复默认」的草稿，字段中文名。
- T4 设置页 `/admin/subscriptions/settings`：订阅页加二级导航（订阅 / 设置）；分块：默认目标、默认定时、搜索、文件、质量、空间、整理、清理；吸底保存条（改了几项、撤销、保存、恢复默认），409 处理同任务中心设置，保存后显示 `warnings[]`。
- T5 每个账号的默认目录。
- T6 TMDB 智能目录：规则模型（条件拆成包含 / 排除、年份区间、大小 GB），列表和编辑表单，字典，模板和标题样式，整体保存，导入、导出。
- T7 命令面板加「订阅设置」。
- T8 e2e：保存、409、warnings；TMDB 规则增改存；手机不横向溢出。
- T9 验证交付：门禁、截图自查、对临时库后端（用 #351 的造数据命令）联调、推分支、开 PR、等 CI。

## 进度

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
| T0 | — | 基线：main 9ebd5e79 的树（#352 合并前在同一棵树上跑过）全量 215 个文件 2376 通过 | — |
