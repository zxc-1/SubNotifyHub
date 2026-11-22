# 热榜订阅模块完整核查报告

2026-11-22 在修复分支 `a7277228` 上复核，又复现 17 项问题，其中 3 项为 P1。触发条件、实测结果与代码位置见[修复后复核](#修复后复核)。

第 1 至 6 节保留 2026-11-21 对基线 `6993e80c` 的审计。对应修复已在 `codex/hotlist-reliability` 本地实施。[实施与验证记录](../plans/2026-11-21-hotlist-reliability.md)

## 1. 范围与结论

覆盖 `douban_hotlist/` 的抓取、解析、规则、匹配、轮询、基线、补抓、缓存、存储和运行入口；`services/hotlist/`、管理 API、Telegram 入口与网页热榜页面。沿真实创建调用链继续核对 `forward_bridge` 的媒体身份、去重和季数更新。由主线与三个独立只读审查分区完成；高影响匹配、基线和并发发现经主线再次执行诊断。

本轮新增整理 15 项可行动问题，N01–N06 为 P1，N07–N15 为 P2。另保留前两轮已确认问题，见第 4 节。P1 表示可能订错目标、误报目标已订阅、覆盖订阅季数或明显违反只追新策略；P2 表示特定条件下漏订、设置失效、重复处理或页面错误。

隔离复现说明代码存在相应缺陷，不等于这些场景已经在线上发生。运行镜像与当前仓库在部分补抓/暂停逻辑上有版本差异；本轮没有重建生产容器、真实订阅或真实外部请求。豆瓣安全验证的首次发生时间与具体风控触发条件仍无历史证据。

## 2. P1：优先处理的新增问题

### N01：片名匹配没有可信度门槛，热门无关影片可击败精确候选

- 位置：[resolver_tmdb_ops.py:221](../../../douban_hotlist/resolver_tmdb_ops.py#L221)、[resolver_tmdb_ops.py:266](../../../douban_hotlist/resolver_tmdb_ops.py#L266)、[resolver.py:293](../../../douban_hotlist/resolver.py#L293)。
- 原因：丢弃评分返回的 coverage，再为票数加最多 1.0 分；选择最高分时没有最低可信度或歧义判断。标题搜索结果未经过 IMDb 路径的标题一致性检查，就会长期缓存并创建订阅。
- 复现：查询 `Unseen Orchid / 2026`；精确候选原始分 `0.99325`、覆盖率 `1.0`，0 票后最终分 `1.05325`；无关 `A Completely Different Film` 原始分 `0.1`、覆盖率 `0`，50,000 票后最终分 `1.16`。真实选择器选中无关候选。仅有无关候选时也被接受。
- 影响：资料不足时的片名回退可能订错片，错误匹配缓存可延续 30 天。
- 建议：先验证标题、年份、媒体类型及歧义，再排序；热门度只在已合格候选中有限加分。没有可信目标则明确无匹配或待重试，不创建、不写长期成功缓存。

### N02：期望剧集却保留电影匹配，下游用季号把电影 ID 当作剧集 ID

- 位置：[resolver_tmdb_ops.py:25](../../../douban_hotlist/resolver_tmdb_ops.py#L25)、[resolver_tmdb_ops.py:45](../../../douban_hotlist/resolver_tmdb_ops.py#L45)、[resolver_tmdb_ops.py:430](../../../douban_hotlist/resolver_tmdb_ops.py#L430)、[subscription_api.py:49](../../../forward_bridge/subscription_api.py#L49)。
- 原因：IMDb 缓存不隔离或校验媒体类型；候选中没有所需类型时仍保留第一个其他类型。TV 纠正搜索失败后不会清除原电影结果；下游只要有季号就把类型改成 TV。
- 复现：输入 `Example Season 2`、期望 TV；IMDb 缓存为 `movie 42`，同名检查可通过；TV 纠正搜索无结果。真实主流程把 `tmdb_id=42, media_type=movie, season=2` 送到创建边界；主线进一步执行真实 `build_payload` 得到 `tv 42, season=2`。
- 影响：电影与剧集 TMDB 数字空间独立，数字不变而类型改变会指向不同作品。没有季号时也可能直接按错误电影类型创建。
- 建议：在缓存读取、IMDb 选择及最终创建边界校验媒体身份；纠正失败清除错误结果。禁止靠季号把已确定的电影 ID 转换成剧集 ID。

### N03：共用订阅去重只按 TMDB 数字，电影和剧集同号时误报成功

- 位置：[sub_cache.py:248](../../../forward_bridge/sub_cache.py#L248)、[subscription_state_repo.py:34](../../../forward_bridge/subscription_state_repo.py#L34)、[subscription_workflow.py:66](../../../forward_bridge/subscription_workflow.py#L66)。
- 原因：`SUB_CACHE` 仅用数字 ID，构建时合并同号条目；工作流读取后不核对缓存条目的媒体类型。
- 复现：真实状态仓储读取已有 `movie 42, selected_seasons=[]`，真实工作流处理 `tv 42, season=2`，返回 `True, already subscribed (all seasons)`；创建网关调用为 0。
- 影响：目标剧集实际未创建，热榜却记录成功并停止补订；其他共享此工作流的入口同样受影响。
- 建议：媒体身份统一为 `(media_type, tmdb_id)`，季数更新还要核验目标 UUID。兼容旧缓存时不能让类型未知条目证明另一个明确类型已订阅。

### N04：同一作品并发订阅缺少保护，并发加季会丢掉一季

- 位置：[subscription_workflow.py:66](../../../forward_bridge/subscription_workflow.py#L66)、[subscription_workflow.py:132](../../../forward_bridge/subscription_workflow.py#L132)、[sub_ops.py:100](../../../forward_bridge/sub_ops.py#L100)、[backfill_flow.py:316](../../../douban_hotlist/backfill_flow.py#L316)。
- 原因：查缓存、合并季数和提交之间没有按作品保护；补抓只在开始时读取一次成功集合。创建成功后缓存刷新为异步安排。
- 复现一：两个补抓同时处理同页同一条目，真实补抓流程两次进入创建边界，两份响应均报成功 1；游标最终只前进一页。独立工作流验证同一目标收到两次创建网关调用和两个 created 事件。
- 复现二：已有第 1 季，同时请求第 2、3 季；真实工作流计算出 `[1,2]` 与 `[1,3]` 两次更新。`sub_ops` 对 `selected_seasons` 是替换 PUT，模拟该远端合同后最后结果缺少其中一季，无法得到 `[1,2,3]`。
- 限制：重复 POST 是否变成两个远端任务，取决于 MediaHelp 去重，未验证真实远端；不能宣称必然创建两条。
- 建议：以 `(media_type, tmdb_id)` 为范围串行完成读取、重新合并、提交和状态确认；不同季也使用同一作品的保护。多进程需共享协调或远端并发控制，通知根据实际副作用发送。

### N05：“只追新 + 前 50 名”初始化仅记录前 20 名，随后补订原有 30 部

- 位置：[backfill_flow.py:145](../../../douban_hotlist/backfill_flow.py#L145)、[backfill_flow.py:155](../../../douban_hotlist/backfill_flow.py#L155)、[poll_prepare.py:89](../../../douban_hotlist/poll_prepare.py#L89)。
- 原因：后台基线使用 `page_size × baseline_pages`，默认 `20 × 1`；日常扫描窗口却使用 `max(page_size, top_n)`。基线范围没有覆盖实际追新范围。
- 真实临时 DB 复现：`new_only, page_size=20, baseline_pages=1, top_n=50, auto_top_n=50`；两次抓取范围分别为 `(0,20)`、`(0,50)`。榜单没有任何变化，下一轮仍对第 21–50 名调用创建，共 30 次。
- 影响：新订阅声称只追后续上榜影片，实际会处理当前榜单旧条目；是否发生还取决于后台基线和第一次轮询的先后顺序。
- 建议：基线覆盖和候选扫描采用同一有效范围，保存被确认的范围；“包含当前”与“只追新”分别验收，避免扩扫描范围时自动绕过用户选择。

### N06：基线 seen 写失败仍标记完成，旧榜单会被当成新片订阅

- 位置：[backfill_flow.py:169](../../../douban_hotlist/backfill_flow.py#L169)、[backfill_flow.py:181](../../../douban_hotlist/backfill_flow.py#L181)。
- 原因：初始化忽略 `add_seen_many` 的写入结果，仅凭第一页抓到响应就设置 `baseline_ready=True`；与轮询基线入口已有的写入检查不一致。
- 故障注入复现：临时 DB 中初始未建立基线，在持久化边界令 `add_seen_many` 返回 0；结果 `baseline_ready=True, persisted_seen=0`。随后真实轮询对原有 3 个条目全部调用创建。
- 建议：确认所有目标身份均已可靠保存后再标记基线完成；存储失败保留未完成状态，下一轮重新建立基线。不能简单把返回 0 都当失败，还要区分“本来已全部存在”和真实写失败。

## 3. P2：其他新增问题

### N07：补抓未覆盖的异常会留下 seen，却没有失败重试记录

- 位置：[backfill_flow.py:268](../../../douban_hotlist/backfill_flow.py#L268)、[backfill_flow.py:325](../../../douban_hotlist/backfill_flow.py#L325)、[backfill_flow.py:428](../../../douban_hotlist/backfill_flow.py#L428)。
- 复现：在创建边界注入 `RuntimeError`，真实补抓已写 `seen(source=backfill)`，异常越过仅捕获 TypeError/ValueError 的分支；无 auto_state，下一轮未再次处理。多条目的 gather 也可能在其他任务尚在运行时先向调用方报整页失败。
- 建议：对单条外部失败记录可识别状态，保留明确取消语义；先保证待办持久化再推进处理状态。手动再次补抓仍可恢复，不能将该问题描述成绝对无法恢复。

### N08：忽略超过 200 条时，补抓和“包含当前”不遵守较旧忽略项

- 位置：[backfill_flow.py:414](../../../douban_hotlist/backfill_flow.py#L414)、[store_ignore_ops.py:94](../../../douban_hotlist/store_ignore_ops.py#L94)。
- 复现：真实 DB 插入 201 条忽略记录，最旧 ID `0` 在轮询全集中但不在补抓默认 200 条中；补抓该影片实际进入创建边界并返回成功。
- 建议：业务筛选用完整忽略集合或按候选 ID 查询；分页仅限展示。

### N09：豆瓣专用代理在当前依赖版本下无法启用

- 位置：[client.py:77](../../../douban_hotlist/client.py#L77)、[client.py:166](../../../douban_hotlist/client.py#L166)、[requirements.txt:13](../../../requirements/requirements.txt#L13)。
- 证据：锁定及本地版本均为 httpx 0.28.1，只支持 `proxy`，不支持代码中的 `proxies`；真实构造抛 `unexpected keyword argument 'proxies'`。模拟请求边界验证 HTML、JSON 两条路径均回退共享客户端。
- 影响：设置非空 DOUBAN_PROXY_URL 后没有使用该专用代理。共享客户端是否直连取决于它自身配置，不能一概称为直连，也不能据此认定造成了本次豆瓣风控。
- 建议：使用锁定版本支持的参数，代理初始化失败要明确失败；验证实际客户端路由，避免仅测试“返回了数据”。

### N10：标题搜索过早结束，后续可匹配变体不再查询

- 位置：[resolver_tmdb_ops.py:190](../../../douban_hotlist/resolver_tmdb_ops.py#L190)。
- 复现：第一个标题变体返回非空但只有电影候选，期望 TV；代码立即返回，随后选择器按类型过滤为空。能够返回正确 TV 的第二个变体没有被请求。
- 建议：以“存在满足类型和可信度要求的候选”为结束条件；保留完整/部分失败状态，不把所有变体无匹配与部分查询失败混为一谈。

### N11：默认规则写入失败仍报告保存成功

- 位置：[default_rules_store.py:30](../../../douban_hotlist/default_rules_store.py#L30)、[routes_hotlist.py:428](../../../admin/routes_hotlist.py#L428)。
- 复现：临时目录先存最低评分 8，令真实 `.json.tmp` 写入失败；保存评分 9 返回 9，重新读取仍是 8。`save_json` 返回 False 被忽略，上层 API 无条件成功。
- 建议：持久化失败明确报错；仅保存成功后返回新规则。

### N12：默认规则不在正式容器的持久化卷内

- 位置：[default_rules_store.py:9](../../../douban_hotlist/default_rules_store.py#L9)、[Dockerfile:51](../../../Dockerfile#L51)、[docker-compose.yaml:23](../../../docker-compose.yaml#L23)。
- 证据：路径基于源码根目录，镜像中为 `/app/data/hotlist/default_rules.json`；Compose 仅持久化 `/data`。`.dockerignore` 排除本地 data，新镜像不包含已保存模板。
- 影响：按该部署重建容器会丢失容器层模板；已有订阅保存在 DB 的规则与默认模板不是同一份，不能误报所有已有规则同时丢失。
- 建议：使用项目数据根路径机制，并提供旧模板兼容/迁移。此项由静态路径证据确认，未执行容器重建。

### N13：列表刷新清空未保存的规则草稿

- 位置：[EditRulesDrawer.vue:44](../../../frontend/src/features/hotlist/components/EditRulesDrawer.vue#L44)、[store.ts:205](../../../frontend/src/features/hotlist/store.ts#L205)、[MySubsPage.vue:211](../../../frontend/src/features/hotlist/MySubsPage.vue#L211)。
- 复现：编译并执行真实组件 watch，评分草稿从 7 改为 9；以相同内容的新 sub 对象模拟 loadList，nextTick 后评分回到 7，dirty=false。WebSocket 降级时每 15 秒刷新即可触发。
- 建议：只在打开或切换订阅身份时初始化；同一订阅刷新保留未保存修改，并处理服务器版本冲突。

### N14：已删除订阅仍能收到“更新成功”

- 位置：[store_subscription_ops.py:114](../../../douban_hotlist/store_subscription_ops.py#L114)、[usecases.py:104](../../../services/hotlist/usecases.py#L104)。
- 复现：临时 DB 创建后删除订阅，再调用真实 patch 用例，返回 `ok=True, backfill_reset=False`，订阅依然不存在。
- 影响：另一个客户端删除后，旧页面保存规则、暂停/恢复、批量应用规则均可能显示假成功。
- 建议：事务中检查更新对象及 rowcount，不存在则返回 404/明确错误；Telegram 同样处理。

### N15：某个用户首次见到条目时，会绕过共享成功记录再次创建

- 位置：[poller_flow.py:281](../../../douban_hotlist/poller_flow.py#L281)。
- 复现：用户 A 已见条目 1，且共享 auto_state 已成功；用户 B 当前未见该条目。真实轮询仍再次调用创建边界。已有状态只在当前用户 seen 包含该条目时检查。
- 影响：重复查询、重复“已订阅”事件和请求；远端可能去重，因此不能直接断言重复任务。并发时还会叠加 N04。
- 建议：将共享真实成功判断放在用户是否 seen 之外，同时保留用户自己的规则、暂停和忽略语义；不要让某用户的规则拒绝成为全局拒绝。

## 4. 前两轮已确认问题仍需一并修复

详细证据与规则矩阵见 [原修复方案](../specs/2026-11-21-hotlist-metadata-reliability-design.md)。本轮新增发现没有替代这些问题：

| 已知问题 | 核心影响 |
| --- | --- |
| 榜单年份、类型丢弃；详情缺失等同规则拒绝 | 新增年份、类型或标签规则后漏订 |
| 验证页/HTTP 200 错误 JSON 未正确识别 | 无效空榜被当成功，可能覆盖有效快照 |
| 元数据空值 24 小时、别名空值 30 天、部分资料最长 90 天缓存 | 短暂故障或缺字段长期影响规则与匹配 |
| 补抓暂时失败写 seen 后没有可靠待办；轮询只处理当前窗口 | 排名变化、掉榜、基线和补抓来源会丢失自动重试资格 |
| 配置并发 3，补抓 20 条元数据峰值仍为 20 | 限流未覆盖真正详情请求；潜在风控诱因，非本次事故已证实原因 |
| HTML 评分对象被丢为 None | 严格评分漏订或宽松无评分错误放行 |
| TMDB 401/429/503 当空结果缓存 180 秒，partial 可能变上层 30 天成功 | 错误伪装无匹配或完整匹配 |
| 旧编辑页覆盖新规则、在途轮询继续使用旧规则 | 修改丢失或保存后的短期行为与新规则不一致 |
| TG AutoTop50 仍只扫描20，旧 top_n 与 auto_top_n 不一致 | 同样规则不同入口效果不同 |
| 规则组合无统一校验和逐项原因 | 倒置年份、黑白名单冲突、未知字段看起来都像正常零订阅 |

显式 strict_meta=False 放行未知字段、暂停期间只记已见、手动补抓可在暂停时运行、批量规则逐个保存并展示失败，均属于当前已有语义，不单凭这些行为认定 bug。热榜外层 `tmdb_id=0` 的缓存读取不认可零 ID，不把它误报为必然阻塞 24 小时。

## 5. 建议修复顺序与影响边界

1. **先保证不会创建错误目标或丢失既有选择。** N01–N04 涉及热榜匹配和共用订阅身份、并发更新；以真实类型、年份、季数和并发场景取得失败回归。修改共用 `forward_bridge` 必须覆盖其他订阅入口，不能仅做热榜私有判断来掩盖共用缓存身份错误。
2. **再恢复可靠的筛选和处理进度。** 年份/类型保留、错误响应与字段完整性、三态规则、按影片身份持久化待办、N05–N08/N15、共享请求限流及 N09。基线、seen、游标和成功状态的写入需要可确认。
3. **最后统一配置与页面的可信状态。** 配置版本、生效边界、规则组合校验、TopN 入口统一，以及 N11–N14；默认模板迁移属于生产数据操作，实施方案需明确兼容与回滚。
4. **共用搜索可靠性单独回归。** TMDB 异常/部分结果传递、N10；不得通过降低匹配门槛解决漏订。部署前生成恢复预览，分别列出待补、明确不符、未知、已成功、疑似错配；不能清空 seen 或成功记录全量重订。

审计之后，隔离工作区已按上述顺序的依赖关系修复相关入口，包括 N01 的标题可信度门槛。生产部署、缓存写入和批量补订保留为独立操作。

## 6. 验证、清理与限制

| 验证 | 本轮结果 |
| --- | --- |
| `tests/unit` 下 43 个文件名含 hotlist 的测试文件 | 168 项通过，退出码 0 |
| 共用 subscription_workflow/state_repo/api/sub_cache_multi_uuid 四个文件 | 22 项通过，0 失败/跳过/错误 |
| 前端 `tests/unit/features/hotlist` | 12 文件、164 项通过 |
| 新增诊断 | 真实评分/选择器、真实规则与轮询/补抓、临时 SQLite、真实文件保存、真实 Vue watch、真实订阅工作流；边界模拟网络、远端创建和消息，分别取得上文证据 |
| 仓库差异检查 | `git diff --check` 通过；运行代码无改动 |

Python 模块测试实际由 `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -B -` 调用 `pytest.main(['-q', *sorted(Path('tests/unit').glob('*hotlist*.py'))])`；实际脚本将 Path 转为字符串。共用四个测试使用相同环境前缀并显式传四个文件。前端使用项目现有 Vitest 配置，`watch:false`、`cache:false`、独立临时 cacheDir，未启动开发服务器。

首次尝试 `pytest -q tests/unit -k hotlist` 在收集阶段被已有未跟踪文件 `tests/unit/tools/test_netdisk_credentials_tool.py` 阻断，原因是缺少 `integrations.netdisk_connections.sqlite_store`；未修改该文件，改为显式选择热榜文件后通过。不能将整仓测试描述为通过。

所有自建临时数据库连接均已关闭，临时数据目录及前端临时缓存已清理；未运行会删除既有产物的全仓清理。唯一原有未跟踪代码文件保持不动。本轮仅新增本报告；报告位于仓库现有忽略的 docs 路径，没有暂存或提交。

未验证项：浏览器 E2E、真实容器重建、真实 MediaHelp 并发 POST 去重、真实豆瓣风控阈值和历史首次验证时间、线上是否已经存在错片/丢季。测试通过证明已有断言通过；本轮诊断同时说明这些错误路径缺乏足够现有回归，不能据通过数认定模块没有缺陷。

## 修复后复核

原始停订发生在 11 月 8 日两张榜单新增“年份 ≥ 2020”之后。旧版丢弃榜单年份，详情页遇到验证又返回空年份，严格筛选随即排除了候选。现场快照中 6 部 2026 年影片被误拦，另有 2 部老片符合排除条件。历史日志不足以确定验证页首次出现的时间和原因。[现场记录](../specs/2026-11-21-hotlist-metadata-reliability-design.md#L17)

以下结果均来自修复分支 `a7277228` 的离线复现。每项给出触发条件和可观察的结果，线上发生次数仍待核对。

### P1

**N16 同榜一个用户的待办满额会中断后续用户的轮询。** 同一榜单建两个订阅，第一个用户已有 1,000 条尚未到期的待办。一个新条目触发 `PendingCapacityError` 时，异常穿过按用户处理的循环。连续执行两轮，第二个用户均未写入该条目的已见记录，也未发起创建。失败范围是该榜单本轮排在后面的用户，外层仍可继续轮询其他榜单。验收时应让满额用户保留待处理进度，同时验证第二个用户可正常订阅。[待办上限](../../../douban_hotlist/pending_store.py#L75) · [同榜循环](../../../douban_hotlist/poller_flow.py#L527)

**N17 “只追新”扩大范围时，会自动处理一直在榜的旧条目。** 固定榜单前 50 名，先记好前 20 名基线。下一轮请求发出后把规则改为前 50 名，该轮实际只读 20 条，却写入 `baseline_coverage=50`。再轮询一次，第 21 至 50 名共 30 部进入创建。另一路径可在升级后的旧订阅触发：已有前 20 名的已见记录、缺少 `baseline_coverage`，此时把 `page_size` 从 20 改成 50，程序用新的页大小推断旧范围，同样发起 30 次创建。两条路径都需要用实际读过的范围建立基线。[抓取后重读规则](../../../douban_hotlist/poller_flow.py#L528) · [旧范围推断与覆盖写入](../../../douban_hotlist/baseline_state.py#L37)

**N18 切换 MediaHelp 实例后，空的新实例也会显示已订阅。** 在 A 创建一部电影，保留热榜数据目录，将 `MEDIAHELP_BASE` 切到空的 B，再次补抓同一条目。结果显示“已订阅 1”，B 收到 0 次列表查询和 0 次创建请求。热榜共享成功记录只按榜单、条目和类型匹配。另行直接调用共用订阅入口，即使刷新得到了 B 的空列表，A 的本地创建回执也能使它返回“已订阅本季”。两层去重均需能识别目标服务。[热榜成功判定](../../../douban_hotlist/pending_store.py#L193) · [本地回执键](../../../forward_bridge/subscription_receipts.py#L18) · [回执读取](../../../forward_bridge/subscription_state_repo.py#L81)

### P2

| 编号 | 触发条件与影响 | 离线复现与代码位置 |
| --- | --- | --- |
| N19 | 掉榜条目按旧规则判为拒绝后，放宽规则仍可能丢失待办 | 2026 年影片原本不满足下限 2030。在最后一次版本检查后、拒绝提交前，另一个线程成功把下限改成 2020。拒绝事务仍删除待办并记录 `year_min`，下一轮创建数为 0。[拒绝前的版本检查](../../../douban_hotlist/pending_flow.py#L273) · [终态事务](../../../douban_hotlist/pending_store.py#L382) |
| N20 | MediaHelp 明确拒绝创建后，修正配置也无法重新提交 | 模拟 `HTTP 200` 且响应体为 `{"code":400,"message":"configuration rejected"}`。首次记录失败，第二次远端已可创建，仍因本地保存“结果未确认”而提前返回。两次调用共 1 次 POST，远端始终为空。[业务码处理](../../../forward_bridge/mediahelp_subscription_gateway.py#L293) · [清理创建意图的条件](../../../forward_bridge/subscription_workflow.py#L277) |
| N21 | 最后一次允许的创建已在远端成功，响应丢失后不再核对 | 前 11 次请求收到明确拒绝，第 12 次远端保存后模拟读取超时。下一轮列表查询数为 0，本地仍为 `last_ok=False`、`create_budget_exhausted`、无下次重试时间，远端已有 1 条。耗尽创建次数后仍需允许只读核对。[次数检查](../../../douban_hotlist/pending_flow.py#L267) · [待办调度](../../../douban_hotlist/pending_store.py#L378) |
| N22 | 剧集加季成功、随后的立即执行失败，重试却提前报成功 | 已有 S1，请求 S2。远端选季确实更新为 `[1,2]`，首次立即执行失败。第二次返回“已订阅本季”，两次调用一共只执行过 1 次。能确认丢失的是此次立即执行的重试，后续远端定时任务的结果未知。[已选季提前返回](../../../forward_bridge/subscription_workflow.py#L154) · [立即执行](../../../forward_bridge/subscription_workflow.py#L166) |
| N23 | 榜单给出片名、年份、类型时，已有 IMDb 映射反而被跳过 | 缓存 IMDb 唯一指向电影 101，标题搜索返回同名同年的 101 和 202。仅给片名时按 IMDb 创建 101，再给年份和电影类型后只走标题搜索，结果为 `no_imdb_no_title_match`、创建 0 次。两组均无需请求豆瓣详情。[元数据捷径](../../../douban_hotlist/resolver.py#L228) · [IMDb 提前返回](../../../douban_hotlist/resolver.py#L253) |
| N24 | 带变音字母的片名可能无法通过精确匹配 | 唯一同名同年候选《Amélie》的原始评分为 0.993、词元覆盖率为 1。热榜把查询名清洗成 `Am lie` 再评分，最终无候选。[标题清洗](../../../douban_hotlist/parser_subject_ops.py#L192) · [候选评分](../../../douban_hotlist/resolver_tmdb_ops.py#L274) |
| N25 | 单字符精确片名会被词元覆盖门槛挡住 | 电影《9》的同年唯一候选得分 0.993，但分词器去掉了单字符数字，覆盖率为 0，无法通过门槛。普通多词片名的正对照通过。[短词处理](../../../domain/tmdb_match/similarity.py#L96) · [覆盖率门槛](../../../douban_hotlist/resolver_tmdb_ops.py#L276) |
| N26 | 历史恢复预览直接接收项目原生快照时，会静默漏掉条目 | 临时库写入一部 2026 年和一部 2012 年影片。用真实 `store.get_snapshot()` 输出作为 `snapshots[list_key]`，无共享状态或待办，预览退出码为 0，结果为 `[]`。仅将 `last_items` 映射到 `items` 后，得到一部“可重评”、一部“明确拒绝”。现有预览可在本地导出副本中做此字段映射，并核对快照条数。[原生快照](../../../douban_hotlist/store_snapshot_ops.py#L50) · [预览读取](../../../tools/hotlist_recovery_preview.py#L22) |
| N27 | 网页确认补抓的名次与后台执行范围不同 | 真实订阅游标为 40、页大小为 20。列表接口隐藏了游标，网页显示第 1 至 20 名。后台按 `start=40,count=20` 抓取第 41 至 60 名。[公开字段](../../../douban_hotlist/config_state.py#L62) · [页面计算](../../../frontend/src/features/hotlist/hotlistView.ts#L169) · [实际抓取](../../../douban_hotlist/backfill_flow.py#L219) |
| N28 | 含旧字段 `region` 的默认模板可以读取，网页修改或复制时会失败 | 模板 `min_rating=7, region=jp` 仅把评分改为 9，保存时报未知字段，文件仍为 7。按网页生成的同样规则创建订阅，真实用例返回 HTTP 500，数据库新增 0 条。[模板读取与保存](../../../douban_hotlist/default_rules_store.py#L15) · [网页复制](../../../frontend/src/features/hotlist/hotlistView.ts#L287) · [新订阅校验](../../../douban_hotlist/store_subscription_ops.py#L145) |
| N29 | 较早发出的列表请求晚返回，会把已暂停的卡片显示成运行中 | 控制两次刷新返回的顺序，先应用版本 1 的“已暂停”，再返回版本 0 的“运行中”。真实 Pinia store 回到版本 0，服务端的暂停状态未被这次读取改写。[列表赋值](../../../frontend/src/features/hotlist/store.ts#L145) |
| N30 | 默认规则保存期间继续编辑，新增草稿会丢失 | 原值 7，提交 9，在响应前继续输入 8。保存成功后页面回到 9，未保存标记被清除。[提交时取值](../../../frontend/src/features/hotlist/store.ts#L351) · [响应覆盖草稿](../../../frontend/src/features/hotlist/store.ts#L357) |
| N31 | Telegram 首次打开榜单遇到豆瓣冷却时，有本地快照也显示空列表 | 预置含一部影片的有效快照，模拟 300 秒冷却。首次预览读取快照 0 次，显示“未解析到条目”。同一榜单的刷新入口会先读快照。[首次打开](../../../tg_bot/features/hotlist/ui_pages.py#L165) · [刷新入口](../../../tg_bot/features/hotlist/ui_router_flow.py#L339) |
| N32 | 新的基线、轮询和补抓写入路径绕过已见记录清理 | 保留期设定为 30 天，在独立进程的临时库中放入一条 365 天前的已见记录。建基线、轮询和补抓后仍存在，调用原写入函数后随即清除。长期使用这些新入口时，过期记录会继续占用存储并参与去重。[当前写入](../../../douban_hotlist/baseline_state.py#L21) · [原清理逻辑](../../../douban_hotlist/store_seen_auto_ops.py#L154) |

### 本轮验证

- 通过 `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -B .superpowers/sdd/verify_affected.py` 重跑 240 个相关 Python 测试文件，1,394 项通过。脚本将数据库和业务数据目录指向临时目录，并屏蔽外部网络。
- 用项目 Vitest 配置非交互运行 `tests/unit/features/hotlist`，13 个文件、199 项通过。N27、N29、N30 另用实际 TypeScript 计算函数及 Vue/Pinia store 复现。
- 表中问题另以临时 SQLite、内存缓存、模拟网络与消息边界复验。N16 和 N17 运行真实轮询，N18、N20 和 N21 运行实际补抓流程，N26 调用恢复预览命令行入口。临时数据库、导出和前端测试缓存均已清理。
- 本轮只更新核查报告。生产版本、历史补订数量及真实 MediaHelp 行为未做现场复验。

## 复核问题的修复验证

2026-11-22 在 `codex/hotlist-reliability` 验收了 N16 至 N32。原始漏订的年份规则继续生效。以下结果来自本地临时数据库和模拟远端。

| 范围 | 已验证的行为 |
| --- | --- |
| N16、N17、N19、N32 | 一个用户的待办满额后，同榜其他用户继续处理。扩大“只追新”范围时，新纳入的旧名次先建基线。规则在拒绝提交前放宽时，待办按新规则重评。已见记录达到上限仍能清理并推进游标。 |
| N18、N20、N22 | 两个 MediaHelp 实例分别核对缓存、回执和创建次数。请求中途切换实例时，旧响应不能给新实例记成功。确定被拒绝的创建可在配置修正后重试。加季已保存、立即执行失败时，后续先核对远端再补执行。 |
| N21 | 第 12 次创建已保存、响应丢失时，重启后按发送时的类型、TMDB ID、实例和季数读远端列表。重新匹配到其他作品、目标季位于第二个订阅 UUID、列表暂无记录等情况均有回归。核对过程发出的 POST、PUT 和立即执行请求均为零。 |
| N23 至 N26 | 榜单资料齐全时仍能使用已有 IMDb 映射。精确匹配支持变音字母及单字符片名。恢复预览直接读取原生快照的 `last_items`，并保留对已有 `items` 导出的支持。 |
| N27 至 N31 | 网页确认补抓时显示实际游标对应的名次。旧模板可编辑、复制。乱序响应不能覆盖新状态，保存期间继续编辑可保留草稿。Telegram 首次预览遇冷却可显示上次有效快照。 |

升级前的创建许可缺少实例和选季记录。旧许可保有明确作品类型与 TMDB ID 时，当前实例的有效 UUID 可以证明同一电影已经订阅。剧集还需要远端明确返回全季订阅。仅订部分季、旧加季执行结果不明或作品身份缺失时继续保留待办并退避。缺少历史实例信息时，当前的命中只记入实际核对的实例。MediaHelp 已执行但执行响应丢失时，后续重试仍可能重复触发立即执行。

定向整链可用 `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hotlist_reliability_integration.py` 重跑，共 41 项通过。扩大到热榜、TMDB、MediaHelp、转发及其共享调用方后，242 个 Python 测试文件共 1,473 项通过。前端全量 Vitest 共 1,537 项通过，Vue 类型检查、ESLint、全仓 Ruff 检查及格式检查均通过。[整链用例](../../../tests/unit/test_hotlist_reliability_integration.py) · [实施记录](../plans/2026-11-22-hotlist-followups.md)

本次验收止于本地分支。生产部署、历史补订以及真实轮询恢复时间仍待现场验证。
