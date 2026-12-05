# 原生媒体后端审计整改（2026-12-04 开工）

承接 12-04 20:20 只读审计。只在 `codex/native-media-backend` 工作树内改动；不部署、不连生产、不向真实外部服务发请求、不新增依赖。行为改动先 RED 再 GREEN；不删测试、不改弱断言、不加 skip/xfail；不往 `tools/baselines/check_layering.txt` 加条目，不放宽 modularity 阈值和热点清单。

## 开工前

- [x] 无其他线程写入：20:15:41 后无文件变更，无 pytest/编辑器进程，Codex 主线 20:06 结束。
- [x] 全量备份 `~/Backups/SubNotifyHub/native-media-20261204-205517.tar.gz`（600，4676 个文件，sha256 `9b01b986d708dbb46770dc4c1e6ceb1accb6457da94e7722e1909f8c8fc4b957`）；旁边有 `.tracked.patch`、`.untracked.txt`（482 行）、`.status.txt`。
- [x] 基线：全量 24 failed / 15825 passed / 8 skipped（410 s）；ruff check 12 个错误、format 12 个文件；layering 23 条；modularity 112 个 C901（含测试）+ 20 处超长；swallowed 0（565 个文件实扫）；human-readable-logs 通过；热点门禁 api/webhook.py、douban_hotlist 4 处。

## 任务

1. 六块收尾（另加进行中的 Emby 删除合并窗口、Bot 整理目标）
   - [x] 逐块盘点完成度
   - [x] TG 监听转发：差得多，另存补丁和文件包后从工作区摘掉，记录恢复步骤
   - [x] Emby 删除合并窗口：补完成功通知；旧测试改为跨过 3 秒窗口再认领
   - [x] Bot 整理绝对路径回归
   - [x] 迁移清单测试按 017 更新
2. [x] 仓库级契约 / 门禁测试 10 个
3. 提交门禁：layering 23 条、modularity、ruff
   - [x] layering 清零，基线文件仍为空：订阅后端搬到 application、旧后端由 bootstrap 注册；通知格式搬到 services，TrackedDelivery 由运行时注入发送函数；BTIH 归一和分享链接解析是纯逻辑，搬进 domain；离线下载、分享接收、内置搜索来源、HDHive 链接解析和来源、配置探测用的 HTTP、Emby 代理的播放处理都由组合根（`services/media_workflows/runtime.py`、`api/media_emby_proxy.py`）注入，端口协议放 `ports/media_workflows/`
   - [x] modularity：596 个改动 / 新增 Python 文件（含测试）`check_modularity --paths` 通过，阈值和热点清单未动。订阅流水线拆成 `subscription_pipeline.py`（1083 行）+ `subscription_steps.py`（检查点按本次尝试取值）+ `subscription_finalize.py`（收尾 mixin）+ `subscription_organizer.py`；`_saved` 拆分前后在 2 万组随机检查点上结果一致；`test_cutover.py` 里的播放回滚用例移到 `test_cutover_playback.py`，7 个测试文件拆分前后收集到的 95 个用例名不变、全部通过
   - [x] ruff check / format 全仓干净（`services/media_workflows/config.py` 只差格式，AST 不变）
   - [x] 分享链接解析去重：集成层的 `account_share_credential` / `share_credential` 副本删除，调用方改用 `domain/media_workflows/share_links.py`
