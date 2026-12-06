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
| T1 接口层 | 61bb52a7 | 模块不存在 | 3 通过；变异 6/6 |
| T2 显示规则 | e62d9b76 | 模块不存在 | 8 通过；变异 8/8（2 个补用例后杀掉） |
| T3 路由、标签、外壳 | 7e6f4a07 | 导航 / 路由 / 页头 3 + 1 失败 | 28 + 3 通过；变异 4/4 |
| 重构：JobRunList | a2aaef2a | 行为不变 | run-history、订阅详情 19 通过 |
| T4 任务列表 | f9687142 | 4 失败 / 9 | 10 通过；变异 12/12（3 个补用例后杀掉） |
| T4 修正：全量 / 修复、停用能跑 | 8db9eb94 | 4 失败 / 11 | 11 通过；变异 5/5 |
| T5 编辑抽屉 | 176f6a5c | 草稿、抽屉模块不存在；保存 6 失败 / 17 | 草稿 19、抽屉 13、STRM 目录 66 通过；变异 62/62（5 个补用例后杀掉） |
| T6 其他生成配置 | b82ab35f | 3 失败 / 22；显示规则和错误码 5 失败 / 26 | STRM 目录 73 通过；变异 11/11 |
| T7 产物 | 57e5cf4b | 组件不存在；1 失败 / 9；任务页链过来 1 失败 / 22 | STRM 目录 82 通过；变异 20/20（1 个挪到组件上杀掉） |
| T8 分享播放 | 900aac94 | 模块不存在；1 失败 / 9；加载更多换筛选 3 失败 / 20 | STRM 目录 93 通过；变异 15/15（1 个补用例后杀掉） |
| T9 设置 | f8ffe9af | 模块不存在；草稿 1 失败 / 12；外壳 soft 1 失败 / 4 | STRM 目录 116 通过；变异 33/33（6 个补用例后杀掉） |
| T10 命令面板 | 645b9bda | 1 失败 / 8 | 8 通过；变异 1/1 |
| T10 e2e、手机 | 189effe0 | 手机 320 宽产物页横向溢出 127px | strm.spec 6 通过，手机通过 |
| T10 e2e 跟进：媒体组标签加 STRM | 6d258cd7 | 推送前全量 e2e 1 失败 / 120 | nav-native 4 通过 |
| 联调修：窄屏其他生成配置的按钮 | 0103e0e7 | 手机 390 宽溢出 25px | 通过；去掉第二条规则的变异被「按钮在内容下面」断言杀掉 |
| 联调修：播放地址说明不重复报错 | 6b5cf945 | 1 失败 / 14 | 14 通过；变异 2/2 |
| 联调修：「在排队或在跑」 | 444b4147 | 3 失败 / 32 | 32 通过 |
| 联调修：202 回执带「查看任务」 | c4fba22b | 5 失败 / 43 | STRM 目录 116 通过；变异 12/12（1 个补用例后杀掉） |

## 临时后端联调（12-06）

临时数据目录 + 造数据命令起 18051，调度暂停领取，看各页真实请求：

- 新建任务：种子账号的凭据后端不认，回 503，抽屉写「这个网盘账号现在用不了：先到「配置 → 网盘」重新核验」；输出目录填 /etc 回 422 `PATH_OUTSIDE_ALLOWED_ROOT`，写不在允许范围。
- 其他生成配置跑修复：回执「修复「演示 STRM」：已受理，进了队列」，「查看任务」打开作业详情（STRM 修复，排队中）。
- 换授权：配置有一轮排着，回 409 `JOB_ALREADY_ACTIVE`，提示「有一轮生成在排队或在跑」。
- 设置：两块各自保存、刷新后还在、恢复默认。手机 390 宽三页不横向溢出。
- 联调发现并修掉 4 处（上表「联调修」）。

后端观察（没改后端）：profile 的全量 / 修复每点一次都新建一个作业（`application/usecases/media_workflows/strm.py` 里 `run_key = uuid4().hex`），联调库里同一个 profile 有两个排队的修复；任务的「立即运行」有一轮在跑时会关联到它。
