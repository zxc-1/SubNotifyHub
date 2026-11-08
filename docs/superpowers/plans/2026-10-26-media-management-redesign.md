# 媒体管理重设计 · 实施计划

- 方案：`docs/superpowers/specs/2026-10-26-media-management-redesign-design.md`（第 8 节 6 个决策：用户 2026-10-26 确认「按建议来」）
- 工作树：`.claude/worktrees/media-mgmt`；PR 线性堆叠，每个 PR 基于上一个分支
- 合并：未授权，每个 PR 绿了以后等用户点头再合。合到 main 不会自动出镜像（`release-image.yml` 只有 `workflow_dispatch`），上线要手动跑一次
- 上一个 PR squash 合并后，下一个分支要先 `git rebase --onto origin/main <上个分支最后一个提交>`，再开 PR（见 CLAUDE.md）

## PR1 `fix/media-mgmt-defects`：与设计无关的缺陷（#282，CI 绿，待合并）

后端（子代理）：
- [x] B1 秒传列表：`order=desc`（最新在前）、`status` 支持逗号多值、响应带全量 `status_counts`
- [x] B2 入库监控日志：`range=24h|7d|30d` 按时间窗过滤，`total_count` 为过滤后的总数

前端：
- [x] F1 去重排序：`sort=field:dir` 拆成 `sort_by` / `sort_order`
- [x] F2 秒传：请求 `order=desc`；计数取 `status_counts`、不随筛选塌陷；「成功」含 cleaned
- [x] F3 热榜忽略计数键改为 `chat::list`（与后端一致）
- [x] F4 发现榜单的订阅态与取消订阅按默认会话（pref_chat_id）匹配
- [x] F5 弹窗被 `.legacy-page-*{height:100%}` 撑高
- [x] F6 ProgressDock 被海报盖住（portal 缺 z-index）
- [x] F7 监控配置加载失败时禁止保存（防止默认值覆盖真实配置）
- [x] F8 「添加订阅」弹窗：补入口、只挂一份、提交失败要提示
- [x] F9 编辑规则「只取前 N 条」改回「全部」时发 `top_n: null` 清掉旧值
- [x] F10 扫描进行中改筛选 / 翻页不带运行中任务的 task_id（避免空网格）
- [x] F11 轮询先拿到扫描终态时也刷新列表
- [x] F12 监控日志请求带 `range` + `limit`，与 B2 对齐

## PR2 `feat/media-shell`：共享外壳与 token 层（#283，CI 绿，待合并）
- [x] 模块 tab、统计行、工具条、卡片、抽屉、状态圆点、质量 / 位置徽标；暗色 + 亮色 token
- [x] 去掉 dedup.css / hotlist.css 对 body、topbar 的全局泄漏

## PR3 `feat/media-dedup-redesign`：重复清理（含后端补齐）（#287，CI 绿，待合并）
- [x] 后端：按 media_id 反查 TMDB（片名 / 年份 / 海报）、全量统计、清理只执行 allowed 项
- [x] 前端：组卡片、扫描条、版本对比抽屉、清理预览
- [x] 后续 PR `fix/dedup-episode-grouping`（#307）：剧集按集分组、清理预览拦下不是同一集的文件；之后补认字幕组裸集号、季目录裸数字、按日期编号、上下期、多集合一和附加内容；再补 `1x02`、全角数字、小数集号，认不出集号的文件按版本键（剩下的数字 / 文字、光盘号、-trailer 后缀）分组，清理预览拦下认不出是同一集的文件。部署后要重新扫描。详见方案 §7.1

