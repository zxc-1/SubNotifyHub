# 原生媒体后端：模块化、业务日志与旧功能融合核查

日期：2026-11-28。这是源码核查和后端实施设计，不是已实现功能清单。沿用已确认范围：SubNotifyHub 独立完成全流程，115 为目标盘，其他网盘为来源；前端交给 Claude。

关联：[主计划](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/plans/2026-11-28-native-media-backend.md) · [总体设计](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-native-media-backend-design.md) · [API 合同](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-native-media-backend-api.md) · [SQL 草案](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-native-media-backend-schema.sql)。以下决定同步回写这些文档，不能只读旧版本实施。

搜索补充依据：[MediaHelp 订阅搜索源码复核](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-mediahelp-subscription-search-audit.md)。历史报告纠正了 TG/NullBr 漏查和 Pansou 合同误读；用户最新要求移除 NullBr，用户补充 re0 即 HDHive 后另见 [re0 / HDHive 接入核查](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-re0-hdhive-integration-audit.md)；当前范围以 [来源、账号登录与 115 获取策略修订](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-media-search-policy-and-acquisition-design.md) 为准，并已同步主计划/API。

## 1. 结论与上一版需要修正的地方

可以复用现有凭据、Rapid、TMDB、通知渠道、日志设施和入口协议，但不适合把 MediaHelp 业务模块整块复制进来，也不能只换 HTTP gateway。新增后端必须拥有自己的订阅、库存、任务和操作回执；旧入口通过应用层接入它。

| 优先级 | 已核实事实与源码证据 | 如果遗漏 | 本轮设计修订 |
| --- | --- | --- | --- |
| P1 | [旧 SubscriptionWorkflow](/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/subscription_workflow.py:74) 校验 MediaHelp target，读取旧缓存和远端回执；[mutation observer](/Users/dala/Desktop/项目/SubNotifyHub/forward_bridge/subscription_mutation.py:73) 也校验远端实例 | native 仍被远端身份、uncertain barrier、参数摘要或缓存阻塞 | legacy adapter 包住整条旧 workflow；native adapter 调用新用例，中立 facade 放 application/ports |
| P1 | [TG 菜单、执行和搜索](/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/mediahelp/handlers.py:471)、[分享入口](/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/share/share_usecase.py:510)、[快捷确认](/Users/dala/Desktop/项目/SubNotifyHub/tg_bot/features/share/callback_commit_stages.py:369) 直接检查 MH URL/Token | 后端已切 native，TG 仍要求登录 MediaHelp | 逐入口改能力判断、命令委托和结果语义，覆盖单结果/多候选/追加/重建分支 |
| P1 | 热榜实际执行在 [resolver_subscription_ops](/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/resolver_subscription_ops.py:12)、[pending_flow](/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/pending_flow.py:167)；[pending_store](/Users/dala/Desktop/项目/SubNotifyHub/douban_hotlist/pending_store.py:299) 持久化发送许可 | 只改 services/hotlist 规则 CRUD 会漏掉执行、预算和旧状态 | 引入 backend identity 和中立提交许可，保留 baseline/seen/generation/12 次预算与只读对账 |
| P1 | [通知 Worker](/Users/dala/Desktop/项目/SubNotifyHub/notifier/worker.py:42) 使用 asyncio.Queue；[EnqueueResult](/Users/dala/Desktop/项目/SubNotifyHub/ports/worker.py:26) 无持久 delivery_id；[聚合 send](/Users/dala/Desktop/项目/SubNotifyHub/notifier/notifiers/aggregator.py:314) 返回可能只是开始聚合 | 上一版“入现有持久队列后查询回执”不能成立，会丢通知或误报已送达 | native outbox 自己持久化；新增窄的可跟踪渠道投递接口，取得实际发送证据 |
| P1 | [Forward status](/Users/dala/Desktop/项目/SubNotifyHub/services/forward/usecases.py:100) 以 MEDIAHELP_BASE/Token 判断 bridge_ok；Rex 登录绑定远端身份 | 新系统正常却健康检查报错，或仍依赖远端认证 | 登录、status、启动/热重载、缓存命名空间一起切换 |
| P2 | [BizLogger](/Users/dala/Desktop/项目/SubNotifyHub/core/logging/bizlog.py:239)、[contextvars](/Users/dala/Desktop/项目/SubNotifyHub/core/logging/logctx.py)、[JSON formatter](/Users/dala/Desktop/项目/SubNotifyHub/core/logging/formatter_builders.py:259) 已存在 | 另建日志设施会重复建设；只加 logger 又无法跨重启追踪 | 复用现有输出，新增持久 CommandContext、结构化业务事件和日志适配 |
| P2 | [warn](/Users/dala/Desktop/项目/SubNotifyHub/core/logging/bizlog.py:475) 默认按 phase/reason 限流；[group 结束](/Users/dala/Desktop/项目/SubNotifyHub/core/logging/bizlog.py:595) 可自动总结“完成” | 不同任务的相同告警被合并；等待外部结果却显示成功 | 关键事件不走 reason 限流，显式 set_result，计数来自持久业务结果 |
| P2 | [配置字段注册](/Users/dala/Desktop/项目/SubNotifyHub/services/admin_config/field_registry.py) 与 [导出白名单](/Users/dala/Desktop/项目/SubNotifyHub/services/admin_config/schema.py) 独立于 settings mixin | 环境字段存在但配置 API 不可见，或重启要求错误 | T03 同步注册四个启动字段；新业务配置仍只由新库管理 |

