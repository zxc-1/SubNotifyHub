# 原生媒体后端剩余风险收尾（2026-12-05 晚）

承接 12-05 下午 #337 联调 8 条（cb9c450c）汇报里列的剩余风险。用户 12-05 晚：「先合并，然后解冲突，然后解决上面所有的剩余风险」。约束不变：只改后端、不碰生产和开发数据、不向真实外部服务发请求、不新增依赖、先 RED 再 GREEN、不删测试不改弱断言、不用 --no-verify。

12-06 凌晨用户又说：「这两个pr解完冲突，没问题的话，不用等我点名合并了，你直接合并就行」。这两个指 #344（本分支）和 #337（前端 P0）：解完冲突、验证和 CI 都过了就直接 squash 合并，顺序 #344 → #337。其余 PR（B9/B12 等）合并仍要点名。

## 合并与冲突

- 「先合并」按上次汇报列的「可以合」：#342（8ef63be1）、#345（0c37d378）squash 进 main；合并前在临时工作树预演全量 14975 passed。
- 「解冲突」：main 0c37d378 合进本分支（2c65fee6）。唯一冲突 `tg_bot/common/url_patterns.py`：#349 的 re0.me 规则搬进 `integrations/hdhive/urls.py`，`url_patterns.py` 继续只转导出。
- 合并后全量里挂的 `test_bot_admitted_share_flows` 是本分支用例混用真假时钟（ba013102 修，探针复现）；7 个 Hypothesis「生成太慢」是机器负载 35–43 造成的，单独重跑全过。
- 原生 OpenAPI 地址只认 re0.me（6f107f31）：停放的 hdhive.com 收不到应用密钥和令牌。
- #337 和本分支之间还有一处语义冲突：#337 的 `frontend/src/types/media.generated.ts` 文件头记的合同 SHA 是 735c7399，本分支导出的是 4a7d98d3，两边都进 main 后 `tests/contract/test_native_media_frontend_types_contract.py` 会失败。#344 合并后，#337 合进新 main 并重新生成类型，前端门禁和这条契约测试都过了再合。
- 结果：#344 于 12-06 squash 进 main（5fd9b159）；#337 合进新 main、按新合同重生成类型，另修了合在一起才失败的仓库级 fetch 契约测试（`api/media/events.ts` 列为有意的例外，store 里两个函数改名），PR CI 和 force_full（17598 passed）都过了，12-06 squash 进 main（d87621ae）。

## 逐项做法

