# 热榜订阅可靠性修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复热榜漏订、错片、规则更新竞态与状态失真，并闭环审计 N01–N15。

**Architecture:** 保留现有轮询、补抓、订阅工作流和 SQLite schema。先修匹配及共享订阅身份，再让数据获取保留可信度、规则输出三态，使用订阅 filters_json 的内部状态持久化待办及配置版本，最后统一轮询、补抓和 UI。所有任务在同一分支串行实施，后续任务依赖前序接口。

**Tech Stack:** Python 3.12 / asyncio / SQLite / httpx 0.28.1 / Vue 3 / TypeScript / pytest / Vitest。

## 本地交付

修复在同一条 `codex/hotlist-reliability` 分支分项提交。规则仍按用户配置执行。年份、类型或标签足够时直接判断，严格模式缺少所需字段时保存待办，按条目身份在后续轮询重试。配置保存按版本校验，真正创建订阅或修改季数前核对当时的规则和暂停状态。

| 工作范围 | 对应本地提交 |
| --- | --- |
| 匹配可信度、类型、续季年份 | `3ab96182`、`5f6ff49d` |
| 共享订阅身份、合季、确认与发送前许可 | `9cc43a2e`、`50908b20` |
| 豆瓣字段、验证页、请求冷却、TMDB 部分结果 | `002ad169`、`d44f27e2`、`59faa3fe` |
| 三态规则、配置版本、草稿与排名窗口 | `f18a20ad`、`ab734e86`、`73eff19e`、`30c60975` |
| 持久待办、失败恢复、多页基线和补抓进度 | `4aaecc73` |
| 跨入口集成回归与只读恢复预览 | `69b4a8fa` |
| 共享入口通知、旧失败预算、榜单补回字段后的重评 | `a8a06eec`、`00cc774d`、`bf151fe9` |

11 月 22 日的离线回归覆盖 240 个 Python 测试文件，共 1,394 项通过。范围包含热榜、共享订阅、TMDB、MediaHelp、Rex、Telegram 和分享入口。网页热榜 13 个测试文件共 199 项通过，Vue 类型检查与前端修改文件的 ESLint 检查通过。整链用例使用临时 SQLite 和模拟远端响应，覆盖改规则后停止旧请求、详情冷却后掉榜重试、远端成功后本地写入失败再重启。早期一组故障测试的 HTML 回退缺少网络替身，无法确认是否曾尝试读取网页。已补齐替身，最终 Python 验证另行禁止外部连接和 DNS。

升级后，历史 `no_tmdb` 失败保留为诊断信息。无法证明已经发送的历史请求不占新的创建预算。待办重新看到可信字段时会保留原入选排名，按最新规则重评。发送结果不明时先与 MediaHelp 对账，多个进程需使用同一数据目录才能共享订阅锁和确认记录。

本地恢复预览使用显式 JSON 导出。输入包含 `subscriptions` 数组、按榜单组织的 `snapshots` 以及共享成功记录 `states`。运行下列命令会生成独立的审查清单。预览只报告已成功、明确拒绝、可重评、未知、疑似错配。没有历史快照或匹配证据时保留未知。

```sh
PYTHONPATH=. .venv/bin/python3.12 -m tools.hotlist_recovery_preview --input export.json --output preview.json
```

生产镜像尚未更新。历史条目的实际恢复数量需核对生产导出。下文保留实施前的任务拆分与验收设计。

## Global Constraints

- 在独立工作区和分支 `codex/hotlist-reliability` 实施，保留源工作区及其中的未跟踪文件。
- 本方案不包含数据库 schema 迁移、新生产依赖、部署方式或 CI 门禁调整。上线、生产缓存处理、补订和通知发送是单独的生产执行步骤。
- 保留用户的「年份不早于 2020」规则；严格模式缺资料待重试，显式 strict_meta=False 保留宽松语义；已知不符优先拒绝。
- 不清空 seen、实际订阅成功状态或用户规则；不通过放松匹配门槛、静默 fallback、吞错误制造成功。
- 修改实现前取得真实 RED，修改后取得 GREEN；测试使用真实业务逻辑及临时数据库，仅替换网络、时间、存储故障和外部副作用边界。
- 每任务记录 BASE SHA、RED/GREEN 命令与关键输出、变更文件、自审和风险，按 Conventional Commits 中文结果提交，禁止提交临时测试产物。
- 不启动常驻服务、浏览器或真实订阅，不发送任何真实通知。前端仅非 watch 测试。
- 对已有正确行为保持兼容：暂停期间仅记 seen，手动补抓可在暂停时运行，new_only 基线不自动补历史，批量规则按项返回部分失败。
- 文档入口为本计划，关联 `../specs/2026-11-21-hotlist-metadata-reliability-design.md` 和 `../reviews/2026-11-21-hotlist-module-audit.md`；实现进度只记 `.superpowers/sdd/progress.md`。