上述优先级表示实施前必须解决的方案缺口，不表示现有 legacy 模式已经出现生产故障。

## 2. 模块化要落实到依赖、数据和副作用

保持一个进程、一个原生媒体运行时，不拆微服务、不引入 Redis/Celery、通用事件总线或可配置 DAG。模块的独立性通过有限的公开接口和单一数据归属实现。

```mermaid
flowchart TB
    API[管理 API] --> NativeUC[原生应用用例]
    Entry[TG / Forward / Rex / 热榜] --> Facade[中立订阅入口]
    Facade --> Backend[订阅后端 Port]
    Backend --> NativeAdapter[native adapter]
    Backend --> LegacyAdapter[legacy adapter]
    NativeAdapter --> NativeUC
    LegacyAdapter --> Old[原 MediaHelp 工作流]
    NativeUC --> Jobs[任务 / 调度 / 回执]
    NativeUC --> Sub[订阅 / 库存 / 候选策略]
    NativeUC --> Library[目录 / 分析 / 整理]
    NativeUC --> Strm[STRM / 产物 / 播放授权]
    NativeUC --> Outbox[交付 outbox]
    Jobs --> Store[事务与分模块 stores]
    Library --> Drive[Drive Port → 115 adapter]
    Sub --> Search[Search / ResourceAccess / Transfer / CloudDownload Ports]
    Strm --> Drive
    Outbox --> Delivery[通知 / Emby Ports]
```

图中 Backend→adapter 是运行时注入关系；端口定义不导入具体实现。runtime 只负责装配和启停，业务服务不能到 runtime/app.state 中反查任意服务。

| 模块 | 拥有的数据/职责 | 公开能力 | 禁止形成的依赖 |
| --- | --- | --- | --- |
| jobs | mw_jobs、attempts、steps、events、idempotency、operation_receipts、external_tasks、schedules/occurrences | submit/claim/checkpoint/transition/cancel/reconcile；调用注册的 handler | 不识别 TMDB、季集、115 SDK，不操作订阅私有字段 |
| library | bindings、cloud_files、snapshots/cursors/entries、analyses/matches、episode_files、plans/actions | scan/analyze/preview/execute；只读 inventory/catalog | 不发订阅通知，不调用 TG，不决定订阅是否 complete |
| strm | profiles、artifacts、playback_grants | preview/generate/repair/resolve artifact | 不要求必须有订阅或 TMDB，不读取旧 SUB_CACHE，不反向依赖 dedup |
| search | 有序来源、查询计划、规范来源结果；快照由 jobs 持久化 | discover/query plan/source outcomes；按订阅策略过滤 share/magnet | 不依赖 TG Bot handlers，不调用转存/STRM，不在发现阶段解锁扣积分 |
| resource access / acquisition | 解锁预算、115 receive/offline/Rapid 路由及操作语义；事实经 jobs receipts 保存 | resolve/submit/reconcile；只经公开存储服务写入 | 不直接改订阅进度，不自建队列/数据库，站点 SDK 不渗入 domain |
| Telegram sessions | 独立账号槽、challenge/generation；密文由 infrastructure secrets 保存 | QR/手机号/2FA/状态/登出/频道访问 | 不复用 Bot Token 或旧 MH 会话，不读桌面账号数据 |
| subscriptions | subscriptions、subscription_items；季集需求和候选策略 | ensure/update/list/pause/archive/缺集计算 | 不直接修改 Rapid、目录或 STRM 的表，不导入旧 bridge 工作流 |
| delivery | outbox；投递计划、分段回执、重试条件 | 投递/查询/安全重试 | 通知失败不改变已核验媒体事实；日志写入不启动业务补偿 |
| infrastructure | config_versions/runtime_control/schema_versions/secrets/legacy_links | 配置快照、UoW、显式导入/维护 | 普通业务服务不自行 DDL、不全局读取 app/settings |
| compatibility | 旧协议 DTO、错误/ID/实例映射 | 校验入口权限后调用中立 facade | 不创建第二套 native 状态机，不用远端 receipt 存本地任务 |