4. API 合同：DELETE 统一 `expected_revision` 查询参数、资源式路由、模型名去前缀、SubscriptionView 海报字段、重新导出合同
   - [x] DELETE：有版本的对象一律必填查询参数 `expected_revision`（maintenance-tasks、strm-tasks、strm-profiles、subscriptions、整理规则 / 模板、cloud-accounts 另带 `force`）；分享播放授权撤销（单向且幂等）、重命名历史清空（整表清空的追加日志）不带版本，理由写进契约测试 `tests/contract/test_native_media_route_style_contract.py`
   - [x] 资源式路由：strm-conversion 改为 `/tasks`、`/tasks/{id}`、`/tasks/{id}/cancel`、`/tasks/cleanup`、`/samples`、`/directories`、`/previews`；life-monitor 去掉 `POST /{action}`，启停走 `PATCH enabled`，重启 `POST /restart`
   - [x] 模型名：去掉 10 个带模块前缀的导出名（`_Episode`、`TemplateList`、`_Confirm`、`CleanupRequest` 撞名），生活事件 `AccountView` 改 `LifeMonitorAccountView`；契约测试拦模块前缀和 `___N` 去重后缀
   - [ ] SubscriptionView 的 poster_path / backdrop_path / year：**12-05 定了做法 A**，放在本分支合并后的后续 PR。库里没有存过订阅的海报和背景图（TMDB 详情只在每轮运行时现取，运行的 metadata 步骤只存了 year，且随任务保留期删除）。两个做法：A 新增正向迁移 019 给 mw_subscriptions 加三列，每轮运行写入；B 不改表，从最近一轮的 metadata 步骤取，任务过保留期后会变空。涉及 schema，按全局规则先确认
   - 用户 22:00 补充（挡前端 P0，每条先 RED 再 GREEN，改完重导合同）：`tests/integration/media_workflows/test_frontend_p0_contract.py` 先 8 条全红，实现后 10 条全绿
   - [x] `/api/media/events` 无游标时从当前末尾开始（`EventStore.latest_id`，不低于保留水位），不重放保留期事件
   - [x] `/task-center`、`/jobs`、`/subscriptions`、`/deliveries`、`/health` 响应加 `event_cursor`（读列表前读取）；`/task-center/{engine}` 单页不带，避免和汇总页模型分叉
   - [x] `jobs/display.py` 给全部 29 种任务类型配中文名（`strm.repair` 原先被统一显示成「STRM 生成」，一并改正）
   - [x] `/jobs`、`/task-center` 的 `state` 支持逗号分隔多值；未知状态 422；汇总页按各执行器自己的状态名取交集
   - [x] `capabilities.features` 补 automations、maintenance、life_events、strm_conversion、share_playback、notifications（通知按 API 规格 §2 带 tracked_channels / unsupported_channels / supports_images）；features 改成固定字段的模型
   - [x] automation-tasks、telegram-command-tasks（含 history）改游标分页（`cursor` / `next_cursor`）和 ISO 时间（`next_run_at`、`started_at`、`finished_at`）
5. 三个真相源（用户 21:15 已拍板，直接实施）
   - [x] 设计文档 `docs/superpowers/specs/2026-12-04-native-media-single-source-design.md`
   - [x] 热榜：只留 douban_hotlist，删除原生热榜（hotlist_models.py、018_hotlist.sql、测试、接线），未发布迁移可重排编号；补 TMDB 榜单来源、每轮新建上限、已在 Emby 跳过、按 TMDB ID 拉黑、运行历史；现有订阅 / 规则 / 忽略列表兼容
   - [x] Emby：地址和 Key 只认集成总线 EMBY_BASE_URL / EMBY_API_KEY；原生只留删除联动、合并窗口等行为设置；不存 emby_api_key，去掉多服务器增删改；postprocess 不再按原生表切换刷新目标
   - [x] 网盘账号：115 只读 CLOUD115_COOKIE，其他网盘只读秒传凭据库（netdisk_connections）；mw_cloud_accounts 只留名称、启用、默认目录、账号身份，凭据改引用，不再写 cloud_credential
   - [x] 正向迁移 018_single_source.sql（不动 001–004）；API 规格和运行手册已写 12-04 增补，合同待最后重导