## PR4 `feat/media-monitor-redesign`：入库监控（#296，CI 绿，待合并）
- [x] 后端：日志三个读接口补派生字段 `media_lookup_id`（反查片名 / 海报）、`decided_by`（auto / manual / null）；`GET /monitor/logs` 支持可重复的 `result` 筛选，先过滤再截断
- [x] 前端：统计行（24 小时重复 / 待你确认 / 已处理 / 仅通知 / 已忽略，与分布图同一套分类）、24 小时分布图、待确认卡片（海报 + 新旧版本对比 + 分差 + 推荐高亮）、处理记录（24 小时 / 7 天 / 30 天，标自动 / 手动）
- [x] 前端：设置收进抽屉，阈值按「分」显示（与后端比较的分差一致）；读取设置失败时锁住保存；监控关闭时页面顶部提示
- [x] 删除旧的 ConfigForm / EventTimeline / StatusHero / EventStripe
- [x] 后续 PR `fix/ingest-monitor-wiring`（#308）：接上 Emby 新入库 webhook，注入评分器和通知服务；剧集按剧集 Id + 季集号判重，文件夹条目不进判重；用 Emby 现有媒体库做比对基线；事件缺字段时按条目 ID 回查，Emby 还没刮削完时按退避重查最多 3 次，停服时取消。打开监控、策略为「通知」的用户会开始收到「检测到重复文件」的 Telegram 消息。详见方案 §7.2
## PR5 `feat/media-hotlist-redesign`：热榜三页（默认规则改名 + 应用到已有订阅；移除地区 / 每日摘要 / 推送策略）（#301，CI 绿，待合并）
实施前核对后端，方案 §7.3 补了 4 条：这个定制版没有热榜 Telegram 推送，轮询只给新上榜、符合规则的条目建 MediaHelp 订阅；「暂停推送」不生效；「立即补抓」是按页补历史；Web 端新订阅首轮会处理当前窗口里的条目。
- [x] 后端：`POST /hotlist/backfill-next` 返回补抓结果（范围、新建 / 失败 / 跳过数）；订阅不存在、全局关了建订阅、抓取失败分别返回 404 / 409 / 502，不再一律 `{ok:true}`
- [x] 后端：`GET /hotlist/list` 带 `auto_create_enabled`、`poll_interval_sec`，页面按真实配置写文案
- [x] 前端：页面根换成 `m-page` + MediaShell；我的订阅改货架（抓取状态快速筛选 / 搜索 / 类型 / 海报与紧凑视图、规则 chip、海报排、「补抓第 N–M 名」、更多菜单、抓取失败提示条）
- [x] 前端：发现榜单按电影 / 剧集 / 综艺 / 综合与图书分组，卡片带海报拼条、前三名、更新时间
- [x] 前端：新订阅默认规则三组展开 + 规则预览 + 「应用到已有订阅…」（先看差异、逐个 patch）；编辑规则改抽屉，与默认规则共用一套字段
- [x] 前端：条目抽屉改 4 列海报网格；添加订阅弹窗去掉「订阅策略」
- [x] 移除地区、每日摘要 / 模式、推送策略、「推送新条目」开关；后端数据保留，地区在 chip 里标「不生效」（旧的暂停标记后来改为真正生效，见下面的后续 PR）
- [x] 编辑规则只覆盖表单管的字段（含「详情缺失时拦截」），保留 TG 端设的类型标签（tag_white / tag_black）和旧的地区
- [x] 新订阅（快速订阅 / 链接订阅 / 应用默认规则）同时写 `top_n`，扫描窗口与「只取前 N 名」一致（与编辑规则弹窗的既有做法相同）
- [x] 删除旧组件 EditRulesModal / SubCard / PosterStrip / RuleChipGroup、hotlist.css、utils 里不再用的函数，以及 shared-base.css / shell.css 里的 `.legacy-page-hotlist` 选择器
- [x] 实施时发现的共用问题（各带回归测试）：弹窗滚动锁定后页面翻过一屏时遮罩后面整片空白（body 锁成 fixed 仍是 `height:100%`）；虚化底图被全局 `img { max-width: 100% }` 截短、右边露一条（含 #287 的去重分组抽屉）；窄屏页头的操作按钮把当前模块 tab 挤出 tab 栏（390 宽下「热榜订阅」整个看不到）
- [x] 后续 PR `fix/hotlist-pause-first-round`（用户 2026-10-31 拍板）：暂停真正生效（卡片上暂停 / 恢复，暂停期间上榜的要手动补抓）；新订阅和 TG 一样只追新（修的时候发现 TG 也没做到：基线之后第一轮把整页当漏订补建），链接订阅可选同时处理当前前 N 名；重复添加不覆盖进度和规则；补抓 / TG「包含当前」失败的条目交给轮询按退避重试；补修 TG 重新订阅不重置进度、TG「包含当前」按规则且与基线串行、补抓跳过已建过的、游标到底回第 1 名、恢复时回退游标。详见方案 §7.3
## PR6 `feat/media-rapid-redesign`：秒传（三区 + 分页加载 + 新建转存抽屉；目录选择器放第二批）
实施前核对：`/media/resolve` 命中 TMDB 后海报恒为 null（`fetch_tmdb_detail` 不带图片路径），新设计以海报为主，先修；列表接口 `status` 多值、`order=desc`、`cursor` 在筛选前定位、`limit` 上限 100，前端按区分别取数即可，不用改后端。
- [x] 后端：秒传媒体信息按 (类型, TMDB id) 反查海报和背景图
- [x] 前端：「全部」分三区，各区按状态单独取数、各自「加载更多」（进行中一页 50、需要处理 20、最近完成 24）：进行中（紧凑行，同一 batch 聚合成一行、分段进度条、展开后子行按文件名自然序）、需要处理（失败 / 等待确认卡片，人话错误；只有 115 Cookie、来源账号这类在配置页能修的错误带修复入口；主按钮重试 / 继续入库）、最近完成（海报网格，剧集在海报角上标集号；已跳过 / 已取消去色，已清理算已入库不去色）。不再用虚拟列表，单区一页 50 条的上限随之去掉
- [x] 前端：状态筛选改为全部 / 进行中 / 待确认 / 失败 / 已入库，计数互斥、取全量 `status_counts`；页头主按钮「新建转存」，齿轮直达配置页秒传面板（配置页支持 `?service=`）
- [x] 前端：新建转存抽屉：粘贴链接即显示来源（与后端 provider_registry 的域名表一致，有同步测试）、自定义勾选框、目录行（点名字进入，右侧「整目录转存」）、粘底条「已选 N 个文件 · 大小」；保存位置暂仍填 115 目录 ID
- [x] 前端：WebSocket 推来的 `task.created` 插入列表；凭据、来源网盘、115 核验这类常见失败码补中文（13 个；其余未映射的英文原因仍落到通用兜底）
- [x] 测试：虚拟列表断言换成分页断言（mobile.spec 首屏条数 + 加载更多 + 翻页游标），删除只为虚拟行高服务的 card-height-source 契约与随之无用的 useVirtualList
- [x] 删除旧组件 RapidTaskCard / RapidToolbar；RapidShareSelection 改名 RapidNewTransferDrawer（内容改为抽屉）；秒传页不再引入 dedup.css
- [x] 窄屏：行内操作位置写死在标题右侧（自动排位曾把操作列塞进 40px 海报列，「取消」只露 13%，e2e 在 393 / 320 宽断言完整露出）；单任务行收起「详情」改为整行可点；画质徽标整组换行，不再从中间截断
- [x] 第二批（在后续 PR `feat/rapid-followups` 里做）：保存位置改为浏览 115 目录挑选（复用去重的 115 目录接口，不用新接口）；列表按名字搜索（后端列表接口加 `q`）；其余 88 个用户可见错误码补中文

