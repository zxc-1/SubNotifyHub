# 原生媒体工作流后端 Implementation Plan

> 2026-12-06 起：MediaHelp 存量导入（`/api/media/imports/*`）、旧 STRM 原位接管（`strm_adopt`）和 `cutover-check` 已删除；库和密钥由服务启动时自动准备，001–019 合成了 `001_baseline.sql`。以[独立完整设计](../specs/2026-12-06-native-media-standalone-design.md)为准，本文相关章节只作历史记录。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> 本项目执行时默认采用 executing-plans 串行推进；是否使用子代理遵循当前用户指令和 AGENTS.md。本文记录后端范围与实施步骤，当前执行授权和生产状态见 Global Constraints。

**Goal:** 让 SubNotifyHub 独立完成媒体订阅、资源筛选、保存到 115、目录分析与整理、STRM 生成、播放、任务管理及交付通知，最终可以停止 MediaHelp。

**Architecture:** 在现有单进程应用内增加一个有持久化状态的媒体工作流模块，复用凭据、Rapid 转存、TMDB、通知、鉴权及生命周期。新模块使用独立 SQLite 库，HTTP/TG/Forward 统一调用应用用例；第三方写入用持久化操作回执恢复，播放直接关联自己的 115 文件。

**Tech Stack:** Python 3.12、FastAPI 0.118.0、Pydantic 2.12.5、aiosqlite 0.20.0、croniter 6.0.0、p115client 0.0.9.0.2，以及仓库现有 HTTP、凭据加密和 pytest 工具。上述版本来自当前项目锁文件/安装包，不要求升级依赖。

## Global Constraints