## Verification commands

所有 Python 测试在工作区根执行，前缀为 `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q`。lint 为 `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache` 后接本任务修改文件。每次提交前 `git diff --check`。测试报告必须报告实际计数/退出码，不能把计划验收当已通过。

## Coverage map

| 风险 | 任务 |
|---|---|
| N01 错片，N02 IMDb 类型与季号错配，N10 变体过早终止 | 1 |
| N03 同号媒体碰撞，N04 并发创建和丢季 | 2；7 补抓协调 |
| 榜单字段丢失、嵌套评分、错误空榜、详情缓存、共享限流、N09 专用代理 | 3 |
| 三态规则、按需补资料、明确拒绝优先 | 4 |
| 规则校验/版本/内部状态保护、TopN 统一，N11/N12/N14 | 5 |
| TMDB 错误与部分结果缓存 | 6 |
| 身份待办/掉榜重试/预算隔离/在途生效，N05/N06/N07/N08/N15 | 7 |
| 草稿保留 N13、冲突提示、待重试和逐阶段状态 | 8 |
| 共享入口回归、故障组合、恢复预览和剩余限制 | 9 |

### Task 1: 可信匹配和媒体身份边界

**Files:** Modify `douban_hotlist/resolver_tmdb_ops.py`, `douban_hotlist/resolver_context_ops.py`, `douban_hotlist/resolver.py`, `forward_bridge/subscription_api.py`; Test `tests/unit/test_hotlist_tmdb_prefer_media_type.py`, `tests/unit/test_hotlist_matching_reliability.py`, `tests/unit/test_forward_bridge_subscription_api.py`。

**Interfaces:** 保持现有 resolver 调用签名；候选必须以 `(media_type, tmdb_id)` 为身份。强类型 `prefer_media_type`、已确定电影类型和季号矛盾时不得改数字 ID 的含义。标题评分继续使用 `score_candidate_meta` 的分数和 coverage。

- [ ] 编写失败回归：精确冷门标题胜过 50000 票无关片；只含无关片时无匹配；同名同年不同 ID 难以区分时不自动选；已知年明显不符时不选；首个变体只有 movie、第二个有 tv 时必须继续；IMDb 缓存/新结果错误类型被拒；TV 纠正失败不携带 movie；movie+season 不能生成 tv 相同数字 ID。

```python
def test_unrelated_popular_candidate_cannot_win():
    from domain.tmdb_match.types import Candidate
    from domain.tmdb_match.scoring import score_candidate_meta
    from douban_hotlist.resolver_tmdb_ops import _pick_best_tmdb_title_candidate
    exact = Candidate(tmdb_id=1, media_type='movie', title='Unseen Orchid', year=2026, vote_count=0)
    wrong = Candidate(tmdb_id=2, media_type='movie', title='A Completely Different Film', year=2026, vote_count=50000)
    payload, score = _pick_best_tmdb_title_candidate([exact, wrong], query_title='Unseen Orchid', year=2026, prefer_media_type='movie', score_fn=score_candidate_meta, detail=False)
    assert payload is not None and payload['tmdb_id'] == 1
```

上述数据使用真实选择器和评分函数，最终断言实际解析 payload。异步测试替换搜索/缓存边界，真实执行选择器和 resolve_and_subscribe。

- [ ] 运行 `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_hotlist_matching_reliability.py tests/unit/test_forward_bridge_subscription_api.py`，记录行为失败。
- [ ] 实现门槛在流行度前的资格筛选。复用域评分和已有 title_consistent 规则；数字/季数、媒体和明确年份不符拒绝。标题资格需 coverage >= 0.8 且基础 score >= 0.7；相同语义的已知年份允许 ±1 发行年差异；明确季号>1的TV条目year表示该季上映年，不能用它过滤TMDB系列first_air_year，搜索与IMDb/最终校验均需季/系列感知。其豆瓣规则year_hint保持原值，匹配仅省略不适用的系列年份约束，不放松标题/类型/歧义。流行度只作已合格同一目标候选的次序，不能压过标题可信度；不同身份最佳基础分差 <0.05 且无年份/精确标题证据区分时返回无匹配。阈值具名常量并由相似/无关/歧义数据测试。

```python
pref = normalize_tmdb_prefer_media_type(prefer_media_type)
qualified = [candidate for candidate in candidates if candidate.media_type == pref] if pref else candidates
# 评分函数返回的 coverage/base_score 用于资格；只在合格集内选择。
# IMDb key 带规范化 pref；旧缓存须检验类型后才使用。
if pref and payload.get('media_type') != pref:
    return None
```

