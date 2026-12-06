# 原生媒体前端 P1a：订阅

- 日期：2026-12-05
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md` 第 6.2、7、8、9 节。
- 分支 `feat/native-media-subscriptions-p1a`，工作树 `.worktrees/native-media-subscriptions`，叠在 P0（#337，`feat/native-media-frontend-p0` b0e7e186）上。#337 合进 main 以后，用 `git rebase --onto origin/main b0e7e186` 挪到 main 上。
- 用户 12-05 同意先叠在 #337 上做，不等后端合并。合并顺序 #344 → #337 → 本 PR，每个都要用户点名。
- 12-06 #344、#337 已合进 main（5fd9b159、d87621ae），本分支按上面的命令挪到 main 上，PR 的 base 是 main；本 PR 合并仍要用户点名。

## 约定

- 一个任务一个提交，先 RED 后 GREEN；RED 写在下面的进度表里。
- 单测命令：`cd $WT/frontend && PATH=/tmp/snh-pnpm-shim:$PATH pnpm exec vitest run <文件>`。
- 只格式化本 PR 新建的文件和 origin/main 上本来就干净的文件（P0 记过的 6 个脏文件不动）。
- 取值表（状态、来源、单位、原因码）先在 Codex 工作树 `git grep` 后端的取值来源，夹具用后端真实取值（P0 第二轮联调的教训）。
- 合同 SHA-256 前缀 735c7399（12-05 15:23 从后端 20b54cee 导出核对过）。后端改了订阅接口就重导、重生成类型。
- 12-06 在后端 3663f801 重导是 4a7d98d3，和 735c7399 只差 `WorkerHealth.capacity`、`JobView.cancel_requested_at`，订阅接口没变；#337 合并前已按 4a7d98d3 重生成类型（dcf19a77），挪到 main 后 typecheck 通过。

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
- 自选来源的 `run_exclusion`：用例算出了「这条来源这轮用不上」（停用了、网盘不在来源范围、要秒传但没开……），TG 机器人会提示；HTTP 路由的 `ManualSourceChange` 没声明这个字段，响应里被丢掉，网页拿不到。要后端把它加进响应模型，前端再显示。
- 季集记录没有文件名、大小、质量（见下面「偏离设计」）。
- 自选来源的 `next_check_at` 是这次核验结果的过期时间（有效 1 天、其他 5 分钟，`search.py` 的 `_source_recheck`），后端不会到点自己再核验，只有点「重新核验」才会；改链接、停用 / 启用会清空。名字像「下次核验」，界面写成「结果多久过期」。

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
| T8 | d6e8e70f | 导入失败；变异 8 条全失败（各破坏一条规则：任务事件按版本去重、只在已读范围内插入、离开留 2 秒缓冲、详情先探游标、版本冲突先重读、归档的移出列表、复用进行中的请求、离开时退订而不是停流） | 19 通过；事件流加 `stopIfUnused`，11 通过 |
| T9a | 0614b3f5 | 导入失败（卡片、列表页各一次），展示规则新用例 5 条失败；变异 4 条全失败 | 卡片 6、列表页 7、展示规则 15 通过 |
| T9b | 89aed5a3 | 新用例先失败：接口 1 条（批量结果的游标）、store 1 条、结果抽屉 1 条、列表页 3 条；变异 8 条，「运行全部不先确认」第一轮没杀掉，补断言后全失败 | 列表页 10、结果抽屉 4、store 20 通过 |
| T10a | d11aed68 | 没先跑 RED（先写了实现），用变异补证：8 条里「自选来源跟着保存」第一轮没杀掉，补用例后全失败 | 9 通过 |
| T10b | c115bc68 | 表单模型 2 条新用例先失败；三个组件先写了实现再写用例，第一轮 4 条失败是组件和用例自己的错，不算 RED，用变异补证 7 条全失败 | 表单模型 11、组件 8 通过 |
| T10c | c7b476dd | 导入失败（抽屉、作品展示各一次），store、列表页新用例各 1 条先失败；`serverErrors` 先写了实现、没单独跑 RED；变异 6 条全失败 | 抽屉 6、作品展示 2、store 21、列表页 11 通过 |
| — | 009f8019 | 对后端 `inventory.py`：`waiting` 是选了但还没播出，原来写成「转存中」；改文案的用例先失败 1 条 | 展示规则 15 通过 |
| T11 | 1b1033d4 | 导入失败（季集矩阵、运行记录、详情页各一次）；顶部组件先写了实现、没跑 RED，用变异补证 15 条全失败；详情页第一轮 2 条失败查出真问题：切路由时 route 先变、页面后卸载，卸载时靠 route.params 退订会漏掉；变异：详情页 14、季集矩阵 14（「季名不用 TMDB」「选了的季不画」第一轮没杀掉，补用例后全失败）、运行记录 11 全失败 | 详情页 8、季集矩阵 6、运行记录 3、顶部 3 通过；全量 206 个文件 2291 通过 |
| T12 | d99b6a8f | 导入失败（搜索展示规则、自选来源、搜索预览各一次），原因码中文的新用例 1 条、详情页新用例 2 条先失败；自选来源实现后第一轮 3 条失败是组件和用例自己的错，不算 RED；变异：搜索展示规则 17 全失败，自选来源 25 条里「秒传原因丢」「磁力写成分享」、搜索预览 18 条里「不轮询」「换任务不清」「卸载不停」、详情页 7 条里「发起中不标」第一轮没杀掉，补用例后全失败 | 搜索展示规则 8、自选来源 6、搜索预览 6、详情页 10 通过；全量 209 个文件里 2 个页面用例在负载 50 左右时超时，单跑 3 次都过，负载降下来后全量通过 |
| T13a | 62086c87 | 表单分区名的新用例 1 条、编辑组件导入失败、详情页新用例 2 条先失败；编辑组件实现后第一轮就全过；变异：编辑组件 19 条里「按当前版本发」「只读也能存」、详情页 6 条里「归档了也能编辑」「卸载不撤离开守卫」第一轮没杀掉，补用例后全失败 | 表单 12、编辑 6、详情页 12 通过 |
| T13b | 16da83e6 | 重找对话框导入失败，详情页新用例 1 条先失败；变异：对话框 11 条里「空着不算整季」没杀掉，查下来是多余的判断（空串本来就解析成整季），删掉；详情页 5 条里「选了的季不用」没杀掉，补用例后失败 | 对话框 5、详情页 13 通过 |
| T13c | e1598413 | 清理展示规则、归档对话框导入失败，详情页新用例 2 条先失败；变异：22 条里「另外勾的不排除默认会删的」「认不出的动作不跳过」、后加的「关了再开按当时状态换界面」第一轮没杀掉，补用例后全失败；详情页 5 条全失败 | 清理规则 2、对话框 7、详情页 15 通过 |
| T6b | 44ecd216 | 目录动作接口导入失败，选择器新用例 6 条先失败；变异：接口 5 条里「取消后还轮询」没杀掉，查下来等待后的那次检查是多余的（下一轮开头会查），删掉；选择器 15 条里「新建在错的地方」没杀掉，补用例后失败 | 接口 4、选择器 12 通过；全量 214 个文件 2350 通过 |
| T14 | 399fd3e2 | 导航、顶栏、页头新用例 5 条，列表页 `?runAll=1` 1 条，路由 1 条先失败 | 29、12、1 通过；全量 215 个文件 2357 通过 |
| T15 | ba2a05b5 | 验收已有行为，第一次就过；用变异补证：覆盖保存用旧版本、丢掉已有订阅的 ID、「媒体」指回去重、立即运行取反，对应的 4 个用例都失败，其余用例照过 | 三个文件 24 个用例通过（新增：订阅 4、导航 1、手机 1） |
| — | a4384cbd | 对照后端控件矩阵补三处：季集矩阵每季计数 2 条、自选来源说明 1 条、整理说明 1 条先失败；变异 4 条全失败 | 季集矩阵 8、自选来源 6、表单 9 通过；订阅目录 181 通过 |
| — | c3fcca36 | 「存到」写成「115 · pan115 · 9f3c2a」：账号显示 1 条、详情页 3 条、列表页（账号筛选）1 条先失败；变异 8 条全失败 | 账号显示 4、详情页 16 通过；订阅目录 186 通过 |
| — | e1c9eeb6 | 自选来源的 `next_check_at` 写成「下次核验 马上」，后端没有到点自动核验：2 条先失败；变异 3 条全失败 | 7 通过 |
| T16 | 8a38e369 | 截图自查：320 宽详情 tab、390 宽候选筛选折成两行字，手机 e2e 2 条先失败；变异：不滚到当前 tab、筛选按钮会收缩都失败；「tab 去掉不折行」没杀掉，按钮不收缩时本来就不折行，留着当保险 | 2 通过 |
| T16 | 8a5d3206 | 截图自查：手机上季集一行在格子边上截断，看不出后面还有集；单测 2 条先失败；变异 6 条全失败；e2e 验真排版，去掉类名绑定、去掉 CSS 变量两个变异都失败 | 单测 10、e2e 1 通过 |
| T16 | 758c15ca | 截图自查：新建第一步底栏是一条空栏；1 条先失败；变异 1 条失败 | 6 通过 |
| T16 | 6dec5795 | 截图自查：编辑页吸底保存条的 background 拿渐变当渐变色标，整条作废，手机上字和按钮压在表单上；e2e 1 条先失败（底色、模糊都没有） | 1 通过 |
| T16 | 08ada776 | 截图自查：候选头上的不用原因和下面「质量：」重复；1 条先失败；变异 2 条全失败 | 8 通过 |
| T16 | 62f1ba0c | 临时库联调：没配 TMDB 时搜索回 502 `UPSTREAM_ERROR`，抽屉写成「没搜到」；1 条先失败；变异 2 条全失败 | 7 通过 |
| — | 6cf12d16 | 挪到 main 后跑仓库级 `tests/contract`：`test_frontend_no_scattered_fetch` 按子串查 `fetch(`，订阅 store 的 `queueRefetch(` 等命中，1 条失败；同 #337 改名 | 这条通过，`tests/contract` 4546 通过；订阅单测 186 通过 |

## T16 验证

- 截图自查：夹具造已配置状态，桌面 1440×900、手机 390×844 各截列表、详情、自选来源、搜索预览、编辑（另加一张视口截图看吸底保存条）、新建两步、重找对话框。查出的 5 处见上表 T16 行。夹具自己的错（编造的原因码 `QUALITY_BELOW_MINIMUM`、来源写成 `telegram`、能力表没开搜索来源）只改了截图脚本，后端真实取值是 `QUALITY_RESOLUTION_BELOW_MINIMUM`（`domain/media_workflows/policies.py`）和 `tg`。整页截图里顶栏和吸底保存条画在页面中间，是整页截图的假象，视口截图正常。
- 临时库真后端（后端 3663f801，18051 / 5183，没有任何凭据）：空列表、新建抽屉搜索和热门（没配 TMDB，都回 502 `UPSTREAM_ERROR`）、运行全部的确认、不存在的订阅都正常；只有「没搜到」文案不对（62f1ba0c）。已配置状态只能看夹具，等 B12。
- 门禁（挪到 main d87621ae 之后重跑）：`pnpm lint` 0、`pnpm typecheck` 0、`pnpm test:unit` 215 个文件 2376 通过、`pnpm build` 通过、全量 e2e 108 通过（chromium + mobile-chrome）、`tests/contract` 4546 通过。

## 控件矩阵核对

- 对照后端控件矩阵（`docs/evidence/2026-12-03-subscription-full-surface.md`）补的三处见 a4384cbd。
- 矩阵里的「每页条数」：列表用游标「加载更多」，没有页码和每页条数。
- 「快速创建」：就是新建抽屉，没有另一个入口。
- `TmdbPicker` 没单独抽成组件：作品搜索和热门只在新建抽屉里用。
- 「设置」标签（订阅默认值、TMDB 智能目录规则等）放 P1b。

## 偏离设计的地方

- `SeasonEpisodePicker`、`QualityPolicy` 只有订阅用，放在 `features/subscriptions/components/`（设计写的是 `features/media/components/`）。共享的 `TriState`、`ByteSize`、`CronField`、`OrderedToggleList`、`CloudDirPicker` 和目录接口 `api/media/directories.ts` 仍在共享目录。
- T6b（目录新建、改名、删除）挪到 T13 之后：订阅表单只需要选目录，目录动作要走预览、确认两步，单独做。
- 质量优先顺序没列到的标签后端只给低分，所以界面上关着显示，保存只写打开的，不把它们补进顺序。
- 合同里清理预览的模型名是 `Preview-Input` / `Preview-Output`（后端有两个叫 Preview 的模型，导出时靠后缀区分）。后端改名会让别名失效，typecheck 能查出来。
- T9、T10 各拆成几个提交（T9a / T9b、T10a / T10b / T10c），每个提交单独能跑过测试。
- 目录搜索后端要求 `media_type`，新建抽屉没有「全部」，只能在剧集、电影之间切。
- 新建和编辑表单不放「来源提供方」（`source_providers`），跟默认设置走。
- 季集记录里只有 `file_id` / `artifact_id`，没有文件名、大小和质量：电影的「版本列表」先只写保存情况、网盘文件 ID、STRM 产物和核验时间；剧集格子的详情同样只写这些。
- 详情页顶部的海报和背景用按 TMDB ID 取色的底板（B9 之前订阅没有图）。
- 归档：设计写的是「归档 → 预览 → 确认」。后端归档（DELETE）时按订阅默认设置的 cleanup 自动排清理、不经过预览，所以对话框先读默认设置、写明会自动删什么，「先看看要删的」只用来看；另外想删的在归档后按新版本预览、确认。没读到默认设置不让归档。
- 搜索预览的任务 ID 放进地址（`?search=`），刷新、分享都能接着看；候选只读，不在前端算分。
- 编辑标签打开过就一直挂着（`v-show`），切标签草稿不丢；有没保存的修改时离开页面、换订阅先确认（组件里注册 `router.beforeEach`，卸载时撤掉；只切标签不问），关浏览器页面也提醒。
- 命令面板的「新建订阅」「运行全部启用的订阅」走地址参数 `?new=1`、`?runAll=1`，到了订阅页照常走确认。
- 目录动作的预览也是任务：任务成功前读计划回 409 `PLAN_NOT_READY`，失败原因在任务上，所以前端每秒读一次 `/jobs/{id}` 等它结束再读计划。
- 自选来源不让选资源类型（分享 / 磁力），后端按链接认；认不出时写明。
- e2e 的订阅假后端单独放在 `tests/e2e/subscription-helpers.ts`，接在 `mockNativeMedia` 之后，没接的接口交还给它。
- 手机上季集仍是每季一行横向滑（设计第 7 节），另加了两端淡出提示还能滑；详情 tab 和候选筛选放不下时也在栏里横向滑，当前 tab 自动滚到能看见。
