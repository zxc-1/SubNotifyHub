# 原生媒体前端 P1a：订阅

- 日期：2026-12-05
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md` 第 6.2、7、8、9 节。
- 分支 `feat/native-media-subscriptions-p1a`，工作树 `.worktrees/native-media-subscriptions`，叠在 P0（#337，`feat/native-media-frontend-p0` b0e7e186）上。#337 合进 main 以后，用 `git rebase --onto origin/main b0e7e186` 挪到 main 上。
- 用户 12-05 同意先叠在 #337 上做，不等后端合并。合并顺序 #344 → #337 → 本 PR，每个都要用户点名。

## 约定

- 一个任务一个提交，先 RED 后 GREEN；RED 写在下面的进度表里。
- 单测命令：`cd $WT/frontend && PATH=/tmp/snh-pnpm-shim:$PATH pnpm exec vitest run <文件>`。
- 只格式化本 PR 新建的文件和 origin/main 上本来就干净的文件（P0 记过的 6 个脏文件不动）。
- 取值表（状态、来源、单位、原因码）先在 Codex 工作树 `git grep` 后端的取值来源，夹具用后端真实取值（P0 第二轮联调的教训）。
- 合同 SHA-256 前缀 735c7399（12-05 15:23 从后端 20b54cee 导出核对过）。后端改了订阅接口就重导、重生成类型。

## 接口（来自合同，12-05 核对）

- 列表 `GET /subscriptions`：`title`（同时搜 title、display_name）、`lifecycle`（active / paused / archived）、`media_type`、`binding_id`、`progress`（complete / incomplete）、`cursor`、`limit`；响应带 `event_cursor`。
- 详情 `GET/PATCH /subscriptions/{id}`；归档 `DELETE ?expected_revision=`（有活动任务回 409）；`run`、`pause`、`resume` 带 `expected_revision`；`items`（`season`、`acquisition_state`）；`runs`（JobView 分页）。
- 批量 `POST /subscriptions/batch-{pause|resume|archive}`：`items[{subscription_id, expected_revision}]`，逐项回 updated / failed；`POST /subscriptions/batch-runs`（`scope=all_active`，202）和 `GET /subscriptions/batch-runs/{batch_id}/items`（created / reused / skipped / failed）。
- 自选来源 `GET/POST /subscriptions/{id}/sources`，`PATCH/DELETE /sources/{sid}`，`POST /sources/{sid}/revalidate`（202）；版本都用订阅的 revision；链接只回 `masked_ref`。带链接、密码的请求标成敏感。
- 搜索预览 `POST /subscriptions/{id}/search`（202）→ `GET /search-results/{job_id}`、`/candidates`（`decision`、`resource_kind`、游标）；任务没到终态回 409 `SEARCH_RESULT_NOT_READY`。
- 重找 `POST /refetch`：`seasons_episodes{seasons, episodes{季: "all" | 集号[]}}`，电影不带范围。
- 归档清理 `POST /cleanup/previews`（`cloud`、`strm`、`expected_revision`）→ `POST /cleanup/confirm`（`preview_id`、`digest`）。
- 新建 `POST /subscriptions`（201，`subscription` 和可选 `initial_job`；重复回 409 `SUBSCRIPTION_EXISTS`），作品来自 `/catalog/search`、`/catalog/{type}/{id}`（剧集季列表，`?season=` 读集）和 `/subscriptions/discover/{popular-movies|popular-tv|trending-mixed}`；默认值 `/subscription-defaults`；账号 `/cloud-accounts`；目录 `/directories`；STRM 配置 `/strm-profiles`；后缀 `/subscriptions/video-extensions`。
- 事件：`subscription.updated`（payload `state`=lifecycle、`revision`、`kind`），以及订阅类任务的 `job.*`（带 `subscription_id`）。
- 上次结果 `last_outcome`：任务结果的 `outcome`（complete / updated / no_update / search_incomplete / organization_review_required / strm_analysis_review_required / unlock_unknown / already_verified …），没有时是最近的错误码。

## 后端还没给的

- 海报（B9）：订阅没有海报字段，定在 #344 合并后的后续 PR。之前订阅卡用类型占位图；目录搜索和热门推荐用 TMDB 的 `poster_path` 拼 TMDB 图床地址（去重页的回退也是这样）。
- 造数据命令（B12）：同上。真后端联调只能看空状态和能建出来的订阅，已配置状态看夹具。

## 任务

- T0 准备：工作树、装前端依赖、基线全量单测。
- T1 类型别名和夹具：`types/media.ts` 加订阅相关别名；`tests/fixtures/media/subscriptions.ts` 按生成类型标注。
- T2 接口层 `features/subscriptions/api.ts`：读接口和写意图；单测核对路径、方法、请求体、查询参数（DELETE 的版本在查询参数）、敏感标记。
- T3 展示规则 `features/subscriptions/subscriptionView.ts`：生命周期、完成度、上次结果、来源标记、进度（`wanted` 为 null 写「总集数未知」）、季集格子、自选来源核验、批量结果、候选决定。
- T4 共享表单组件（`features/media/components/`）：`TriState`、`ByteSize`、`CronField`、`OrderedToggleList`。
- T5 `SeasonEpisodePicker`：季列表多选（含 S00），每季最小集、最大集、排除集，产出 `selection`。
- T6 `CloudDirPicker`：账号 + 面包屑 + 子目录分页（`/cloud-accounts`、`/directories`）；新建、改名、删除走目录动作预览和确认，放 T6b。
- T7 `QualityPolicy`：分辨率、HDR、编码顺序上下移动，排除项，六个评分开关；只读显示 `rank_components`。
- T8 订阅数据层 `features/subscriptions/store.ts`：列表（筛选、游标、事件更新、批量）、详情（订阅、季集、运行记录、自选来源）。
- T9 列表页：海报墙卡片、筛选、加载更多、批量模式（暂停 / 恢复 / 归档，逐项结果）、运行全部启用的订阅（结果抽屉分页读逐项结果）。
- T10 新建抽屉：找作品（搜索 / 热门）→ 选范围 → 存哪、怎么找；201 跳详情；409 `SUBSCRIPTION_EXISTS` 给已有订阅的链接。
- T11 详情页：顶部和动作（立即运行 / 暂停 / 恢复 / 搜索预览 / 重找 / 编辑 / 归档）、剧集季集矩阵 / 电影版本列表、运行记录（点开用任务中心的详情抽屉）。
- T12 详情·自选来源、搜索预览。
- T13 编辑（表单同新建第 3 步，版本冲突提示）、重找对话框、归档清理（预览 → 确认）。
- T14 导航和路由：媒体组加「订阅」并作为媒体默认入口；`/admin/subscriptions`、`/admin/subscriptions/:id`；按 `features.subscriptions` 开关；`subscription_backend=mediahelp` 时只读并写明；命令面板加「新建订阅」「运行全部订阅」。
- T15 e2e：`tests/e2e/subscriptions.spec.ts`（冒烟、新建成功、重复订阅 409 带链接、保存时版本冲突），手机项目跑一遍列表和详情；`nav-native` 跟上新导航。
- T16 验证和交付：`pnpm lint`、`pnpm typecheck`、`pnpm test:unit -- --coverage`、`pnpm build`、`pnpm test:e2e`；夹具造已配置状态，桌面和手机截图拼图自查；对临时库后端联调；推分支，开草稿 PR（base 为 `feat/native-media-frontend-p0`，写明叠在 #337 上、不要合并），等 CI 跑完汇报。

## 进度

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
| T0 | — | 基线全量 187 个文件 2142 通过 | — |
| T1 | a1d11d58 | 类型和夹具，没有运行时行为，靠 vue-tsc 核对 | typecheck 通过 |
| T2 | 7005fb99 | 导入失败 | 10 通过 |
| T3 | d8e192b2 | 导入失败 | 12 通过 |
| T4 | 0b436bbe | 导入失败 | 11 通过 |
| T5 | 2e7e1a6f | 没先跑 RED（先写了实现），用变异补证：选了 S00 不带特别篇、最大集小于最小集不判错，2 条失败 | 6 通过 |
| T6 | 5e70a63e | 导入失败（目录接口、选择器各一次） | 8 通过 |
| T7 | e01abd6f | 导入失败；变异：保存时不滤掉关着的标签，1 条失败 | 8 通过 |

## 偏离设计的地方

- `SeasonEpisodePicker`、`QualityPolicy` 只有订阅用，放在 `features/subscriptions/components/`（设计写的是 `features/media/components/`）。共享的 `TriState`、`ByteSize`、`CronField`、`OrderedToggleList`、`CloudDirPicker` 和目录接口 `api/media/directories.ts` 仍在共享目录。
- T6b（目录新建、改名、删除）挪到 T13 之后：订阅表单只需要选目录，目录动作要走预览、确认两步，单独做。
- 质量优先顺序没列到的标签后端只给低分，所以界面上关着显示，保存只写打开的，不把它们补进顺序。
- 合同里清理预览的模型名是 `Preview-Input` / `Preview-Output`（后端有两个叫 Preview 的模型，导出时靠后缀区分）。后端改名会让别名失效，typecheck 能查出来。