- [ ] 搜索变体以存在可信候选为停止条件；有效空结果与异常保持区分供任务 6 接入。缓存匹配版本升级或读取资格校验避免旧错配复用。显式 movie+season 在公共 API 返回明确 ValueError/失败，不再自动转 tv；类型未提供且有季号才可推定 tv。完整 resolver 创建前再次校验。
- [ ] 运行本任务三个测试文件、相关 hotlist resolver 测试及 ruff，提交 `fix(hotlist): 校验匹配可信度和媒体身份`。

### Task 2: 共用订阅身份与并发原子流程

**Files:** Modify `forward_bridge/sub_cache.py`, `subscription_state_repo.py`, `subscription_workflow.py`, `sub_ops.py`, `mediahelp_subscription_gateway.py`, `subscriptions_tasks.py`, `subscriptions_core.py`, `subscriptions.py`（以上均在 forward_bridge）；Create `forward_bridge/subscription_coordination.py`（async/flock）, `forward_bridge/subscription_identity.py`（规范化/可信查找）, `forward_bridge/subscription_receipts.py`（intent/receipt原子持久化）；Test `tests/unit/test_forward_bridge_subscription_workflow.py`, `test_forward_bridge_subscription_state_repo.py`, `test_forward_bridge_sub_cache_multi_uuid.py`, `test_forward_bridge_sub_ops_notify.py`, `test_forward_bridge_subscription_coordination.py`（以上均在 tests/unit）。确切需要适配的读调用由 rg SUB_CACHE/get_snapshot/get_entry 列出，限于身份合同所需改动。

**Additional identity consumers (confirmed discovery):** `forward_bridge/sub_models.py`, `mh_api.py`, `state.py`, `routes.py`, `routes_subscription.py`, `jobs.py`, `rex_bridge/service.py`, `tg_bot/features/mediahelp/handlers.py`, `tg_bot/features/share/share_usecase.py`, `share_mh.py`, `command_flow.py`（后两者在同 share 目录）。只改实际身份合同与共享PUT协调所需代码。读取 `.superpowers/sdd/task-2-discovery.md` 的精确函数表。

**Interfaces:** `get_entry(tmdb_id, media_type: str = '')` 和 `refresh_entry(tmdb_id, media_type: str = '')`；typed lookup 验证类型。内部 canonical cache 使用 `(media_type, tmdb_id)`；旧无类型查找只允许唯一确定身份，歧义返回 None/明确错误；Forward pending/job key也包含media_type，取消链路贯通payload.type；TG新按钮含短type token、校验64字节，旧无type按钮歧义提示重选；JSON 展示不输出 tuple 对象键，使用现有记录里的 ID/type。`subscription_guard(media_type: str, tmdb_id: int)` 为 async context manager，在所有工作流实例共享。

- [ ] 写 RED：movie42 和 tv42 各有 UUID 均保存，TV 季号只更新 TV UUID；未知类型/歧义旧条目不能证明已订，也不能据此断言未订并盲目POST；mutation明确返回identity_unavailable要求可验证身份；两个并发 workflow 创建同一目标只调用一次创建；已有 S1 并发加 S2/S3 最终 [1,2,3]；两次事件只有一个 created；取消等待者不泄漏锁；不同媒体同号互不串错；显示列表和删除行为正确。

```python
results = await asyncio.gather(workflow_a.ensure_subscription(season2), workflow_b.ensure_subscription(season3))
assert all(ok for ok, _ in results)
assert remote[('tv', 42)]['selected_seasons'] == [1, 2, 3]
assert remote[('movie', 42)]['selected_seasons'] == []
```

- [ ] 运行上述定向失败测试并记录 RED。
- [ ] 在读取、合季、创建/更新、确认与本地状态更新的完整区间使用同一作品 guard；锁内重新读取。创建成功在释放锁前更新可证实的状态（包括 selected_seasons 和 UUID），避免异步刷新导致下一位仍看不到。更新/删除均携带验证后的 media_type/UUID，防止同号覆盖。同身份多UUID只删除目标记录，保留未删记录。share_mh PUT与添加季共用guard且锁内重读params，不抹去user_custom_links。gateway._resolve_meta不能在guard内改变已确定身份。

```python
async with subscription_guard(media_type, tmdb_id):
    entry = await state_repo.refresh_entry(tmdb_id, media_type)
    # 从本次读取的 seasons 计算 union，调用 gateway，成功后确认缓存。
    # 成功事件由真正 created/updated 分支触发，已有项不再重复宣称 created。
```