| 编号 | 风险 | 做法 | 状态 |
| --- | --- | --- | --- |
| R1 | 错误码没有中文默认说明时，任务原因显示错误码本身；处理程序抛出的异常说明没带进任务原因 | domain 层加错误码中文说明表（310 个），统一出口：说明含中文就用说明，否则用表里的，表里没有用带错误码的中文兜底。任务视图、任务失败原因、媒体接口错误信封都走它；扫描源码的完备性测试防止以后漏 | 完成 13c7d474 |
| R2 | 批量订阅、搜索部分完成没有具体错误码，只显示占位码 | 批量订阅给 `SUBSCRIPTION_BATCH_PARTIAL` 和「N 个里 F 个失败」；搜索按原因给首个没返回完整结果的来源的错误码 / 待人工确认的原因 / 命中预算 / 候选被截断 | 完成 dff280dc |
| R3 | 计过 0 的步骤之后只报状态，会显示 `processed: null` | 不改表：`checkpoint_in` 把上一次 checkpoint 里的计数字段带进新的 checkpoint，视图照旧按 checkpoint 判断「计过数」 | 完成 0736967e |
| R4 | 改动前的维护任务，步骤名停在「维护操作」（名字记在 checkpoint 里） | 维护操作的名字挪到 services 层生成；视图遇到没有名字的 `maintenance:*` 步骤，用操作回执里记的操作补名字 | 完成 acb2bf17 |
| R5 | 跑门禁后工作树留下空目录 `data/deadletter`、`data/poster_cache` | 根因是预检用例只替换了 `data_paths.path_writable`，`bootstrap_preflight` 自己导入的那份照样建目录。原定从 main 单独开 PR；用户允许 #344 直接合并后改为放进本分支，随 #344 进 main | 完成 44887185 |
| R6a | 迁移带校验和，回滚要把库和 `keyring.json` 一起恢复 | `apply` 先拿独占维护锁，有待执行迁移时先写一批备份：库副本 + `keyring.json`（保留权限）+ 带 SHA-256 的清单；新增 `restore` 命令，校验成对、库副本版本已知、密钥环能解开库里的凭据后，在停机状态下换回。这次升级另按手册停机整目录拷贝 | 完成 ea1562eb |
| R6b | 热榜两张表和热榜新功能（每轮上限、Emby 跳过、黑名单、TMDB 榜单、运行记录）不受开关控制，默认路径比 main 多读写 | 新增重启生效的 `HOTLIST_AUTOMATION_ENABLED`，默认关。关时不建这两张表、不读黑名单、不写运行记录、不出 TMDB 榜单、自动化接口回 404，默认路径和 main 一致 | 完成 7b8a383c、07276960 |
| R6c | 原生登录（Forward / Rex 走原生时）用自己的限流器：按直连 IP、10 次 / 300 秒、键满了新用户一律 429，没接 #323 | 改用 main 的 `LoginGuard`：按可信代理取 IP、5 次 / 600 秒、先记失败再校验密码、MediaHelp 以外的原因不计失败、限流回 `LOGIN_RATE_LIMITED` + 通知节流；删掉自带的限流器 | 完成 f9c14ef9 |
| R6d | B9（订阅海报）/ B12（造数据命令）没做 | 按 12-05 定的方案做；#344、#337 合并后从新 main 开分支和草稿 PR，合并要点名 | 完成，分支 `feat/native-media-subscription-artwork`（a41ddbdd、79128390、6b31891a、87bba427、0f811636），见下节；合并要点名 |
| R7 | `test_organization_absolute_paths.py::test_absolute_rule_executes_from_cloud_root_and_freezes_root[move]` 偶发 | 原因：`_components` 用真时钟、租约 1 秒，满载时进程停顿超过 1 秒心跳来不及续，租约过期后任务停在 reconciling。探针（第一次 move 前 `time.sleep(1.2)`）让原代码 [copy] / [move] 稳定失败；租约放长到 60 秒后带探针 46 passed | 完成 cc0cef3e |

## B9 / B12（后续分支）

- B9 选 A：迁移 019 给 `mw_subscriptions` 加 `poster_path`、`backdrop_path`（TMDB 相对路径，CHECK 只认 `/` 开头）和 `year`；订阅每轮运行读到 TMDB 详情时写入（在租约栅栏里写，不涨 revision），不是 TMDB 相对路径的值不写。订阅、TMDB 目录搜索和详情、推荐返回 `poster_url` / `backdrop_url`：先暖进 poster_cache 给 `/poster_cache/` 地址，缓存不可用或出错时给 TMDB 原图地址，不经过会把地址换成 `[REDACTED_URL]` 的文本清洗（#314 秒传海报丢过）。019 之前的订阅用 `tools.media_workflows_artwork backfill` 补，只拿共享维护锁、TMDB 答不上来的列出来并退出码 1。分析分组和搜索候选没做：它们手上没有 TMDB 图片字段。
- B12：`tools.media_workflows_seed --data-dir <新的空目录>` 在进程里走真实的路由和任务处理，造出账号、目录、STRM、4 个订阅和各状态的任务，最后暂停领取和调度；断网、凭据引用不是 `CLOUD115_COOKIE`、来源是磁力、海报本地生成，起后端以后不会自己去连网盘或 TMDB。回归里用真实的 `MediaWorkflowsRuntime`（默认的 115 网盘适配器）打开种子：订阅海报从缓存出、网盘操作回 `CREDENTIAL_UNAVAILABLE`、暂停的队列不领新任务、全程零联网尝试。
- 合同 SHA 从 4a7d98d3 变成 ac4008e8（订阅、目录详情、推荐多了可选的 `poster_url` / `backdrop_url`，订阅多了 `year`），前端类型同一分支重生成；前端代码不用改，P1a 订阅页可以直接用这几个字段。

## 验证

每项先 RED 再 GREEN，一项一个提交。全部做完：全量 pytest、`npm run pr:gate`、合同重导（R1–R7 不改合同；B9 改合同，只在后续分支）、pre-push，推送后看 PR CI，再手动跑一次 force_full。