具体约束：

1. `domain/media_workflows/` 按 jobs/library/subscriptions/strm/search/acquisition/delivery/context 拆模型；`models.py` 仅作兼容导出。`ports/media_workflows/` 按 drive/transfer/cloud_download/search/resource_access/catalog/library_refresh 拆文件；不把全部服务塞进一个 models.py/ports.py。
2. 接口只放真实替换边界：第三方网盘、Rapid、搜索、元数据、外部通知、旧/新订阅后端。纯计算函数和同模块普通协作不逐个加 Port/Factory/Registry。
3. 跨媒体模块编排放 `application/usecases/media_workflows/subscription_pipeline.py`、`transfer_jobs.py`、`offline_jobs.py`；服务层负责本模块逻辑。pipeline 经各模块公开服务/UoW 组合，不直接写其他模块 SQL。
4. 同库的“订阅变化＋Job＋事件＋HTTP 幂等响应”由应用用例在一个 UoW 内完成；store 提供 `*_in(tx)`，不嵌套独立提交。网络操作放在事务外。
5. Rapid 库、热榜库/状态与媒体库之间不假装有原子事务：先持久化稳定命令键，再幂等提交、回填回执、重启对账。
6. 管理 route 只鉴权/校验/调用用例/映射响应；domain 不导入 FastAPI/SDK/SQL；native 核心不导入 forward_bridge/rex_bridge/tg_bot/douban_hotlist。旧兼容适配器单独允许这些 imports。
7. dedup 通过只读 ArtifactCatalogPort 解析 native STRM 文件身份，由组装层注入；native 不导入 dedup，聚合任务中心只能调用各执行器 facade。
8. 单模块可独立验收：没有订阅时 raw STRM 可工作；没有搜索时已有盘目录可分析；关闭通知不影响保存；Rapid 不可用仅禁用对应来源。

新增 `tests/contract/test_media_workflow_boundaries.py`，用 AST 检查上述 import 方向、router 不直接调用 SDK/SQL、models 导出无副作用。测试必须覆盖 `from ... import` 与相对导入；不能只 grep 文件名。运行这项定向测试即可，暂不扩大全仓 CI 门禁。

## 3. 业务日志合同

### 3.1 复用哪些，新增哪些

复用 `core.logging.get_biz_logger`、BizLogger.entry/set_result/detail、logctx、现有文本/JSON formatter 和轮转文件。新增 `services/media_workflows/business_log.py` 只做字段投影、上下文绑定和阶段语义；不是新日志框架，不建第二份日志文件。

| 信息 | 真相来源 | 用途/失败处理 |
| --- | --- | --- |
| 任务及外部操作事实 | Jobs/steps/operation_receipts/artifacts | 判定状态和是否可重试；不能靠日志文本推导 |
| 持久业务事件 | mw_job_events，与对应状态变更同事务 | 任务详情、SSE、审计、重启追踪；事件写失败则事务失败，不继续发外部写入 |
| 运行日志 | 事务提交后调用现有 BizLogger | 运维定位、耗时和采样细节；输出失败不回滚已交付事实，不触发重新转存 |
| 发给用户的通知 | mw_outbox＋实际渠道回执 | 用户可见交付；日志里写“成功”不等于消息送达 |

业务事件有保留期，不是永久审计仓库。默认事件 7 天；被未决操作/投递引用的事件保留到解除引用。合规留存不是首期范围。

### 3.2 持久关联信息

`CommandContext` 固定包含 `actor_key,origin,request_id,trace_id,backend_instance_id,parent_trace_id,parent_span_id`；`owner_key` 单独表示媒体库作用域。origin 使用 `admin_api/tg/forward/rex/hotlist/scheduler/import/system` 枚举。入口 actor 来自已有认证，不能信任 body 中的 username/source_tag。

- 创建 Job 时把 context 与输入快照同事务落库；contextvars 仅用于当前协程传播，不是恢复依据。
- Job 的 trace_id 是该逻辑任务稳定关联 ID；每个 attempt 新建 span_id。用户重试/取消的当前请求另记事件 request_id/actor/trace，并保留 Job 原 trace 供关联。
- 普通子 Job 保存 parent_job_id 和 parent trace/span；共享 acquisition 的 parent_job_id=null，保留原触发 trace，各订阅以持久 dependency_job_ids 关联，取消一个等待者不级联取消共用任务；调度触发 actor=system:scheduler，不冒充原创建人，原订阅 created_by 单独保留。
- 每次领取恢复上下文，退出用 token reset；两个并发 Job 不串 trace/phase。日志适配器不将整个 payload/context 对象原样 dump。
- 将 `/api/media` 纳入现有用户请求日志识别；播放 query 中 token 必须去除，播放只记 artifact、结果码、耗时和字节数。

