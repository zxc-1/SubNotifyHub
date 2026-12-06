# 原生媒体后端改成独立完整（不再兼容 MediaHelp）

日期：2026-12-06　依据：同日审计（origin/main 10b69175，后端到 f837ae2d 没变）

## 目标

SubNotifyHub 自己就能完成订阅、搜索、转存、整理、STRM、Emby 联动和通知，全程不开 MediaHelp。用户确认（12-06）：

- 不要存量导入、旧 STRM 原位接管、入口切换核对。新功能在本项目里从零配置。
- MediaHelp 老接入（Forward/Rex 的 MediaHelp 登录、TG 订阅转发、`/notify/mediahelp`、`MEDIAHELP_BASE`、探活、`_init_mediahelp_runtime`）一起删。
- 生产 11-30 建的原生库（v004，只有导入的 24 条暂停订阅）弃用；部署时先备份再挪走。
- 前端由另一个会话做。后端改 `/api/media` 合同时，同一个 PR 重生成 `frontend/src/types/media.generated.ts`，并提前告诉前端会话。

## 决定

1. **库和密钥启动时自动准备。** 服务进程启动原生运行时时：库不存在就建；库落后就先按原有批次格式备份（库 + keyring.json + manifest，放 `backups/`）再升级；keyring.json 只在库里没有任何密文时自动生成，有密文却缺密钥照旧报 `MEDIA_KEY_MISSING`，不另造密钥。`tools.media_workflows_migrate` 保留给排障（check / backup / restore）。Emby 代理这类只读进程不建库、不升级。
2. **19 个迁移合成一份基线。** 功能没正式用过，唯一的生产库已同意弃用。基线从现有 001–019 在 SQLite 里重放后导出，去掉导入表 `mw_legacy_links`、计划类型 `strm_adopt`、动作 `adopt_strm`、密文用途 `legacy_strm_backup`。迁移机制（校验和、结构比对、升级前备份）不变，以后的改动从 002 往上加。旧历史的库启动报 `MEDIA_SCHEMA_MISMATCH`，不自动挪文件。
3. **删掉只为「从 MediaHelp 搬家」写的代码**：`/api/media/imports/*`、`legacy.preview` / `legacy.import` 任务、旧 STRM 接管、`cutover-check`、导入订阅的 `legacy_schedule_review`。
4. **保留名字带 legacy、但本身是功能的部分**：画质打分 `legacy_scoring`、TMDB 智能目录的 `/organization/legacy-rules` 和 `format=mediahelp` 导出、`title_format`。前端订阅页和智能目录页在用；要不要改名等前端会话一起定，这轮不动。
5. **双后端开关 `MEDIA_SUBSCRIPTION_BACKEND` 和 MediaHelp 老接入最后删。** 用户要等原生全部能用才停 MediaHelp，在那之前开关是生产回退手段。删的时候前端要同步去掉 `subscriptionBackend === 'mediahelp'` 的只读分支、仪表盘和配置页的 MediaHelp 卡片。
6. **过度防御只删「把正常情况当异常」的那部分。** 防重复转存、重复扣积分、误删、重复通知的保护都留；把它们改成只锁真正受影响的对象、能自己核实或有人工关闭入口。

## 要修的问题（切换前）

| # | 问题 | 改法 |
|---|---|---|
| 1 | 任一订阅抛 `CREDENTIAL_UNAVAILABLE`，调度循环整个退出，重启后再死 | 每个到期计划单独处理，出错记到这个计划上并按退避推迟；`_schedule` 记日志后继续下一轮 |
| 2 | 订阅每轮递归扫描整个目标根 | 只扫这个订阅自己的目录。同一目标的第一轮照旧读完整个目标根，把已经放在任何位置的集记进库存；之后每轮只读根目录本身、已有集所在的作品目录和通往它的目录、整理规则会放进的目录、名字是这部作品（片名开头或 TMDB 标记）的目录 |
| 3 | 目标根里有同名无集号文件就 `waiting_review`，挡住后续定时 | 认不出的文件列进结果、不计入已有集，本轮照常跑完 |
| 4 | 任一来源不完整且缺集就判 failed | 还有来源正常返回就算本轮完成，失败的来源写进结果；全部来源失败才 failed |
| 5 | 原生开着但没就绪时 Emby 回调全 503、旧通知也不发 | 没就绪时照旧走原来的通知（和原生没开时一样入队、排入库监控），记一条带原因的告警；这次回调的删除同步和入库记录原生这边不处理 |
| 6 | 通知 429 记 failed、断网记 unknown，都不自动重发 | 确定没送出（429、连不上 Telegram 或 Emby、代理没建起隧道）自动重发：至少等对方给的时间，也不早于从 30 秒起翻倍、最长 30 分钟的间隔，最多 12 次（约三个半小时）；等待时投递是 pending、带上次的错误码，用完记 failed、仍可手动重试；测试推送不自动重发。送出后才断的仍记 unknown、不自动重发，`actions.resend` 为真时用 `POST /api/media/deliveries/{event_id}/resend` 由人确认重发，已经送到的那段会再收到一次 |
| 7 | 115 生活事件 `behavior_type` 是字符串，解析必失败 | 按 115 的事件名映射；不是文件操作的条目跳过；事件组只列了一部分时从行为明细接口补齐 |
| 8 | 只认 `SxxExx`，「第02集」「EP03」「- 05」「[05]」全进复核 | 补这几种写法，年份、分辨率、编码不误认；和裸 `E05` 一样要从文件名或季目录拿到季号，拿不到照旧算认不出 |
| 9 | 一条 unknown 回执锁死整个 115 账号的整理和目录操作 | 只挡同一路径；能自动核实的自动核实；给人工确认入口 |

中等问题：搜索结果超 2 MiB 整轮失败（改成按排序截断）；逐文件转存、每文件一个空暂存目录不删（同一分享合并转存、用完删空目录）；开了洗版完结照样暂停；STRM 任务扩展名写死；`RetentionService` 运行时从不调用；网页新建订阅默认不定时；任务中心依赖原生运行时就绪。

走不到的功能：re0 / 点 115 的接口模式和积分解锁（运行时没注入）、网页搜索模式要图形 Chrome、Emby 代理要另起进程且只听 127.0.0.1。7.4 万份分享 STRM 不接管，停 MediaHelp 后用新的 STRM 任务从 115 重新生成。

## 验收

在授权的 115 测试目录和 Emby 测试库上，不开 MediaHelp，从零配置跑通：新建订阅 → 定时搜索 → 转存 → 整理 → 生成 STRM → Emby 入库 → TG 通知；重启后数据和定时都还在；故意断一个来源、塞一个无集号文件、让 TG 返回 429，各自不影响其他订阅。