## 后续 PR（都基于 #303，互不依赖，未合并）
- `fix/dedup-episode-grouping`（#307）：不同集、认不出集号的不同内容不再并成一个重复组，清理预览拦下认不出是同一集的文件。部署后要重新扫描，已有的错误分组才会拆开
- `fix/ingest-monitor-wiring`（#308）：入库监控在生产接上 webhook、带上 scorer 和 notifier。会开始发 Telegram、按策略改「已知文件」记录；真实 Emby `library.new` 是否带 Path 还没验证
- `fix/hotlist-pause-first-round`（#313）：暂停真正生效（卡片上暂停 / 恢复）；新订阅和 TG 一样只追新，链接订阅可选同时处理当前前 N 名；重复添加不再覆盖进度和规则
- `feat/rapid-followups`（#314）：上面「第二批」三项；另修了核对时发现的问题：poster_cache 未配置或暖图失败时，`/media/resolve` 把回退的 TMDB 图床直链脱敏成 `[REDACTED_URL]`，海报和背景图成了坏图

## 每个 PR 的验证
- 后端：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>`、`ruff check`
- 前端（`frontend/`，pnpm 需走 `/tmp/pnpm-shim` 或 `corepack pnpm`）：typecheck、lint、test:unit、build、test:e2e（4173 被占用时用 4174 临时配置）
- 视觉：`/tmp/snh-media-redesign/shoot.mjs` 配同一套 fixtures，对比前后截图（暗 / 亮，1440 / 390）