### 3.3 稳定字段与事件

所有关键事件包含：`event_id,event_type,level,owner_key,actor_key,origin,trace_id,request_id,backend_instance_id`；适用时包含 `job_id,subscription_id,attempt_no,step_key,operation_key,code,duration_ms,provider_id,binding_id,source_rank,resource_kind,acquisition_mode,enable_rapid,policy_revision,counts,retryable,remedy`。SSE 发送白名单视图，管理员日志也不返回 Cookie/密码。

事件类型：保留 `job.created/job.updated/job.finished/subscription.updated/analysis.updated/queue.updated`；增加 `operation.updated/delivery.updated/log.recorded`。状态事件同时承载业务说明，避免每次状态变更再重复插一条相同日志事件。`log.recorded` 只用于没有对象版本变化的关键诊断。

| 阶段 | 必记信息 | 不能记成 |
| --- | --- | --- |
| 命令受理 | 来源、actor、幂等命中/新建、job/subscription ID | “已保存媒体” |
| 扫描 | 根目录身份、完整性、文件/目录数、失败目录、耗时 | 接口超时=空目录 |
| 识别/搜索/选择 | query_index、source_id/channel_id、耗时、请求/页数、raw_hits/accepted/rejected/review、truncated、来源错误码、缺集 | 搜索异常/未配置/截断=没有更新；原始关键词与密码URL进入明文日志 |
| 来源管理/账号 | effective_sources/移除原因、session generation/challenge 状态/错误码 | 写二维码 token、验证码、2FA、手机号或会话明文 |
| 解锁 | operation_key、预算预留/已用、confirmed/unknown | 发现候选=已解锁；超时=未扣分 |
| 获取/整理 | acquisition_mode、operation_key、发送前意图、远端阶段、verified/unknown、matched/unmatched 文件数 | 云下载 accepted/remote_complete=已交付；秒传开关=许可普通上传 |
| STRM | committed/skipped/conflicted 数量、产物 ID | 写临时文件=产物完成 |
| 收尾 | 媒体结果、刷新结果、通知结果分别记录 | 刷新请求成功=Emby 已入库 |
| 重试/恢复/取消 | 当前 attempt、原操作复用、取消前已发生副作用、后续动作 | cancel_requested=已撤回云盘写入 |

阶段 group 退出必须 `set_result`：waiting_external 按获取方式显示“等待保存回执”或“等待115云下载”、reconciling 显示“待核验”、部分完成列真实数量。BizLogger 内部 ok/skip/fail 是日志调用次数，业务数量使用快照/回执查询结果，放 `counts`，避免被 group 的保留字段覆盖。

分页和逐文件成功使用 detail/detail_item 采样；阶段开始/结束、配置错误、未知写入、取消及恢复始终可见，不依赖 BIZ_DETAIL。关键 warning 使用 `code` 而非会触发全局 phase/reason 限流的 `reason`；warning 同样委托 warn，不能靠换方法名规避。循环噪声才使用限流键。

示例是事件合同，不是本轮执行记录：

```json
{
  "event_id": 42,
  "event_type": "operation.updated",
  "level": "WARNING",
  "owner_key": "library:default",
  "actor_key": "tg:example",
  "origin": "tg",
  "request_id": "request_example",
  "trace_id": "trace_example",
  "backend_instance_id": "native:example",
  "job_id": "job_example",
  "subscription_id": "sub_example",
  "attempt_no": 1,
  "step_key": "transfer",
  "operation_key": "receive_example",
  "code": "OPERATION_OUTCOME_UNKNOWN",
  "created_at": "2026-11-28T08:01:00Z",
  "payload": {
    "message": "接收请求结果待核验，已停止重复提交",
    "counts": {"verified": 1, "unknown": 1},
    "retryable": false,
    "remedy": "等待目录对账；仍无法确认时进入人工核查"
  }
}
```

### 3.4 脱敏边界

[secret_mask](/Users/dala/Desktop/项目/SubNotifyHub/core/secret_mask.py:40) 会处理部分 URL 查询串和 name=value，不保证任意嵌套 JSON 的 cookie/password/token 都被覆盖。新模块先按字段白名单构造事件/日志；异常只保留 code、异常类型和清洗后的摘要，不能直接输出 SDK response、请求 headers 或 repr(payload)。formatter 的正则脱敏保留作最后一道保护。