**12 月 1 日隔离修复进度。** re0 正式搜索与登录命令可共用专用 Chrome，登录命令在页面就绪时自动完成，实站仍显示验证页。阿里分享的目录限定已贯穿选集、转存与重开，另一个公开目录已读到实际文件，原指定样片分享仍为空。2160p 新片源全部 1,052 个分片通过校验，已用真实磁力完成隔离订阅预览，上轮交接记录的旧 115 任务终态为 `OFFLINE_FAILED`。最后一轮媒体与 Rapid 回归 2,785 项通过，2 项 Linux ACL 用例按平台跳过。本轮生产写入、生产迁移、部署和云盘提交均为 0。[三项验收](../../evidence/native-media-backend-acceptance.md#2026-12-01-三项修复与实测)

点115 已购分享 607037 在独立 Chrome 重开前后均从普通网页取得磁力，站点两次确认已购。[已购分享回执](../../evidence/2026-12-01-point115-owned-web-acceptance.json)

**2026-12-01 当前进度。** 本轮在隔离开发工作树修复和验证。下文生产操作均为历史记录。真实 Telegram 已于上海时间 07:54 扫码登录，运行时重开及独立进程回连账号均通过。私密频道按 MediaHelp 的实现进行隔离回归，用户已暂缓真实频道搜索。[本轮验收](../../evidence/native-media-backend-acceptance.md#2026-12-01-telegram-扫码与私密搜索)

**11月30日19:40实际切换。** 新生产快照为 13,921 个文件、760 份已确认库存。使用本轮停写预检切换至 06719454，管理员登录、原生实例及公网 HEAD、GET、Range、重启和撤销均已实测。旧维护任务恢复 6 项，订阅调度及存量路径接管另行核验。此前文中“待配置 Cloudflare”“尚未切换”描述的是当时的运行状态。[切换与播放](../../evidence/2026-11-30-production-switch-public-playback.json)

**2026-11-30 最新候选与登录状态。** 预览S00关键词误入已修，正常HTTP取得1项RED后40项相邻回归、5项重开测试、最终Linux49项回归通过，4条真实订阅预览/run一致。最新候选20261130-search-seasons/06719454，1449运行文件一致，完整启动通过。旧搜索三字段已按原计划的新搜索行为完成逐项审阅。Telegram应用材料已找到并配置隔离库，真实QR生成后未扫码过期；后续需要本人扫码。点115持久profile窗口已验证桌面连接并继续等待登录。[最新修复](../../evidence/2026-11-30-search-season-validation.json) · [登录准备](../../evidence/2026-11-30-native-login-preparation.json)

**2026-11-30 15:44 当前生产状态。** 生产准备已完成一致快照、正式暂停导入、完整库存扫描和审阅、公开来源恢复、原生库与密钥备份恢复及停写期间切换预检。Cloudflare管理材料仍待补齐，已按方案恢复原31个启用任务、三个提交入口和自动删除设置，旧服务healthy。原生24条订阅、1个profile、25条调度均暂停，队列和调度器也暂停，已确认库存758文件/758集。下次切换重新停写、取样、核对订阅及库存增量并重跑预检。[生产准备与恢复](../../evidence/2026-11-30-production-preparation-restored.json)

**2026-11-30 库存集号修复。** 真实E156-4K和E92-4K误识别已取得9项RED，修复范围终点边界后parser及正式分析入口63项通过。Linux最终候选T17+Rapid为2625 passed/1 skip。macOS批次1070 passed/20 skip，指定Chrome后补跑网页登录与动态页面20项通过。新候选581a0e0b的1449个运行文件与工作树一致，默认/native启动均200。此前遗漏2份已进入新分析版本，13份当前TMDB无对应季集的文件保留待核对。[修复验证](../../evidence/2026-11-30-inventory-parser-validation.json)

- [x] 本轮生产快照、暂停导入、完整库存扫描与758份确认。
- [x] 恢复114个原启用公开频道、原排序和云标签、max_pages=1及Pansou，正式配置跨进程重放通过。
- [x] 原生DB/keyring备份恢复，30张表逐项一致，schema、密钥和完整性检查通过。
- [x] 原生产31任务、三个默认提交开关和自动删除恢复，native定义与队列继续暂停。
- [x] 在独立的 macOS 验收资料中完成点115本人登录、已购分享真实取链与浏览器重开复验。[回执](../../evidence/2026-12-01-point115-owned-web-acceptance.json)
- [x] 更新单条原生播放路由，重新停写取样，正式切换，并通过生产公网鉴权播放、重启和撤销验收。[回执](../../evidence/2026-11-30-production-switch-public-playback.json)
- [ ] 2160p 新磁力待在隔离 115 账号完成云下载及双版本复核。阿里→115 待取得指定样片的可读来源或另获准的样片。re0 待普通浏览器通过站点验证后读取真实搜索结果。
- [ ] 处理停止MediaHelp前的存量播放依赖。74,243个分享入口来自10个分享，当前快照没有源数字ID或相对路径对应的自有文件映射，继续保留旧分享入口。13,920个自有入口按审计逐项核验接管条件，存量全部完成前保留MediaHelp。[只读审计](../../evidence/2026-11-30-strm-origin-readonly-audit.json)

**2026-11-30 生产实施历史。** 当时记录的范围包括生产准备、停写快照、备份、迁移预览和切换。12 月 1 日工作范围见本节顶部的隔离验收记录。单文件追加2次刷新已执行完毕，原库原生HEAD200/GET200/Range206、精确回滚、实际grant403与重启去重均通过。首次旧入口和回滚旧入口HEAD500仍保留为历史基线缺陷。完整macOS回归1084 passed/2 skip，Linux T17+Rapid 2613 passed/1 skip，最终1449文件候选新增登录CLI相邻回归双平台各28项通过。剩余外部登录材料与远端下载仅影响对应验收项。[本轮验证](../../evidence/2026-11-30-acceptance-fixes-validation.json) · [原库补验](../../evidence/2026-11-30-original-onefile-final-acceptance.json)

**2026-11-30 同会话网页登录补齐。** 动态搜索使用独立持久 profile，新增本地运维入口 `tools.media_workflows_web_login`，共享点115请求、站点策略、profile算法和既有browser/session生命周期。登录由操作者在该窗口完成，关闭后从正式搜索入口重新验证持久状态。测试覆盖登录页保留、取消清理、关闭重开后真实渲染取链。部署端需在同一运行环境使用持久 `WEB_ACCESS_SESSION_ROOT` 和可交互显示环境，具体配置纳入切换审阅。本轮实现不读取普通Chrome会话。

**2026-11-30 实现修复继续执行。** SEASON1原名已通过正常搜索入口回归。点115已加入动态页面、异步加载更多、已解锁查看、标题/画质证据、按卡片持久检查点与恢复，正式HTTP入口同步公开分页能力；真实账号浏览器会话仍需联验。旧订阅导入新增显式加权评分，保留旧评分开关、大小与音频分量并共用预览/执行策略，`zh`按已查明的旧行为记为未参与筛选；生产迁移仍须使用停写后的快照。115播放地址按文件、凭据版本和UA复用，强制验号确认同账号后保留地址。原位控制器已补定向刷新完成事件、分步探针及自有超时容器清理；先前两次原位刷新已经使用，追加补验单独列具体范围。当前正在完整回归、候选重建和文档核对。[本轮修复与验证](../../evidence/2026-11-30-acceptance-fixes-validation.json) · [播放连接额度对照](../../evidence/2026-11-30-mediahelp-playback-comparison.json)

**2026-11-30 12:40 实施清单。** 三项未完成的实机验收按 12 月 1 日回执更新。生产操作属于 11 月 30 日的历史记录。

- [x] 原库单文件接管和精确回滚已执行。两次定向 Emby 刷新均204，同条目源地址切换及恢复已核对，106字节、SHA-256、0644和uid501恢复，撤销后的grant实际403。重启后6个Job、2条操作回执、6次尝试均无增加。[本轮原位回执](../../evidence/2026-11-30-original-onefile-acceptance.json)
- [x] 原库播放时序修复与补验。已按刷新完成事件执行新一轮2次刷新，原库原生播放、精确回滚、实际grant403与重启去重通过。115连接额度和旧入口500边界保留在回执。
- [x] SEASON1原始整季名识别。10项RED后97项定向回归和本轮完整回归通过，覆盖正常搜索、部分选集与恢复。
- [x] 点115普通动态网页搜索及已购分享取链。单条分享明确授权打开已购详情，两次网页搜索所得链接与原购买摘要相同，片名、年份及画质来自页面。默认订阅预览仍在站点要求提交解锁操作时返回受限。[回执](../../evidence/2026-12-01-point115-owned-web-acceptance.json)
- [x] 旧订阅字段与评分兼容实现。auto/空串/null质量、zh旧行为、加权排序及逐字段报告已验证，正式预览与/run跨重启通过。生产停写快照和正式迁移继续按下项推进。
- [ ] 2160p 云端双版本交付。原第二轮已失败，新磁力对应的完整视频和隔离订阅预览已核验。原两次提交额度已用完，新版尚待独立 115 绑定及一次新提交确认。[来源与预览](../../evidence/2026-12-01-2160p-file-verification.json)
- [ ] 阿里→115 完整 Rapid 链路。目录链接已修复并匿名读到演示片，原指定样片分享仍为 200 / 0 项，另一个 149 文件合集也无匹配。临时自建来源分享返回 403 后已回收。[目录实测](../../evidence/2026-12-01-aliyun-scoped-directory.json)
- [x] Telegram 真实扫码、隔离运行时重开和独立进程回连原账号。真实私密频道搜索按用户要求暂缓。[验收记录](../../evidence/native-media-backend-acceptance.md#2026-12-01-telegram-扫码与私密搜索)
- [ ] re0 真实普通网页搜索。静态 HTTP 和专用 Chrome 均收到 403，需在站点完成真人验证后按实际结果验收。[实站回执](../../evidence/2026-12-01-re0-ordinary-browser.json)
- 11 月 30 日生产切换结果已归档。存量播放接管另列历史计划，本次只执行隔离验收。[历史回执](../../evidence/2026-11-30-production-switch-public-playback.json)

本轮每个实机项按本节顶部的回执核验。

**2026-11-30 续接与画质升级。** 同一真实电影已完成 1080p 云下载、原种分片和 STRM 播放核验。提高下限至 2160p 后，搜索预览误用旧 `verified` 状态的问题取得 1 项 RED，改为在受理事务中按当前策略核对共享库存，43 项定向回归通过。macOS T17 为 1,022 passed / 2 skipped，另有 6 项分享解析通过。11 月 30 日的取样中，第二轮正在等 115 下载。原任务后续以 `OFFLINE_FAILED` 结束，12 月 1 日的新片源预览与真实交付进度见本节顶部。[升级实测与修复](../../evidence/native-media-backend-acceptance.md#真实画质升级与搜索预览库存修复)

**2026-11-30 候选验证。** 最新 `20261130-search-inventory` 候选的 1,447 个运行源码与工作树一致，Linux T17 与 Rapid 合并回归为 2,557 passed / 1 skipped，默认及 native 完整应用启动均通过。部署差异草案已更新候选并重新离线校验。点115 已按用户批准仅解锁一次并扣5积分，真实裸磁力因缺标题被预览拒绝，人工补充网页可见名称后同一候选获准，独立进程重放通过。re0 验证码问题继续等待原回复。[最新验收](../../evidence/native-media-backend-acceptance.md#最新候选与普通网页进展2026-11-30)

**2026-11-30 远端和迁移复查。** 原1924年影片于08:28（上海）结束为 `failed / OFFLINE_FAILED`，115只读复查确认下载失败且暂存目录为空。两个独立进程通过管理API重放后均复用原Job，实际下载提交始终一次，监控已正常退出。当时 2160p 第二轮仍在等待，后续记录为 `OFFLINE_FAILED`。生产旧订阅当前为24条，原32条预演需在获准停写后重新取样。已给出质量、语言及具体排序差异的审阅稿。[远端与迁移进展](../../evidence/native-media-backend-acceptance.md#原下载任务与迁移清单复查2026-11-30) · [失败终态与重放](../../evidence/2026-11-30-offline-terminal-acceptance.json)

**2026-11-29 22:26 五文件实机整理。** 沿用 115 验收根的同盘复制授权，《Pioneer One》E01/E02/E03/E04/E06 经真实 TMDB 分类、五页筛选和正式 copy 计划，全部回填独立目标 ID 与规范分层路径。源文件保持不变，另进程重放原 execute 的新增任务/尝试/回执为 0。五个 organized STRM 的 HEAD 和十个原种分片 Range 均通过；通知和 Emby 刷新为 0。动画电影仍仅预览，生产未切换。[实机整理与回填](../../evidence/native-media-backend-acceptance.md#真实五文件整理与跨页回填)

**2026-11-29 22:40 部署准备。** 已生成现有 `emby_notifier` 服务的候选镜像/四个 native 字段 override 和保留旧 URL 的单条 Tunnel 路由片段。Compose 合并、候选 Settings 及 cloudflared 五种路径的离线验证通过，生产配置仍原样；停写、备份恢复、迁移、原库与真实入口联验依旧未完成。[可审阅切换差异](../../evidence/native-media-production-cutover-proposal.md)

**2026-11-29 真实文件生命周期补验。** 用户批准后，对原验收目录的一份 312 KB 自制片副本完成临时改名、移出受管叶子目录、显式清理 STRM/撤销授权及恢复云文件。新旧 STRM 保持同一 artifact 和 URL，独立进程重放无新增任务/写入；最终原元数据及整文件摘要一致，四次云端变更均确认，未删除云文件。私有临时库与密钥已清理。[实机回执](../../evidence/2026-11-29-115-file-lifecycle-acceptance.json)

**2026-11-29 21:49 续接。** 单文件演练脚本在真实 STRM 副本上复现接管后重启失败并修复：沿用持久备份与原 Job，回滚后重启不再接管，改写后的副本得到保护。最新 movie-suffix 镜像经 Emby 网络再次验证 HEAD/Range 和撤销后的 403，29 项相关回归通过；其完整应用的默认与 native 启动亦已补验，readyz 均为 200 并明确报告外部能力降级。生产原文件和配置未变。[重启证据](../../evidence/2026-11-29-onefile-restart-acceptance.json) · [最新镜像启动](../../evidence/2026-11-29-native-candidate-startup.json)

**2026-11-29 21:20 续接。** 真实整季已按 E03–E06 排除 E05 交付 E03/E04/E06，六个视频的原种分片、三个 STRM 和重开去重均通过；原始 SEASON1 名称自动识别仍有限制。真实目录分类和跨页预览完成。实际 1080p/2160p 库存补验暴露并修复声道/副本计数误认集号，RED 6 项后 macOS T17 1,027 passed / 2 skipped；最新 movie-suffix 候选 Linux T17+Rapid 2,556 passed / 1 skipped。生产未切换，原库单文件授权、私密 Telegram 与可读阿里分享等完整验收缺口保持。[新增实机证据](../../evidence/native-media-backend-acceptance.md#整季真实下载与部分交付)

**2026-11-29 实施更新。** 隔离工作树 `codex/native-media-backend` 已实现本地运行时、库存、订阅、三种获取、STRM、播放、兼容入口及任务中心。T12C 的点115、re0 普通网页和 Bot 入口已在受控响应下取得候选。公开 Telegram 实得 2 个 115 分享候选，本机 Pansou 实得 1 个磁力候选，演示端点另验了空结果。Telethon 和 python-socks 已锁定。T06 已用真实 ffplay 播放到片尾，并在本机 Apache HTTPS 反代核对 Range、解码帧、撤销及日志。T14 管理通知已通过幂等和事务回滚验证。T16 已从真实 Linux/arm64 发行镜像完成备份恢复与双向切换。独立 Emby 4.9.3.0 在共享卷上用另一个 UID 实测接管前、接管后、回滚后的播放与刷新。T17 已验真实 115 扫描、同盘复制、混合分享的单文件接收、接收后中断重开及 STRM 区间播放。隔离 Emby 从空库经一次原生刷新后，通过自身媒体端点读出了同一份 115 样片。《Pioneer One》同一订阅的两轮真实云下载均已完成。第二轮仅补 E02，11 月 29 日 17:38（上海）完成两集正片及 STRM 区间核验。重开原库后两轮均复用原 Job。《Interplanetary Revolution (1924) - Scored》继续在独立库监控原任务。订阅关闭 Rapid 时外调为零，真实 115 写端已分别核实秒传命中、未命中和进程重开。阿里刷新错误已按精确响应修正为需重新登录；用户扫码后凭据已保存、续期成功，但原分享根清单为 0 项。暂存、Rapid 任务和目标写入均为 0，另经授权建立同一临时样片，但创建及管理分享均返回 403；样片和目录已回收。完整跨盘交付等待可读分享。指定 Telegram 频道已真实发送一条测试通知，回执 sent，重开原库后新增派发 0。另修复了旧订阅 null 视频后缀被转换为空列表、导致漏用库存的问题，78 项相关回归通过。真实旧库的 32 条订阅和 1 个 profile 已完成隔离导入及重启去重，仍保留质量/语言等待审差异。旧 URL 的 fileId 已核实为 pickcode，按 extra_data 中的数字身份完成原路径只读预览；真实 STRM 临时副本已通过备份恢复后的原字节回滚与 grant 撤销。T12G 私密测试会话、两站真实资源、部署反代和原 Emby 库仍需联验。点115 SDK/Key 和 re0 新域名 OAuth 合同仅涉及官方 API 模式。[逐项验收记录](../../evidence/native-media-backend-acceptance.md) · [导出的 API](../../contracts/native-media-backend-v1.openapi.json) · [运行手册](../runbooks/native-media-backend.md)

本地复验已覆盖 T01–T17 的运行路径。T12 搜索预览与正式运行可按来源页或关键词跨进程恢复，已确认的回执保留原候选与来源。T15 原生登录、默认目录、S00、热榜和旧 UUID 兼容有正式入口回归。MediaHelp 的暂停操作按旧协议返回 `ACTION_NOT_SUPPORTED`。T16 任务中心和批量订阅都对整个请求核验幂等键。分享分析的截断续读、历史漏页识别、库存同毫秒变更、STRM 旧计划的祖先目录核验和维护 CLI 均已补验。修正了把发行片名里搭配声轨的 2048 像素宽度认作年份的错误。阿里补丁之前两个平台的 T17 加 6 项分享解析均收集 999 项，macOS 为 997 项通过、2 项平台跳过，Linux/arm64 为 998 项通过、1 项平台跳过。续接后 macOS T17 仍为 997 passed / 2 skipped；Rapid 回归 1,535 passed，新增管理 API 重开用例后的相关两文件 66 passed。本次新建 linux/arm64 候选镜像后，T17 与 Rapid 合并回归为 2,526 passed / 1 skipped；默认与原生模式均通过隔离启动、迁移和密钥检查。部署侧待验目标列在验收记录末表。[分享选集与分页](../../../tests/integration/media_workflows/test_share_pagination.py) · [恢复回归](../../../tests/integration/media_workflows/test_search_recovery.py) · [兼容入口](../../../tests/integration/media_workflows/test_native_entrypoints.py) · [跨引擎命令](../../../tests/integration/media_workflows/test_task_center_idempotency.py)

- 原计划中的绝对路径指向起草时的主工作区。复验本次实现时，从 `/Users/dala/.codex/worktrees/fdcc/SubNotifyHub` 运行命令，使用工作树自己的 `.venv/bin/python3.12`。可直接复制的当前命令见[验收记录](../../evidence/native-media-backend-acceptance.md)。
- 只做后端；不修改前端组件、页面、CSS、模板、前端依赖和前端构建流程。
- 首期仅 `pan115` 是目标盘；默认只找 115 分享和磁力，磁力走 115 云下载。每订阅 `enable_rapid=false`；开启后其他受支持网盘才作为 Rapid 来源，不隐式授权普通上传。首期沿用默认账号，但文件身份必须包含账号绑定。
- 搜索来源支持排序、停用、移除和每订阅覆盖。NullBr 已从范围移除。re0（HDHive）和点115 支持普通网页、Telegram Bot 及兼容的官方 API 模式。两站逐项记录实际可获得的资源及权限。
- 保持单容器、单进程 `APP_ROLE=all`，不引入 Redis/Celery，不拆分 worker 服务；复用现有依赖。T12G 已锁定获准的 Telethon 和 python-socks。点115 官方 API 模式单独核实 SDK 分发及目标账号。
- 新模块默认关闭；`MEDIA_WORKFLOWS_ENABLED=false`、`MEDIA_SUBSCRIPTION_BACKEND=mediahelp`。所有新能力先在隔离测试环境完成。
- 新库默认 `/data/media_workflows/runtime.db`，使用项目的数据路径回退机制。启动只检查 schema，不隐式执行 DDL。
- 设计阶段生成文档和 SQL 草案；实施阶段仅对隔离临时库执行迁移。生产 schema、配置、密钥、真实网盘写入和存量迁移按 AGENTS.md 确认。
- 实现每个行为先得到 RED，再写实现得到 GREEN。本文测试代码和结果均为未来验收要求，不能当作已执行的测试证据。
- 不清空旧业务状态、不替换现有 Rapid 状态机、不恢复 Rapid 已移除的 115 receive 路径。
- MediaHelp 作为流程和算法参考，不整体复制其 scheduler、数据库、全局配置或客户端；如确需复制具体源码，先确认该文件来源与许可。
- v1 不包含自动删旧升级、删除云盘媒体、115 Life Monitor、全量 NFO/海报刮削、多目标盘或跨进程队列。
- 模块按数据归属和公开服务隔离；跨模块编排/UoW 在 application 层。native 核心不依赖 TG/Forward/Rex/热榜，不复用旧 MediaHelp 工作流状态机；runtime 只组装。
- v1 使用服务端赋值的共享媒体库 `owner_key=library:default`；actor/origin 单独审计。日志复用 BizLogger，通知依赖实际回执，不能将内存入队记成送达。
- 当前已有未跟踪文件 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/tools/test_netdisk_credentials_tool.py` 属于既有工作，不能覆盖或一并提交。

---

## 1. 文档入口和执行规则

| 文档 | 用途 |
| --- | --- |
| [架构设计](../specs/2026-11-28-native-media-backend-design.md) | 模块边界、状态机、恢复原则、配置默认值 |
| [API 合同](../specs/2026-11-28-native-media-backend-api.md) | 后端接口、请求/响应、错误码、Claude 交接边界 |
| [SQL 草案](../specs/2026-11-28-native-media-backend-schema.sql) | 30 张目标表、约束及四组迁移边界；不是生产迁移脚本 |
| [源码调研](../../research/2026-11-28-mediahelp-native-workflows-assessment.md) | MediaHelp 耦合点和当前项目复用证据 |
| [模块化、日志与旧功能融合核查](../specs/2026-11-28-media-backend-modularity-logging-integration.md) | 模块数据归属、日志合同、旧入口逐项融合、热榜许可与真实通知回执 |
| [搜索专项复核](../../research/2026-11-28-mediahelp-subscription-search-audit.md) | 附件历史搜索行为、排序/移除及真实合同问题；历史 NullBr 证据不代表新建范围 |
| [re0 / HDHive 接入核查](../../research/2026-11-28-re0-hdhive-integration-audit.md) | 项目已有 HDHive 复用、旧新域名、OpenAPI OAuth、TMDB查询与旧入口解锁融合 |
| [来源与获取策略专项](../specs/2026-11-28-media-search-policy-and-acquisition-design.md) | 本轮范围真相：去掉 NullBr、TG 完整登录、re0/点115、来源管理、磁力和秒传开关 |
| [四大功能继承与优化核查](../../research/2026-11-28-mediahelp-inheritance-and-optimization-audit.md) | 每项来源符号、保留/修正/延后决定，以及季集纠正、共享质量决策、全量/增量产物一致性验收 |
| [1.7.8.57 发行镜像二次复核](../../research/2026-11-28-mediahelp-deployed-feature-gap-audit.md) | 逐项记录发行包证据、恢复版差异和对应实施任务；第 21 节列出原 22 项的验收位置 |

文件标为“新增”表示规划时需要创建。各任务中的示例和故障、边界案例都属于验收范围，实施证据以工作树中的测试和验收记录为准。

每项任务按“写测试 → 运行确认失败 → 实现 → 定向测试 → 相邻回归 → 检查改动”推进。大型任务内部按列出的子项分别重复这个循环，测试辅助代码也随所属行为加入，不提前搭建无用途框架。下面的提交摘要只在用户要求提交时使用，本轮不执行 Git 提交。

T01 必须定义本文用到的公共类型；各任务的 Interfaces 是后续任务的依赖合同。测试中使用的新增函数均在对应任务的 Files/Interfaces 中声明。不要以 mock 代替真实状态机、事务、路径归属和候选筛选，fake 仅替代外部 HTTP、时间和网盘。

## 2. 里程碑、依赖与完成条件

| 里程碑 | 任务 | 可交付后端能力 | 必须通过的独立验收 |
| --- | --- | --- | --- |
| A：已有媒体可播放 | T01–T07 | 任务队列、115 扫描、原样 STRM、授权播放 | MediaHelp 不运行时，扫描已有目录、生成、GET/HEAD/Range；重启可恢复 |
| B：目录分析与整理 | T08–T09 | TMDB/季集识别、人工纠正、整理预览与执行 | S00、多集文件、重名冲突、过期计划拒绝；半途失败可对账 |
| C：订阅自动交付 | T10–T14（含 T11B、T12A–G） | TG 公开/私密、Pansou、re0/点115、三条获取路径、补集、STRM、通知 | 各来源独立/组合验收；完整 TG 登录；秒传开关两态；磁力核验后交付；外站协议/SDK 未就绪项必须列缺口 |
| D：接管与交接 | T15–T17 | TG/Forward/热榜/Rex 接管、导入、任务中心、合同 | 停止 MediaHelp 后全流程；真实测试目录验收；可供 Claude 调用 |

发行版对照增加四个完成条件。A 要验证同一文件改名后原路径安全收尾。B 要验证复制保源、纠正持久回读和跨页选集。C 要用混合分享和按集范围订阅分别走通一次性与持续获取。D 要在原 Emby 库路径验证接管、回滚、批量回执和定时导入。

```mermaid
flowchart LR
    T01 --> T02 --> T03 --> T04 --> T05 --> T06 --> T07
    T04 --> T08 --> T09
    T07 --> T08
    T07 --> T09
    T02 --> T10
    T04 --> T10
    T09 --> T11 --> T11B
    T08 --> T12
    T11 --> T12
    T07 --> T13
    T12 --> T13
    T09 --> T14
    T10 --> T14
    T11 --> T14
    T11B --> T14
    T13 --> T14
    T14 --> T15 --> T16 --> T17
```

依赖图表示代码依赖；建议实际按 T01→T17 串行实施，减少共享模型和 runtime 同时变化。T03 只注册已实现的 handler；T07 才启用通用 cron 调度及 STRM schedule；T13 在同一调度器接入 subscription，不能启动第二套定时循环。

工期不能从文件数可靠推算。排期以这四个验收点为单位；A 完成后根据真实 115/播放器兼容结果重新估算 C。T10/T11/T11B 的不确定结果对账、T12C 的站点协议和 SDK、T06 播放代理、T15 旧协议兼容是主要风险，不应压缩成“改几个接口”。

## 3. 文件责任与公共合同

新增包目录：

| 完整路径 | 职责 |
| --- | --- |
| `/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/` | 类型、状态迁移、季集/质量策略、错误 |
| `/Users/dala/Desktop/项目/SubNotifyHub/ports/media_workflows/` | 分文件的 Drive/Transfer/CloudDownload/Search/ResourceAccess/Catalog/LibraryRefresh 接口 |
| `/Users/dala/Desktop/项目/SubNotifyHub/ports/media_subscription_backend.py` | 旧/新订阅后端中立合同 |
| `/Users/dala/Desktop/项目/SubNotifyHub/ports/notification_delivery.py` | 通用可跟踪通知计划与渠道回执 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/` | 配置、连接、迁移、stores、jobs、library、strm、subscriptions |
| `/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/` | 统一命令入口，供管理 API 和旧入口调用 |
| `/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/` | 115、Rapid、搜索、TMDB、Emby/通知适配 |
| `/Users/dala/Desktop/项目/SubNotifyHub/admin/media_workflows_models.py` | 明确的 Pydantic 请求/响应类型；按模块拆分时保留稳定导出 |
| `/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_*.py` | 管理 API；鉴权、校验、响应，不承载循环和 SDK 调用 |
| `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/` | 临时库与外部 fake 下的行为测试 |
| `/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/` | 启停、跨模块、故障恢复和 API 集成测试 |

所有新增 Python 包按仓库习惯补 `__init__.py`，只做导出，不产生运行时副作用。公共类型字段以设计第 4 节为准；本文扩展以下内部合同：

- `MediaWorkflowError(code: str, message: str, *, retryable: bool=False, details: dict|None=None)`：业务错误，API 按固定映射转换。
- `MigrationReport(applied: tuple[int,...], current_version: int)`：只表示本次迁移结果。
- `ParsedName(title: str, year: int|None, season_episodes: tuple[tuple[int,int],...], quality: dict, explicit_tmdb_id: int|None)`：识别前证据，允许没有 TMDB；不能伪造 EpisodeKey。
- `SqlTransaction`：由新模块 Db 的 `transaction()` 上下文提供，暴露 async `execute/fetchone/fetchall`；退出时提交或回滚。
- `JobCommand` 包含可空 parent_job_id 和必填 CommandContext；parent、actor/origin/request/trace/backend 字段都持久化到 mw_jobs；attempt 保存 span/触发上下文。`PlanAction.depends_on` 持久化到 mw_plan_actions.depends_on_json，不能只存内存。
- JobStore 公开方法采用设计第 5 节合同，并新增 `create_in(tx, command)`、`heartbeat(claim, now_ms, lease_ms)`、`resume(job_id, expected_revision, reason, *, analysis_ref=None)`、`reprioritize(job_id, expected_revision, priority)`。
- JobStore 另提供 `claim_control(worker_id: str, now_ms: int, lease_ms: int) -> JobClaim|None`，仅领取到期且没有本进程活执行者的 waiting_external/reconciling/cancel_requested，保留原状态；`transition(claim: JobClaim, next_state: str, result: dict|None=None, available_at_ms: int|None=None) -> None` 用同一 fencing 校验更新状态/事件并释放租约。运行态 finish 是终态专用封装。控制协程只读取/对账及请求取消，确认后重新 queued 才执行下一次写入。
- 任何“业务对象 + Job + HTTP 幂等响应 + 事件”写入使用同一个 `SqlTransaction`；不让各 store 自行提交其中一半。
- 各模块拥有的表和允许依赖按融合核查第 2 节；每个 store 只写自身归属表。跨库提交先持久化意图，再稳定 key 幂等调用和对账，不使用跨库假事务。
- 测试辅助文件 `/Users/dala/Desktop/项目/SubNotifyHub/tests/media_workflows_support.py` 随 T03/T04/T07 加入真实测试 app、受控 FakeDrive、显式驱动 worker 的 fixture，不启用后台无限循环。

共享接入文件的写入归属：T04/T05/T08/T09/T11/T12/T13/T16 新建管理 router 时，都要修改 `/Users/dala/Desktop/项目/SubNotifyHub/admin/routes.py` 的显式 include_router 和 `/Users/dala/Desktop/项目/SubNotifyHub/admin/media_workflows_models.py` 的真实类型；新增 handler 时修改 `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/registry.py` 和 `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/runtime.py` 的组装。按任务串行修改这些文件，不由多个执行者同时编辑。

任务 kind 固定登记到 registry：`library.scan`、`library.analyze`、`share.analyze`、`plan.build`、`plan.execute`、`strm.generate`、`strm.repair`、`strm.cleanup_preview`、`playback.rotate`、`subscription.search`、`subscription.run`、`subscription.batch_run`、`transfer.execute`、`acquisition.offline`、`legacy.preview`、`legacy.import`。mode/plan kind 在规范 payload 中表达，不拼接任意 Python 函数名执行。

原T01–T17章节保留实施设计、RED/GREEN步骤模板与建议提交摘要。下列原始检查框用于追溯设计，本轮实际完成项和待办以上方当前状态及权威验收表为准。Git提交由用户另行决定，本轮持续保留工作树改动。

## 4. T01：领域模型、数据库和迁移工具

依赖：无。完成后可在临时库初始化和重复检查 schema，业务默认关闭。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/models.py`、`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/states.py`、`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/policies.py`、`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/errors.py`。
- 新增分域模型：`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/context.py`、`jobs.py`、`library.py`、`strm.py`、`subscriptions.py`、`search.py`、`acquisition.py`、`delivery.py`（同目录）；models.py 只作稳定导出，不承载所有实现。
- 新增 Port 包：`/Users/dala/Desktop/项目/SubNotifyHub/ports/media_workflows/` 下的 drive.py、transfer.py、cloud_download.py、search.py、resource_access.py、catalog.py、library_refresh.py；按实际替换边界定义，不给每个纯函数加接口。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/db.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/config.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/migrations.py`。
- 新增 SQL：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/sql/001_core.sql`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/sql/002_library_strm.sql`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/sql/003_analysis_organization.sql`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/sql/004_subscriptions_delivery.sql`。
- 新增 CLI：`/Users/dala/Desktop/项目/SubNotifyHub/tools/media_workflows_migrate.py`。
- 新增加密基础与 CLI：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/secret_vault.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tools/media_workflows_secrets.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_migrations.py`。

**Interfaces**

`apply_migrations(path: Path) -> MigrationReport`、`check_schema(path: Path) -> MigrationReport` 均为 async；`Db.open(path)`、`Db.transaction()` 负责连接与短事务。`MediaConfig` 是禁止未知字段的 Pydantic 模型，默认值逐项对应设计第 10 节；配置哈希不包含密钥。ResourceHit 区分 share/magnet/unknown 与 access_state；SearchQuery 固定有效来源顺序、资源类型及 enable_rapid。单文件 SourceCandidate/TransferPort 保持清晰；新增 MagnetCandidate/CloudDownloadReceipt（多文件）及 CloudDownloadPort，ResourceAccessPort 单列可能扣积分的链接解析。

- [ ] 先写迁移可重复、校验 checksum、非法状态/外键拒绝、缺 schema 只检查不创建的测试。最小样例：

```python
import pytest
from services.media_workflows.migrations import apply_migrations, check_schema

@pytest.mark.asyncio
async def test_migrations_are_repeatable(tmp_path):
    path = tmp_path / "runtime.db"
    first = await apply_migrations(path)
    second = await apply_migrations(path)
    checked = await check_schema(path)
    assert first.applied == (1, 2, 3, 4)
    assert second.applied == ()
    assert checked.current_version == 4
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_migrations.py`。首次应因尚无迁移模块失败；随后故意修改 checksum fixture，必须得到 schema mismatch。
- [x] 将 SQL 草案按四个标记拆成不可变迁移；T01 一次提供完整版本 1–4，解决早期 STRM profile schedule 对后期表的依赖。迁移逐版本在事务中完成，记录 checksum/时间；校验失败不能自动重写历史版本。
- [x] 连接设置 `foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout=5000`。初始化事务插入 `MediaConfig` 默认版本 1 和 runtime_control 单例、稳定 runtime_instance_id（native 身份不能等于空 MH URL hash）；重复迁移/重启保持原实例。同步 Job context/attempt span/事件检索字段、订阅 created_by/origin 与 outbox CAS/分段回执列；不创建账号绑定、不访问网盘。
- [x] CLI 实现 `check --db PATH`、`apply --db PATH` 和 `backup --db PATH --output PATH`。backup 使用 SQLite backup API 包含 WAL 中已提交数据，不直接复制正在使用的 DB 文件。生产缺库时 `check` 返回 MEDIA_SCHEMA_REQUIRED，不能偷偷创建空库。
- [x] `check_schema` 使用只读连接；检查顺序是文件存在→mw_schema_versions→版本集合→checksum→foreign_key_check，未知新版本或 checksum 改变返回 MEDIA_SCHEMA_MISMATCH。`Db.open` 在检查通过后才启用运行连接，关闭时显式释放连接，不靠垃圾回收。
- [x] 同步提供 `media_workflows_secrets init --db PATH` 与 `check --db PATH`：key 固定在库同目录的 keyring.json，init 仅在无已有密文且 key 不存在时创建，已存在则只校验；不覆盖密钥。`MediaSecretVault.open(db_path)` 只读取，提供 encrypt/decrypt/request_hmac 三个独立用途方法。T02 使用 request_hmac，T05 扩展 secrets store；测试 key 仅在 tmp_path 显式初始化。
- [ ] GREEN：重跑上述命令；额外断言数据库 30 张 mw_ 表、foreign_key_check 为空，进程中断后只出现完整迁移版本。检查 Domain/Ports import 无网络、文件写入和任务注册。
- [ ] 审查通过时可用提交摘要：`feat(media): 建立媒体工作流模型与可校验迁移`。

## 5. T02：可靠任务、幂等、租约和操作回执

依赖：T01。完成后任务可恢复，HTTP 重试不会创建重复任务。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/jobs.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/idempotency.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/receipts.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/events.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/runner.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/recovery.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/registry.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/states.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_jobs.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_idempotency.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_job_recovery.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_job_context.py`；T02 验证 context 落库与恢复，T03 验证实际日志投影。

**Interfaces**

消费 JobCommand/JobReceipt/JobClaim。`JobStore` 提供设计及第 3 节列明的方法；`ReceiptStore.prepare_in(tx, operation_key, job_id, step_key, kind, intent, request_digest)`、`mark_dispatched(claim, operation_key)`、`confirm(claim, operation_key, receipt)`、`mark_unknown(claim, operation_key, error_code)`。`IdempotencyStore.execute(actor_key, operation, request_key, normalized_request, command_handler) -> tuple[int,dict]` 在一个事务里调用只做数据库写入的 command_handler；禁止在锁内访问网盘。

- [ ] 在 `jobs/runner.py` 和 `test_job_recovery.py` 用可控时钟先写卡住但心跳正常的用例。每次 attempt 固定 `timeout_seconds`，只累计占用执行槽的时间。到期停止派发、释放槽并记录 `TASK_TIMEOUT`。已有 dispatched 写入先对账，不能因取消协程重发。重启沿用本 attempt 已用预算，人工新 attempt 重置预算并复用回执。

- [ ] 最小 RED 测试先证明关闭连接后仍能去重，不只验证内存缓存：

```python
import pytest
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore

@pytest.mark.asyncio
async def test_business_dedupe_survives_reopen(tmp_path):
    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    command = JobCommand(kind="library.scan", subject_ref="root:0",
                         dedupe_key="request:one", payload={"root_id": "0"},
                         config_revision=1, owner_key="library:default",
                         context=CommandContext(actor_key="admin:1", origin="admin_api",
                                                request_id="req-one", trace_id="trace-one",
                                                backend_instance_id="native:test"))
    first_store = await JobStore.open(path)
    first = await first_store.create(command)
    await first_store.close()
    second_store = await JobStore.open(path)
    try:
        second = await second_store.create(command)
        assert second.job_id == first.job_id
        assert second.created is False
    finally:
        await second_store.close()
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_jobs.py tests/unit/media_workflows/test_idempotency.py tests/unit/media_workflows/test_job_recovery.py`。缺实现时失败；补齐后保留并发、过期租约和取消回调三类反例。
- [x] 领取使用短事务 `BEGIN IMMEDIATE`，按 priority DESC、created_at、job_id 选择；增加 lease_epoch。checkpoint/heartbeat/finish 全部带 attempt_no、lease_epoch、lease_owner 的 CAS。`rowcount=0` 抛 LEASE_LOST，不静默忽略。
- [x] 同 Job 的 retry 增加 attempt_no，保留 confirmed step 和 operation_key；同 subscription 的活动任务由数据库部分唯一索引兜底。已取消任务重新运行创建新 Job，先重新读库存。
- [ ] HTTP 幂等先规范化字段，用 HMAC 纳入敏感字段；同键不同摘要返回 409。创建对象、任务、响应缓存和事件同事务提交。reserved 不能因 TTL 到期就重新执行可能已产生副作用的命令，必须读取关联 Job/回执恢复。
- [ ] 恢复分类：只有纯读取/未 dispatched 的步骤可重新排队；dispatched 无确认的写入进入 reconciling；取消请求保留到最终状态。waiting_external/waiting_review/reconciling 释放普通执行槽，由有界协调器读取外部状态。
- [x] 持久化 CommandContext、attempt span/trigger context，状态与业务事件同事务提交。事件记录 owner/actor/origin/request/trace/backend/level/code/step/attempt/operation；提交失败不继续外部写入。子任务保留父关联，恢复不依赖旧进程 contextvars。对事件事务失败、重启后的上下文、重试操作者不同于原创建者写真实临时库测试。
- [ ] 新增 context 验收命令：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_job_context.py`；先 RED 后 GREEN。
- [ ] GREEN：重跑 RED 命令，验证两个连接同时 claim 只成功一个、旧 lease 无法 finish、cancel_requested 不被晚到成功覆盖、重复 HTTP 请求返回原 201/202、不同 payload 409、未知写入绝不第二次发出。
- [ ] 审查摘要：`feat(media): 增加持久任务与幂等恢复机制`。

- [x] 经正式取消接口和临时数据库重开验证，有未决回执的待审任务保留取消意图，原账号核实后收尾。同一幂等键重放期间不会再次扣费。历史误标取消的记录可在同订阅空闲时复核。[正常入口](../../../tests/integration/media_workflows/test_subscription_unlock_selection.py) · [历史回执](../../../tests/unit/media_workflows/test_job_recovery.py)

## 6. T03：运行时接入、配置、任务 API 和事件

依赖：T02。完成后可从管理 API 创建/观察测试任务，禁用时无副作用。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/runtime.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/config.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/event_stream.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/business_log.py`；修改 `/Users/dala/Desktop/项目/SubNotifyHub/core/logging/logctx.py` 的用户请求路径识别；复用现有 formatter/BizLogger，不新增日志设施。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/settings/media_workflows.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/jobs.py`、`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/configuration.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/admin/media_workflows_models.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_system.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_jobs.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/settings/all.py`、`/Users/dala/Desktop/项目/SubNotifyHub/bootstrap/lifecycle_hooks.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/admin_config/field_registry.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/admin_config/schema.py`；接入启动字段公开/导出投影与 restart_required。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_business_logging.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/contract/test_media_workflow_boundaries.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_system_api.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_runtime_lifecycle.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_event_stream.py`；新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/media_workflows_support.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/conftest.py`，显式导入测试辅助文件的 pytest_asyncio fixtures；合同测试在自己的测试模块显式导入使用，避免修改全仓 conftest。

**Interfaces**

`MediaWorkflowsRuntime.start()`、`stop()`、`run_once(now_ms: int) -> bool`；`run_once` 是生产循环和测试共用的有界执行入口。`build_capabilities(enabled: bool, schema_ready: bool, handlers: frozenset[str], dependency_status: dict[str,str|None]) -> dict`。测试 helper `build_test_app(db_path: Path, *, enabled: bool, authenticated: bool=True)` 返回 FastAPI，只装真实 media routers/响应 middleware、注入当前临时库和测试身份，不跑全仓 startup；T03 定义 `media_client` fixture 通过 httpx ASGITransport 调用它。

`MediaBusinessLog.bind(context, *, job_id, attempt_no, span_id)` 是同步上下文管理器，使用现有 logctx 并可靠 reset；`emit_committed(event_view)` 只输出已经提交的白名单事件，不发业务命令；`stage_result(state, counts, code=None)` 显式映射 BizLogger.set_result。接口不接收整个 SDK response/request payload。

- [ ] 在 `/jobs?view=queue` 返回与 claim 同一筛选和次序的可领取项，延迟项列 `available_at` 并另查；`view=history` 按完成时间。Job 详情和 `/health` 返回实际工作时长、起止时间、最后调度心跳和最近历史。`test_jobs.py` 与 T16 的 `test_task_center.py` 覆盖晚入队的高优先级、未到期的重试、先创建后完成和暂停队列。

- [ ] 用管理端点验证版本冲突，避免只测试 Pydantic：

```python
import pytest

@pytest.mark.asyncio
async def test_config_revision_conflict_is_visible(media_client):
    current = (await media_client.get("/api/media/config")).json()["data"]
    body = {"expected_revision": current["revision"],
            "patch": {"worker_concurrency": 3}}
    first = await media_client.patch("/api/media/config", json=body,
                                    headers={"Idempotency-Key": "config-one"})
    second = await media_client.patch("/api/media/config", json=body,
                                     headers={"Idempotency-Key": "config-two"})
    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "REVISION_CONFLICT"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/media_workflows/test_system_api.py tests/integration/media_workflows/test_runtime_lifecycle.py tests/integration/media_workflows/test_event_stream.py`。首次新路由/fixture 不存在；接口出现后冲突状态、鉴权和 disabled 用例必须实际断言。
- [ ] settings mixin 只增加设计中的四个启动字段，同步 admin_config 注册/白名单/restart_required；业务配置仅存新库。capabilities 永远可读，其余 disabled 返回 503，不建库；backend_instance_id 在缺库时为 null，不影响旧系统启动。
- [x] enabled 后只检查已迁移库与已初始化 vault；缺失或 checksum 错误时保留 health/capabilities 诊断，不启动写任务。缺 key 的写命令返回 MEDIA_KEY_MISSING，不能为使 API 可用而自动生成替代密钥。
- [x] 在 Rapid runtime 后启动 media runtime；关闭时先停止新调度/新领取，再保存检查点、停止 media workers，之后才关闭 Rapid、notifier 和 HTTP。用现有 TaskRegistry 记录协程；不可只依赖它保存业务状态。
- [ ] 加入 `/capabilities,/config,/bindings` 的模型骨架及 `/health,/queue,/jobs`、取消/重试/恢复/优先级端点。未完成 T04 的绑定能力显示 unavailable；路由不返回模拟账号。health 包含 queue_revision、未知操作数与积压时间。
- [x] SSE 从持久事件表读取，事务提交后才可见；Last-Event-ID 重连补发，过期 cursor 在响应开始前 409，15 秒心跳，断连释放资源；事件 payload 脱敏，不让日志中出现 Cookie、分享密码、播放 token。
- [ ] SSE 每次心跳复核会话版本，密码重置后及时断开；无权限不能凭 job_id 订阅别人的事件。事件表为空且已执行保留清理时，保留 cutoff watermark，避免误接受已过期 cursor。
- [ ] 实现事件 level/step/attempt/code/type 过滤及 trace/origin Job 查询。关键状态事件同时携带业务消息，不重复插同义 log.recorded；诊断事件仅在无对象版本变化时使用。JSON/API 输出与日志字段使用同一白名单规则，异常摘要先清洗。
- [ ] 所有阶段显式 set_result；waiting_external/reconciling/202 不记录交付成功。counts 来源于回执/库存，不用 BizLogger ok/skip/fail 计数。关键 warn 传 code，避免 reason 限流跨任务吞记录；detail 采样仅限高频成功信息。
- [x] AST 边界测试覆盖 domain 不依赖 SDK/SQL/HTTP、native 核心不依赖旧入口、route 不直接 SQL/SDK、dedup 单向 Port、models 导出无副作用；runtime 仅组装。此任务只增加定向合同，不扩大 CI 默认门禁。
- [ ] 日志/边界 RED→GREEN：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_business_logging.py tests/contract/test_media_workflow_boundaries.py`。覆盖并发相同 code 均保留、上下文 reset、重启 trace、BIZ_DETAIL 关闭、嵌套密钥/异常脱敏、输出日志失败不触发任务重跑；相邻回归执行 tests/unit/test_logging_json_formatter.py、tests/unit/test_secret_mask.py 和 tests/contract/test_bizlog_properties_context.py。
- [ ] GREEN：重跑 RED 命令，再执行 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_task_registry.py tests/unit/test_bootstrap_netdisk_rapid_lifecycle.py tests/contract/test_response_envelope_pr1_contract.py tests/contract/test_runtime_env_purity.py`。
- [ ] 审查摘要：`feat(media): 接入运行时配置与任务管理接口`。

- [x] 任务详情、列表和导出合同包含已核验文件、已确认产物和未决操作三项计数。订阅按物理文件计数，重试保留旧证明，STRM 可分别报告来源与产物。[合同](../../../tests/contract/test_native_media_api_contract.py) · [运行与重试](../../../tests/unit/media_workflows/test_jobs.py) · [STRM 进度](../../../tests/unit/media_workflows/test_strm_generator.py)

## 7. T04：115 账号绑定、目录读取和可恢复扫描

依赖：T03。完成后能分页浏览和扫描自己的 115 目录，扫描失败不伪造完整快照。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pan115_drive.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/credentials.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/library.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/scanner.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/library.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_library.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_system.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/runtime.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/media_workflows_support.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_pan115_drive.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_scanner.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_account_binding.py`。

**Interfaces**

`Pan115Drive` 实现 MediaDrivePort 的 verify_binding/list_page/stat/free_space_bytes；写方法到 T09 才开放能力。`assert_same_principal(expected: str, observed: str) -> None`。`Scanner.run(claim: JobClaim, binding_id: str, root_id: str, recursive: bool) -> str` 返回 snapshot_id，检查点保存 cursor，先落页结果后推进游标。FakeDrive 在测试辅助文件实现相同端口，支持设置页序列、指定页抛错、记录调用；不模拟 Scanner/JobStore 本身。

- [ ] `Pan115Drive.free_space_bytes(binding_id)` 经绑定账号读取目标可用字节，能力不可用返回明确原因。FakeDrive 覆盖低于、等于阈值及超时，供 T13 受理、T14 外部写入前复查。分享目录 ID 只进入 T11 的分享工作台，不能登记为本账号文件。

- [ ] RED 首先覆盖换账号不能接管旧映射：

```python
import pytest
from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.credentials import assert_same_principal

def test_cookie_for_another_account_is_rejected():
    with pytest.raises(MediaWorkflowError) as exc:
        assert_same_principal("account-a-digest", "account-b-digest")
    assert exc.value.code == "ACCOUNT_IDENTITY_CHANGED"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_pan115_drive.py tests/unit/media_workflows/test_scanner.py tests/unit/media_workflows/test_account_binding.py`。
- [ ] 从已有目标凭据渠道读取 CLOUD115_COOKIE，借 SDK user_info 校验稳定用户身份并摘要；同用户 Cookie 更新仅更新凭据 revision，身份变化置 identity_changed。所有文件/快照/产物都保留 binding_id。
- [ ] 每次取得账号客户端时读取当前凭据 revision，按 revision 缓存并在变化时关闭旧实例、重新验身份；不要求绕过项目热更新机制重启整站。写入前重新确认绑定，避免旧凭据客户端继续操作。
- [x] 适配当前本地 SDK 的 fs_files/fs_file 参数；错误响应不能解析成空列表。file_id/cid 为字符串，包括根目录 "0"；分页读 raw response 到领域类型的测试锁定 f/cid/pickcode 字段含义。
- [x] 每页短事务写 cloud_files、snapshot_entries、目录待办和 cursor；内存只保留一个分页与有界队列。目录变动引起重复身份合并，页数/计数异常标记不稳定后重扫，不以 complete 推断原子云快照。
- [x] 实现 `/bindings/verify,/directories,/scans,/snapshots/{id},/snapshots/{id}/files`。快照终态后元数据不可原地改写；下一次扫描产生新 snapshot_id。
- [x] scope_json 固定 recursive、root、过滤条件及扫描规则版本。complete 仅描述该 scope 已遍历；非递归或过滤后的快照不能用于推断整个 profile 根目录缺失。
- [ ] GREEN：跨三页目录、中断第二页再开库、相同 file_id 不同账号、根目录、空目录、限流和取消全部通过。缺页快照必须 incomplete，目录异常必须可见，不能触发清理。
- [ ] 审查摘要：`feat(media): 增加115绑定与持久目录扫描`。

## 8. T05：STRM 配置、路径归属、授权和原子产物

依赖：T04。完成后能安全规划/登记 STRM，原子写入后崩溃可补回数据库映射。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/strm.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/secrets.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/paths.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/writer.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/grants.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/templates.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/secret_vault.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/strm.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_strm.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_strm_paths.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_strm_writer.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_playback_grants.py`。

**Interfaces**

`safe_output_path(root: Path, relative: str, allowed_roots: tuple[Path,...]) -> Path`；`ArtifactWriter.commit(claim, artifact_id: str, content: bytes) -> dict`；`GrantService.issue(artifact_id: str) -> tuple[str,str]` 只在内部返回 grant_id/token；`validate(artifact_id, grant_id, token) -> None`、`revoke(artifact_id) -> None`。模块 vault 使用现有 Keyring/CredentialVault 格式和独立文件，不触碰 Rapid 密钥。

- [ ] 在 `strm` 写入器、计划 store、`test_strm_writer.py` 加入现有路径的两类操作 `relocate_strm`、`adopt_strm`。一个 artifact 保留一个有效位置。所有写者用同一短事务检查 artifact 和未决路径回执，锁定旧、新规范路径。先无覆盖安装新内容、核对摘要，再切映射，最后只清理旧位置仍匹配的受管内容。改名保留 artifact/grant，未知文件、手改及同 basename 冲突出具预览冲突。

- [x] 路径测试必须证明 symlink 越界被拒绝：

```python
import pytest
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.strm.paths import safe_output_path

def test_symlink_parent_cannot_escape_allowed_root(tmp_path):
    root = tmp_path / "strm"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "redirect").symlink_to(outside, target_is_directory=True)
    with pytest.raises(MediaWorkflowError) as exc:
        safe_output_path(root, "redirect/movie.strm", (root,))
    assert exc.value.code == "PATH_OUTSIDE_ALLOWED_ROOT"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_strm_paths.py tests/unit/media_workflows/test_strm_writer.py tests/unit/media_workflows/test_playback_grants.py`。
- [ ] profile 创建/修改/归档验证 binding、root、扩展名、模板和 base_url。raw 和 organized 均先校验模板，只允许受控变量和格式宽度；禁止 eval、可执行 Jinja 和任意属性访问。
- [ ] profile 已有 artifact 后 binding/cloud_root/output_root/mode/template 固定，改变这些字段需要新 profile；有活动任务的结构修改返回 409。name、schedule、extensions、min_file_size_bytes、analysis_ref、task_timeout_seconds、postprocess、base_url、play_mode 可按 revision 更新，旧 Job 仍用原快照，base_url 变化通过 repair 重写受管文件。禁用 profile 只停止生成，不撤销已有播放授权。
- [x] 为每个目标路径计算规范 path_key；macOS 测试覆盖大小写/Unicode 归一化碰撞，Linux 也采用保守一致规则。同名不同文件拒绝；新目标用 no-clobber 创建；已登记目标更新前核对旧内容/文件身份。
- [ ] 写文件必须再次以目录句柄和 no-follow 方式验证边界，不能仅依赖提前 resolve。先记录 writing/摘要/回执，再写同目录独占临时文件、fsync、提交，最后确认映射；失败保留可恢复证据。受管根仅由应用写入，外部改动检测为冲突。
- [ ] token 使用 secrets.token_urlsafe(32)，验证使用 compare_digest；加密后仅保存在模块 secrets，公开 API 和事件只返回 configured 状态。已有密文但 key 丢失返回 MEDIA_KEY_MISSING，不新建 key 掩盖丢失。
- [ ] GREEN：在“文件已落盘、DB 尚未确认”注入中断，重启识别摘要补记 committed；新文件碰撞、用户修改旧文件、未知临时文件、路径越界均不覆盖；撤销 grant 后旧 token 立即失败。
- [ ] 审查摘要：`feat(media): 建立受管STRM产物与播放授权`。

## 9. T06：独立播放、302 与受控流代理

依赖：T05。完成后播放 URL 不再依赖 MediaHelp 或过期 CDN 地址。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/api/media_playback.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/playback.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/playback_http.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/api/router.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pan115_drive.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_playback_policy.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_playback_http.py`。

**Interfaces**

`select_playback_mode(target: PlaybackTarget, configured_mode: str, client_ua_matches: bool) -> str` 返回 redirect/stream；`PlaybackService.resolve(artifact_id, grant_id, token, user_agent) -> PlaybackTarget`；`PlaybackHttp.open(method, target, range_header, conditional_headers)` 返回受控上游流上下文。sdk.resolve_playback 以实际请求 UA 取链接，不能使用固定全局 UA 生成后转发给任意播放器。

- [x] 在 `test_playback_http.py` 覆盖 GET/HEAD 的 302、200、206、416 与鉴权失败，每个响应带 `Referrer-Policy: no-referrer`。用测试上游捕获请求头，入站 Referer、带 grant 的播放 URL 均不得传给上游，HEAD 零响应体。

- [ ] 最小测试固定 Cookie 约束下必须走代理：

```python
from domain.media_workflows.models import PlaybackTarget
from services.media_workflows.strm.playback import select_playback_mode

def test_cookie_bound_url_requires_streaming():
    target = PlaybackTarget(url="https://cdn.example.test/video", headers={},
                            expires_at_ms=None, requires_cookie=True, ua_bound=True)
    assert select_playback_mode(target, "auto", True) == "stream"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_playback_policy.py tests/integration/media_workflows/test_playback_http.py`。
- [x] 新增管理前缀外的 GET/HEAD `/media/play/{artifact_id}`，校验 grant、artifact committed 状态、binding 身份后再解析 URL。所有 token 失败统一 403，不输出内部路径、Cookie、token；日志过滤 query 中授权参数。
- [ ] auto 下 Cookie/UA 条件不满足使用 stream；redirect 配置不能绕过该限制，返回 PLAYBACK_UNAVAILABLE 并给管理诊断原因。只通过已验证 HTTPS、DNS/连接目标和逐跳 redirect，拒绝 loopback/link-local/private；不信任客户端自带 URL。
- [x] SDK 返回的授权 headers 仅发给已验证的 115 下载目标，跨源重定向不携带敏感头；调用方 Cookie/Authorization 绝不转发。复用现有 HTTP 连接管理并用有界 semaphore 限制并发，流速限制独立于任务 worker。
- [x] 单 Range 传递 200/206/416、Content-Range/Length、Accept-Ranges；多 Range 416。HEAD 不读取 body，客户端断开 finally 关闭上游。错误与成功均 Cache-Control private,no-store；不得被 JSON envelope 包装。
- [ ] GREEN：fake HTTP 验证完整/部分/越界读取、HEAD 零 body、token 撤销、断开回收、上游超时、恶意重定向、UA 不同和达到并发上限。真实播放器拖动留到 T17，不能以假响应证明可播放。
- [ ] 审查摘要：`feat(media): 实现独立授权播放与流式代理`。

## 10. T07：扫描到 STRM 闭环、修复和通用调度

依赖：T06。里程碑 A 的完成门槛。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/generator.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/cleanup.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/scheduler.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/schedules.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/plans.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_plans.py`；本任务只注册 STRM 计划查询与本地执行，T09 再增加云盘整理动作。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/strm.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_strm.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/runtime.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/dedup/services/strm_resolver.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/dedup/services/strm_catalog_builder.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_strm_generator.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_scheduler.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_scan_strm_playback.py`。

**Interfaces**

`raw_relative_path(cloud_relative_path: str) -> str`；`StrmGenerator.run(claim, profile_id, mode, snapshot_id, file_refs, analysis_ref=None) -> dict`；`Scheduler.tick(now_ms: int) -> int`；`coalesce_due(due_at_ms: tuple[int,...]) -> tuple[int|None,int]` 返回最后到期点和合并次数，空输入返回 (None,0)。STRM schedule 创建扫描父任务并串联生成，不以空 snapshot 跳过扫描。

- [x] 生成器与 `test_strm_generator.py` 共用映射解析器。每条旧映射对应一个 profile；全量与增量按启用映射中的最长匹配祖先目录决定唯一归属，同深冲突待审。先选映射再套该映射的后缀和 `min_file_size_bytes`，大小等于下限可生成；被过滤不自动清理。同设备两个嵌套根、一个禁用映射和同后缀样片都要验收。
- [ ] 在 `cleanup.py` 和 `test_scan_strm_playback.py` 验证同一 file_id 从 `S01/A.mkv` 改为 `S02/B.mkv` 后新路径可播放，重启只有一个映射。分别在新文件落盘、映射切换、旧文件清理前中断；新位置被占或旧内容后来被人修改时保留文件。移出根要用同账号 stat 和父链证实后单独预览撤销，清除受管旧文件并撤销 grant；缺页、超时和过滤只产生诊断。
- [ ] `strm.generate` 的 full/incremental/定时 Job 保存 `analysis_ref={analysis_id,revision}`。raw 直接使用自有快照。organized 的确认和覆盖核对在 T08/T09 启用，T14 传最终已核验目标的引用。缺文件、版本已改或有歧义时进入 `waiting_review`；禁止用最新分析代替确认。测试同一扫描两份分析、人工变更及新到文件。
- [ ] 独立 profile 的手工、定时或 repair 确有新增、改写、迁移或清理时汇总一个 `strm.changed` 事件，与本地结果及启用的 outbox 行同事务提交。重启和空跑不再建行。订阅子任务交 T14 的交付事件统一收尾。T07 验行数，T14 再验证真实 dispatcher 接口、刷新失败只重试收尾。

- [ ] 最小测试覆盖原样目录及多个点号的文件名：

```python
from services.media_workflows.strm.generator import raw_relative_path
from services.media_workflows.jobs.scheduler import coalesce_due

def test_raw_mode_keeps_relative_folders():
    assert raw_relative_path("Series/S01/A.S01E01.1080p.mkv") == "Series/S01/A.S01E01.1080p.strm"

def test_missed_runs_are_coalesced():
    assert coalesce_due((1000, 2000, 3000)) == (3000, 3)
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_strm_generator.py tests/unit/media_workflows/test_scheduler.py tests/integration/media_workflows/test_scan_strm_playback.py`。
- [ ] preview 只创建不可变 plan，不写本地 STRM；full 要求 complete snapshot，incremental 验证每个 file_ref，repair 只查受管 artifact。每个操作写稳定 operation_key；重复运行同文件同内容只回用 artifact，不换 token。
- [x] 继承全量分批与保存后增量生成，共用同一 generator/artifact store；并发 full/incremental 处理同一 binding/file/profile 时只登记一个产物，同内容不重复写入或重复通知。验证写文件后映射失败的恢复；首期不隐式移交 Life Monitor，新增一集只处理其 verified 增量。
- [ ] full/cleanup 校验 snapshot 的 binding、root、递归和过滤范围覆盖 profile；incremental 校验文件身份及到 cloud_root 的目录归属，不允许仅提交任意已知 file_id 写入别的 profile。plans 的 GET/actions/execute 在本任务即可使用，本地动作由 generator/cleanup 处理。
- [x] profile 的 schedule、队列暂停与配置 revision 落库；cron+timezone 转 UTC，tick 同事务写 occurrence/Job/next_run；misfire 合并一次。DST 跳过不存在时间，对重复本地时间按 UTC occurrence 去重并锁定行为测试。 [调度、恢复与改版回归](../../../tests/unit/media_workflows/test_scheduler.py)
- [ ] 实现 profile preview/runs、artifacts 查询、grant rotate、cleanup-preview。rotate 先撤销旧 grant，再登记修复任务，新内容失败显示待修复。cleanup 只处理本地受管 STRM，完整扫描后逐文件 stat 确认缺失或按父链确认移出根；同 ID 在根内改名走 relocate_strm。
- [ ] dedup resolver 经 T01 catalog.py 的只读 ArtifactCatalogPort 解析新播放路径，由组装层注入；native 不导入 dedup，避免双向依赖。不得下载带 token 的 STRM URL 猜 file_id；旧 URL 分支保持既有合同，敏感 token 不进入去重日志。
- [ ] GREEN：临时库+FakeDrive+临时输出目录完成扫描→生成→重开库→重复生成→播放授权；断言产物数不增、未登记文件不覆盖。补有界大目录测试，记录分页最大驻留数量，不一次加载整棵树。
- [ ] raw 模式不需要 T08 的 TMDB 识别；organized 模式在 T08/T09 完成前返回 ACTION_NOT_SUPPORTED。capabilities 按模式分别报告，不能因为 raw 已通过就把 organized 宣告可用。
- [ ] 相邻回归：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_strm_resolver.py tests/unit/dedup/test_strm_catalog_builder.py tests/contract/test_runtime_delivery_single_container_contract.py`。
- [ ] 审查摘要：`feat(media): 跑通目录扫描到STRM播放闭环`。

## 11. T08：媒体识别、季集解析和人工纠正

依赖：T04、T07。完成后目录分析可供整理和订阅库存共同使用。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/parser.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/matcher.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/analyzer.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/quality.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_quality_policy.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/analysis.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/tmdb.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/library.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_library.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/media_workflows_models.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_media_parser.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_media_matcher.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_analysis_corrections.py`。

**Interfaces**

`parse_media_name(name: str, parent_names: tuple[str,...]=()) -> ParsedName`；`MediaMatcher.match(parsed: ParsedName, manual: dict|None) -> MediaEvidence`；`Analyzer.run(claim, snapshot_id: str, mode: str) -> str` 返回 analysis_id。`TmdbAdapter.search(media_type, title, year) -> list[dict]`、`details(media_type, tmdb_id) -> dict`、`season(tmdb_id, season) -> dict` 经已有 TmdbPort/TMDB gateway 实现，季详情使用现有 get_json，不虚构已存在专用方法。

`evaluate_quality(evidence, policy) -> QualityDecision` 为无 I/O 纯函数，显式接收策略快照，输出 allowed/reason_codes/rank_components/policy_revision；目录分析与 T12E 候选共用。MediaHelp 的评分因子作为规则参考，不整体复制其带全局依赖的 organizer；不能假设独立 scorer.update_config 会保存配置。

- [x] 在 `library/matcher.py` 与 `test_media_matcher.py` 加地区别名、原名、年份与 TMDB 季容量证据。对同一季按不同集号计数；半季不能证明季容量矛盾。证据不足保留候选和理由。汇总按 canonical 类型/TMDB 合片、剧下分季，保留来源目录和各文件版本，未知组以稳定文件身份区分。`summary` 输出唯一集数、版本文件数、按物理文件去重的字节及分辨率/HDR/编码分布，缺证据单列 unknown。
- [ ] 用 `test_analysis_corrections.py` 先复现改组后重新 GET 仍看到旧季集的失败。`decision=review` 的解绑清 canonical 关联、留原始证据；单组或多组用冻结文件集批量纠正/清除，可提交显式 `episode_map`。读取新分组、单文件和统计，验证未选项不变、原确认作废、旧计划拒绝。显式 `/analyses/{analysis_id}/confirm` 绑定当前版本，后续修正必须重新确认。
- [ ] 列表、跨页全选和整理预览使用同一过滤实现。覆盖同名不同年、TMDB、待审/已整理、跨两页，冻结选中身份后列表变化不能扩大选集。T09 逐文件回填已核验的整理结果，局部失败可按状态重选。

- [x] 《Sintel》原片名中的 2048 搭配 stereo/surround 时按画面宽度与声轨标记处理，文件或父目录可补真实年份。缺年份和 TMDB ID 时仍保留待审。[发行文件与解析实测](../../evidence/native-media-backend-acceptance.md#真实磁力云下载与重启对账)
- [x] 测试至少锁定 S00、多集、父目录补季及不确定格式：

```python
from services.media_workflows.library.parser import parse_media_name

def test_specials_and_multi_episode_are_not_lost():
    parsed = parse_media_name("Example.S00E01-E02.1080p.mkv")
    assert parsed.season_episodes == ((0, 1), (0, 2))

def test_date_episode_stays_unmapped_without_catalog_evidence():
    parsed = parse_media_name("Example.2026-11-28.mkv")
    assert parsed.season_episodes == ()
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_media_parser.py tests/unit/media_workflows/test_media_matcher.py tests/unit/media_workflows/test_quality_policy.py tests/integration/media_workflows/test_analysis_corrections.py`。
- [ ] 分离文件名解析与 TMDB 匹配，按人工 > 显式 TMDB > 文件/父目录 > 搜索选择证据。分数低于 0.90 或领先不足 0.10 时 decision=review；阈值是默认策略，不宣称经过真实样本校准。重复解析不产生重复季集映射。
- [x] analysis 绑定不可变快照；每个文件保留原始证据、候选、理由和版本。人工更新匹配在单事务中增加 match/analysis revision，撤销受影响的旧 episode 映射并标记依赖计划过期；不触发移动。
- [x] 继承电影↔剧集重分类与明确季集纠正：覆盖 S02E03→S01E15、S00、多集，原始证据不覆盖；movie 要求空 episodes，tv 要求明确季集和相应 TMDB 类型。更新分组/匹配/季集关系为单次事务；多个单文件 PATCH 各有回执；显式批量更新另走同一 analysis revision。未 verified 文件仍不能计入已交付库存。首期不新增全局自动季集规则库。
- [x] 质量决策通过真实 public 函数验证：相同证据＋策略在目录与订阅得到一致结果；硬排除、未知质量、HDR/编码偏好、同分稳定排序有可读原因。变更策略只能影响新快照，文件大小不覆盖身份或质量硬门槛；不把 scorer 的 update_config 空方法作为实现。
- [x] 实现 `/analyses`、详情、分组、文件、纠正及 `/catalog/search,/catalog/{type}/{id}`。结果分页读取，未知也出现在 files；group_key 稳定，不能把整棵目录一次返回前端。
- [ ] 一个多集文件生成多条 episode_files；电影固定 season/episode=-1。字幕只在有明确主视频关联时跟随；无法归属保留原位。匹配库存还要 stat 或有效 verified 证据，不能只凭标题登记交付。
- [ ] GREEN：覆盖同名不同年份、电影/剧集冲突、S00、跨季、E01E02、E01-E02、中文字幕、低置信度、TMDB 超时、用户修正后旧计划失效。分析接口全部通过统一鉴权和 envelope。
- [ ] 审查摘要：`feat(media): 增加目录媒体分析与人工纠正`。

## 12. T09：整理计划、确认执行和部分失败恢复

依赖：T08、T07。里程碑 B 的完成门槛。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/planner.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/organizer.py`；修改 T07 创建的 `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/plans.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/organization.py`；修改 `/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_plans.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pan115_drive.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/generator.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_organization_plans.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_organization_recovery.py`。

**Interfaces**

`build_plan(claim, analysis_id, analysis_revision, selection, target_root_id, naming, rename, operation_mode) -> str` 返回 plan_id；`assert_plan_fresh(*, revision, expected_revision, digest, expected_digest, expires_at_ms, now_ms) -> None`；`Organizer.execute(claim, plan_id) -> dict`。MediaDrivePort 的 mkdir/rename/move/copy 开放，所有写操作都由 organizer 先记 intent，再调用 port，再 stat 核验。

- [x] 在 `library/planner.py`、`organizer.py` 和已有 `test_organization_recovery.py` 支持同盘 `operation_mode=copy`。预览源 ID/父目录、目标目录、预计命名；复制进专属 staging，经大小/可用摘要和独立目标 file_id 核验，再在目标上改名或移入最终目录。保留原件，STRM 使用目标身份。丢响应先对账，目标同名或结果有歧义停止，重复执行不再复制。
- [x] 按配置 revision 编译分类规则（TMDB 类型、genre、国家/地区、原语言、年份及关键词），按 priority 降序、稳定 rule_id 选一条。受控模板分别形成分类目录、作品目录、季目录和文件名。预览列命中规则和完整相对路径，识别缺失或规则变化要求重审。测试动漫与普通剧分流、重叠规则、双版本同名。整理成功/冲突/失败逐条投影回原分析，采用冻结选集，不随分页或改名扩大范围。

- [ ] 最小测试证明过期计划不能执行：

```python
import pytest
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.planner import assert_plan_fresh

def test_expired_plan_must_be_previewed_again():
    with pytest.raises(MediaWorkflowError) as exc:
        assert_plan_fresh(revision=2, expected_revision=2, digest="d1",
                          expected_digest="d1", expires_at_ms=1000, now_ms=1001)
    assert exc.value.code == "PLAN_STALE"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_organization_plans.py tests/integration/media_workflows/test_organization_recovery.py`。
- [ ] plan 固定选中文件、analysis revision、配置快照和 canonical JSON digest；默认有效期 24 小时。before 存 file_id/parent/name/size/SHA1，after 存目标。mkdir 先于 move，依赖 action_id 持久化在 depends_on_json。每个 action 稳定 operation_key，不随 retry 改变。
- [ ] 预览检查路径冲突、同名文件、父目录是否来自当前绑定和实际选区。v1 不覆盖目标、不自动处理重命名交换环，发现冲突直接列给前端；selection 可按文件、分组或显式 filter 冻结，去重后 1～5000 个叶子，空选或超限 422。
- [x] 执行时再次校验 digest/revision/过期、before 和目标冲突。同账号写操作串行；超时先 stat 对账，确认已达 after 则补回执，不盲重发。不能确定原状态或存在同名歧义则 reconciling/waiting_review。
- [ ] 实现 organization-plans、plans 查询/actions/execute；复用执行器支持 strm plan 和 strm_cleanup，后者只删有所有权且摘要匹配的本地文件。操作只支持声明的动作枚举，不提供任意路径删除接口。
- [ ] GREEN：第 2 个动作后中断，重开库后确认第 1/2 个动作不重复、后续继续；手工修改云盘后 PLAN_STALE；取消保留已完成事实；预览零写入。organized STRM 按已确认结果生成。
- [ ] 审查摘要：`feat(media): 增加可核验的媒体整理计划`。

- [x] 真实五文件的 TMDB 分层 copy 已执行，五页筛选与计划选集相等，分析列表回填五个独立目标。源文件保留，原请求跨进程重放无新增工作；五个 organized STRM 均完成真实 HEAD/Range 与原种分片校验。[实机回执](../../evidence/2026-11-29-organization-live-acceptance.json)

## 13. T10：Rapid 持久幂等桥接与跨库恢复

依赖：T02、T04。必须完成后才能启用其他网盘来源的自动订阅保存。

**Files**

- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/facade.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/native_task_service.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/persistent_store.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/task_store.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/recovery.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/models.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/netdisk_rapid/native/executor.py`；按真实调用链同步任务构造/恢复，禁止改共享 executor 属性临时切换策略。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/rapid_transfer.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/external_tasks.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/netdisk_rapid/test_idempotent_submission.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_rapid_bridge_recovery.py`。

**Interfaces**

新增 facade/service 方法 `submit_native_entry_idempotent(*, request_key: str, payload_digest: str, provider_id: str, source_share_id: str, source_entry_ref: str, source_entry_path: str, password: str|None, target_cid: str, target_type: TargetType, requested_source_account_id: str|None=None, requested_target_account_id: str|None=None, allow_ordinary_upload: bool|None=None) -> RapidSubmitReceipt`；保持已有 submit_native_entry 行为。新增 `get_submission_by_key(request_key: str) -> dict|None`。

store 增加 `reserve_submission(request_key: str, payload_digest: str, proposed_task_id: str) -> dict` 和 `finalize_submission(request_key, task_record, secret_records, route_snapshot) -> dict`。前者通过已有 KV 多键 CAS 预留，返回 task_id/digest/state；后者把 task、secret/route 引用与 ready 状态原子持久化。内存 store 实现同合同供既有测试使用。RapidTransferAdapter 实现 TransferPort，public provider ID 只在该适配边界转换。

- [x] 最小测试使用真实 Rapid 临时库，证明不同进程实例回用预分配 ID：

```python
import pytest
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

@pytest.mark.asyncio
async def test_submission_reservation_survives_reopen(tmp_path):
    path = tmp_path / "rapid.db"
    first = PersistentNetdiskRapidStore(path)
    a = await first.reserve_submission("media:op-1", "digest-1", "task-a")
    reopened = PersistentNetdiskRapidStore(path)
    b = await reopened.reserve_submission("media:op-1", "digest-1", "task-b")
    assert a["task_id"] == b["task_id"] == "task-a"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_idempotent_submission.py tests/integration/media_workflows/test_rapid_bridge_recovery.py`。
- [x] 在现有 netdisk_rapid_kv 增加 kind=`native_submission`，不新增 Rapid 表。关键顺序：新库 prepared → Rapid reserve → 固定 task_id 组装凭据引用 → Rapid 原子 ready → 原有 worker 入队 → 新库回填 external_task_id。重复 key/digest 必须返回原任务，digest 不同报冲突。
- [x] ready 后、入队前崩溃由 Rapid recovery 扫描补入队；reserved 尚无完整凭据时继续同 reservation 或显式失败，不能创建第二个 task_id。入队失败按既有补偿合同处理，不能把原提交拒绝记录复活成新成功任务。
- [x] 新库未回填前崩溃，reconcile 用 operation_key 查询 Rapid 提交记录。上层不直接改 Rapid task status。使用原有真实目标回执，再 stat 核对 file_id/parent/size/摘要；仅上传接口成功不算 verified。
- [x] GREEN：同时提交相同 key、相同 key 不同内容、每个崩溃窗口、任务已失败再同 key 查询、secret 丢失、已取消与晚到回执均有行为测试。两个库交互不尝试伪造跨库事务。
- [x] 相邻回归：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_native_submit_recovery.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_recovery_concurrency.py tests/contract/test_netdisk_rapid_115_contract.py`。
- [ ] 单列任务级策略验收：新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/netdisk_rapid/test_task_upload_policy.py`，先 RED 后 GREEN 运行 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_task_upload_policy.py`。TransferTaskRecord/patch/持久序列化及 recovery 保留 nullable allow_ordinary_upload：旧入口 null 继承现状，新媒体固定 false；有效值=全局允许且任务未禁止，不让任务 true 越过全局 false。
- [x] 受控端点通过正式 `/run` 验证 Rapid 根目录 `0`。SDK 返回整数父目录时仍能核实身份，缺失或别名冲突会被拒绝，普通上传计数为 0。[写后核验](../../../tests/unit/netdisk_rapid/test_python_115_writer.py)
- [x] Rapid 未命中且任务禁止普通上传返回明确 RAPID_MISS，不创建 upload checkpoint；已有 upload checkpoint 与 false 冲突时停止并可诊断。覆盖并发两种入口互不污染、存量无字段兼容、重启恢复、payload_digest 含策略、禁止普通上传仍允许必要的来源摘要读取。只在 facade 加未消费参数不能验收。
- [x] 真实 115 目标对受控来源的命中和未命中各初始化 1 次，两种结果的普通上传均为 0；独立进程重放均新增 0 次目标初始化。[实机记录](../../evidence/native-media-backend-acceptance.md#订阅秒传开关与真实-115-目标)
- [x] 在原部署容器中用临时代码和独立数据库，按正式 Rapid 凭据租约核对来源账号与 115 隔离目标。阿里登录续期返回 HTTP 400 和 `InvalidParameter.RefreshToken`，应用当时返回 `NATIVE_PROVIDER_UNAVAILABLE`。在清单读取前停止。Rapid 任务、暂存、115 初始化及普通上传均为 0，来源凭据 revision 增量为 0。[阿里续期实测](../../evidence/native-media-backend-acceptance.md#阿里来源凭据续期实测)
- [ ] 审查摘要：`feat(rapid): 增加媒体转存的持久幂等提交`。

## 14. T11：115 分享原生接收、staging 和结果核验

依赖：T09、T02。这是一条独立于 Rapid 的新接收路径，使用 T09 的 mkdir/move 能力。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pan115_receive.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/share_sources.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/staging.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/verification.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/runtime.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pan115_drive.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_pan115_receive.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_receive_reconciliation.py`。

**Interfaces**

`Pan115ReceiveAdapter` 实现 TransferPort。`classify_receive_observation(dispatched: bool, matches: tuple[CloudEntry,...], expected_size: int|None, expected_sha1: str|None) -> str` 返回 verified/unknown/failed，歧义或摘要证据不足保持 unknown。`StagingService.ensure(claim, operation_key, binding_id, parent_id) -> CloudEntry` 使用回执证明目录归属；Pan115Drive 补 remove_empty_dir，只用于受管空 staging。

- [ ] 新增 `services/media_workflows/library/share_analysis.py`、`admin/routes_media_share_analyses.py` 与 `tests/integration/media_workflows/test_share_workbench.py`。`POST /share-analyses` 仅注册 `share.analyze`，raw 保留目录/名，tmdb 可按作品和季分组。分页 checkpoint 保存分享范围内的条目身份和脱敏证据；不写自有 snapshots/matches。刷新按来源类型找回 Job，密码只存 vault 引用。
- [x] `POST /share-analyses/{analysis_id}/receive-plans` 将明确选择固定为 `share_receive` 计划。复用 plans 预览/确认和本任务的接收回执；确认前零云写，确认后仅对所选叶子文件接收。raw 可按原相对路径接收，规范整理须对自有目标再走 T08/T09。用两部电影、一剧和未识别文件只选一部，重复确认、变更源、页不全、同名不同 ID 和重启都要测；不建订阅，来源分享绝不成为播放目标。
- [ ] 工作台定向 RED/GREEN 命令：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/media_workflows/test_share_workbench.py`。

- [x] 超时后空结果不是再次接收许可，必须有单独测试：

```python
from services.media_workflows.library.verification import classify_receive_observation

def test_empty_observation_after_dispatch_is_unknown():
    assert classify_receive_observation(
        dispatched=True, matches=(), expected_size=1024, expected_sha1="a" * 40
    ) == "unknown"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_pan115_receive.py tests/integration/media_workflows/test_receive_reconciliation.py`。
- [ ] 复用 integrations/share115 分享展开及解析；source file_id 和目标 file_id 必须分开保存。仅选择已通过媒体/质量筛选的条目，不整份盲转。批量分享包含多文件时拆成可核验操作，控制账号写并发为 1。
- [ ] 每个 operation 用专属受管 staging；mkdir 本身先落 intent。share_receive 发出前写 dispatched，参数按当前 SDK 的 share_code/receive_code/file_id/cid；密码从 vault 临时取出，不写事件和 intent 明文。
- [x] 接收后读取目标实际身份，核验唯一文件、size 和可得 SHA1；无法取得要求的证据不计成功。对账读取使用退避和时间上限，超过后进入人工检查，不能因一次/多次暂时没看到就自动重发。
- [ ] verified 后再执行最终目录移动；空 staging 只在所有权证据完整且 stat 确认空时清理。取消后仍可能收到远端结果，回执必须记录已保存事实，不删除交付媒体。
- [x] GREEN：假 SDK 覆盖请求已生效但响应丢失、延迟出现、两个同名目标、摘要不符、密码失效、staging mkdir 超时、取消后到达；每个 operation 的 share_receive 调用数始终不因恢复而增加。
- [ ] 同时跑 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_115_contract.py`，证明没有把 115 receive 加回 Rapid。
- [ ] 审查摘要：`feat(media): 增加115分享接收与不确定结果对账`。

- [x] 作者已取消的真实 115 分享，经工作台分析和跨进程请求重放均返回 `SHARE_SOURCE_EXPIRED`。保持一个 Job，零接收和零产物。[实测和仍待接收的样本](../../evidence/native-media-backend-acceptance.md#真实-115-网盘与播放)

### T11B：磁力到 115 云下载、持久轮询和输出核验

依赖：T11 的 staging/verification、T02 的回执/控制领取；复用现有 `integrations/cloud115/client.py`、`cloud115_transport.py` 和 `cloud115/extract.py`。不复用 TG handler 的仅提交成功语义或只读第一页的标题确认轮询。

**Files / Interfaces**

- 新增 `/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pan115_offline.py`、`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/offline_jobs.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/acquisition/operations.py`；注册 `acquisition.offline`，复用现有 jobs/steps/receipts/external_tasks，不建第二套队列。
- 使用 T01 的 MagnetCandidate/CloudDownloadRequest/CloudDownloadReceipt 和 CloudDownloadPort；`OfflineJobs.submit_or_attach(claim, request) -> str` 返回共用 acquisition Job ID，`reconcile(claim)` 由 control runner 执行短查询，`AcquisitionOperations.find(binding_id, infohash)` 按稳定身份查询，不按标题。
- 新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_pan115_offline.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_offline_reconciliation.py`。

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_pan115_offline.py tests/integration/media_workflows/test_offline_reconciliation.py`。覆盖 hash hex/base32 归一、同账号并发/跨订阅去重、不同账号不碰撞、两页列表、超时与重启。
- [x] operation_key 由目标 binding+规范 BTIH 稳定派生；只支持现有解析能核验的 BTIH 磁力，无 BTIH 的 v2/btmh 明确 unsupported。完整磁力入 vault，不把 tracker/passkey 写日志；hash 不当文件 SHA1。调用 add 前持久 prepared/dispatched、受管非根 staging 和预期媒体，明确传非零 wp_path_id，避免当前客户端对 0 假值省略参数。
- [ ] 已有 pending/unknown 操作先挂靠对账；多个订阅等待关系存各自 checkpoint 的 dependency_job_ids。共享 Job 无单一订阅父级级联取消：parent_job_id=null，原触发 trace 持久保留，各等待者单独关联；一方取消不破坏另一方。远端已存在同 hash 但无法证明输出归属则 waiting_review，不能重下或挪动他人目录。共享下载的同文件若要求不同最终目录/命名返回 TARGET_DESTINATION_CONFLICT，不能重复移动或把一份文件计为两处交付；验收覆盖同根复用/异根冲突。
- [ ] accepted 后 waiting_external 释放普通 worker；控制领取按完整分页查询账号+infohash，记录 cursor/next_check。默认 30 秒轮询、最大 300 秒退避，24 小时无进展转 waiting_review，限流遵守更长等待。筛选 stat 与返回 status 分别建合同 fixture，不拿 stat=11 当响应状态。
- [x] remote_complete 后读取受管输出目录真实文件，保存每个 file_id/size/摘要与归属证据；调用媒体核验后才形成多文件 targets，output_complete 只表示输出扫描完整。允许整个合集下载；只整理订阅所需文件，额外文件留 staging，不自动删除。下载成功但错片/输出未找到/扫描不全均不记订阅完成。
- [x] 取消只阻止该订阅新交付，不调用远端删除；仍需记录晚到结果和收尾对账。最后一个等待者取消也不清掉未知回执。未决同集先对账，不能用下一个候选再次下载。
- [ ] GREEN 重跑上述命令，断言提交超时/重启/晚到/分页漏首屏时 add 调用数不增加；整季多文件只提交一次；不伪造 file_id、未核验不能进入 STRM。实际 115 状态/输出结构在授权测试目录单独联验。

- [x] 真实 115 混合队列的 ED2K/AICH 预检已复验。出版方授权单片经正式订阅提交，原幂等键重放得到同一任务，重启后远端唯一身份与受管目录相符。[云下载实测](../../evidence/native-media-backend-acceptance.md#真实磁力云下载与重启对账)
- [x] 真实 VODO 的 E01、E02 在同一订阅两轮交付，每个单集 BTIH 各有一个确认回执。重开原库后两个原始请求均返回原 Job，两集的正片大小、115 SHA-1 及播放首尾 Range 均已核验。六个附带文件留在各自的暂存目录。[两轮实测](../../evidence/native-media-backend-acceptance.md#真实剧集范围与跨盘来源)
- [ ] 《Interplanetary Revolution (1924) - Scored》原任务已结束为 `failed / OFFLINE_FAILED`，目标暂存目录为空，文件摘要与播放验收仍缺少产物。失败终态持久化、原请求两进程重放及单次下载提交均已核对。[失败终态与重放](../../evidence/2026-11-30-offline-terminal-acceptance.json)

## 15. T12：独立资源搜索、来源管理与完整账号流程

依赖：T08、T11；T12F 的订阅路径由 T13 注册后联合验收。当前范围为 tg_public/tg_private/pansou/re0/dian115/crawler/manual；NullBr 已删除。T12C 两站均按实际选定入口验收。普通网页和 Telegram Bot 使用正常用户可访问的搜索界面，官方 API 模式另验 SDK/OAuth 发行条件。T12G 记录测试账号登录和权限证据。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/query_planner.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/coordinator.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/results.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/resource_access.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/tg_public_search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/tg_message_parser.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/re0_search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/dian115_search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/pansou.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/crawler_search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/manual_search.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/subscriptions/candidates.py`、`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_search.py`。
- 修改 T01 的 search/acquisition 模型、policies、Search/ResourceAccess Ports、config、secret_vault 和 T11 share_sources；按第 3 节接 router/runtime/handler/models，串行修改共享文件。
- 新增单测目录 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/` 下的 test_search_sources.py、test_tg_public_search.py、test_tg_message_parser.py、test_re0_contract.py、test_dian115_contract.py、test_resource_unlock.py、test_pansou_contract.py、test_candidate_selection.py；新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_search_api.py`。
- fixture 目录 `/Users/dala/Desktop/项目/SubNotifyHub/tests/fixtures/media_workflows/search/` 只放合成或获准脱敏的 HTML/JSON，不保存账号、密码、会话或聊天原文。

**Interfaces**

`QueryPlanner.build(query: SearchQuery, max_keywords: int) -> tuple[str,...]` 是纯函数；`SearchCoordinator.search(query: SearchQuery) -> SearchResult` 注入来源配置快照、adapters、时钟、业务事件记录器；`SearchSourcePort.discover(query, keywords, deadline_ms) -> SourceOutcome` 只发现，不下载、不解锁。

`parse_pansou_response(payload: dict) -> list[dict]`、`parse_tg_messages(html: str, channel_id: str) -> list[dict]` 和两站按实测协议定义的 parser 只处理已知合同；含密码/磁力的中间结果立即入 vault。`ResourceAccessPort.resolve(hit, operation_key, max_points) -> ResourceHit` 只在真实 run 中经预算/操作回执调用，返回解锁后的规范证据；preview 不调用。

`ShareSources.expand(hit, deadline_ms, max_files) -> ExpandedShare` 只接 ready share；`select_candidates(query, candidates, inventory, policy) -> tuple[SourceCandidate,...]` 核验已展开文件，`select_magnets(query, hits, inventory, policy) -> tuple[MagnetCandidate,...]` 单独处理下载前媒体证据，两者都保存 rejected/review 原因。`SearchUsecase.preview/get_result/list_candidates` 按 API 6.1 的作用域、冻结分页和大小限制执行。

### T12A：关键词、来源顺序、策略、预算和回执

- [ ] 真实 planner/coordinator 测试覆盖自定义词优先、标题/原名去重、通用季名不独搜、点115 同媒体分页不按关键词重复、部分来源失败保留结果、原始命中后全被拒绝仍查询后续来源。
- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_search_sources.py`。
- [ ] `search.sources` 是有序 {id,enabled} 数组；每订阅 null 继承，数组覆盖，[] 不 fallback。新写重复/未知 ID 拒绝，全局停用/移除优先，恢复来源需重新添加。快照保序，重启不重排，测试上下移动、移除零调用、重新添加、全局优先级和旧订阅诊断。
- [ ] 关闭 enable_rapid 时有效资源只有 pan115 share/magnet；开启按能力加入其他 share provider。站点支持过滤才发送真实支持的参数，返回本地再校验；没有 provider 的 magnet 不被丢掉，unknown/locked 在解析前不能冒充允许资源。manual/crawler 执行同策略。
- [ ] 来源串行、有界预算；TG 频道内并发。对有效自动来源平均预留预算、未用顺延；manual/crawler 各最多 5 秒且计入总预算。单次请求不超过剩余时间；取消向下传播，读取重试遵守 Retry-After。候选先满足媒体/质量，再按 115分享→磁力→Rapid，同路按来源顺序/质量/稳定 ID；不按响应快慢选中。
- [x] SourceOutcome 可 skipped，aggregate 不使用 skipped：主动策略排除不算失败，有效列表为空是 not_configured；一部分完成其余异常是 partial，全不支持 unsupported，其余全不可用 failed，truncated 至少 partial。查询成功但未解析/未解锁/未完成核验不可 no_update。
- [x] checkpoint 保存来源/关键词/游标、规范引用、统计，稳定 hit 去重；缓存含媒体+来源+配置/凭据版本，失败不缓存为空成功。日志按源聚合含 source_rank、resource_kind、enable_rapid、筛选原因、请求/页数/耗时，不记录二维码/会话/密码/完整磁力。GREEN 重跑本项。

### T12B：TG 公开频道

- [ ] HTML fixture 覆盖两页、多作品、多盘/磁力、仅无关消息页、重复 before、单频道失败、所有失败、编码关键词；只 mock HTTP，不 mock parser/coordinator。
- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_tg_public_search.py tests/unit/media_workflows/test_tg_message_parser.py`。
- [ ] 复用现有 HTTP/beautifulsoup4；代理显式使用 T12G 的 Telegram 网络配置并独立验证传输支持，配置频道 q/before 正确编码，游标用整页最小消息 ID；保留标题—资源配对和频道/消息时间。cloud_tags 只作已知能力提示，无标签/混合频道可查询，不把包含磁力的频道因无 pan115 标签跳过。
- [ ] 公开 channel_id 只接受单路径合法标识，私密 ID 不拼公开 URL；中转域限定已注册解析器、最多 2 跳/单页 1MiB/逐跳校验。未支持链接明确原因。GREEN 包含真实 adapter→coordinator 无 code 字段合同，覆盖附件已复现的问题。

### T12C：新增点115 与 re0

两站分别记录网页、Bot 和官方 API 结果。普通用户方案覆盖以下检查。

- [x] 新来源默认网页，自定义搜索词、结果入口、受限状态和候选可从正式 API 回读。来源配置修改后，已排队任务继续使用受理时的模式。
- [x] Bot 搜索冻结 Telegram 用户会话代次，复核 Bot 身份及其声明的搜索能力。更换账号、缺少历史身份或需要交互时保留原因，公开入口不派发积分解锁。
- [x] 点115 与 re0 原 SDK/OAuth 配置保持兼容，旧任务对账仍核对来源账号与资源。
- [ ] 在普通用户实际可见的页面和获授权 Telegram 会话中分别核实两站最终搜索结果。当前匿名实测和剩余条件见[验收记录](../../evidence/native-media-backend-acceptance.md)。

#### T12C-D：点115 正式 API 与链接解锁

- [ ] 对照官网公开文档组件，正式接口 POST `/api/portal/openapi/list-shares`、`/unlock`；查询 tmdb_id+media_type 或 resource_id，season 包括 0，page/size/sort 和文档支持的过滤。share_kind=115/offline，offline_type=magnet 才归磁力，多行链接拆分并规范去重。不得把网页普通接口当无鉴权 OpenAPI。
- [ ] 先取得用户自己的 API Key 与合法获批开发者 SDK；v2 envelope 由 SDK 完成，不猜密钥/伪造 identity。实际安装/分发前按依赖规则确认；缺 SDK 时能力明确 not_configured/SEARCH_SDK_REQUIRED，不执行明文旧协议。
- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_dian115_contract.py tests/unit/media_workflows/test_resource_unlock.py`。先用获准响应 fixture 锁定分页/身份/错误/115/magnet/锁定状态，SDK transport 可 fake，真实 parser 不替换。
- [ ] discover 只 list-shares；真实 run 选择满足策略的候选后由 ResourceAccessService 经 ResourceAccessPort 解锁。默认 unlock.enabled=false、max_points_per_run=0、max_unlocks_per_run=0；配置明确授权且可知成本才执行，preview 永不 unlock。未知资源类型不能在关闭秒传时先付费再判盘型。
- [ ] 用来源账号稳定本地绑定 source_account_key+share_id 去重（存来源凭据密文、不用可轮换 Key、不占用目标 mw_bindings）；联验 `/me` 是否有稳定 ID，无可靠 ID 时换 Key 必须确认同账号，身份不明暂停旧对账，不自动换新身份重新扣分；mw_operation_receipts 保存 prepared/dispatched/confirmed/unknown，预算预留与 step checkpoint 同事务、覆盖并发。超时查已解锁事实，无法证明则保持 unknown，不能重复扣分或释放未知预留再花。receipt 记录 secret_ref，不记录链接/密码。
- [ ] GREEN 包含预览零解锁、预算不超额、共享候选只解锁一次、重启 unknown 不重扣、身份不符拒绝、分页截断；虚拟缓存只作来源证据，不能当本账号库存。最后用合法 SDK/授权账户做只读联验；真实扣分联验须另行授权。

#### T12C-R：re0 / HDHive 中立复用、OpenAPI 与账号授权

- [ ] 先读 [re0 / HDHive 接入核查](../../research/2026-11-28-re0-hdhive-integration-audit.md)。项目已有 HDHive 账号/页面解析/解锁，不从零复制另一个站点模块。规范 source_id=re0，hdhive 仅兼容别名；别名归一后校验顺序/重复项，历史导入首次出现保序去重并警告。
- [ ] 新增 `/Users/dala/Desktop/项目/SubNotifyHub/integrations/hdhive/urls.py`、`parsing.py`、`openapi.py`（后两项同目录）和 `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/re0_account.py`；既定 re0_search.py 映射规范候选，resource_access.py 管解锁授权/回执。中立包不 import tg_bot、MediaHelp 或 CMS；仅实际共享的纯解析从旧模块提取。
- [ ] 修改 `/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/common/url_patterns.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/hdhive/parser.py` 为兼容委托。精确识别 re0.me/hdhive.com 的 movie/tv 和已支持 resource 路径；host/path 合法性、slug 与 TMDB ID 分开，拒绝相似域名。旧域名请求不携带凭据自动重定向到新主机。
- [ ] 新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_re0_oauth.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_re0_account_api.py`，和既定 test_re0_contract.py。先 RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_re0_contract.py tests/unit/media_workflows/test_re0_oauth.py tests/integration/media_workflows/test_re0_account_api.py`。
- [ ] 优先协议 hdhive_openapi_oauth：参考客户端 GET `/api/open/resources/{media_type}/{tmdb_id}`、`/api/open/shares/{slug}`、POST `/api/open/resources/unlock`，X-API-Key=应用 Secret、Bearer=用户 OAuth。真实 re0 响应/分页/价格/磁力类型需要获准 fixture 锁定；查询每媒体一次，不跟每关键词重复。不要采用其他项目的 CMS `/api/hdhive/*` 中转合同。
- [ ] 新 API 按合同第6.4节注册；应用 Secret 加密入 search_credential，账号授权与旧 HDHIVE_ACCOUNTS 分开。state 随机、10分钟、一次消费并绑定 actor/redirect_uri/账号槽，缺失或不匹配必须拒绝；code只JSON body、不长期保存。短期授权/持久token通过 mw_secrets，不新增数据库表；revision 独立全局配置。
- [ ] account_generation 只在重新授权/换账号/断开变化，token_revision 在刷新时递增；刷新单飞、加密原子保存，换码/刷新结果未知需重新授权，不无限重放。新账号不接管旧账号的未知扣分；普通GET返回脱敏状态，断开本地授权不假称远端已撤销。实际换码/刷新/token协议只在用户主动授权后联验。
- [ ] preview只发现不unlock；run按明示预算调用 ResourceAccess，默认关闭解锁、额度0；免费次数也有上限，未知成本不自动提交。已有链接/已解锁先复用。source+稳定账号+slug同一operation，unknown不按旧签名/Server Action/Go API再次扣分。读取刷新可按已确认协议重试，unlock不能跟随通用HTTP自动重试。
- [ ] GREEN覆盖别名/域名与策略、TMDB查询完整性、错误合同、state过期/重放/账号切换、刷新竞态/日志脱敏、免费/收费额度、预览零解锁和重复回执。再运行旧相邻合同：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hdhive_signed_resource_api.py tests/unit/test_hdhive_direct_resource_page.py tests/unit/test_hdhive_handler_result.py tests/unit/test_hdhive_media_info_and_labels.py tests/unit/test_common_parser_live_hdhive_helper_pr112.py tests/unit/test_app_parse_urls_live_hdhive_helper_pr111.py`。
- [ ] 最后真实新域名只读联验、应用授权和能力检查。源码/公开客户端证据不能替代实际可用性，能力返回具体 not_configured/auth_required/protocol_unverified；不以主页403推断无API。旧网页登录流程在显式legacy模式保留，实际域名调整仅在复核合同后实施，不作OAuth失败时隐式回退。

### T12D：Pansou merge 合同

- [ ] 用真实结构验证配对与未知 schema 拒绝，最小样例：

```python
import pytest
from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.pansou import parse_pansou_response

def test_merge_contract_preserves_each_title_and_link():
    payload = {"code": 0, "data": {"total": 2, "merged_by_type": {
        "quark": [{"url": "https://pan.quark.cn/s/example_a", "note": "Example A"}],
        "115": [{"url": "https://115.com/s/example_b", "note": "Example B"}]
    }}}
    rows = parse_pansou_response(payload)
    assert {(r["title"], r["url"]) for r in rows} == {
        ("Example A", "https://pan.quark.cn/s/example_a"),
        ("Example B", "https://115.com/s/example_b")
    }

def test_unknown_search_schema_is_not_an_empty_success():
    with pytest.raises(MediaWorkflowError) as exc:
        parse_pansou_response({"unexpected": []})
    assert exc.value.code == "SEARCH_SCHEMA_UNSUPPORTED"
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_pansou_contract.py`。
- [ ] GET 配置地址 `/api/search`，kw/res=merge/src=all，refresh=False，支持实际 plugins/channels；逐 data.merged_by_type 规范链接/类型/password/note/datetime/source，不改成 results.links。磁力以返回 URL 解析，未核实站点过滤不编造参数。
- [ ] 管理员可配置内网服务，资源链接只交已注册解析器；密码入 vault，重复链接保留多来源证据。GREEN 包含无磁力支持时如实能力、未知返回格式报错及 enable_rapid 关闭后的本地过滤。

### T12E：分享/磁力候选核验和统一策略

- [x] 123、夸克和 UC 的跨盘分享在候选预算耗尽时停止请求下一页，保留已验证叶子和供应商续页。原 TG 整层浏览可继续读全目录。[分页与候选](../../../tests/unit/media_workflows/test_search_expansion.py)

- [ ] 在 `test_candidate_selection.py` 验证同一份 `episode_ranges`、后缀、单文件大小上下界和质量硬条件在手工、搜索、分享筛选及磁力输出复核生效。S01E03–06 排除 05 得 03、04、06。一个物理文件同含允许/排除集时留待审、零自动转正；磁力全包可在 staging，只发布完全符合的文件。大小未知且有硬门槛需复查。

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_candidate_selection.py`。覆盖标题对但文件错、同名不同年、S00/错季、多集、质量、部分目录、暂停审核与已保存重复。
- [ ] manual 读取加密来源；crawler 复用 `services/crawler/query_service.py`/item_query_handlers.py 的 query_items_page 及已注入 pool，不另建索引。两者也执行开关和 share/magnet 策略。
- [ ] 分享复用现有 115/Rapid 来源树能力，保留 complete/cursor；只选已证明缺集的具体文件，全部负匹配不回退整份保存。临时失败不永久拉黑整个分享。
- [ ] 与 T08 共用 evaluate_quality，传本轮策略快照并保留 quality_decision；通过真实 adapter→coordinator→selector 组合检验字段转换与策略生效。媒体身份/质量硬门槛先于获取成本、来源顺序及质量偏好排序。
- [ ] 磁力无完整文件证据时只形成 MagnetCandidate；证据不够 waiting_review，不假造 file_id/SHA1。初选 accepted 仅授权启动云下载，T11B 完成后再次核验；已有 pending/unknown 同集获取先对账。
- [ ] GREEN 验证直接 115/磁力优先、同路径来源顺序、开启 Rapid 后只增加可支持来源、显式 provider 子集不能越过总开关、manual 不能绕过。

### T12F：配置、来源管理、凭据和结果 API

- [x] 在管理 API 的来源排序、添加自选、提交预览、分页读取候选链路验证了非自选有效配额、自选与自动命中合并、共同尝试总数和截止时间。[预算与候选](../../../tests/integration/media_workflows/test_search_api.py)

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/media_workflows/test_search_api.py`。T13 联测用真实订阅持久状态。
- [ ] `/config` PATCH 维护有序来源与 TG 频道全量数组；`/search/sources` 返回全部 registry 的 in_plan/enabled/order/available/reason 和能力，移除仍可重新添加。配置 revision/策略快照清晰，普通变化下轮生效；[] 保存 paused，active/run 拒绝无可用来源。
- [ ] credentials/revoke 加密入 mw_secrets 并原子更新配置引用，普通 GET 不回显。轮换新引用，撤销立即失效；re0 接收应用 Secret，OAuth 用户授权由独立 account API 管理，不接受旧站点密码/token冒充新协议。站点 SDK 仅受审部署绑定，不提供任意代码上传执行。
- [ ] result_json 有总大小上限，终态冻结分页；处理中 GET complete=false，候选页 409 SEARCH_RESULT_NOT_READY。返回 source_outcomes、effective_sources、enable_rapid、过滤/锁定/解锁预算原因；原始磁力、密码、二维码/会话不进入结果 JSON。
- [ ] 注册 subscription.search，只发现/核验不解锁/转存；GREEN 包含源排序/移除/空/恢复/重启、跨作用域、凭据轮换/撤销、preview 零副作用、部分失败和结果冻结。

### T12G：Telegram 账号登录、扫码、2FA 和私密搜索

这是必需后端能力。公开频道网页无需账号；私密搜索由独立用户会话授权，不复用 Bot Token、MH session 或 Telegram Desktop 凭据。Telethon/适用代理依赖实际加入前依项目规则确认，二维码可复用项目已有 qrcode/Pillow。

- [ ] 新增 `/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/tg_private_search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/telegram_sessions.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_tg_private_search.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_telegram_session_api.py`；生产依赖在实际实施时锁定已核验版本。
- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_tg_private_search.py tests/integration/media_workflows/test_telegram_session_api.py`。
- [ ] TelegramSessionService 提供 status/start_qr/start_phone/confirm_code/confirm_password/challenge_status/cancel_challenge/logout/list_channels/check_access；端点按 API 6.2 全量注册。配置 API ID/加密 API Hash，新增 search.tg_private.proxy 的 enabled/scheme/host/port/rdns，proxy_auth 与 API Hash 一起加密引用；配置代理失败不能静默直连，公开 HTTP 与 Telethon 分别适配。API 管理仅本地管理员；真实登录另由用户主动操作，不向聊天发登录验证码。
- [ ] QR 后台等待扫码、跨 DC token 迁移、2FA、expires 取服务器值；GET 只读进度。手机号 challenge 最多 5 分钟，两种 method 不混用；绑定 actor/generation，最多 5 次错误确认，FloodWait 返回 retry_at。code/password 在 JSON body 且用后丢弃。
- [ ] challenge/session 的 revision 独立 config。mw_secrets 的 purpose=telegram_user_session 密文内分别保存专用账号槽的 generation/session_revision、短期 challenge/revision、临时会话；短事务解密校验 revision 后更新，网络等待放事务外。稳定 owner_ref 区分 session 与 challenge，不新造配置中心；过期/取消后 token 不可复活，重启未完成 challenge 标 expired/restart_required。
- [ ] 已登录 StringSession 密文成功落库才 ready；新登录未成功前保留原 ready session，切换 generation 时停止旧客户端读取并重新解析频道实体；旧搜索快照绑定原 generation，身份变化报告 SESSION_IDENTITY_CHANGED，不用新账号默默续跑。不要假定 StringSession 保存全部 entity/access_hash。账号数据仅用本项目授权，logout 超时本地停止使用、远端 unknown 保留加密对账材料。
- [ ] QR URI 只给发起管理员且 no-store；专用幂等处理只持久引用/请求 HMAC，短期密文可重取尚有效 QR，过期只回状态。长期 idempotency 响应禁止保存二维码、验证码、密码或 session。后台任务由 TaskRegistry 管，进程退出有界收尾。
- [ ] 私密搜索按已有权限 iter_messages、与公开搜索共用规范化；频道列表/check-access 不自动加入频道，登录撤销/代理断线/限流均有来源原因。GREEN 覆盖扫码过期刷新/跨 DC/2FA/错误次数/取消晚到/重启/session 切换/登出 unknown/日志脱敏和源顺序。

T12 总验收包含 A–G（C-D、C-R 分开报告）真实 adapter→coordinator 组合；外部阻塞不能省略成已完成。审查摘要：`feat(media): 增加可管理资源来源与Telegram账号搜索`。

## 16. T13：订阅对象、库存、选季和定时

依赖：T07、T08、T12。完成后可以保存/查询订阅，调度只创建真实待执行 Job。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/subscriptions.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/subscriptions/inventory.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/subscriptions/selection.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/subscriptions.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_subscriptions.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/scheduler.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/media_workflows_models.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_subscription_selection.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_subscription_inventory.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_subscription_api.py`。

**Interfaces**

`normalize_selection(media_type: str, selection: dict) -> dict`；`missing_episodes(expected: frozenset[EpisodeKey], verified: frozenset[EpisodeKey]) -> frozenset[EpisodeKey]`。`SubscriptionUsecase.create(actor, payload, request_key) -> dict`、`update(actor, subscription_id, expected_revision, patch, request_key) -> dict`、`run(actor, subscription_id, expected_revision, request_key) -> JobReceipt`，pause/resume/archive/add_source/search_preview 各为独立方法。`MediaActor(key: str, is_admin: bool, scopes: frozenset[str])` 定义在领域 models，由当前认证上下文构造，不从 HTTP body 读取。

- [ ] 在 `subscriptions/selection.py`、`inventory.py` 与现有选集/库存测试覆盖每季含端点范围和排除表。先求已播且范围允许的需求，再与本订阅 variant 的合格库存求差。1080p 已存在仍允许 2160p 显式订阅保持缺集，未知质量单列待核验，偏好不当硬门槛。默认订阅可复用符合策略的自有文件，各版本不删旧。
- [ ] 扩展订阅 API 的来源列表、逐条 PATCH/移除/重验。稳定 source_id、版本和正/负核验的到期时间随订阅读回；密码替换使旧缓存失效，网络限流可退避。可选目标容量门槛在启用、立即创建或 run 受理前检查，等于门槛通过，低于或无法核实分别报告；暂停草稿可保留。新增后缀和单文件大小按字节归一，修改仅影响下一轮。
- [ ] 提供 `POST /subscriptions/batch-runs`，按授权范围冻结订阅及版本，分页回读每项新受理、复用活动轮次、跳过或失败，重启不重复提交；批次子项事务内用 INSERT…SELECT 固定，批次 worker 分页推进。不依赖前端遍历所有分页。对勾选项的批量暂停、恢复和归档复用单项 revision/幂等接口，每一项显式回执。`test_subscription_api.py` 验证暂停、并发归档、部分队列拒绝、重放和未选项。订阅列表同测标题、状态、类型及绑定筛选。

- [ ] 明确空数组与 S00 的规范化行为：

```python
from services.media_workflows.subscriptions.selection import normalize_selection

def test_explicit_specials_are_kept_and_deduplicated():
    result = normalize_selection("tv", {"mode": "explicit", "seasons": [1, 0, 1],
                                        "include_specials": False})
    assert result == {"mode": "explicit", "seasons": [0, 1], "include_specials": True}
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_subscription_selection.py tests/unit/media_workflows/test_subscription_inventory.py tests/integration/media_workflows/test_subscription_api.py`。
- [x] 订阅唯一键是 owner+media_type+tmdb_id+binding+target_root+variant。v1 owner 为服务端赋值的 library:default，actor/origin 分离，订阅记录 created_by/created_origin。selection、policy、schedule 同事务保存；同 Idempotency-Key 回放原响应，业务重复返回 existing_id。跨入口身份映射到同库但不绕过原入口认证；详情/运行/来源追加同样校验 scope，缺 owner 不默认可见。
- [ ] 新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_subscription_scope.py`，按 RED→GREEN 验证不同授权 actor 共用同媒体对象、不同目标/variant 不错误合并、伪造 owner/username 不能越权、S00 合并。命令：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_subscription_scope.py`。
- [ ] 电影 selection 固定 all；电视剧 all 根据 TMDB 季信息扩展，显式季保留 0。期望总集数不明标 unknown；只将已播且目标策略需要的集列为 wanted，尚未播出列 waiting。ended 且已选择全集核验完才 complete/自动暂停；连载保持调度。
- [ ] 库存统一读取 episode_files+cloud_files，只算已核验身份；文件缺失/失效改成 unknown 后复查。一个多集文件可满足多集，多个版本不重复累计完成数。读取库存失败停止本轮，不基于空集合重复转存。
- [x] policy 增 enable_rapid=false、source_providers=null、search_sources=null；null 继承，显式 [] 不 fallback。全局 defaults 只影响新订阅。sources 接 share/magnet 并加密，禁用跨盘策略不通过手工来源绕过；保存 paused 可以有警告，启用/run 校验实际有效来源和目标能力。
- [ ] 实现全部 subscription API：defaults、CRUD、run、pause/resume、items、sources、search。PATCH 不改变正在运行 Job 的配置快照；有活动任务不可归档。pause 停未来调度，取消当前任务仍走 Job cancel。
- [x] 复用 T07 Scheduler；同订阅活动 Job 合并触发，schedule occurrence 指向已有轮次，不积压每次错过触发。调度器只接受 active 且 enabled 的 schedule。run_immediately=true 创建 subscription+初始 Job 同事务，T14 未注册 handler 时返回 ACTION_NOT_SUPPORTED。
- [ ] 未注册 subscription.run handler 时也不能由 cron 偷偷入队；该 schedule 在 capabilities/health 中标为待启用。T14 注册后才允许自动调度，不把缺 handler 的任务持续重试。
- [ ] GREEN：并发创建/手动+cron 同时触发只一活动轮次；选季修改不覆写当前快照；未播/未知总集数不误 complete；owner 隔离、修复 inventory 及 sources 去重通过。
- [ ] 审查摘要：`feat(media): 建立原生订阅与库存调度`。

## 17. T14：订阅完整执行链和可靠交付收尾

依赖：T09、T10、T11/T11B、T13。里程碑 C 的完成门槛。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/subscription_pipeline.py`、`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/transfer_jobs.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/outbox.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/delivery.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/postprocess.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/ports/notification_delivery.py`、`/Users/dala/Desktop/项目/SubNotifyHub/notifier/tracked_delivery.py`、`/Users/dala/Desktop/项目/SubNotifyHub/notifier/media_workflows_format.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/deliveries.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_deliveries.py`；在 admin/routes.py 注册。按需抽取 notifier/telegram 的纯格式化/分段函数；旧 Worker/聚合重试语义保持原合同。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/runtime.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/subscriptions/inventory.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_delivery_outbox.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_subscription_pipeline.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_subscription_crash_recovery.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_tracked_notification_delivery.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_deliveries_api.py`。

**Interfaces**

`SubscriptionPipeline.run(claim: JobClaim) -> None` 位于 application 层，分阶段调用各模块公开服务，不在父任务内长时间等待子任务；`TransferCoordinator.submit(claim, requests: tuple[TransferRequest,...]) -> tuple[str,...]` 创建 transfer.execute 子 Job；`summarize_run(*, verified: int, artifacts: int, required_artifacts: int, failed: int, unknown: int) -> str` 返回 Job 状态。`OutboxDispatcher.run_once(now_ms: int) -> int`；`notification_retry_allowed(state: str, receipt: dict|None) -> bool` 针对单个分段。postprocess.py 中 EmbyRefreshAdapter 实现 LibraryRefreshPort，NativeNotificationAdapter 转换领域事件到通用 NotificationContent。

NotificationDeliveryPort 的 `prepare(content, channel_snapshot) -> DeliveryPlan` 为纯准备；`send_part(part: DeliveryPart) -> ChannelReceipt` 为单次外部发送。通用 DTO 定义于 ports/notification_delivery.py，不导入 media stores。DeliveryPlan 保存 event 引用、目的渠道/收件目标快照、credential_ref/revision、内容摘要与 parts；DeliveryPart 保存稳定 part_id、channel、目的地址和已渲染内容；ChannelReceipt 保存 part_id、state、message_id、code、retryable、retry_after。Token 不进入计划，API 仅显示脱敏目的地址。凭据身份/配置版本变化时暂停旧计划，不按新设置把旧消息发给另一个目标。

`DeliveriesUsecase.list/get/retry(actor, ..., expected_revision, request_key)` 校验 scope 和安全重试条件；retry 同事务更新未发分段、revision、事件与幂等响应，返回 event_id/state/revision，不创建媒体转存 Job。

- [ ] 各获取路径在首次外部写入前复查容量门槛，低于阈值或查询失败保留任务与可读原因；已派发的未知写先对账。复用库存、登记季集、决定完成及 STRM 生成均使用同一范围与 variant 策略。独立 STRM 事件 `subscription_id=null` 共用已有 dispatcher；订阅父子只发一次，空跑零投递。`test_subscription_pipeline.py`、`test_delivery_outbox.py` 验证这些交叉场景。

- [ ] 先锁定未核验写入不能记成功、未知通知不能无条件重发：

```python
from application.usecases.media_workflows.subscription_pipeline import summarize_run
from services.media_workflows.jobs.delivery import notification_retry_allowed

def test_unknown_transfer_prevents_success():
    assert summarize_run(verified=1, artifacts=1, required_artifacts=2,
                         failed=0, unknown=1) == "reconciling"

def test_unknown_notification_is_not_retried_blindly():
    assert notification_retry_allowed("unknown", None) is False
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_delivery_outbox.py tests/integration/media_workflows/test_subscription_pipeline.py tests/integration/media_workflows/test_subscription_crash_recovery.py`。
- [ ] 实现固定阶段 `inventory → metadata → search → select/resolve → acquire → verify → organize → strm → finalize`。每阶段有稳定 step_key，使用 Job config_snapshot；选定候选和目标 intent 落库后才能提交。取消检查在每个外部写入之前和回调之后进行。
- [x] share+pan115 走 T11；magnet 走 T11B；其他 share 仅 enable_rapid=true 且能力齐备才走 T10，固定 allow_ordinary_upload=false。ResourceAccess 只对预算允许且媒体/类型合格的锁定候选解析。子任务等待释放父槽，分页展开并限制活动数；磁力多文件结果逐个核验、复用同一次云下载，不为每集重复提交。
- [ ] 不同获取方式均遵守 pending/unknown 先对账；Rapid 未命中只在确认无目标副作用后换候选；云下载远端完成不等于文件匹配或 STRM 完成。来源排序/开关来自本轮快照，取消某订阅只解除其等待/新交付，不级联取消共用 acquisition。
- [x] 两个不同订阅可能指向同一目录/媒体。取得目标账号写锁后，再查已核验库存和同目标媒体的未决操作回执：已有文件则复用，已有未知写入则等待对账，不能因订阅 ID 不同再保存一份。等待依赖存 step checkpoint 的 dependency_job_ids，不能只靠协程引用。 [竞争与回执恢复](../../../tests/integration/media_workflows/test_subscription_crash_recovery.py)
- [ ] 目标写入已 verified 才更新 episode_files/subscription_items；整理不开启时保留原名，开启时按保存策略生成并执行 plan。STRM 失败单独重试生成，不重新转存；size/SHA1 核验不足保留未知。
- [x] finalize 把库存结果、Job result、业务事件与 outbox 同事务提交；管理 CRUD 通知由应用用例产生、交付通知由 pipeline 产生，按 source_event_id+kind 去重。Job 可空以支持管理事件。媒体结果与通知/Emby 结果分别展示，通知故障不回滚媒体交付。native 来源为 native_media，不通过 /notify/mediahelp，也不让 wrapper 重复广播。
- [x] 任务详情和列表在读取任务的同一 SQLite 事务中返回 `postprocess.emby_refresh[]` 和 `postprocess.notify[]`。重启后待发送、跳过、失败的逐项回执可与独立投递详情核对，媒体任务仍可为成功。[STRM 到交付回执](../../../tests/integration/media_workflows/test_scan_strm_playback.py) · [导出合同](../../contracts/native-media-backend-v1.openapi.json)
- [ ] 修正持久性假设：现有 Worker 是内存队列，EnqueueResult 无 delivery_id。native outbox 是唯一可靠存储；其 dispatcher 直接调用可跟踪渠道 Port，不依赖旧 Worker/聚合器处理完成。outbox 状态采用 API 的七种枚举，去掉 accepted，加入 partial_success/skipped。
- [x] 冻结分段计划，逐段发送前 CAS 落 dispatching/dispatch_epoch/lease，拿不到数据库证据不发请求；成功响应和 message_id 落库才 sent。receipt_json 存逐渠道/段事实，任一未知则 unknown；已发段永不因别段失败重发。dispatching 崩溃/超时/回执写失败按 unknown 恢复；无分段 dispatched 的 pending 可安全重排。 [分段回执](../../../tests/unit/media_workflows/test_delivery_outbox.py)
- [ ] 首期 tracked 仅支持 Telegram 文本/HTML，复用纯格式化/分段/anti-loop 与 tg_call_json；显式 max_attempts=1、parse_mode_fallback=false，断言底层 HTTP wrapper 无自动重试。dummy/dry-run 为 skipped，其他无回执插件明确 unavailable；不把图片自动降级发送当作无副作用重试。
- [ ] 从现有 notifier 配置解析已启用渠道/目的地址/凭据版本，media notify 开关不能绕过 NOTIFIER_TYPES、NOTIFIER_DRY_RUN 或目标限制；沿用 transport 全局限流。旧聚合窗口去重不替代 outbox 事件去重，不把被抑制消息记录 sent；热改后重新核验旧计划目标/身份。
- [x] deliveries 列表、详情和重试按已持久化的分段回执返回状态与动作。确定未发的可重试分段允许重试，未知结果返回 `DELIVERY_OUTCOME_UNKNOWN`。Emby 429 遵守 `Retry-After`，200/202/204 记录刷新请求获确认，入库结果仍由 Emby 核实。两个收尾开关默认关闭。[投递 API](../../../admin/routes_media_deliveries.py) · [回执与重启](../../../tests/unit/media_workflows/test_delivery_outbox.py)
- [ ] tracked/接口 RED→GREEN：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_tracked_notification_delivery.py tests/integration/media_workflows/test_deliveries_api.py`。断言入队不算 sent、聚合提前返回不被误用、分段部分成功、超时不发第二次、dispatch 后崩溃、回执落库失败、凭据热改、dummy/unsupported、管理/交付通知不重复及不污染最近入库。
- [x] 在隔离工作树运行通知相邻回归，40 项通过。`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -o addopts='' -q tests/unit/test_worker_enqueue_result.py tests/unit/test_notifier_aggregation_delivery.py tests/unit/test_notifier_retry_policy.py tests/unit/test_notifier_worker_owner_boundary.py tests/integration/test_notifier_worker_runtime_flow.py`。
- [x] GREEN：一部电影、一个剧集选季、S00、一个多集文件分别跑通；第二轮仅补新增集；搜索失败不报 no_update；模拟保存成功后进程中断不重复 transfer，STRM/刷新/通知失败独立可见和恢复。
- [ ] 审查摘要：`feat(media): 串联原生订阅交付与可靠收尾`。

## 18. T15：接管旧入口、登录和 MediaHelp 运行依赖

依赖：T14。完成后 native 模式不需要 MediaHelp 登录、探活或执行 API。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/subscription_entrypoints.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/native_subscription_backend.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/native_auth.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/ports/media_subscription_backend.py`、`/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/legacy_subscription_backend.py`、`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/subscription_executor.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/subscription_api.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/subscription_workflow.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/subscription_state_repo.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/subscriptions_tasks.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/routes_subscription.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/sub_cache.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/mh_api.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/routes_auth.py`、`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/route_dependencies.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/jobs.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/mediahelp/handlers.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/share/share_mh.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/share/share_usecase.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/share/callback_commit_stages.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/share/callback_deps.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/account/handlers.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/account/views.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/resolver_subscription_ops.py`、`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/pending_flow.py`、`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/pending_store.py`、`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/instance_state.py`、`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/store_seen_auto_ops.py`、`/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/poller_flow.py`。services/hotlist/usecases.py 主要是规则 CRUD，不能用只改它替代实际执行链改造。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/rex_bridge/auth.py`、`/Users/dala/Desktop/项目/SubNotifyHub/rex_bridge/service.py`、`/Users/dala/Desktop/项目/SubNotifyHub/rex_bridge/routes.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/bootstrap/lifecycle_hooks.py`、`/Users/dala/Desktop/项目/SubNotifyHub/core/services/dashboard_health.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/pages/dashboard_service_loader.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/dashboard/usecases.py`。
- 修改：`/Users/dala/Desktop/项目/SubNotifyHub/services/forward/usecases.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/runtime/usecases.py`、`/Users/dala/Desktop/项目/SubNotifyHub/bootstrap/bootstrap_wiring.py`、`/Users/dala/Desktop/项目/SubNotifyHub/core/smoke.py`；核验 `/Users/dala/Desktop/项目/SubNotifyHub/services/cloud115/usecases.py` 的可选 MH Cookie 导入不被 native 自动调用。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_backend_selector.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_native_bridge_auth.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_native_entrypoints.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_native_tg_flows.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_native_hotlist.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_native_health.py`。

**Interfaces**

`select_subscription_backend(name: str, *, native, mediahelp)` 位于 application facade，只返回指定后端，错误不 fallback。SubscriptionBackendPort 定义 capabilities/ensure/update_selection/list/get/run/pause/archive/add_source/defaults；ensure 返回 subscription_id/created/changed/job_receipt/backend_instance_id。NativeSubscriptionBackend 复用 SubscriptionUsecase，LegacySubscriptionBackend 调用原 workflow 的底层实现，不回调兼容 wrapper。协议字段转换留在旧入口；native 不依赖其 DTO/缓存/receipt。

`NativeBridgeAuth.login(username, password) -> dict` 复用 `get_admin_auth_usecase().login`；`current_binding() -> dict` 返回本地 username、session_version 和稳定 native backend identity，不含密码。热榜 executor 注入所选 backend identity 与 facade，将现有持久许可的 command_key 传入 ensure；permit 保留 generation/rules_version/expected_item 和真实提交计数，不用 native 去实现旧远端 mutation observer。

以下是实际源码补查发现，不能漏项：Forward 登录、RexBinding、TG 多个 have_token 门禁、热榜 permit/instance 和 Forward status 都依托 MH。旧 SubscriptionWorkflow 本身也强绑定 mediahelp_target/远端回执；不能把 native gateway 塞进去复用整条旧状态机。完整证据和融合矩阵见专项核查第 1、5 节。

- [x] 旧 TG 的订阅批量运行沿用 T13 同一用例和权限，明确分派 `/run sub:all` 与仓库原有 `/run <tmdb_id>`。现有 `/queue` 的 115 离线语义维持，媒体队列历史与取消由计划内的管理 API 提供；旧独立自动转存与批量 STRM 的 TG 别名列入接管报告。整理机器人自动写、全库 Emby 缺集导出和多 Emby 反代端口均单列范围，不能由订阅、刷新或单条播放测试代为验收。

- [x] selector 测试先锁定无回退：

```python
from application.usecases.subscription_entrypoints import select_subscription_backend

def test_native_selector_never_returns_remote_fallback():
    native, remote = object(), object()
    assert select_subscription_backend("native", native=native, mediahelp=remote) is native
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_backend_selector.py tests/unit/media_workflows/test_native_bridge_auth.py tests/integration/media_workflows/test_native_entrypoints.py`。
- [x] 子项 15A：增加中立 selector/facade、native/legacy adapter；legacy 包住完整旧流程，native 直接进入新用例。创建、选季更新、查询、状态、defaults、run/pause/archive、来源追加全部走同一后端；旧函数名只做兼容 wrapper。检查调用图无 facade→adapter→wrapper 递归。缓存 key 含 backend identity+库 scope，local UUID 不发往远端；canonical `/api/media` 始终为 native。未知旧 UUID 没有导入映射则明确 NOT_FOUND，不临时创建替身。
- [x] 子项 15B：native 登录验证本地管理员凭据，初始密码必须更换时拒绝桥接登录；沿用请求限流 middleware，测试确认新路径被覆盖，不假定 AdminAuthUsecase 自带账号锁定。Forward 保留已有 verify_forward_token 边界，测试登录返回兼容协议；native 模式不持久化 MEDIAHELP_TOKEN、不读取远端登录状态。若现有 middleware 无覆盖，本任务在 native_auth 增加每来源 IP/用户名每 5 分钟 10 次失败的有界限制并返回 429，不改全站登录策略。
- [x] 子项 15C：Rex native 会话存已有 AsyncKVStore，独立版本/命名空间，绑定本地 username+admin session_version；密码重置、账号变更、backend 切换立即令旧会话失效。legacy Rex 会话继续原合同；native 登录后创建的会话不得用于 legacy，也不能绕过原订阅 owner 检查。客户端需要改为本地账号，这是明确的切换事项。 [双向切换、重启与 KV 恢复](../../../tests/unit/rex_bridge/test_auth.py) · [主应用挂载](../../../tests/integration/test_rex_bridge_mount.py)
- [x] 子项 15D：改 TG /sub 菜单/详情、/run、/search 元数据查询及 /s 单命中/多候选/确认、share 新建/追加/缓存失效/重建、快捷订阅确认、account 状态和目录选择。native 门禁使用 backend capability；无 MH_BASE/TOKEN 不提示 MH 登录。分享解析走规范 provider 能力，保存来源与 run 分开；已受理提示不能写成媒体已交付。原权限与 callback 有效期保留，不重做 TG 界面。
- [x] 子项 15E：改实际 douban_hotlist 执行链，保留规则 owner=TG_CHAT_ID、baseline/seen/ignore/暂停/回补/generation/rules_version、12 次真实提交预算和只读对账。native identity 为持久 runtime instance，不是空 URL hash。热榜许可先落库再用稳定 command_key 幂等提交 native，成功后回填；回填失败重放原 key，不申请新许可。发许可前复核规则/暂停，已受理工作保留真实结果；补 season=0 回归。旧实例证据保留、无核验不提升为本地 verified。
- [x] 子项 15F：停用 native 下 MH init/续登/dashboard 探活/runtime token 热同步/smoke 初始化；修改 Forward status 和 bootstrap auth-state 绑定为后端能力判定。缺本地 Cookie 明确 CREDENTIAL_UNAVAILABLE，可选 MH Cookie 同步不自动执行。MediaHelp 专属管理页和 /notify/mediahelp 回调可保留 legacy 功能，但不能影响 native readiness/Job 状态。native 业务通知只由 T14 outbox 产生，旧包装层只回复当前操作结果，不重复广播。
- [x] 子项 15D 搜索兼容补充：保留旧 TG `/search` 的本地 TMDB 候选匹配，去掉订阅创建对 MH Token 的依赖；原生资源搜索独立由 T12 执行。`search_keywords` 逗号字符串转有序数组并校验上限，`search_sources=tg` 按配置 public/private 展开，pansou 保留，nullbr 以 SOURCE_REMOVED 明确剔除并保留剩余相对顺序；新默认 enable_rapid=false，不从旧多盘列表推断开启。没有频道或私密模块不可用明确 warnings，未知来源不能静默丢弃；旧 defaults 的读取/写入也使用同一转换器。新增转换测试放 `/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_native_search_compat.py`，用 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_native_search_compat.py` 取得 RED→GREEN。
- [x] 子项 15D-HD：修改 `/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/hdhive/handlers.py`、`callbacks.py`、`service.py`（后两项同目录），native 的 HDHive 链接入口委托中立解析/ResourceAccess；手动确认形成该资源/成本上限的一次授权，自动订阅用配置预算，两者共享去重回执。签到与旧账号管理保持独立，不因搜索触发签到；不让 native 核心 import TG。新增 `/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_native_hdhive_entrypoints.py`，RED→GREEN 命令：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/media_workflows/test_native_hdhive_entrypoints.py`；覆盖旧/新URL、权限/确认过期、同资源跨入口零重扣、native无MH请求和legacy委托。
- [x] 子项 15G：所有目标入口用 spy 令任意 MH 网络调用立即失败；测试首次启动无 MH_BASE/TOKEN、首次登录/重启会话、列表/查询/选季/退订/追加/执行、配置热更新和 health。多入口同媒体复用 shared library 对象，同时验证 actor 审计和既有权限不能绕过。
- [ ] 专项 RED→GREEN：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/media_workflows/test_native_tg_flows.py tests/integration/media_workflows/test_native_hotlist.py tests/integration/media_workflows/test_native_health.py`。热榜包含：许可后重启、native 提交成功但回填失败、generation 改变、暂停竞态、预算耗尽、旧实例切换；不能只 mock ensure 返回 True。
- [x] 热榜/TG/status 相邻回归：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hotlist_pending_reliability.py tests/unit/test_hotlist_pause_first_round.py tests/unit/test_hotlist_store_seen_auto_ops.py tests/unit/test_hotlist_reliability_integration.py tests/unit/test_mediahelp_handlers_workflow.py tests/unit/test_share_callbacks_dependency_registry.py tests/unit/test_forward_usecase_status.py`。
- [x] GREEN：重跑新测试，再执行 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_subscription_workflow.py tests/unit/test_forward_bridge_subscription_state_repo.py tests/unit/test_forward_bridge_subscription_api.py tests/unit/test_forward_bridge_subscription_status.py tests/unit/test_forward_bridge_subscription_instances.py tests/unit/test_forward_bridge_subscription_facades.py tests/unit/test_forward_bridge_subscription_coordination.py tests/unit/test_forward_bridge_subscription_events.py tests/unit/test_share_usecase_subscription_task_return.py tests/unit/test_hotlist_usecase_subscription_patch.py tests/unit/rex_bridge/test_auth.py tests/unit/rex_bridge/test_rex_service.py tests/integration/test_forward_bridge_subscription_flow.py tests/integration/test_rex_bridge_subscription_flow.py tests/unit/test_dashboard_health_mediahelp_probe.py`。参数化 native/legacy，不删除既有断言来掩盖回归。
- [ ] 审查摘要：`feat(media): 接管订阅入口并移除原生模式的远端依赖`。

## 19. T16：存量导入、任务中心和维护回滚

依赖：T15。完成后用户可以预览接管，任务中心不会越权修改其他执行器状态。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/legacy_import.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/task_center.py`、`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/retention.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/imports.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_imports.py`、`/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_task_center.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/tools/media_workflows_maintenance.py`。
- 新增测试：`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_legacy_import.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/media_workflows/test_retention.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_task_center.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_cutover.py`。

**Interfaces**

`normalize_import_subscription(row: dict, binding_mapping: dict) -> dict`；`LegacyImportService.preview(claim, payload) -> str` 返回 import_id=preview job_id；`commit(claim, import_id, expected_revision, digest) -> dict`。preview 的规范输入与 digest/revision/expires_at/conflicts 保存在该 Job.input_json/result_json；映射保存在 mw_legacy_links，不引入另一个未经定义的 imports 表。

`TaskCenter.list(engine: str, filters: dict) -> dict`、`action(engine, task_id, action, expected_version) -> dict` 仅调用唯一执行方 facade。维护 CLI 支持 `status --db PATH`、`retention-preview --db PATH`、`retention-apply --db PATH --digest DIGEST`；queue 暂停经现有管理 API，离线 CLI 只对已停止的 runtime 写入维护结果。

- [x] 在 `library/legacy_import.py` 与 `test_legacy_import.py` 映射每季范围、后缀、文件字节、容量、画质排除、自选链接引用与名称（custom_name→display_name，保留 canonical title）。导入报告逐字段列出已转换、需重验或不适用；max_validate_links、max_valid_links、validate_interval 分别映射验链预算、非自选有效链接目标、请求间隔秒；保留自选链接独立计数。超出预算标 truncated。旧订阅大小标作 GB 时按 2³⁰ 转 bytes，上下限的取整分别见 API。旧任务多条 `path_mappings` 按旧任务+映射稳定身份拆 profile，记录原 enabled、minFileSize（bytes）和嵌套归属，全部先禁用，逐条确认启用。 [字段与计数回读](../../../tests/integration/media_workflows/test_legacy_import_report.py)
- [x] 预览含来源实例、原时区及原 cron。比较时第六位秒、第七位年；有界年份须核对两边同时耗尽。比较 5/6/7 字段的字段位置、固定基准后连续五个 UTC 触发点，含秒、年份及跨夏令时样例；再验证运行时 tick 能保留要求的精度。时区缺失、无法证明等价或精度不足保留原式、暂停且不给可启用动作。profile 详情回读上次结果和下次 UTC；任务中心将定义总数/启用数与实际运行数分列。 [导入审阅与恢复](../../../tests/integration/media_workflows/test_cutover.py)
- [x] 实现 `/imports/{import_id}/strm-plans` 的 adopt/rollback 显式预览，再用 `plans/{plan_id}/execute` 确认。旧自有播放路径 `/videoPlayUrl`（并覆盖可核实的 `/stream`）的实例、可配置参数名、账号/pickcode→自有 file_id、原路径、旧摘要与既有映射证据逐项核实；导入非敏感 legacy_artifacts 映射清单作为旁证。旧行没有内容摘要时，用可信旧实例、参数映射及自有身份重建预期单 URL 并与原文件比对；其他内容或有歧义留待审。预览锁定实际字节摘要，展示可接管/冲突/跳过。导入后可在定时仍禁用时手工确认接管计划。两种旧命名均原位写入，记录保留原相对路径的命名来源，日后普通 repair 不改回简洁命名。执行前重新核对内容和归属，把原始字节加密保留供显式回滚；回滚只恢复仍匹配接管后摘要的文件并撤销新 grant。未知、手改、外部分享、伪造同名、碰撞全部保留。
- [x] 在 `test_cutover.py` 从两个旧命名、同 basename 不同扩展名开始，经历预览、用户改文件、确认、断点重开和回滚。核对旧 Emby 路径、保存的旧内容和授予的播放权限。过期预览与已转手路径都不再写入。

- [x] 最小测试保证所有导入订阅默认暂停：

```python
from services.media_workflows.library.legacy_import import normalize_import_subscription

def test_imported_subscription_is_always_paused():
    row = {"id": "old-1", "media_type": "tv", "tmdb_id": 1396,
           "title": "Example", "selected_seasons": [0, 1],
           "cloud_account_id": "old-account", "root_id": "100", "enabled": True}
    result = normalize_import_subscription(row, {"old-account": "binding-1"})
    assert result["lifecycle"] == "paused"
    assert result["selection"]["seasons"] == [0, 1]
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows/test_legacy_import.py tests/unit/media_workflows/test_retention.py tests/integration/media_workflows/test_task_center.py tests/integration/media_workflows/test_cutover.py`。
- [x] preview 限制四类原始导出记录合计 1000 条、总大小 5 MiB，拒绝凭据字段；把未知字段、账号/目录映射缺失、重名订阅、旧 URL 来源不明列为冲突。raw 导出不直接进入日志。预览有效期 24 小时，重复 source_instance+external_id 用 payload_digest 检查冲突。
- [x] 旧自动季集映射规则不静默丢弃：列 EPISODE_MAPPING_REQUIRES_REVIEW warning，保留非敏感规则到导入结果供人工核对，导入订阅保持 paused；首期文件级纠正不等价于跨运行自动映射。验收 S02E01-E12→S01E13-E24 的旧规则不会丢失后直接启用。
- [x] 搜索导入 preview 同时处理 search_config/tg_channels/secret_bindings：不接受真实 appkey/API Hash/session，只允许非敏感配置及本项目已有凭据引用映射。列出旧 tg 拆分、hdhive别名归一为re0并保序去重、来源未配置、频道重复/访问类型冲突和需重建会话；保存目标 config revision。commit 不覆盖现有全局值，新频道默认 disabled，订阅保留仍受支持来源的相对顺序并给 warnings，nullbr 以 SOURCE_REMOVED 剔除，enable_rapid 默认 false；需要合并的新配置与导入 Job 检查点同事务落库，幂等重放不重复创建版本，配置已变化则 SEARCH_CONFIG_CONFLICT。对暂停订阅上的原关键词和搜索顺序做导入回读断言。
- [x] commit 重新校验摘要/当前约束，把新订阅统一 paused、profile 禁用；逐条可恢复写入 legacy_links，部分失败可见且再次 commit 不重复导入。已有 STRM 不自动认领；旧 shareVideoPlayUrl 不能当自己的 115 file_id。
- [x] task-center 返回 media/rapid/dedup 三组独立分页，total 未知为 null。actions 由各引擎实际能力决定；Rapid 使用自己的 run_no/状态版本，dedup 不支持重试就 409，不在聚合层改库。不可用引擎输出 warning 而不阻断其他两组。
- [x] retention 先 preview 固定选集和 digest，按依赖自叶向根清理，仅处理超过保留期且不被活动 Job/回执/artifact/导入/outbox 引用的记录。保留去重 tombstone 或对应键以防旧请求变成新操作；不可删除用于认领文件和播放的记录。删除事件同事务推进 events_pruned_through_id，以最大已清理 ID 保守拒绝旧 cursor；不能只看剩余最小 event_id 或空表。
- [ ] 切换演练：备份新库与独立 vault→停 MH 调度及热榜 poll/backfill 新提交、阻断兼容入口新写命令→确认无旧活跃写入/未决许可→导入 paused→扫描库存→切 native 并重启→恢复入口并逐条启用。保留原热榜规则/baseline/seen/ignore/预算与旧实例证据，不能清空重跑。回滚先 PATCH queue 的 paused=true/scheduler_paused=true，并停止 native 热榜/入口新提交，等待当前写入和未知操作对账收尾后再停 runtime、切回 legacy；保留 DB/STRM，不执行 schema 降级、不删除媒体。
- [x] GREEN：重复导入零重复对象、过期 digest 拒绝、部分提交重启、旧来源不明不认领、真实 FK 下 retention 不破坏依赖；任务中心动作只委托一次；双方调度重叠时验收脚本明确拒绝切换。
- [x] 只读切换与回滚预检已通过临时库验收。默认 `forward` 允许 worker 领取隔离导入。`rollback` 另核对 worker 队列、正在运行或仍可推进的任务、待派发和正在派发的通知及 Emby 刷新。历史未知投递另列，两端调度重叠、旧写未收尾、native 云写未决或观测缺失均拒绝切换。[维护 CLI](../../../tools/media_workflows_maintenance.py) · [预检回归](../../../tests/unit/media_workflows/test_cutover_check.py)
- [ ] 审查摘要：`feat(media): 增加接管预览与统一任务维护`。

- [x] 独立 Linux/arm64 发行容器验证了迁移、备份恢复、切换和回滚。独立 Emby 4.9.3.0 验证了共享目录的真实读取权限、原路径、刷新和区间播放。真实 115 原片已从部署 Emby 所在网络读取；原库接管仍待验。[单容器演练](../../evidence/native-media-backend-acceptance.md#linux-单容器切换与备份恢复) · [Emby 实测](../../evidence/native-media-backend-acceptance.md#实际-emby-读取与刷新)

- [x] 原位回滚通过两份实际临时 STRM 验证。预览后被移走的文件保留原状，另一份仍可恢复。归还文件后重新预览并确认，可以恢复其原始字节并撤销剩余授权。[回滚回归](../../../tests/integration/media_workflows/test_cutover.py)

- [x] 真实旧库的 32 条订阅完成云根只读身份核对，13,927 条映射的实际后缀均在原生集合内。继续复核发现质量别名错排与 HDR Vivid 识别遗漏；分别先得到 7 项及 5 项失败，修复后 121 项相关回归在 macOS/Linux 通过。最新 quality-alias 候选的 1,447 个运行源码与工作树相同。旧加权评分、分辨率顺序、质量/语言字段和 250 条旧分享历史继续留待审阅，不改变生产配置。[策略复核](../../evidence/2026-11-29-legacy-policy-review.json) · [云根身份](../../evidence/2026-11-29-legacy-target-root-preflight.json) · [最新候选](../../evidence/2026-11-29-native-candidate-quality-alias-manifest.json)

## 20. T17：全链验证、合同导出和 Claude 交接

验收同时遵循 [继承与优化核查](../../research/2026-11-28-mediahelp-inheritance-and-optimization-audit.md)。从附件选择性移植的规则需登记来源符号、输入样例、预期行为、主动修正差异和所属测试；测试使用可提交的无凭据 fixture，不依赖用户桌面的附件路径，不把附件替身合同当作真实 SDK 合同。

依赖：T16。里程碑 D 完成后才宣称“全流程可脱离 MediaHelp”。

**Files**

- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_no_mediahelp_e2e.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tests/integration/media_workflows/test_fault_matrix.py`。
- 新增：`/Users/dala/Desktop/项目/SubNotifyHub/tests/contract/test_native_media_api_contract.py`、`/Users/dala/Desktop/项目/SubNotifyHub/tools/export_media_workflows_contract.py`。
- 后续生成：`/Users/dala/Desktop/项目/SubNotifyHub/docs/contracts/native-media-backend-v1.openapi.json`、`/Users/dala/Desktop/项目/SubNotifyHub/docs/contracts/native-media-backend-v1.examples.json`。
- 后续新增：`/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/runbooks/native-media-backend.md`、`/Users/dala/Desktop/项目/SubNotifyHub/docs/evidence/native-media-backend-acceptance.md`。
- 修改：本计划、架构/API 文档中与最终实现不一致的合同；不修改前端。

**Interfaces**

`export_media_contract(app, examples: list[dict]) -> tuple[dict,list[dict]]`：从真实 FastAPI app.openapi() 提取 `/api/media/*` 和 `/media/play/*`，保留递归引用的 components、安全定义、非 JSON 响应和错误模型。import app 不运行 lifespan，导出不连接真实服务。`no_mediahelp_client` fixture 在测试辅助文件构造 enabled native app，明确禁用所有 MH 网络目标并注入外部 fake；存储/路由/调度/状态机均真实。

- [ ] 在已有 `test_no_mediahelp_e2e.py`、`test_fault_matrix.py` 及 T11 分享工作台测试为第 21 节的 22 项逐行记录 fixture、断言与实测状态。隔离实机分别验原 Emby 库路径接管后 GET/HEAD/Range 和回滚、混合 115 分享只存所选、同盘复制保源以及受限集范围+画质第二轮补缺。另用可控时钟验证批量部分失败、实际时限和 cron 等价。发行前端调用、恢复版测试和原生实施验收各有独立记录。

- [x] 先写合同测试，保证 feature flag 也可被客户端查询且路径确实注册：

```python
import pytest
from tests.media_workflows_support import no_mediahelp_client

@pytest.mark.asyncio
async def test_native_contract_has_runtime_and_playback(no_mediahelp_client):
    caps = await no_mediahelp_client.get("/api/media/capabilities")
    assert caps.status_code == 200
    assert caps.json()["data"]["subscription_backend"] == "native"
    schema = (await no_mediahelp_client.get("/openapi.json")).json()
    assert "post" in schema["paths"]["/api/media/subscriptions"]
    assert "head" in schema["paths"]["/media/play/{artifact_id}"]
```

- [ ] RED：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_native_media_api_contract.py tests/integration/media_workflows/test_no_mediahelp_e2e.py tests/integration/media_workflows/test_fault_matrix.py`。先增加尚未覆盖的断网/崩溃/合同用例确认失败，再修复暴露的问题；不能人为造错只为得到 RED。
- [x] 故障矩阵覆盖：数据库锁、进程重启、旧租约写回、网盘限流、凭据过期/换账号、请求已生效响应丢失、Rapid 跨库窗口、文件落盘映射未提交、取消与成功竞态、通知未知、磁盘满、HTTP 断开。每项断言任务/回执/产物事实，不能只断言没有异常。
- [x] 追加日志/融合矩阵：重启 trace、并发 code 告警、日志脱敏、202≠完成、outbox 逐段 partial/unknown、管理/交付通知唯一生产点、热榜双库回填窗口、共享库跨入口去重、native 配置热更新/health；保留 AST 依赖合同并执行 `tests/contract/test_media_workflow_boundaries.py`。
- [ ] 搜索验收分别覆盖 TG 公开/私密、Pansou、点115/re0 及组合；真实 adapter→coordinator→候选，只 mock 外部边界。按采用的网页、Bot 或官方 API 方式分别记录真实外站联验。覆盖来源排序/移除/恢复/空覆盖、关键词/分页/预算、错片/季、凭据、QR/手机号/2FA/会话、预览不解锁、积分 unknown 不重扣、旧配置去除 NullBr；不再用虚构 TG code 掩盖合同。
- [x] 获取矩阵：默认只115/磁力且 Rapid 零调用；开关打开后其他盘可进入且不普通上传；云下载跨页/超时/重启/整季/多订阅/取消晚到只一次提交，输出未核验不计成功；完整 STRM 后才交付。
- [x] 无 MH E2E 覆盖手工链接电影、自动搜索剧集、S00/多集、第二轮补集、目录整理、原样及 organized STRM、GET/HEAD/Range、TG/Forward/Rex/热榜真实入口与重启会话；对所有 MediaHelp 网络调用硬失败，而非只填空 URL。至少一例从 TG 创建、管理 API 查到、Forward 执行、热榜 ensure 复用同一对象。
- [x] GREEN：`cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/media_workflows tests/integration/media_workflows tests/contract/test_native_media_api_contract.py tests/contract/test_media_workflow_boundaries.py tests/contract/test_media_task_center_contract.py tests/unit/netdisk_rapid/test_idempotent_submission.py tests/contract/test_runtime_delivery_single_container_contract.py tests/contract/test_runtime_env_purity.py tests/contract/test_response_envelope_pr1_contract.py`；再跑 T10、T15 中受影响的相邻回归，不无条件反复跑全仓。
- [x] lint 使用 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache .`；区分已有失败与本次引入问题，不顺手格式化无关目录。清理本轮缓存用 `cd /Users/dala/Desktop/项目/SubNotifyHub && npm run clean`，清理后核对没有删除用户资产。
- [x] 实现导出 CLI 并运行 `cd /Users/dala/Desktop/项目/SubNotifyHub && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.export_media_workflows_contract --output-dir docs/contracts`。每个示例经实际 Pydantic 模型验证，检查全部 $ref 可解析、错误响应和 SSE/媒体类型正确，不生成前端 SDK。
- [ ] 用户授权的隔离 115 目录做真实验收：已有小视频→扫描→STRM→实际播放器拖动；115 分享接收一次→重启对账；至少一条磁力云下载→持久追踪→实际文件核验→STRM，含重启；关闭/开启秒传分别验收，开启后至少一个其他来源经 Rapid→115 且未命中不完整上传；一条订阅第二轮只补新增；Emby 刷新/通知只对指定测试目标执行。保存脱敏结果，不把 Cookie、分享密码或 grant token 写进报告。
- [x] 真实开发账号的隔离 115 目录已完成样片保存、扫描到 STRM、播放器定位、同盘复制、重启重放和副本 Range 核验。本机 Pansou 非空结果已通过正式协调器。《Sintel》缺少年份，进入待复核；另一份出版方原磁力通过身份校验，已真实派发并恢复轮询，两例分别记录。[115 实测](../../evidence/native-media-backend-acceptance.md#真实-115-网盘与播放) · [搜索实测](../../evidence/native-media-backend-acceptance.md#telegram-公开频道与-pansou)
- [x] 真实 115 公开测试分享完整列出 19 个片段，选 1 个接收。远端成功后强制退出，再从原库恢复，接收调用、确认回执和目标文件各 1 个。该文件生成的 STRM 首尾区间均返回 206。[选集与重启实测](../../evidence/native-media-backend-acceptance.md#混合分享中的目录与选集)
- [x] 11 月 29 日 17:38（上海），真实 VODO 的同一订阅完成 E01、E02 两轮交付。第二轮正式预览判定 E01 已满足，只交付 E02。用原库重放两次原始请求均返回对应的原 Job。独立复查为 1 条订阅、2 个正片、2 个 STRM、2 条有效播放授权和 0 条 outbox 投递。两集各读取首尾 65,536 字节，四段 SHA-256 与发行源逐段相符。[下载与两轮验收](../../evidence/native-media-backend-acceptance.md#真实剧集范围与跨盘来源)
- [x] 同一真实 VODO 整季 BTIH 一次下载，按 S01E03–E06 排除 E05 仅交付 E03/E04/E06；六个源视频的原种分片、三个 STRM 的 HEAD/Range、原库重开去重均通过。使用真实 E03 叶子名提示；原始 SEASON1 自动识别仍未通过。[整季实测](../../evidence/native-media-backend-acceptance.md#整季真实下载与部分交付)
- [x] 真实动画电影与普通剧目录完成分类命名、五页选集和预览计划一致性、确认后的跨进程回读；未执行本批 copy。[目录预览](../../evidence/native-media-backend-acceptance.md#真实目录分类与跨页预览)
- [x] 真实 1080p/2160p 电影版本核对库存，并修复编码后声道与副本计数误认集号；6 项 RED 后定向 53 项、macOS T17 1,027 项通过，源文件未改写。实际获取升级仍另列待验。[质量实测](../../evidence/native-media-backend-acceptance.md#真实质量库存与电影后缀修复)
- [x] 真实 115 整理副本上的已排队任务在配置改指分析 B、进程重开后仍按 A 生成 STRM，实际播放、增量、修复和旧版本拒绝均已核验。真实 TMDB 译名、季容量和播出日期配合人工清单得到半季 8 集、9 个版本。[固定分析](../../evidence/native-media-backend-acceptance.md#隔离盘的已确认分析与整理后播放) · [地区译名和版本](../../evidence/native-media-backend-acceptance.md#地区译名半季与重复版本)
- [x] 隔离实例用真实 TMDB 目录和 115 绑定完成一次批量订阅运行。两条错片订阅都以无更新结束，冻结前和冻结后暂停的项分别排除、跳过，重启重放三个逐项回执一致。[隔离批次](../../evidence/native-media-backend-acceptance.md#隔离实例中的批量订阅运行)
- [x] 真实阿里分享在默认关闭 Rapid 的订阅中被明确排除，正式运行的来源外调、获取子任务和库存均为 0。另在受控来源下实测真实 115 命中、未命中及重放。[秒传实测](../../evidence/native-media-backend-acceptance.md#订阅秒传开关与真实-115-目标)
- [x] 阿里失效刷新凭据明确返回 `NATIVE_AUTH_REQUIRED`；定向 6 项通过。正式管理 API 经库重开、重新配置验证恢复，相关两文件 66 项通过。用户已扫码，同账号登录保存与自动续期成功。[阿里续期实测](../../evidence/native-media-backend-acceptance.md#阿里来源凭据续期实测)
- [x] 经新增授权，从原 115 文件完整核对同一 118 MB 样片，并在阿里建立一份临时来源。分享创建及管理接口均返回 403 / `Forbidden`，未重发；样片和目录回收后按 ID 确认缺失。正式 Rapid 与 115 写入均为 0。[临时来源实测](../../evidence/native-media-backend-acceptance.md#阿里临时来源与分享权限)
- [x] 三项代码修复通过合并回归，范围含 re0 普通网页会话、阿里指定目录的 Rapid 重开、自选电影磁力下载结果与库存归属。[验证结果](../../evidence/native-media-backend-acceptance.md#2026-12-01-三项修复与实测)
- [ ] 阿里→115 指定片段跨盘整轮。原分享 200 / 0 项，无下一页。另一个公开目录经四步读取确认有文件，追加检查的 149 个文件中仍无相符片段。本轮来源暂存、115 初始化及普通上传均为 0。[目录与样片证据](../../evidence/2026-12-01-aliyun-scoped-directory.json)
- [x] 指定 Telegram 频道经用户批准发送一条测试通知，正式 outbox 记录 `sent` 及消息 ID；同来源 enqueue 幂等，独立进程重开后的新增派发数为 0。[真实通知](../../evidence/native-media-backend-acceptance.md#指定-telegram-频道真实投递)
- [x] 在全新 Emby 4.9.3.0 隔离库，真实 115 样片经扫描、STRM 和一次原生刷新入库。从 Emby 媒体端点核对 GET、HEAD 与 Range，重开后同一条目仍可播放，无变化重跑的新增回执为 0。[隔离库端到端验收](../../evidence/native-media-backend-acceptance.md#隔离-emby-从真实-115-样片播放)
- [x] 已单独记录本机 Apache TLS 反代、本机 ffplay 及 Telegram 公开频道和 Pansou 演示端点的实测范围。部署 Emby 网络已从真实 115 播放。公开 Telegram 查得 2 个 115 分享候选，本机 Pansou 查得 1 个磁力候选。其余实机项见验收表。[播放证据](../../evidence/native-media-backend-acceptance.md#本机播放器与切换预检) · [匿名实站结果](../../evidence/native-media-backend-acceptance.md#telegram-公开频道与-pansou)
- [x] 新候选镜像完成 Linux T17 与 Rapid 合并回归（2,526 passed / 1 skipped）及两种模式隔离启动。原部署只读盘点为 88,156 份 STRM、40 个旧定时任务（39 个启用）；13,912 份映射文件存在且 ID 相符、14 份缺失。32 条旧订阅共用的绝对路径与旧映射云根一致，旧 115 UID 与获准绑定一致；未切换生产。[部署预检](../../evidence/native-media-deployment-preflight.md)
- [x] runbook 写清迁移 check/apply/backup、允许输出根、可达 base_url、默认开关、native 登录改用本地账号、切换/回滚步骤、key 备份及故障排查。Claude 交接提供已实现 OpenAPI/示例/状态/actions/错误码/SSE，前端只能消费合同。
- [x] 2026-11-30交接复核修正96处旧工作区链接，纳入六份原字节历史证据，并列明12份缺失原始附件的复验限制。正式接口导出与交付逐字节相同，运行手册已指向当前候选。[交接复核](../../evidence/2026-11-30-native-handoff-validation.json)
- [x] 检查 `git diff --check`、`git status --short`，报告本轮验证与未验证的真实服务范围；docs 当前被忽略，归档/提交时遵循仓库规则，不静默改 ignore。审查摘要：`test(media): 完成原生媒体闭环与接口交接验证`。

## 21. API 到实施任务的覆盖表

路径均在 `/api/media` 下，播放例外。

| 合同端点组 | 负责实现 | 关键验收 |
| --- | --- | --- |
| capabilities/config/health/queue | T03 | disabled 无副作用、revision、实际能力 |
| jobs、events、取消/重试/恢复/优先级 | T02/T03 | 幂等、取消竞态、SSE 重连 |
| deliveries 列表/详情/安全 retry | T14 | 实际渠道/分段回执、unknown 拒绝重发、scope/revision |
| bindings、directories、scans、snapshots | T04 | 账号身份、分页、完整性 |
| strm-profiles CRUD、preview/runs、artifacts、rotate/cleanup-preview | T05/T07/T09 | 归属、计划/执行分离、修复与清理 |
| GET/HEAD `/media/play/{artifact_id}` | T06 | 专用授权、Range、UA/Cookie、代理释放 |
| analyses/groups/files/matches、catalog | T08 | 人工校正、S00、多集、未知 |
| organization-plans、plans/actions/execute | T09 | 不可变选集、冲突、过期/部分失败 |
| subscription-defaults、subscriptions、items、run/pause/resume/sources/search | T12/T13/T14 | 选季、补缺、配置快照、真实交付 |
| search/sources、credentials/revoke、search-results/candidates、search 配置 | T12A–F | 顺序/移除/null/[]、来源回执、凭据、结果、预览不解锁、解锁预算 |
| search/telegram/session、qr-login、challenges/status/cancel/password、login/confirm/logout/channels/channel-access | T12G | 完整 QR/手机号/2FA、独立会话、权限/代理/重启；缺实现不计完成 |
| subscriptions sources 磁力输入、acquisition.offline Job 回执 | T11B/T13/T14 | 持久轮询、远端完成后核验、多文件、取消/共享去重 |
| search/re0/account/authorize/confirm/disconnect | T12C-R/T12F | 应用配置与OAuth分离、state/刷新/账号绑定/撤销、脱敏 |
| imports preview/get/commit | T16 | 暂停导入、幂等映射、来源核验 |
| task-center 分组/详情与动作 | T16 | 各执行器唯一状态权、独立分页 |
| share-analyses、groups/files、receive-plans、plans/execute | T08/T11 | 来源清单与自有文件隔离，固定混合分享的选集 |
| analyses/confirm、批量 matches、organization-plans 的 copy | T08/T09 | 清除/重分类可回读，选集、规则版本、复制目标可核验 |
| subscriptions/batch-runs、items、自选来源 PATCH/DELETE/revalidate | T12E/T13/T14 | 单批逐项回执、版本化核验和变更后的库存约束 |
| imports/{id}/strm-plans、task-definitions/summary、jobs 的队列/历史视图 | T02/T03/T05/T16 | 接管和回滚验摘要，运行队列与启用定义独立统计 |
| 旧 Forward/TG/热榜/Rex 协议及登录/状态 | T15 | 全部入口门禁、热榜许可/实例、native 无 MH 网络依赖 |

### 21.1 发行镜像的 22 项差异与验收

前五项是上一轮优先场景，其余 17 项来自同一核查报告。每行列出实施负责人对应的任务和拟编写或补强的测试。新发现的发行/恢复行为差别见表后的四项补验。

| 使用场景 | 实施任务 | 验收文件 | 至少观察到的结果 |
| --- | --- | --- | --- |
| 存量 Emby 的 STRM 原位接管与回滚 | T05/T06/T16/T17 | `test_cutover.py` | 两种旧名、非标准查询键，原库路径 GET/HEAD/Range；手改和无归属保留，回滚逐字节恢复 |
| 按季的集范围与排除 | T12E/T13/T14/T16 | `test_subscription_selection.py` | E03–06 排除 E05 只需 03、04、06；跨界复合文件留待审 |
| 独立混合分享只选部分作品接收 | T08/T11/T17 | `test_share_workbench.py` | 预览无云写、无订阅；仅一部作品的自有目标可整理或播放 |
| 同一文件 ID 改名、移根与收尾 | T05/T07 | `test_scan_strm_playback.py` | 新旧路径和 grant 可对账；移出根有独立撤销确认；中断重开只认领一个产物 |
| organized 的已确认分析版本 | T07/T08/T09/T14 | `test_strm_generator.py` | 两份分析加一次纠正，手工/cron/增量同样使用固定版本，缺证据停待审 |
| 订阅文件后缀与大小边界 | T12E/T13/T16 | `test_candidate_selection.py` | 样片、过大、禁用后缀和未知大小分别给原因；边界值可用 |
| 目标盘最低剩余空间 | T04/T13/T14 | `test_subscription_pipeline.py` | 阈下停止、相等通过、查询出错可重验；未派发写操作 |
| 自选链接修改、移除与重验 | T12E/T13/T16 | `test_subscription_api.py` | 换密码后旧缓存失效，过期链接可再验，瞬时超时不永久屏蔽 |
| 一键运行启用订阅 | T13/T15 | `test_subscription_api.py` | 活动项复用，已暂停未入选，冻结后暂停跳过，拒绝有逐项回执 |
| 按画质版本判定库存 | T08/T13/T14 | `test_subscription_inventory.py` | 已有 1080p 不满足 2160p 硬条件，旧文件可继续使用 |
| 同一 115 盘内复制整理 | T09/T17 | `test_organization_recovery.py` | 源 ID/路径保留，STRM 关联独立目标 ID，超时不多复制 |
| TMDB 分类与分层命名模板 | T08/T09 | `test_organization_plans.py` | 动漫和普通剧分流，重叠规则的胜出者与完整路径可复核 |
| 撤销错误的 TMDB 关联 | T08 | `test_analysis_corrections.py` | 单组/批量清除后仍能从待审找回并重绑；旧计划失效 |
| 筛选、跨页选集和整理回填 | T08/T09 | `test_organization_plans.py` | 同名不同年跨两页选中集合与列表一致，失败项可复选 |
| 目录质量、版本和容量汇总 | T08 | `test_analysis_corrections.py` | 同一集两版计一集两文件，字节按身份累加，未知质量单列 |
| TMDB 别名、年份和季容量 | T08 | `test_media_matcher.py` | 地区译名、同名不同年、重复版本与半季样本有可读匹配证据 |
| 多目录映射、逐条停用与最小大小 | T07/T16 | `test_strm_generator.py` | 嵌套根全量/增量同归属，停用映射和样片不会生成 |
| 独立 STRM 刷新和通知 | T07/T14 | `test_delivery_outbox.py` | 一次真实变化各建一条启用的投递，空跑零条，失败仅处理收尾 |
| 播放来源页策略 | T06 | `test_playback_http.py` | 成功、重定向及错误响应都有 no-referrer，上游收不到入站 Referer |
| 单次实际运行时限 | T02/T03 | `test_job_recovery.py` | 卡住但持续心跳仍超时，让出执行槽，未知写只对账 |
| 队列次序、时长和上次/下次执行 | T02/T03/T07/T16 | `test_task_center.py` | 晚入高优先级先领取、延迟项另列、历史按完成排序，定义数与运行数分列 |
| 旧 cron 与时区等价导入 | T07/T16 | `test_legacy_import.py` | 同基准核对五个 UTC 时间；秒、年份、DST 及缺少时区分别验 |

第二遍核对发行包追加四项补验。① T08 重新打开分析核对整组重分类及 episode_map，按同一谓词核对跨页全选。② T13 按勾选 ID 启用、暂停、归档，任何一项失败仍读到其余回执。③ T03/T16 分别暴露订阅、STRM 的定义总数及启用数，独立自动转存未接管时显示不可用。④ T15 保持现有 TG 命令含义，订阅批量走相同 usecase。

## 22. 实施前后检查单

- [ ] 每个里程碑前确认其依赖任务已完成，读取现存实现与测试，避免把本计划的拟新增路径当成已有代码。
- [ ] T01：实际迁移结构、生产配置/密钥写入按项目规则确认；本轮 SQL 内存验证不是上线批准。
- [ ] T06：真实 base_url、反向代理 query 日志脱敏、Emby 到服务网络可达性单独验收。
- [ ] T10/T11/T11B：通过每一个跨库/外部写入窗口后才开启自动保存；任务级禁普通上传真正生效，unknown 不当失败重发，磁力输出核验不省略。
- [ ] T12 按正常网站、Telegram Bot、官方 API 三种方式分别记录外站结果。官方 API 另需点115 SDK/Key 或 re0 新域名 OAuth。私密频道和 Bot 联验需实际测试会话。
- [ ] T15：客户端本地登录方案涉及权限边界，实施前说明影响；不能保持旧 MH 登录依赖却宣称独立。
- [ ] T16：先停旧调度并核对库存再启 native；回滚必须先暂停 native 并收尾。
- [ ] T17：自动化验证、实际网盘、实际播放器、通知/Emby 分别记录证据。不能将 fake 网络测试写成真实转存成功。

## 23. 关键纯逻辑的实施基准

下面代码是计划中的核心规则参考，实施时放入对应任务已经声明的文件，并保持测试先行；它们不替代各任务的事务、HTTP 和故障用例。通用错误类型构造按第 3 节合同。

`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/scheduler.py`：错过多次执行只产生一个本轮 occurrence，计数仍可审计。

```python
def coalesce_due(due_at_ms: tuple[int, ...]) -> tuple[int | None, int]:
    unique = sorted(set(due_at_ms))
    return (unique[-1], len(unique)) if unique else (None, 0)
```

`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/planner.py`：在检查云盘 before 之前先拒绝版本、摘要和时间不匹配。

```python
import hmac
from domain.media_workflows.errors import MediaWorkflowError

def assert_plan_fresh(*, revision: int, expected_revision: int, digest: str,
                      expected_digest: str, expires_at_ms: int, now_ms: int) -> None:
    valid = (revision == expected_revision
             and hmac.compare_digest(digest, expected_digest)
             and now_ms < expires_at_ms)
    if not valid:
        raise MediaWorkflowError("PLAN_STALE", "计划已变化或过期，请重新预览")
```

`/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/subscription_pipeline.py`：未知操作优先对账，部分交付不能报全成功。no_update 由 result.last_outcome 表达，Job 仍可 succeeded。

```python
def summarize_run(*, verified: int, artifacts: int, required_artifacts: int,
                  failed: int, unknown: int) -> str:
    if min(verified, artifacts, required_artifacts, failed, unknown) < 0:
        raise ValueError("counts must be non-negative")
    if unknown:
        return "reconciling"
    if failed or artifacts < required_artifacts:
        return "partial_success" if verified or artifacts else "failed"
    return "succeeded"
```

`/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/delivery.py`：只有下游明确拒绝且证明未发送的通知失败可以自动重新提交。

```python
def notification_retry_allowed(state: str, receipt: dict | None) -> bool:
    return (state == "failed"
            and receipt is not None
            and receipt.get("state") == "rejected_before_send"
            and receipt.get("retryable") is True)
```

## 24. 文档验证记录

记录按各版计划分别保留。此次镜像复核与回填的校验见 24.2。

### 24.1 前序方案版本

累计同步 9 份方案产物（8 份 Markdown、1 份 SQL 草案），范围包括来源排序/移除、完整 TG 账号、两新站、磁力、秒传开关及旧入口兼容。仍只有文档变更，未实现业务模块。docs 当前被 Git 忽略，本轮保持本地交付，未改 ignore、暂存或提交。

上轮来源策略修订检查：22 个 Python 示例可 ast.parse、9 个 JSON 示例和 1 个 SSE JSON 可解析；本地 Markdown 链接/行号有效且无行尾空白。17 个主任务及前置依赖顺序有效，T11B 和 T12C-D/C-R/T12G 均有具体合同/路径/验收；该版本 API 为 71 行端点合同，HDHive 本次修订新增4项账号端点；新鲜文档检查以末段附记为准。文档示例不是已经可调用的功能。

上轮 SQL 在 :memory: SQLite 建成 30 张 mw_ 表，26 项约束检查通过，含 pan115_offline 引擎、同账号外部 ID 唯一、不同账号规范 ID 不碰撞、共享 acquisition 的去重、来源解锁身份不误用目标 binding，以及 secret purpose/JSON/外键/租约/单订阅活动轮次。foreign_key_check 为空、integrity_check=ok；SHA256 为 `10316b25ed32dd2e90b8c2cf32a5abb6b4d0edc56154025305294158826480a1`。这不是生产迁移批准，也没有执行真实数据库。

上轮来源策略修订匹配 12 个本地文件摘要/关键标记。此前 6 组搜索 probe 保留为历史离线结果，本次来源策略修订未重跑它、不沿用其数字冒充新站点验证。最新记录：[文档与内存 SQL 检查](../../research/evidence/2026-11-28-media-backend-document-validation.json) · [源码及公开站点证据](../../research/evidence/2026-11-28-media-search-policy-evidence.json)。

本轮外部访问仅公开页面/静态 JS 和 Telethon 文档；点115 已核实公开 API 合同但无合法 SDK/账号联验，re0 匿名主页遇 HTTP 403/浏览器安全验证；用户补充它是HDHive后已查到本项目旧模块及公开OpenAPI/OAuth客户端，实际新域名合同仍待联验。没有登录、解锁扣积分、下载、发通知或安装依赖。3 个临时站点下载文件及其临时目录已清理，仅保留 URL/摘要和合同证据。

`git diff --check` 已通过；忽略的文档另做上述直接检查。未修改业务/附件源码，未运行项目 pytest/ruff、服务或生产迁移；既有 tests/unit/tools/test_netdisk_credentials_tool.py 未动。静态/内存检查不能证明 TG 登录、两站搜索、115 云下载、播放器、通知等真实端到端可用，仍须在实施验收中逐项记录。

HDHive 身份纠正附记：本次追加 [re0 / HDHive 接入核查](../../research/2026-11-28-re0-hdhive-integration-audit.md)，补来源别名、中立代码复用、按TMDB查询、OAuth四项账号API、积分/免费额度与旧TG入口融合。SQL未变化，沿用上述相同SHA的内存验证，不将其记作本次重跑。没有新增临时下载文件，未执行项目pytest、实际登录或解锁；本次文档语法/链接/合同覆盖检查保存于文档验证JSON的 re0_hdhive_revision 字段。

### 24.2 发行镜像复核与本次回填

本轮按 Docker 导出清单的 16 层顺序处理覆盖与 whiteout，验证 arm64 配置对应本机 mediahelper。1.7.8.57 的 323 个发行前端成员、版本文件与后端主程序均匹配。第 21.1 节把 5 个优先场景和另外 17 项关联到具体任务、测试和可观察结果，原生接口与 SQL 仍属实施草案。内存 SQLite 建立 30 张表，34 项定向正反约束检查通过，foreign_key_check 为空，integrity_check 为 ok。两份恢复方法离线探针各通过 6 项；另从旧方法复算按集选择与三种 cron 的连续触发点。逐域成员摘要、编译元数据、文档校验和内存 SQLite 结果见[本轮复核记录](../../research/evidence/2026-11-28-mediahelp-release-plan-recheck.json)。