进程内 loop-local asyncio 锁不能独自声称跨进程安全。沿项目现有文件锁思路，在共享数据根为每个 identity 建 fail-closed advisory lock，使用非阻塞尝试加 async 等待（不用同步 time.sleep 阻塞事件环）；无法锁定返回可重试错误，支持当前 POSIX 部署。锁内强制远端刷新且刷新失败不得据旧空缓存 POST。mh_api分页任一页HTTP/JSON/结构失败都向严格刷新抛错，完整有效空列表才证明未订。在POST前原子持久化创建intent；进程中断、超时、无UUID成功且列表不可见等不确定结果保留uncertain，后续先远端对账，不能仅因TTL到期再POST；只有明确未执行的拒绝或远端确认才解除。日志/API将不确定状态明确返回，不宣称跨服务exactly-once。如远端创建响应尚未出现在列表，保留短期已确认 receipt（身份、UUID、seasons、时间，原子文件写、30 秒），由所有进程读取；显式删除清除 receipt。从真实create响应提取UUID或通过严格列表确认；没有 UUID 且列表不可见须返回可重试state unavailable，不得将响应记为已确认。最小receipt没有完整params时仅能防重复POST/确认已含季数，不能直接构造PUT覆盖远端配置；需要修改时等待可验证完整entry，否则明确重试。receipt失败不得降级为未订继续POST。旧兼容fakes应补真实type/UUID，不削弱断言。用临时路径的两个进程/独立状态仓储回归确认协调；不能仅测 asyncio 锁。
- [ ] 运行 forward_bridge 订阅/cache/state/jobs/routes、rex service、TG菜单和share相关测试（精确文件见discovery），验证无真实网络；ruff 和 diff check；提交 `fix(subscription): 隔离媒体身份并串行合并订阅状态`。

### Task 3: 豆瓣可信字段、响应、缓存与请求控制

**Files:** Modify `douban_hotlist/models.py`, `parser_hotlist_ops.py`, `parser_subject_ops.py`, `client.py`, `fetcher.py`, `poll_fetch.py`, `resolver_context_ops.py`, `resolver.py`（required_fields facade）, `store_snapshot_ops.py`, `tg_bot/features/hotlist/snapshot.py`; Create `douban_hotlist/request_control.py`; Test `tests/unit/test_hotlist_metadata_reliability.py`, `test_hotlist_http_reliability.py`, `test_hotlist_snapshot_type_conversion_prc.py`。

**Interfaces:** HotlistItem 新增 `year: int | None = None`, `media_type: str | None = None`；所有序列化还原保留。`DoubanFetchError(reason: str, retry_after: float | None = None)` 携带 challenge/rate_limited/unauthorized/network_error/invalid_payload。`resolve_subject_meta(subject_id, *, required_fields: set[str] | None = None)` 返回旧字段和 `known_fields`、`field_sources`；required_fields 为空时保持已有调用可用。

- [ ] RED：API/JSON script 年份类型和嵌套 rating.value roundtrip；HTTP200 错误对象与验证 HTML 不能成空榜；有效 items=[] 正常末页；错误保留旧快照与 last_success；httpx 实际构造使用 proxy；代理失败不切换路由；20 条并发峰值受限、相同 subject singleflight；429 Retry-After/challenge 冷却可恢复；旧空/部分缓存不能阻止所需字段刷新；AKA/IMDb 共用有效详情响应。

```python
item = parse_hotlist_api_items(list_key='movie_hot', list_url='', data={'items': [{'id':'1','title':'新片','year':'2026','type':'movie','rating':{'value':8.5}}]}).items[0]
assert (item.year, item.media_type, item.rating) == (2026, 'movie', 8.5)
```

解析入口按现有 parser 公共 API 接线，断言真实 HotlistItem；不新增同义解析器。网络测试使用 httpx MockTransport 或替换 client request 边界。
- [ ] 定向 pytest 取得 RED。
- [ ] 统一响应验证，可使用 core.http.async_request_with_retry 原始 Response，finally aclose；max_attempts=1 使首次challenge/429立即交host控制，重试由明确冷却/待办承担。保留最终 URL、status 和 content type，错误抛结构化异常，日志仅主机/路径。保持 parser_extract → parser facade → parser_hotlist_ops 的现有委派合同。API 列表字段必须实际存在且为 list；HTML 必须可识别有效榜单/subject 结构；不把空字符串作为网络成功。专用 proxy 使用 `proxy=` 且构造/请求失败传递。
- [ ] request_control 为同 event loop 所有入口提供共享 host semaphore，默认上限 3，配置只读取已有相关设置并取有效正值；同 subject 请求 shield singleflight，完成清理；challenge 冷却 300 秒，429 用合法 Retry-After（秒数或日期，至少 1 秒，最多 3600 秒）。用注入 clock 验证，无测试 sleep 长等待。冷却只抑制真正豆瓣请求，已有可信榜单字段可继续用。
- [ ] 缓存 schema v2 包含 known_fields/source；有效非空字段可复用，缺必需字段继续刷新，旧空结果不当完整命中；成功解析且明确存在的空标签容器才算 known tags，错误/缺节点仍 unknown。部分成功采用 300 秒刷新期限，完整资料沿既有合理 TTL；AKA 空结果只有有效 subject 文档的显式缺别名才短缓存 300 秒。IMDb/AKA/meta 共用 subject HTML singleflight，避免独立抓取。
- [ ] 定向测试及已有 snapshot/list_degrade/preview 回归、ruff；提交 `fix(hotlist): 保留可信元数据并识别上游获取失败`。