必须测试：嵌套 secret 字段、编码后的分享链接、Telegram URL、播放授权、异常包含凭据；两个并发任务同 code 的关键告警都可见；重启后 trace 可关联；BIZ_DETAIL=false 仍有关键事件；202 和 waiting_external 不产出“交付完成”。

## 4. 通知融合：复用发送能力，补真实回执

现有通知链有重试、聚合和失败恢复记录，应保留。它们不能直接充当新 Job 可查询的持久投递状态：Worker 接受的是内存队列，[handler 完成](/Users/dala/Desktop/项目/SubNotifyHub/notifier/worker.py:553) 不保证聚合后的消息已发出，[TelegramNotifier.send](/Users/dala/Desktop/项目/SubNotifyHub/notifier/telegram/telegram_notifier.py:103) 返回 None，[底层调用](/Users/dala/Desktop/项目/SubNotifyHub/integrations/telegram_client.py:144) 默认还会重试。

首期选定最小可验证方案：

1. `mw_outbox` 是 native 通知的唯一持久队列。`OutboxDispatcher` 在同一 media runtime 中运行，不让旧 Worker/聚合器成为 native 可靠交付的隐含前提。
2. 增加通用 `ports/notification_delivery.py` 和 `notifier/tracked_delivery.py`。接口接收通用 NotificationContent/DeliveryPlan，不导入 media 的 store 或状态机。原生 adapter 负责把 DeliveryEvent 转为内容。
3. `prepare(content, channel_snapshot) -> DeliveryPlan` 只冻结目的渠道、内容、分段 ID 和摘要；`send_part(part) -> ChannelReceipt` 返回 `sent/rejected_before_send/unknown/skipped` 及真实 message_id、retryable、code。render/split/anti-loop 标记和 Telegram transport 尽量复用已有纯函数；不调用会提前返回的 aggregate send。
4. v1 tracked 通知支持现有 Telegram 渠道的纯文本/HTML 消息及分段；图片可省略，避免失败后自动降级为另一条消息产生重复。其他插件/图片投递只有实现回执能力后才声明支持，unsupported 明确报错。dry-run/dummy 返回 skipped，不是 sent。
5. 每一分段发送前，将其状态和 outbox 的 dispatch_epoch/lease 同事务设为 dispatching。抢占失败或数据库不可写时不能发请求。成功响应及 message_id 落库后才 sent；响应丢失/进程中断/结果落库失败按 unknown 处理。
6. tracked 路径显式设置 `max_attempts=1`、关闭自动 parse_mode fallback，检查更下层 HTTP wrapper 也不重试。只有证据表明服务端拒绝且未发送的分段可按 Retry-After/退避重试；超时未知不能当作无副作用失败。
7. 计划/分段状态放 outbox 的 payload_json/receipt_json，不加一套通用投递数据库；只含脱敏内容、渠道引用和 message_id，不存 token。成功分段永不重发；任一 unknown 则整个事件展示 unknown 并列出已发送部分；部分成功其余终止失败为 partial_success。
8. 入内存任务队列不是 accepted 状态；本方案删去旧草案的 accepted。outbox 状态固定 `pending/dispatching/sent/partial_success/unknown/failed/skipped`。pending 可含已成功分段和待重试分段，必须展示明细。
9. `/deliveries` 提供状态/分段查询与安全 retry；只补明确未发送的可重试项。unknown 在 v1 不提供自动或强制重发、人工伪造 sent；返回具体核查建议并保留证据。Telegram 不保证可查询丢失响应对应的 message_id，因此明确不承诺 exactly-once。

组装时从现有 notifier 配置解析已启用渠道、目标、dry-run 和凭据引用；`postprocess.notify=true` 不能绕过全局渠道选择或 dry-run。保留现有 Telegram transport 的全局限流，复用既有内容清洗/anti-loop；新增投递记录承担该事件的幂等，不能被旧聚合窗口的去重误判成送达。配置热变更与旧计划身份核验纳入测试。

媒体交付成功与通知结果分开。订阅 CRUD 的管理事件由应用用例生成，pipeline 生成交付事件，均以稳定事件 ID＋通知类型唯一入 outbox。入口只回答当前请求是否受理，不再额外调用旧 `notify_mediahelp` 广播同一次 native 成功。

独立 STRM 手跑/定时在实际提交产物变更后产生 strm.changed，按该 profile 的开关分别写 emby.refresh/notify。生成 Job 与事件关联，subscription_id 可空；同一批操作恢复或无变更时不重复投递。订阅派生的 STRM 子任务把结果交订阅父轮，沿用同一交付事件。