6. 前端 PR #337 的合并条件和后续（用户 12-05 01:24 补充；不改 frontend/，每条先 RED 再 GREEN，仓库级 tests/contract 不能比改动前多失败）
   - [x] 重新导出合同：openapi.json 184 个路径、219 个操作（12-03 导出按同一算法是 176 / 211）
   - [x] B3 合同漂移契约 `tests/contract/test_native_media_frontend_types_contract.py`（本树没有前端类型文件时 skip 并写明原因）
   - [x] 调度台状态组合、事件 payload 形状：`test_frontend_p0_contract.py` 两条，原实现已满足，RED 用临时插件改坏实现取得
   - [x] 列表带 progress（`/jobs` 各视图、`/task-center`、`/task-center/media`，每页一次批量查询）
   - [x] 秒传项可空 `display_name`（只有分享链接时为 null，不带链接和提取码）
   - [x] `GET /jobs?view=history` 支持 `q`（task_name 子串不区分大小写，或 job_id 完全相等；游标绑定 q）
   - [x] B13：`TELEGRAM_LOGIN_INVALID` 401 → 409，`tests/contract/test_native_media_status_codes_contract.py` 扫描全部 `/api/media` 错误码不回 401
   - [ ] B9 poster_url / backdrop_url：12-05 定了做法 A（迁移 019 存 poster_path / backdrop_path / year，每轮运行的 metadata 步骤写入，另带回填命令；URL 走 poster_cache，返回前检查没被脱敏成 `[REDACTED_URL]`），和 SubscriptionView 海报字段一起放后续 PR
   - [ ] B12 造数据命令：12-05 定了和 B9 放同一个后续 PR

## 验证与提交