### Task 4: 三态规则评估与匹配线索

**Files:** Modify `douban_hotlist/rules.py`, `rules_eval.py`, `flow_types.py`, `resolver.py`, `resolver_context_ops.py`; Create `douban_hotlist/evaluation.py`; Test `tests/unit/test_hotlist_rules_eval.py`, `test_hotlist_rule_decisions.py`, `test_hotlist_matching_reliability.py`。

**Interfaces:** `RuleDecision(status: Literal['match','reject','defer'], reasons: tuple[str,...], missing_fields: frozenset[str])`; `evaluate_rules(item, *, rules, meta=None, fallback_top_n=None) -> RuleDecision` 纯函数；`evaluate_item(item, *, rules, fallback_top_n=None) -> tuple[RuleDecision, dict]` 为按需补资料异步入口。`resolve_and_subscribe` 兼容新增可选 `year_hint`, `media_type_hint`（由榜单可信字段传入，不靠 TMDB 反推豆瓣规则）。

- [ ] RED 覆盖严格/宽松 × 年份/类型/标签 × 已知/未知；已知2012且标签未知必须 reject；2026+movie 已够无需详情；标签未知 defer；明确空标签对白名单 reject、黑名单 match；nested rating 正常；block_unrated 无评分门槛保留原语义。

```python
decision = evaluate_rules(HotlistItem('1','老片','',year=2012), rules={'year_min':2020,'tag_black':['综艺']})
assert decision.status == 'reject'
assert 'year_min' in decision.reasons
```

- [ ] 定向 pytest 验证失败。
- [ ] 每个规则先独立产生 known failure/unknown；先汇总 reject，再看严格 unknown；显式宽松 unknown 返回 match 但缺字段信息保留。item year/media_type 优先，metadata 仅补空缺；实际需要的字段以 required_fields 传给任务3接口。evaluate_item 捕获 DoubanFetchError 转 defer 原因但不吞取消，已知拒绝无需请求。

```python
if failures:
    return RuleDecision('reject', tuple(failures), frozenset(missing))
if missing and rules.get('strict_meta', True):
    return RuleDecision('defer', tuple(reasons), frozenset(missing))
return RuleDecision('match', tuple(reasons), frozenset(missing))
```

- [ ] 兼容现有 bool wrappers，由三态映射为 status=='match'，避免两个判断实现分叉；本任务提供接口，任务7切换流程并持久化 defer。已知 year/media_type 随 resolver context 传递，减少无谓详情。
- [ ] 回归规则/resolver 测试，ruff；提交 `fix(hotlist): 区分规则拒绝和资料待补状态`。

### Task 5: 配置事务、版本、统一窗口和默认模板持久化

**Files:** Modify `douban_hotlist/store_subscription_ops.py`, `store.py`, `rules.py`, `rules_eval.py`, `poll_prepare.py`, `default_rules_store.py`, `services/hotlist/usecases.py`, `admin/routes_hotlist.py`, `tg_bot/features/hotlist/commands.py`, `tg_bot/features/hotlist/ui_router_flow.py`；Create `douban_hotlist/config_state.py`; Test `tests/unit/test_hotlist_config_reliability.py`, `test_hotlist_usecase_subscription_patch.py`, `test_hotlist_commands_arg_text_prc.py`。

**Interfaces:** 内部根键 `_hotlist_state`（只由存储内部函数写）含 `version: int` 和任务7的 `pending`。读取 subscription 顶层提供 `rules_version`；内部保存不可复用的 generation 标识，删除后同键重建不能让旧任务获得新许可。内部store读取保留状态，HTTP列表仅返回公开status和version，不暴露整个pending或permit。`patch_subscription_filters(..., expected_version: int | None = None) -> int` 返回版本；不存在抛 `SubscriptionNotFoundError`，旧版本抛 `SubscriptionConflictError`。用户 patch auto_rules 为整对象替换，null 删除顶层键；TG 字段修改先读最新完整 auto_rules+version 再 CAS 提交。

- [ ] RED：两旧编辑者第二次409，删除后404，一次多字段原子；规则更改不会覆盖内部 pending；用户不能写 _hotlist_state；filters=None 保留，filters={} 清用户规则但保留内部；无效年区间/评分0..10外/非法type/TopN0或>100/明显黑白同词拒绝；模板写失败真实抛错，旧模板只读兼容，容器路径/data；TG auto_top_n50 与 Web相同扫描50，清空 unlimited按page_size扫描且最多100、旧top_n不残留。