新通知 provenance=`native_media`，source event 用 `media.subscription.created/media.run.finished/media.run.failed` 等固定名；不经过 `/notify/mediahelp` 回环。Emby webhook 仍是实际入库通知的来源。[最近入库记录](/Users/dala/Desktop/项目/SubNotifyHub/bootstrap/bootstrap_wiring.py:308) 继续只接收 Emby 事实，不能把 STRM 生成通知伪装成入库。

## 5. 原有依托 MediaHelp 的功能逐项融合

| 功能/现有位置（项目根内） | 保留 | native 接管点 | 必须回归的分支 |
| --- | --- | --- | --- |
| Forward：subscription_api、subscriptions_tasks、jobs、routes_subscription、sub_cache | 协议、入口 Token、输入归一化、合法季集 | facade ensure/list/status/update/run/pause/archive；缓存按 backend/scope 分区 | 重复创建、取消某季、旧返回字段、失败通知不重复 |
| TG：features/mediahelp/handlers.py | 原命令/回调权限与菜单协议 | `/sub` 列表/详情、`/run`、`/search` 全部用 backend capability | 无 MH Token、单一命中、多候选确认、S00、选季修改 |
| TG 分享：share_usecase、share_mh、callback_commit_stages、callback_deps | 分享识别、用户确认、现有权限 | native 来源解析→追加或 ensure→显式 run | 新订阅、已存在追加、缓存失效、确认过期；不能执行旧远端“重建”路径 |
| TG 账号：features/account/handlers.py、views.py | 本地 115 凭据维护、账号入口 | 显示 native readiness/绑定/目录；MediaHelp 专属登录仅 legacy 功能 | native 无 Cookie 提示本地配置；不要求 MH 登录 |
| 豆瓣热榜：douban_hotlist/* | 规则、baseline、暂停/恢复、seen/ignore、回补游标、generation、预算 | 中立许可和后端身份；执行器调用 facade | 暂停竞态、规则变更、换实例、回填失败、S00、12 次预算耗尽 |
| Rex：auth/service/routes | 客户端协议、账号访问边界 | 本地登录＋native session namespace＋中立订阅入口 | 密码更改、重启、backend 切换、旧会话拒绝 |
| 默认订阅参数、目录选择 | API 形状/必要兼容字段 | 读取 native config、115 binding、DirectoryService | 缺目录/凭据明确失败；不读 MH 默认值 |
| 媒体条目搜索 | 现有 TG /search 的 TMDB 候选匹配 | 复用 catalog，确认后走 native ensure/run | 不把 TMDB 条目当分享资源；创建门禁不再读取 MH Token |
| 资源搜索 | 现有来源解析、爬虫索引与 HTTP/BeautifulSoup | 新增 TG 公开/私密、Pansou、re0/点115；manual/crawler 补充；来源排序/移除与每订阅策略 | 来源回执、配置/凭据/频道、分页与文件核验；未配置不报无更新，无 MH 运行依赖 |
| 登录/健康/热重载：lifecycle、dashboard、services/forward、services/runtime、smoke | legacy 运维入口、已有本地认证 | native 不探测/续登 MH；独立 status 字段 | 未填 MH_BASE/TOKEN 启动、配置热更新、状态汇总 |
| HDHive旧TG资源入口 | 现有账号/解析/权限/确认 | re0别名与新域名识别，中立解析；native经ResourceAccess，OAuth独立授权 | 已有链接不重复解锁、手动/自动共用回执、unknown不换协议重扣；签到不随搜索触发 |
| cloud115.sync_cookie_from_mediahelp | 可选 legacy 导入工具 | native 使用已有本地 Cookie/扫码能力 | 本地凭据缺失不偷偷从 MH 拉取 |
| `/notify/mediahelp`、mediahelp_notify | 已有外部通知接收与鉴权，可继续保留 | 与 native 执行隔离；不能写 native Job/库存 | 历史来源仍能识别，不将外部旧回调视作本地任务完成 |
| 旧 STRM/去重 | 旧 URL 解析合同、用户已有文件 | 新 artifact catalog 提供稳定 115 身份 | 不下载带 token 的 STRM URL 猜 ID，不认领来源不明文件 |
| Rapid/dedup 任务 | 原唯一执行器、状态机、取消能力 | task-center 只聚合/委托，transfer 子 Job 保存外部引用 | 两套状态分别可见，不由任务中心直接改其他库 |

这些 TG handler、状态 DTO 和回调文案是后端入口适配，本轮不设计网页、菜单排版或前端组件。新前端仍由 Claude 根据最终 API 合同实现。

### 5.1 中立 facade 与兼容适配

新增 `ports/media_subscription_backend.py`、`application/usecases/subscription_entrypoints.py`；runtime 注入 `integrations/media_workflows/legacy_subscription_backend.py` 与 `native_subscription_backend.py`。selector 不导入实现，只根据配置返回注入对象。

`SubscriptionBackendPort` 提供 capabilities、ensure、update_selection、list、get、run、pause、archive、add_source、defaults。ensure 返回 `subscription_id,created,changed,job_receipt,backend_instance_id`；“已订阅”表示需求已落库，不等于媒体已交付。

旧 create_mediahelp/ensure_mediahelp 等函数可暂保留薄 wrapper 和旧返回字段；native ID 必须携带 backend 命名空间或在明确映射里解析，不能发回旧远端。legacy adapter 调用 wrapper 下面的原 workflow 实现，防止 facade→adapter→wrapper→facade 递归。旧只读对账和 uncertain barrier 留在 legacy 内，不要求 native 伪造 MH params_digest。

### 5.2 身份、作用域与多入口去重

v1 推荐固定一个共享媒体库：服务端赋 `owner_key=library:default`；actor_key 表示真正操作者，origin 表示入口。owner_key 是历史字段名，语义为库作用域，不是 TG 用户名或 Forward 用户名。授权 TG 管理者、Forward、Rex、本地 admin 都映射到同一库，才不会“同一部剧从三个入口创建三份”。这不引入完整多租户系统。

- 现有 TG allowlist/chat scope、Forward Token、本地 AdminAuth/Rex session 仍必须验证；通过这些权限之后才映射库作用域。
- 热榜规则的 owner 继续使用 TG_CHAT_ID，不替换为点击者；规则所有者与媒体库作用域是两个概念。
- 订阅唯一键保持 `(owner_key,media_type,tmdb_id,binding_id,target_root_id,variant)`；不同季选择默认合并到同一对象，显式 replace 需 revision。不同目标/variant 才是不同交付对象。
- 新管理 API 重复创建返回 SUBSCRIPTION_EXISTS；旧 ensure 入口返回既有对象，并明确 created=false。HTTP request key 按 actor 隔离，业务唯一键跨入口共享。
- native 查询都带已验证 scope，不继承旧数据“缺 owner 默认可见”的兼容 fallback。actor 不能从客户端可修改标签得出。

### 5.3 热榜的持久许可与切换

不能用 `mediahelp_instance_key("")` 代表 native。新库初始化生成稳定 runtime_instance_id，后端身份为 `native:<runtime_instance_id>`；重启不变化，legacy 使用原实例规则。身份写入 Job、事件、热榜许可和缓存 key。

将 pending_flow 对远端 mutation observer/target 的依赖下沉到 legacy executor；native executor 使用中立的提交合同，保留当前 `generation/rules_version/expected_item` 校验和最多 12 次真实提交许可：

1. 先做只读查询/元数据解析，确认是否已订阅；无写入不消耗创建许可。
2. 需要创建/变更时，在热榜现有持久状态中重新校验 generation、规则、暂停状态，发放许可。许可包含 backend identity、subject、规则版本和稳定 command_key。
3. 相同许可重放使用同一个 key，调用 native 幂等用例；用例把订阅、Job、事件、幂等响应同事务提交。
4. 回填热榜 success/submitted。若原生成功但回填失败，重启以原 key 查询结果；不能再申请新许可或重复建订阅。
5. 许可预算耗尽时仅只读对账，不重复尝试写入。规则暂停发生在许可发出之后，已受理工作仍真实存在；后续未受理项停止，不能声称刚才的提交未发生。
6. 旧 seen/baseline/ignore/规则/游标不清空；旧远端成功和未决执行证据保留在 legacy namespace，不能未经核库存直接转成 native verified。

对 `resolver_subscription_ops` 当前 season>0 的归一化补 S00 回归。热榜切换先停止 poll/backfill 的新提交并等待在途许可收尾，导入 paused、核对库存，再切 native 并恢复；仅停 MediaHelp 定时器还不够。

## 6. 配置与健康的融合

T03 注册四个启动字段及 restart_required/公开投影；`/api/media/config` 只管理有版本的业务策略。settings、admin config API 和新库各管各的唯一来源，不双向镜像同一字段。

T15 同时处理 `services/runtime/usecases.py` 的 MH token 同步、`bootstrap/bootstrap_wiring.py` 的 auth-state 绑定、`core/smoke.py`、`services/forward/usecases.py`、dashboard 与 TG 账号状态。native readiness 来自本地 schema/vault/handler/115 凭据状态；显式 MediaHelp 管理页面仍可管理 legacy，但不能决定 native 是否可用。

健康返回 `subscription_backend,backend_instance_id,backend_ready,backend_reason`；legacy 专用 mh_connected 可保留兼容字段，但不把 native 正常伪装为 MH 已连接。capabilities 按扫描/STRM/播放/搜索/转存/通知分别报告，搜索再按 tg_public/tg_private/pansou/re0/dian115/manual/crawler 返回状态，搜索未配置不阻断目录分析。搜索配置由 config_versions 管，凭据由专用 API/vault 管；TG 私密 session 不复用 Bot Token、MH 会话或本机 Telegram Desktop 数据。

## 7. 实施顺序与验收门槛

沿用 17 个任务，补齐内部工作，不额外开一轮“大重构”。

| 任务 | 本轮新增验收 |
| --- | --- |
| T01 | 分模块模型/Port、稳定 runtime instance、owner/actor/context 字段和索引；SQL 草案约束同步 |
| T02 | Job/attempt 关联上下文，事件与状态原子提交；重启/并发不串日志；receipt 的关键失败有事件 |
| T03 | BizLogger adapter、日志/事件筛选、配置字段注册、模块边界合同；API 202 不写完成日志 |
| T07 | dedup 只读 artifact port，不产生双向 import |
| T10/T11/T11B | 三条获取路径共用持久回执；Rapid 任务级禁止普通上传；云下载完成/归属/多文件核验；共享任务取消隔离 |
| T12A–F | 有序来源/移除、QueryPlanner、TG 公开/Pansou/re0/点115、真实 adapter 组合、解锁预算、share/magnet 策略、配置/结果 API |
| T12C-R/T15D-HD | HDHive纯解析中立提取、OpenAPI/OAuth、按TMDB查询、新旧域名及旧TG入口融合 |
| T12G | QR/手机号/2FA/代理/加密会话/频道访问完整流程及依赖决策；未实现不能算账号能力交付 |
| T13 | 单库多入口业务去重、actor 审计与 owner 隔离、S00 合并语义 |
| T14 | 应用层 pipeline；tracked Telegram 分段真实回执；unknown 不重复；管理通知和交付通知各只有一个生产点 |
| T15A | 中立 facade＋完整 legacy adapter＋native adapter；不经过旧远端状态机 |
| T15B/C | Forward/Rex 本地登录、会话失效；TG account/status 不再要求 MH |
| T15D | TG 菜单/搜索/分享全部分支、业务结果文案；来源与执行分开 |
| T15E | 热榜许可、预算、规则/baseline/seen/generation、跨库恢复、实例迁移 |
| T15F/G | 启动/热重载/health 与原通知入口隔离；全入口阻断 MH 网络仍运行 |
| T16 | 停所有旧提交源、导入 paused、库存核验、切换/回滚；不清历史重跑 |
| T17 | 旧入口行为矩阵＋模块依赖＋日志＋通知未知结果＋脱离 MH 的端到端证明 |

未来新增定向测试：`test_media_workflow_boundaries.py`、`test_business_logging.py`、`test_job_context.py`、`test_subscription_scope.py`、`test_tracked_notification_delivery.py`、`test_native_hotlist.py`、`test_native_tg_flows.py`、`test_native_health.py`。准确归属、路径与运行命令见主计划对应任务。

必须保留的相邻回归包括现有 [热榜 pending 可靠性](/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/test_hotlist_pending_reliability.py)、[首次/暂停行为](/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/test_hotlist_pause_first_round.py)、[TG workflow](/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/test_mediahelp_handlers_workflow.py)、[通知聚合交付](/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/test_notifier_aggregation_delivery.py)、[Forward status](/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/test_forward_usecase_status.py)、[日志 JSON 格式](/Users/dala/Desktop/项目/SubNotifyHub/tests/unit/test_logging_json_formatter.py)。不能删除旧断言来让 native 测试通过，需按后端参数化或保留 legacy fixture。

## 8. 本轮证明范围

已做源码与测试合同的静态核查；修订设计、实施计划、API 与 SQL 草案。没有实现上述新增模块，没有执行项目 pytest、生产迁移或真实网盘/通知请求；文档示例和拟新增测试不代表功能通过。搜索专项已执行实际函数的离线隔离验证并保存 probe，不能用其替代其他业务验证。文档与内存 SQL 的本轮验证结果记录在主计划末尾。

现有 `docs/*` 被 Git 忽略；这些是工作区本地文档，未改 ignore、未强制加入索引、未提交。已有未跟踪测试文件保持不动。本轮不创建磁盘测试库或缓存，不清理用户已有临时文件。