- [x] 全量测试（12-05 03:00，工作区）：15896 passed / 1 failed / 9 skipped，392 s；唯一失败是 `tests/contract/test_exception_metrics.py` 的 Hypothesis 生成过慢健康检查，8 进程负载下偶发，单独连跑 3 次 18 passed。仓库级 `tests/contract` 单独跑 4472 passed / 1 skipped（改动前 4460 passed，没有新增失败）
- [x] ruff check / format 全仓干净；layering OK（基线文件仍只有一个换行）；modularity、swallowed 按 596 个改动文件的相对路径实扫（swallowed 实扫 596 个、0 处）；human-readable-logs、热点门禁通过
- [x] `DATA_FALLBACK_ROOT=$(mktemp -d) npm run pr:gate` EXIT=0（pyright errorCount 444 为既有基线），`npm run clean` 通过
- [x] 按模块分 8 批提交（领域与端口、迁移存储与队列、领域服务、外部集成、应用用例、组合根与管理接口、旧入口适配与端到端测试、文档），每批提交时 pre-commit 全部通过，并在 `git archive HEAD` 导出副本跑门禁、导入本批模块、跑本批测试；第 3 批有 3 个测试经子进程调用的 CLI 和 `core.logging` 再导出依赖后续批次，已移到第 7 批。提交前扫描 650 个文件，只命中测试替身和占位值
- [x] 第 7 批提交后（44c416f3）在 `git archive HEAD` 导出副本跑全量：15874 passed / 1 failed / 9 skipped，297 s。唯一失败 `tests/unit/test_local_debug_data_paths.py::test_preflight_rejects_repo_data_paths_when_local_runtime` 依赖仓库根目录真有 `.git`：`bootstrap/bootstrap_preflight.py` 按名字导入了 `running_from_project_repo`，测试替换 `core.data_paths` 上的函数够不着它。main（b5239811）的导出副本同样失败，副本里放一个空 `.git` 目录后这个文件 8 个用例全过。导出副本比工作区少收集 22 个用例，全是 `test_no_deprecated_imports` 对 `docs/evidence`、`docs/research` 下探针脚本的参数化，这两个目录按要求不提交
- [x] 运行手册按用户 12-05 的决定挪到 `docs/superpowers/runbooks/native-media-backend.md`，`check-local-only-paths` 不改；手册里 78 个相对链接和 5 份规格 / 计划里的引用同步改了，顺带把迁移序列更新到 018，补上「升级后回滚镜像要连库和 keyring 一起恢复备份」和升级前在正式库副本上演练 `check` / `apply`。`docs/contracts/native-media-backend-v1.examples.json` 和 openapi.json 一样不提交：导出器生成的文件和它逐字节相同，契约测试也是现导到临时目录再校验
- [x] 第 8 批后（fb1392cd）导出副本全量：15874 passed / 1 failed / 9 skipped，315 s，唯一失败仍是上面那条依赖 `.git` 的用例
- [x] 第一次推送被 pre-push 的 pr:gate 拦下：`test_site_web_search` 断言提取码 `a1b2` 不在 `repr(result)` 里，而 repr 里的 `secret_ref` 是 `uuid4().hex`，那次恰好含 `a1b2`；`test_account_binding` 断言 `123` 不在 `repr(fresh)` 里，会撞上随机的 `binding_id`（每次约 0.7%）。06134382 把提取码换成 `k7mq`、账号 ID 换成 9 位数字，断言不变。临时插件把随机 ID 固定成含旧值时，改前 3 个用例失败、改后 49 个全过；让随机 ID 带上新值模拟泄漏，3 个用例照样失败
- [x] 推远端同名分支备份（12-05 04:11 推到 908233ad，当时定的是不开 PR、不合并）
- [x] 12-05 用户对「等你决定 / 剩余风险」9 条全部按建议做：B9 选 A、B12 一起做，放在本分支合并后的后续 PR；运行手册挪进 `docs/superpowers/runbooks/`（db4c56a5）；确认 telethon、python-socks 两个新依赖；把 main 合进分支后开草稿 PR 跑 CI，写明不要合并，合并顺序是本分支 → #337 → B9 / B12；偶发失败另开只改测试的 PR；生产不动，schema 以后先在正式库只读副本上演练、备份后再上
- [x] 合并 main（b4a36069，18 个提交）：d1285846，不 rebase、不强推。8 个文件冲突两边都保留；合并后语义对不上的 5 处跟着改：原生快速订阅回执改用 `finish_with_kb`（先补用例，改前 4 failed），测试跟上 main 拆开的 MediaHelp 登录、`/search` 的 TMDB Key 检查、选择回调只弹提示不改消息、回执用例的假 ctx 补 `user_id`，细节在合并提交说明里。合并后全量 17509 passed / 1 failed / 9 skipped，唯一失败是 main 上就有的 `test_ui_filter_properties` 偶发（hypothesis 把源码里的 TRUEHD 当标题生成）；ruff、门禁（合并提交里 287 个 Python 文件实扫）、pr:gate、pre-push（build、e2e 87 个）通过；重导合同，openapi.json 的 SHA-256 前缀仍是 735c7399，和 #337 的前端类型一致
- [x] 草稿 PR #344（标明不要合并）。偶发失败只改测试的 PR：#342（三类测试隔离）、#345（UI 过滤属性测试的标题生成器按 `_is_garbage_hint` 过滤，加守卫用例）。合并都等用户点名

## 进度记录