```python
v = patch_subscription_filters(chat_id=1, list_key='movie', patch={'auto_rules':{'min_rating':9}}, expected_version=0)
assert v == 1
with pytest.raises(SubscriptionConflictError):
    patch_subscription_filters(chat_id=1, list_key='movie', patch={'auto_rules':{'year_min':2020}}, expected_version=0)
```

- [ ] RED 使用真实临时SQLite；先确认 `_db._with_retry` 的事务边界，不以 SELECT 后自动事务假定原子。
- [ ] 所有过滤器读改写在 BEGIN IMMEDIATE 或现有等价串行事务内完成；保护内部状态、检查 rowcount；只有用户可执行配置变更提升 version，游标/pending/统计不升规则版。公共写入拒绝内部键，系统基线/游标用专用内部更新入口。usecase/API 映射404/409/400，TG显示真实错误；rule_logic对非法数字/类型/未知字段不再静默忽略后返回已更新；合法别名先规范化再统一验证，del/null清空语义保留。HTTP旧版本未携带 expected_version 的配置编辑拒绝409并提示刷新；规则、暂停和批量应用全部由页面传读时version，已知服务内部明确读最新版本。
- [ ] `effective_top_n(filters)` 以 auto_rules 存在的 auto_top_n 为准（显式 null=无限），无该键才回退旧 top_n；`effective_scan_count(filters)` 返回 min(100,max(page_size,top_n or 0))；unlimited指取消排名过滤，每轮仍按page_size（默认20）扫描，绝不声称一次抓全榜。规则保存时同步移除旧残留 top_n，poll_prepare 用此函数，任务7基线/补抓复用。
- [ ] 默认模板路径 `resolve_file_with_data_fallback('/data/hotlist/default_rules.json', fallback_name='hotlist/default_rules.json')`；新路径不存在才读取旧 repo/data/hotlist/default_rules.json；读取不迁移不写盘；显式保存写新路径且 save_json False 抛 OSError，API返回失败。验证后保存，保持已有订阅规则独立。
- [ ] pytest/rUff 和接口回归，提交 `fix(hotlist): 校验规则版本并可靠保存配置`。

### Task 6: 共用 TMDB 搜索错误和部分结果完整性

**Files:** Modify `integrations/tmdb_match/search.py`, `integrations/tmdb_match/tmdb_match_api.py`, `douban_hotlist/resolver_tmdb_ops.py`; Create `integrations/tmdb_match/search_result.py`; Test `tests/unit/test_tmdb_search_reliability.py`, `tests/unit/test_hotlist_matching_reliability.py` 和搜索现有回归。

**Interfaces:** `SearchCandidates(list[Candidate])` 带 `complete: bool`, `errors: tuple[str,...]`；保持 list 兼容消费。全部请求失败抛 `TmdbSearchError(reason, status=None)`，部分成功返回 complete=False；有效 results=[] 为 complete=True；热榜必须检查完整性，无可靠唯一结果或 partial 时返回明确可重试失败且不写30天成功缓存。

- [ ] RED 参数化 movie/tv/multi × 401/429/503/invalid JSON/network；恢复后第二次真正请求；合法空结果仍负缓存；两语言/两页部分失败保留候选+partial且不写完整缓存；上层不能吞掉状态写30天选中缓存。

```python
first = await search_candidates_tv_via_tmdb('Example', year=2026)
assert first.complete is False
assert first.errors
second = await search_candidates_tv_via_tmdb('Example', year=2026)
assert second.complete is True
assert request_count > first_request_count
```

- [ ] 定向 pytest 取得 RED。
- [ ] `_fetch_search_page` 验证 HTTP 和 results 存在且list，认证/限流/服务/invalid 分别 raise；收集层只捕获可识别搜索错误并累计 errors，成功页即使[]也标已成功；未实际请求/参数失败不算有效空结果。只 complete 结果写内存/DB缓存；缓存key schema升级规避旧伪负缓存。外层包装保留类型和complete，热榜partial可用于日志但等待完整后再自动选并长期缓存。
- [ ] shared TMDB既有匹配/机器人调用回归，检查新异常是否被调用方恰当地上报；只改明确会把错误重缓存的调用处。ruff；提交 `fix(tmdb): 区分搜索失败和完整空结果`。

### Task 7: 持久待办、基线、补抓与执行许可闭环

**Files:** Modify `douban_hotlist/poller_flow.py`, `poll_auto_create.py`, `backfill_flow.py`, `flow_types.py`, `resolver.py`, `resolver_subscription_ops.py`, `store_seen_auto_ops.py`, `store_ignore_ops.py`, `store.py`, `poll_prepare.py`, `config_state.py`; Create `douban_hotlist/pending_store.py`, `douban_hotlist/pending_flow.py`; Test `tests/unit/test_hotlist_pending_reliability.py`, `test_hotlist_backfill_next_result.py`, `test_hotlist_pause_first_round.py`, `test_hotlist_poller_loop.py`, `test_hotlist_store_seen_auto_ops.py`。

