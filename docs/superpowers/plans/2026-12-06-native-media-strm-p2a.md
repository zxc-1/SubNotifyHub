# 原生媒体前端 P2a：STRM 页

- 日期：2026-12-06
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md` 第 6.3 节 STRM、第 9 节 P2。P2 拆成两个 PR：P2a 是 STRM 页，P2b 是集成总线各面板的扩展和两个新面板（6.6）。
- 分支 `feat/native-media-strm-p2`，工作树 `.worktrees/native-media-subscriptions`（复用），从 main f837ae2d（含 #354）开。
- 用户 12-06 说前端计划的 PR 不用点名，验证完自己合并、接着做。

## 约定

- 同 P1：一个任务一个提交，先 RED 后 GREEN，变异测试；取值先 `git grep` 后端；夹具用后端真实取值。
- 只格式化本 PR 新建的文件和本来就干净的文件（`mobile.spec.ts` 不动格式）。

## 接口（admin/routes_media_strm*.py、routes_media_share_playback.py、routes_media_config_tools.py）

- 任务 `/strm-tasks`：`GET`（整表，不分页）、`POST`（`StrmTaskDefinition`：name、binding_id、base_url、enabled、schedule{enabled,cron,timezone}、path_mappings[{mapping_id,cloud_root_id,output_root,enabled}]≤100、postprocess{emby_refresh,notify}、task_timeout_seconds）、`PATCH /{id}`（同字段 + expected_revision；schedule、postprocess 逐项合并；换账号回 422「请为另一个账号创建新的 STRM 任务」；运行中回 409 JOB_ALREADY_ACTIVE）、`DELETE /{id}?expected_revision=`（归档）、`POST /{id}/runs` {expected_revision}（所有开着的映射跑全量；已有一轮在跑时返回那一轮，`created=false`）、`GET /{id}/history`（游标分页的任务）。
  - 校验：mapping_id 不重复；开着的映射云盘目录不能重复；改了根目录的映射先校验（输出目录不在 `MEDIA_STRM_ALLOWED_ROOTS` 内回 422 `PATH_OUTSIDE_ALLOWED_ROOT`）。
  - 每个映射各有一个 profile（`mapping_set_id` = task_id，按 cloud_root_id + output_root 对上）；新映射的 profile 从全局 `strm` 设置取默认（base_url、simple_naming、play_mode、extensions、min_file_size_bytes）。
- profile `/strm-profiles`：游标分页带 total；`POST /{id}/runs` {expected_revision, mode: full|incremental|repair}；`DELETE /{id}?expected_revision=`（归档）；有产物后账号、云盘根、输出根、模式、模板改不了（409 `PROFILE_REQUIRES_NEW`）。
- 产物 `/artifacts?profile_id&state&cursor&limit`：带 total，只能按 profile 和状态（planned / writing / committed / missing / conflict / revoked）筛，后端没有文字搜索；`POST /artifacts/{id}/playback-grants/rotate` {expected_revision}。`absolute_path` 是服务器路径，界面不显示。
- 分享播放：`GET /share-playback/recent-receives?binding_id&cursor&limit`（最近接收的复制：copy_id、source_id、state、touched_at_ms、name、size）；`DELETE /grants/{source_id}` 撤销、`POST /grants/{source_id}/reissue` 重签；`POST /cleanup` 立即清理。签发授权要分享分析（`analysis_id` + `entry_keys`），属于整理 / 分享流程，放 P3。后端没有授权列表接口。
- 设置：`PATCH /config` 的 `strm`（base_url、play_mode auto|redirect|proxy、simple_naming、min_file_size_bytes）和 `playback`（max_streams、max_total_bytes_per_second、concurrent_copy_enabled、copy_roots、share_output_root、share_target_path、cleanup_enabled、cleanup_cron、copy_retention_days）；URL 参数 `GET / PUT /config-tools/strm-url-params`（parameters、defaults，版本号和 config 共用，空对象重置）。
- 能力：`features.strm`（原样 STRM）、`features.strm_modes.{raw,organized}`、`features.share_playback`、`features.playback`。

## 不在这期

- profile 预览（要先扫描拿 snapshot_id）、organized 模式（要已确认的分析）、分享 STRM 签发（要分享分析）：都跟整理工作台走，放 P3。
- 产物按文字搜索：后端没有，记为后端缺口。

## 和设计、计划不一样的地方（按后端来）

- 映射行上没有「增量」：增量运行要指定文件（`file_refs`，生活事件、订阅流水线用），只带模式会回 422；映射行给「全量」（扫描这个目录再生成，要映射开着）和「修复」（重写已经生成的文件，关着也能跑）。
- 任务的「启用」只管定时（`strm_tasks.py` 的 `schedule_in`、排程开关），停用了照样能手动运行；没有开着的映射时「立即运行」不能点。
- 设计写有产物后云盘根、输出根置灰：任务映射改目录后端是允许的（`store.update` 只把换账号、模式、模板、简洁命名算换归属），只有换账号回 422；改了目录或删了映射，下次运行成功后，挪到新位置的旧文件会删掉。

## 任务

- T1 接口层 `api/media/strm.ts`。
- T2 STRM 视图模型：任务行（映射对上 profile）、状态和模式的中文、播放方式、定时说明、产物状态。
- T3 路由 `/admin/strm`、媒体组加「STRM」、二级分段（任务 / 产物 / 分享播放 / 设置）、能力开关。
- T4 任务列表：拓扑行（账号 → 云盘目录 → 输出目录，每条映射的开关和产物数）、定时和上次结果、立即运行、映射的增量 / 修复、归档、运行记录。
- T5 新建 / 编辑任务抽屉：账号（建好后不能换）、映射（目录选择器、输出目录、开关、增删）、播放地址、定时、超时、收尾。
- T6 其他生成配置（不属于任何任务的 profile）：列表、运行、归档。
- T7 产物：按 profile、状态筛，分页，轮换播放授权。
- T8 分享播放：最近接收、撤销 / 重签、立即清理。
- T9 设置：STRM 默认值、URL 参数、分享播放和并发。
- T10 命令面板、e2e、手机、门禁、截图、临时后端联调、PR、CI、合并。

## 进度

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