- 21:15 基线完成，计划建立；收到第 5 项决定，改为直接实施。
- 21:40 任务 1：TG 监听转发另存 `shelved-telegram-forwarder-20261204-205517.{tar.gz,patch}` 后摘掉（5 个文件）；原生热榜另存 `shelved-native-hotlist-…` 后删除（3 个文件）；Emby 删除合并窗口补上 `emby.delete` 结束通知（jobs.py 结束钩子改成表驱动）、旧测试跨过 3 秒窗口；Bot 整理恢复 `_destinations`；迁移测试按 017 更新。媒体目录 1994 passed。
- 22:30 任务 5 Emby、网盘账号完成：迁移 018_single_source.sql；`/api/media/emby/server` 单数接口；网盘账号不收凭据、DELETE 改查询参数；postprocess 只用集成总线。
- 23:10 任务 5 热榜完成：douban_hotlist 加 `tmdb_lists.py`（12 个 TMDB 内置榜）、`automation.py`（每轮上限、黑名单 / Emby 检查）、`emby_presence.py`、`store_automation_ops.py`（tg_bot 库新增 douban_hotlist_blacklist / douban_hotlist_runs）、管理接口 `/admin/api/hotlist/automation`；`pending_flow._consume_locked` 拆成准备 / 评估 / 提交三段。热榜相关 509 个测试 + 新增 12 个通过。
- 12-05 01:10 任务 3 layering 23 → 0；application 下 12 个文件的 15 个 C901 已拆（transfer_jobs、automations、directory_actions、emby_deletions、emby_proxy、maintenance、organization_settings、search、share_recognition、strm_tasks、strm、subscription_library），runtime.py 的 start / stop、pan115_offline 的 ensure_submitted / reconcile 已拆。API 规格加「2026-12-04 增补合同」，运行手册「Claude 前端交接」同步。
- 12-05 02:50 任务 3 收口：四个模块化子代理 02:16 被停（两个已完成并验证；订阅用例、测试拆分两个因接口报错中断），剩余的订阅流水线 / 生命周期和 4 个测试文件在主会话拆完；modularity、ruff、layering、静默异常、可读日志、热点门禁全部通过。PR #337 第 6、8 条实现转绿，规格 12-04 增补和运行手册补上 progress、q、display_name、401 → 409，合同重导。
- 12-05 03:40 代码分 7 批提交（3eaa8ef2 … 44c416f3），每批都在导出副本验证过；第 7 批后导出副本全量只剩上面那条依赖 `.git` 的既有失败。第 8 批只提交 `docs/superpowers/` 下 29 份规格和计划；运行手册和 examples.json 被 `check-local-only-paths` 拦下，留在本地等决定。
- 12-05 13:06 运行手册挪进 `docs/superpowers/runbooks/`（db4c56a5）。
- 12-05 14:18 合并 main（d1285846），14:24 推送（pre-push 全过），14:29 开草稿 PR #344；14:33 `test_ui_filter_properties` 偶发失败另开 #345。

## 测试改写说明（功能按决定移除，断言保留原意）

- `test_emby_servers.py`：多服务器增删改 → 单服务器设置跟随集成总线、换服务器后重新绑定。
- `test_emby_deletion_guard.py::test_deletion_windows_are_isolated_per_server` → 未绑定服务器的删除不进本服务器的合并窗口。
- `test_emby_proxy.py`：去掉「第二台服务器端口冲突」段，改测集成 Key 轮换后代理要求重启。
- `test_emby_notifications.py::test_unconfigured_native_refresh…` → 刷新目标不读原生表。
- `test_maintenance_tasks.py` 海报任务：两台服务器 → 运行中途集成总线换服务器，已冻结的任务仍用原服务器。
- `test_cloud_accounts.py` / `test_cloud_account_defaults.py`：多 115 Cookie、PATCH 轮换凭据 → 115 读 CLOUD115_COOKIE、其他读秒传凭据库、轮换即时生效、身份不符被拦、迁移来的账号要先核验。
- `test_managed_playback.py`：账号自带 Cookie → 绑定记录的是旧 Cookie 摘要。
- 依赖注入后的测试调整（断言不变）：直接构造 OfflineJobs、TransferCoordinator、SearchUsecase、ManualResourceCommands 的测试补上组合根注入的 `adapter_factory`、`receive_factory`、`builtin_sources`、`parse_link` / `source_factory`；公开 Telegram 页面的替身从 `search.telegram_http_get` 改挂 `search_sources.telegram_http_get`；`test_config_tools` 改替换 `runtime.http_get`；`test_bot_organization` 的 TrackedDelivery 替身接受运行时传入的 `call`。