**Interfaces:** pending 根为 filters['_hotlist_state']['pending']，以 subject_id 为行内唯一键（行含 chat/list），每项保存 item.to_dict、source、admitted_rank、admitted_at、rules_version、rule_fingerprint、metadata_attempts、create_attempts、reason、next_retry_ts。`put_pending(chat_id,list_key,item,source,...)`、`update_pending(...)`、`remove_pending(...)`、`list_due_pending(chat_id,list_key,now)` 使用原子逐项事务更新。规则指纹用于重评版本追踪，不用旧指纹复制出重复待办。不存在订阅均 fail closed。

- [ ] RED：偏移40→39/掉榜/整榜失败仍消费；重启后可恢复；两个用户待办互不覆盖共享成功；RuntimeError留可重试、CancelledError传播；pending写失败不推进seen/游标；201个忽略全部生效；Top50 new_only基线覆盖50；seen写0需核验已有集合，实际失败不ready；用户B unseen仍尊重shared success；并发补抓页只推进一次；并发pending新增和改规则无覆盖；改规则/暂停/删除发生在网络await中时不得以旧许可创建。

```python
await run_backfill_next_page(chat_id=1, list_key=key)
assert stored_pending('42')['item']['subject_id'] == '42'
# 变更网络榜单为空/失败，前移重试时钟，重新创建 poller：
await poll_once(key)
assert gateway_created_ids == ['42']
assert stored_pending('42') is None
```

- [ ] 定向pytest实测RED，存储故障注入只位于存储提交边界。
- [ ] 普通候选在任何 seen/游标推进前持久化；明确reject删除待办并记录原因，defer保留；已有成功先去重且不被任何meta failure覆盖；强媒体偏好仅使用同偏好的可证明成功，旧空pref成功保留但不能证明另一个强媒体目标已订。pending容量每订阅1000项，到限时报明确 capacity错误并停止推进，不淘汰。退避 min(3600,60*2**min(metadata_attempts,6))，元数据/TMDB获取或匹配未决次数独立于实际create max12；在resolver真实创建边界标记是否提交，no_tmdb/challenge/partial/规则变化等未到创建阶段不得累计create_attempts；耗尽创建预算仍保留可见状态，规则变更不清实际成功/预算。规则严格化重新评估pending，普通seen且无成功可按既有补漏重评，baseline历史不得自动扩张。
- [ ] 每轮先/独立消费到期pending，即使当前榜单fetch失败也消费；按item保存历史入选rank，资料规则用最新规则，暂停/global auto off/ignore保持不创建。手动backfill暂停可执行但retry自动阶段尊重暂停。已知规则足够时无需触发详情验证。
- [ ] 配置写事务与执行许可事务共享同一DB串行边界：网络解析后、真正外部订阅前在事务内重查订阅存在、generation、version、暂停、忽略、共享成功，验证 expected_version并记录许可。版变返回 reevaluate，重新按新规则判断；持久permit是生效线性化点，许可先于保存的已获准请求不追溯撤销。resolver增加执行前回调或先解析后创建，保证回调位于最后外部创建边界；保存后尚未获准者一定用新规则。
- [ ] 同一 chat/list 的补抓页用共享协调（任务2机制可提取最小公共原语，避免重复锁实现），请求先记 expected_cursor/generation，锁内重读cursor；如果等待期间已推进则返回已处理/刷新结果，不自动再推进下一页，单项 gather return_exceptions=True但取消传播且等待其他任务结束，不允许返回后隐式建订阅。完整忽略集用bulk接口。先确认pending/seen持久化再推进cursor；基线必须完整覆盖 effective_scan_count并记录baseline_coverage；new_only后续扩大扫描范围时先将扩展区当前身份记为基线，不能把原有21–50名自动当新增。旧记录无coverage时以原page_size/已确认旧范围保守初始化扩展区，保留全部实际成功和seen。移除 poll_prepare/poller_flow 中仅凭 seen_any 就把未完成基线置 ready 的捷径；失败/partial页不ready，持久化0通过查询目标全集来辨别已经存在或写失败。
- [ ] `upsert_auto_state` 不再吞写失败，last_ok true 单调保留，meta/规则 defer 不调用实际创建计数；成功外部副作用但本地失败保留pending并显式报 state_write_failed，任务2身份幂等保护重试。
- [ ] 阶段统计新增 fetched/already_subscribed/rule_rejected/metadata_pending/created_ok/created_fail、last_subscription_success、next_retry及reason。保持旧响应字段兼容但skipped只含明确拒绝/已订等，不吞pending；API/TG补抓显示pending。
- [ ] 全热榜Python回归及共享订阅回归、ruff；提交 `fix(hotlist): 持久重试条目并校验执行时规则`。

### Task 8: 规则编辑草稿、版本冲突和可见状态

**Files:** Modify `frontend/src/features/hotlist/api.ts`, `store.ts`, `hotlistView.ts`, `MySubsPage.vue`, `components/EditRulesDrawer.vue`, `components/RuleFields.vue`, `components/SubShelf.vue`, `DefaultsPage.vue`（组件路径均该features目录）；Test `frontend/tests/unit/features/hotlist/edit-rules-drawer.test.ts`, `store.test.ts`, `my-subs-page.test.ts`, `rule-fields.test.ts`, `hotlist-view.test.ts`。

**Interfaces:** Subscription含 `rules_version`；patch API传 `expected_version`；EditRulesDrawer打开/身份变化时保存原始version和完整auto_rules快照，save payload携带该version，不用刷新后的props version掩盖冲突。BackfillResult与subscription status接任务7统计，用户文案只描述原因和操作，不展示内部state key/技术实现。

- [ ] RED：打开rating7编辑9，15s列表同内容新对象刷新仍9/dirty；服务器规则变化仍保留draft和旧version；切换身份/关闭重开重新初始化；409保留draft提示刷新再确认，404说明已删除；年区间等无效保存禁用；补抓0成功+1pending不显示一切正常；批量部分失败统计不回归。

```ts
await wrapper.setProps({ sub: { ...sub, filters: structuredClone(sub.filters) } })
expect(ratingInput.element.value).toBe('9')
expect(wrapper.text()).toContain('有未保存的改动')
```

- [ ] `cd frontend` 后用现有 Vitest API 非watch、cache:false、临时cacheDir运行以上文件取得RED；不要写共享node_modules缓存。
- [ ] watch改为open/identity初始化；同身份干净时可更新服务端快照，dirty时保留完整base和version；冲突不可自动重发覆盖。UI前端校验对齐后端合法范围。展示规则拒绝/待补字段原因/下次轮询重试的最早时间（不能把next_retry_ts显示成精确定时承诺）、榜单抓取和订阅成功时间，未知不伪装已确认无资料；保存或默认模板失败保留输入并报错。
- [ ] 跑热榜前端完整测试、`pnpm typecheck`及修改文件eslint；清独立临时cache；提交 `fix(hotlist-ui): 保留规则草稿并显示待重试原因`。

### Task 9: 整体回归、恢复预览与交付复核

**Files:** Test `tests/unit/test_hotlist_reliability_integration.py`; Modify本计划进度和两份审计文档状态；必要的最小跨任务修正带RED/GREEN。Create `tools/hotlist_recovery_preview.py` 只读本地快照/导出数据（不联网、不写状态）。

**Interfaces:** `build_recovery_preview(subscriptions, snapshots, states) -> list[dict]` 使用真实evaluate_rules，输出subject/list/chat/category/reasons，category为已成功/明确拒绝/可重评/未知/疑似错配。命令要求显式本地JSON输入文件与输出路径，缺上下文保留未知，输出不含密钥。不得从生产自动抽取或恢复。

- [ ] RED：真实临时DB和边界假远端联动年份2026匹配、2012拒绝、未知待重试；两个订阅不同规则；中途改规则、冷却恢复、外部创建成功本地写失败重启；预览不会修改输入或任何业务状态。

```python
rows = build_recovery_preview(subscriptions, snapshots, states)
assert next(r for r in rows if r['subject_id']=='old')['category'] == '明确拒绝'
assert next(r for r in rows if r['subject_id']=='unknown')['category'] == '未知'
```

- [ ] 实现预览为纯函数+显式文件CLI，仅对提供证据分类，不猜生产错片；为未来上线提供可审查清单，当前无生产输入时提供fixture演示，明确未生成真实恢复清单。
- [ ] 完整热榜43+新增文件、forward_bridge受影响入口、TMDB相关回归及前端热榜测试/typecheck；全仓ruff记录已有失败与新增失败，禁止将未运行整仓测试说成通过。检视清理脚本作用域后仅清工作区本轮临时缓存；保留审计/计划/进度和可审查产物；`git diff --check`、`git status --short`。
- [ ] 整分支只读review使用起始6993e80c到HEAD包，修复所有Critical/Important后重验覆盖测试；Minor写ledger由最终review裁定。文档强制加入版本控制仅本任务明确的三份文档，不改全仓ignore。提交 `test(hotlist): 覆盖故障恢复并提供只读预览`。
- [ ] 最终报告分支/工作区、实修范围、实际测试、清理和剩余生产边界。未部署、未操作生产缓存/订阅、无法确定豆瓣首次验证时间与风控原因必须保持事实准确。
