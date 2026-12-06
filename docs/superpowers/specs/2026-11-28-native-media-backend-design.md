# 原生媒体工作流后端设计

> 2026-12-06 起：MediaHelp 存量导入（`/api/media/imports/*`）、旧 STRM 原位接管（`strm_adopt`）和 `cutover-check` 已删除；库和密钥由服务启动时自动准备，001–019 合成了 `001_baseline.sql`。以[独立完整设计](2026-12-06-native-media-standalone-design.md)为准，本文相关章节只作历史记录。

2026-11-28 的后端设计以脱离 MediaHelp 为目标，首期以 115 为目标盘，其余受支持网盘作为来源。前端由 Claude 后续实现。2026-11-29 的隔离工作树已经具备原生运行时，本地验收使用临时库和受控外部服务，实际切换须逐项核对实机结果。[实施验收](../../evidence/native-media-backend-acceptance.md) · [运行手册](../runbooks/native-media-backend.md) · [生产路由合同](../../contracts/native-media-backend-v1.openapi.json)

关联交付：

- [实施计划](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/plans/2026-11-28-native-media-backend.md)
- [API 合同与前端交接](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-native-media-backend-api.md)
- [最终目标数据结构草案](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-native-media-backend-schema.sql)
- [源码调研](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-mediahelp-native-workflows-assessment.md)
- [模块化、业务日志与旧功能融合核查](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-media-backend-modularity-logging-integration.md)
- [订阅搜索源码复核与纠正](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-mediahelp-subscription-search-audit.md)
- [四大功能继承与优化核查](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-mediahelp-inheritance-and-optimization-audit.md)

本轮用户修订以 [来源、账号登录与 115 获取策略修订](/Users/dala/Desktop/项目/SubNotifyHub/docs/superpowers/specs/2026-11-28-media-search-policy-and-acquisition-design.md) 为准：移除 NullBr，加入 re0/点115，补来源排序和完整扫码登录，默认 115 分享＋磁力，跨盘秒传按订阅开关启用。

## 1. 交付范围与固定决策

后端负责订阅 CRUD/选季补集、资源搜索与筛选、持久化队列、115 目录分析、整理预览和执行、STRM 生成/修复、独立播放、Emby 刷新与通知、配置、旧入口切换和存量导入预览。提供 OpenAPI、错误码、事件合同和示例，不修改 `frontend/`、模板、CSS、前端依赖或前端构建流程。

固定决策：

1. Python 3.12；FastAPI/Pydantic；核心范围使用已有 aiosqlite、croniter、p115client、BeautifulSoup 和凭据加密工具，不新增生产依赖。TG 账号/私密搜索为 T12G 的必需交付，Telethon/代理依赖及点115 SDK 在实施前确认版本与分发方式，当前不安装；未实现时如实 unavailable。
2. 遵循 `/Users/dala/Desktop/项目/SubNotifyHub/core/roles.py` 的单容器、单进程 `APP_ROLE=all` 合同，不设计独立 worker 容器、Redis 或 Celery。
3. 新运行时挂在 `app.state.media_workflows`，由现有 lifespan 启停。`TaskRegistry` 只托管协程，数据库才是任务状态真相。
4. 新业务使用独立 `/data/media_workflows/runtime.db`，经 `resolve_file_with_data_fallback(..., fallback_name="media_workflows/runtime.db")` 定位，避免改写主业务库。跨 Rapid 库调用采用幂等提交与回执对账。
5. 公共 provider ID 使用现有连接命名：`pan115`、`quark`、`uc`、`aliyun`、`baidu`、`pan123`、`pikpak`、`cloud189`、`thunder`、`guangya`；Rapid 旧 `*_share` 名称只在适配器边界转换。
6. 首期一个默认 115 目标绑定；来源使用现有默认凭据。数据键仍包含稳定账号绑定，不能把“单账号”实现成全局文件 ID。
7. 默认只生成 STRM，不改动原网盘命名。管理员保存整理策略或确认具体计划后，才执行对应移动/重命名。取消订阅仅停止追更，不删除媒体。
8. v1 支持新增/补缺和质量门槛；自动淘汰旧版本、云盘删除、115 Life Monitor、跨进程调度、多目标盘、全量 NFO/海报刮削不在本次交付范围。质量评分用于选择候选，已存在合格版本不自动删除或替换。
9. 搜索提供 TG 公开/私密、Pansou、re0、点115，manual/crawler 作补充；来源有序列表可排序、停用、移除、恢复。re0 即 HDHive，复用项目现有账号/解析边界并优先接 OpenAPI OAuth，新域名合同待实测；点115 需自己的 API Key 和合法开发者 SDK，缺少时能力明确不可用。NullBr 不实施。
10. 每订阅 enable_rapid=false：默认只接收 115 分享和磁力；true 才允许其他已支持网盘经 Rapid 到 115。磁力走独立 115 云下载，完成后定位核验文件。新订阅的秒传未命中不隐式普通上传。
11. 数据库 schema、配置启用、密钥文件、真实网盘写入及存量迁移，执行时遵循仓库确认边界；本轮只生成设计产物。

## 2. 源码核查补充

当前 Rapid 原生来源不包含 115 分享，历史计划明确禁止在 Rapid 中恢复 `share/receive`。当前 `integrations/share115/` 和 `ports/share115.py` 主要是分享读取与识别。本方案复用这部分，但另建 `integrations/media_workflows/pan115_receive.py` 实现接收与核验；不能声称已有完整接收器，也不恢复 Rapid 的历史 `same_provider_receive` 执行路径。

本地已安装 `p115client==0.0.9.0.2`；静态核对该版本包含 `fs_files`、`fs_file`、`fs_mkdir`、`fs_move`、`fs_rename`、`share_receive`、`download_url`、`user_info`。实现以当前安装版本的真实调用签名为准，通过适配器 fake transport 测试锁定请求，不增加同名第三方包。

`download_url` 的本地文档明确存在 UA 和 Cookie 约束；因此“拿到 URL 就 302”不构成完整播放器支持。播放任务同时实现 302 可用条件判断与受控流式代理。

附件搜索的历史来源和缺陷见专项报告；本项目按用户最新范围移除 NullBr，不再建设对应适配器。已确认来源配置有上移/下移/删除/添加，Telegram 账号具备扫码与 2FA 流程；当前项目已有磁力提交/任务列表客户端，但还需完成新订阅的持久对账与文件核验。详见本轮修订第 1 节的源码证据。

## 3. 代码组织与依赖方向

根目录统一为 `/Users/dala/Desktop/项目/SubNotifyHub`。下列目录均为拟新增位置，不代表已有实现。

| 完整位置 | 责任 |
| --- | --- |
| `/Users/dala/Desktop/项目/SubNotifyHub/domain/media_workflows/` | 规范类型、状态迁移、季集/质量策略、业务错误；不导入 HTTP、SDK 或存储 |
| `/Users/dala/Desktop/项目/SubNotifyHub/ports/media_workflows/` | drive/transfer/cloud_download/search/resource_access/catalog/library_refresh 分文件；仅真实替换边界定义 Port |
| `/Users/dala/Desktop/项目/SubNotifyHub/ports/media_subscription_backend.py` | 中立的旧/新订阅后端合同，不依赖 bridge |
| `/Users/dala/Desktop/项目/SubNotifyHub/ports/notification_delivery.py` | 通用内容、分段发送和实际渠道回执合同 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/stores/` | SQLite 事务和查询；按 jobs/library/strm/subscriptions 分文件 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/jobs/` | 领取、执行、检查点、恢复、定时、事件、只读旧任务适配 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/library/` | 扫描、匹配、季集解析、计划生成、整理执行 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/strm/` | 路径规划、受管文件写入、产物登记、播放授权 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/search/` | 关键词规划、搜索协调、预算、去重与来源回执；不创建订阅或执行转存 |
| `/Users/dala/Desktop/项目/SubNotifyHub/services/media_workflows/subscriptions/` | 缺集计算、候选选择、周期执行和进度更新 |
| `/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/media_workflows/` | 将命令转为持久化记录/任务的应用入口，供 HTTP/TG/Forward 共用 |
| `/Users/dala/Desktop/项目/SubNotifyHub/application/usecases/subscription_entrypoints.py` | 旧入口中立 facade、selector、规范化命令；不直接使用具体后端 |
| `/Users/dala/Desktop/项目/SubNotifyHub/integrations/media_workflows/` | 现有 SDK/凭据/Rapid/搜索/TMDB/Emby/通知的适配 |
| `/Users/dala/Desktop/项目/SubNotifyHub/admin/routes_media_*.py` | 管理接口；统一依赖 `get_admin_user`，不启动后台循环 |
| `/Users/dala/Desktop/项目/SubNotifyHub/api/media_playback.py` | `/media/play/{artifact_id}`；独立播放授权，不使用管理员会话 |

依赖方向为 route → application → services/domain/ports；integrations 实现 ports；runtime 组装实例。模块导入不得打开数据库、创建账号客户端、调度任务或发请求。

每个模块只写其拥有的表；跨模块事务由应用用例/UoW 组合各 store 的 `*_in(tx)`。订阅 pipeline 和 transfer 子 Job 编排放 application 层，jobs 不理解季集/SDK，library/strm 不反向依赖 subscriptions。runtime 不作 service locator；构造函数注入小依赖，不把完整 app/settings/db 传给每个服务。dedup 通过只读 ArtifactCatalogPort 获取 native 文件身份，不能形成双向 import。完整数据归属和 AST 依赖合同见融合核查第 2 节。

## 4. 规范类型与外部接口

ID 是不透明非空字符串，生产使用 UUID 派生 ID；网盘 file_id/cid/pickcode 均为字符串，绝不经 JavaScript 数字中转。内部时间采用 UTC 毫秒整数，API 使用 UTC ISO 8601 `Z`；cron 另存 IANA 时区。

下表类型按 context/jobs/library/strm/search/acquisition/subscriptions/delivery 分文件定义在 `domain/media_workflows/`；`models.py` 仅稳定导出，状态在 `states.py`，错误在 `errors.py`，纯策略在 `policies.py`。不能把所有业务实现集中到 models.py。

| 类型 | 完整核心字段 |
| --- | --- |
| `CommandContext` | `actor_key: str, origin: str, request_id: str, trace_id: str, backend_instance_id: str, parent_trace_id: str\|None=None, parent_span_id: str\|None=None` |
| `JobCommand` | `kind: str, subject_ref: str, dedupe_key: str, payload: dict, config_revision: int, owner_key: str, context: CommandContext, priority: int=50, parent_job_id: str\|None=None` |
| `MediaActor` | `key: str, is_admin: bool, scopes: frozenset[str]`；由现有认证与入口权限构造 |
| `JobReceipt` | `job_id: str, state: str, attempt_no: int, revision: int, created: bool` |
| `JobClaim` | `job_id: str, attempt_no: int, lease_epoch: int, lease_owner: str, lease_until_ms: int` |
| `CloudEntry` | `binding_id: str, file_id: str, parent_id: str, name: str, is_dir: bool, size: int, sha1: str\|None, pickcode: str\|None, modified_at_ms: int\|None` |
| `DirectoryPage` | `entries: tuple[CloudEntry,...], next_cursor: str\|None, complete: bool`；complete 仅指本次目录分页结束 |
| `PlaybackTarget` | `url: str, headers: dict[str,str], expires_at_ms: int\|None, requires_cookie: bool, ua_bound: bool`；禁止序列化进日志和普通 API |
| `EpisodeKey` | `media_type: str, tmdb_id: int, season: int, episode: int`；电影 season/episode 固定 -1，电视剧季 >=0、集 >=1 |
| `MediaEvidence` | `title: str, year: int\|None, episodes: tuple[EpisodeKey,...], quality: dict, confidence: float, reasons: tuple[str,...]` |
| `ResourceProvenance` | `source_id: str, query: str\|None, channel_id: str\|None, message_id: str\|None, page: int\|None, published_at_ms: int\|None` |
| `ResourceHit` | `hit_id: str, resource_kind: str, access_state: str, provider_id: str\|None, source_ref: dict, secret_ref: str\|None, evidence: MediaEvidence, reported_tmdb_id: int\|None, reported_media_type: str\|None, provenance: tuple[ResourceProvenance,...]`；尚未证明分享内有目标文件 |
| `SourceCandidate` | `candidate_id: str, provider_id: str, source_ref: dict, secret_ref: str\|None, evidence: MediaEvidence, expected_size: int\|None, expected_sha1: str\|None, provenance: tuple[ResourceProvenance,...]`；引用已展开的具体文件，转存后仍须目标核验 |
| `TransferRequest` | `operation_key: str, candidate: SourceCandidate, target_binding_id: str, target_parent_id: str, owner_key: str` |
| `TransferReceipt` | `operation_key: str, state: str, external_task_id: str\|None, target: CloudEntry\|None, error_code: str\|None`；state 仅 accepted/running/verified/unknown/failed/cancelled |
| `PlanAction` | `action_id: str, kind: str, file_ref: dict, before: dict, after: dict, operation_key: str, ordinal: int, depends_on: tuple[str,...]=()` |
| `SearchQuery` | `media_type: str, tmdb_id: int, title: str, original_title: str\|None, year: int\|None, seasons: tuple[int,...], season_names: tuple[str,...], custom_keywords: tuple[str,...], requested_sources: tuple[str,...], source_providers: tuple[str,...], resource_kinds: tuple[str,...], enable_rapid: bool` |
| `SourceOutcome` | `source_id: str, status: str, hits: tuple[ResourceHit,...], requests: int, pages: int, truncated: bool, error_code: str\|None, retry_at_ms: int\|None, channel_errors: dict[str,str]`；status=success/partial/failed/not_configured/unsupported/skipped |
| `SearchResult` | `hits: tuple[ResourceHit,...], status: str, outcomes: tuple[SourceOutcome,...], truncated: bool`；status=success/partial/failed/not_configured/unsupported，不使用 skipped；主动策略排除不算来源故障，有效来源全空为 not_configured，部分失败/截断保留所有诊断 |
| `MagnetCandidate` | `candidate_id: str, infohash: str, magnet_secret_ref: str, evidence: MediaEvidence, provenance: tuple[ResourceProvenance,...]`；不是已列出文件的 SourceCandidate |
| `CloudDownloadRequest` | `operation_key: str, candidate: MagnetCandidate, target_binding_id: str, staging_parent_id: str, owner_key: str` |
| `CloudDownloadReceipt` | `operation_key: str, state: str, remote_state: str, infohash: str, external_task_id: str\|None, targets: tuple[CloudEntry,...], output_complete: bool, error_code: str\|None`；state=accepted/running/verified/unknown/failed/cancelled，verified 仅在文件核验完成后 |
| `ExpandedShare` | `candidates: tuple[SourceCandidate,...], complete: bool, next_cursor: str\|None, error_code: str\|None`；不完整读取不能证明某季集不存在 |
| `DeliveryEvent` | `event_id: str, source_event_id: int, kind: str, owner_key: str, job_id: str\|None, subscription_id: str\|None, payload: dict`；payload 为脱敏结果 |
| `RefreshReceipt` | `state: str, code: str\|None, retryable: bool`；state 仅 requested/failed/unknown，requested 不等于 Emby 入库 |

`ports/media_workflows/` 中相应分文件的接口签名如下；端口是合同，不包含默认成功或静默 fallback：

```python
class MediaDrivePort(Protocol):
    async def verify_binding(self, binding_id: str) -> str: ...
    async def list_page(self, binding_id: str, parent_id: str, cursor: str | None, page_size: int) -> DirectoryPage: ...
    async def stat(self, binding_id: str, file_id: str) -> CloudEntry: ...
    async def free_space_bytes(self, binding_id: str) -> int: ...
    async def mkdir(self, binding_id: str, parent_id: str, name: str, operation_key: str) -> CloudEntry: ...
    async def rename(self, binding_id: str, file_id: str, name: str, operation_key: str) -> CloudEntry: ...
    async def move(self, binding_id: str, file_id: str, parent_id: str, operation_key: str) -> CloudEntry: ...
    async def copy(self, binding_id: str, file_id: str, parent_id: str, operation_key: str) -> None: ...
    async def remove_empty_dir(self, binding_id: str, file_id: str, operation_key: str) -> None: ...
    async def resolve_playback(self, binding_id: str, file_id: str, user_agent: str) -> PlaybackTarget: ...

class TransferPort(Protocol):
    async def ensure_submitted(self, request: TransferRequest) -> TransferReceipt: ...
    async def reconcile(self, operation_key: str) -> TransferReceipt: ...
    async def request_cancel(self, operation_key: str) -> TransferReceipt: ...

class CloudDownloadPort(Protocol):
    async def ensure_submitted(self, request: CloudDownloadRequest) -> CloudDownloadReceipt: ...
    async def reconcile(self, operation_key: str) -> CloudDownloadReceipt: ...

class ResourceAccessPort(Protocol):
    async def resolve(self, hit: ResourceHit, operation_key: str, max_points: int) -> ResourceHit: ...

class ResourceSearchPort(Protocol):
    async def search(self, query: SearchQuery) -> SearchResult: ...

class SearchSourcePort(Protocol):
    async def discover(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int) -> SourceOutcome: ...

class LibraryRefreshPort(Protocol):
    async def refresh_library(self, event: DeliveryEvent) -> RefreshReceipt: ...

class ArtifactCatalogPort(Protocol):
    async def resolve_artifact(self, artifact_id: str) -> CloudEntry | None: ...
```

签名中的 Protocol 和返回类型由上述文件导入。`verify_binding` 返回规范账号身份摘要，必须与已有绑定一致；变化时抛 `ACCOUNT_IDENTITY_CHANGED`。remove_empty_dir 仅供 staging 收尾使用，调用方必须出示持久化归属且适配器重新确认目录为空；不暴露为管理删除接口。Port 的网络异常经 adapter 分类为凭据失效、限流、临时失败、结果未知，不把错误变成空目录或无搜索结果。

## 5. 任务、幂等与恢复

任务状态全集：`queued, running, waiting_retry, waiting_external, waiting_review, reconciling, cancel_requested, succeeded, partial_success, failed, cancelled`。

| 当前状态 | 允许动作/迁移 |
| --- | --- |
| queued | 领取到 running；取消到 cancelled；修改排队优先级 |
| running | 写检查点；等待子任务到 waiting_external；重试到 waiting_retry；待人工到 waiting_review；写入不确定到 reconciling；请求取消到 cancel_requested；已核验后进入终态 |
| waiting_retry | 到期回 queued；取消到 cancelled |
| waiting_external | 读取子任务回执；确认后回 queued 执行下一步骤；取消按执行器能力处理并等待核验；共享云下载只解除该订阅等待，不删除远端任务 |
| waiting_review | 修正对应对象后用 revision 恢复 queued。取消时，已核清的任务进入 cancelled，有未决回执则进入 cancel_requested 对账，已有副作用照实保留 |
| reconciling | 只读核验，确认后回 queued 或终态；无法核验转 waiting_review；不自动重复外部写入 |
| cancel_requested | 收尾核验后进入 cancelled。结果未明时进入 reconciling，需要修正账号或补充证据时进入 waiting_review。保留取消意图，后续只核验已派发操作 |
| succeeded | 终态；新一轮运行创建新 Job |
| failed/partial_success | 用户重试生成新 attempt，保留已确认步骤和 operation_key；不得先清除副作用证据 |
| cancelled | 终态；重新执行创建新 Job，并重新检查已有库存/回执 |

JobStore 签名固定为：`open(path: Path) -> JobStore`（async classmethod）、`close()`、`create(command: JobCommand) -> JobReceipt`、`claim(worker_id: str, now_ms: int, lease_ms: int) -> JobClaim|None`、`get(job_id: str) -> dict`、`checkpoint(claim: JobClaim, step_key: str, payload: dict) -> None`、`finish(claim: JobClaim, state: str, result: dict) -> None`、`cancel(job_id: str, expected_revision: int) -> JobReceipt`、`retry(job_id: str, expected_revision: int) -> JobReceipt`、`recover_expired(now_ms: int) -> int`，除 get 的返回映射外不返回数据库连接。生产 open 只打开已迁移库，测试先用测试初始化函数建临时库。组合事务的 create_in、heartbeat、resume、reprioritize 及控制态 claim_control/transition 签名见实施计划公共合同。

数据库启用 foreign_keys、WAL、busy_timeout=5000；写事务短小，不包住网络/磁盘长操作。领取使用 `BEGIN IMMEDIATE`，校验状态及到期时间，更新 lease_epoch/owner/lease_until；终态和检查点更新须匹配 job_id、attempt_no、lease_epoch、lease_owner。

媒体模块内同一账号的冲突写动作串行；Rapid 的工作并发仍由原执行器配置管理，不能把 media 的并发设定误称为全系统限流。相同目标的未决回执阻止本模块再次提交或提前整理该文件。租约不能用来启动同一个尚未退出的协程副本。旧执行者失去租约后不能再落库；已发出去的第三方请求不能靠本地租约撤销。进程退出/超时恢复先检查步骤收据，已 dispatched 且未确认的写入进入 reconciling。

runtime_control 初始化一次稳定 runtime_instance_id，native 后端身份为 `native:<runtime_instance_id>`，重启不重建，不能使用空 MH URL 的 hash。分别记录 queue_paused 与 scheduler_paused：前者停止领取新执行任务，后者停止产生 cron 任务；对账/已发写入的取消收尾仍继续。SSE 清理记录 events_pruned_through_id，事件表清空后仍能拒绝过期 cursor。

每次 HTTP 命令的 Idempotency-Key 以 `(actor_key, operation, key)` 定位。请求摘要由规范化字段和敏感输入的 HMAC 构成，不记录密码。相同键相同请求回放原响应，键相同而请求不同返回 409。业务 Job 另以 dedupe_key 防止不同入口重复触发，例如同一订阅同一到期时间；请求幂等与业务幂等不可混为一个键。

重试采用同 Job 新 attempt；步骤 operation_key 由稳定业务身份产生，不包含 attempt_no。改变目标目录、候选资源或策略属于新操作，必须创建新计划/Job。

领取只选到期且可运行项，按 priority DESC、created_at ASC、job_id ASC。每个 attempt 在第一次领取时固定业务预算，优先取订阅、profile 或整理请求的 task_timeout_seconds，再取任务 kind 默认和全局默认。心跳/让出执行槽时持久化已占用毫秒；恢复从最后计量点开始，宕机和 waiting_external/review 的停等不吃执行预算。运行中的 watchdog 独立于心跳，到期记录 TASK_TIMEOUT 并封住本次派发；无副作用可终止，有 dispatched 回执只可对账。正常恢复沿用剩余预算；显式新 attempt 分配新预算，历史累计可回读。释放槽前必须证实旧执行者已停止派发，过期执行者的写回受 fencing 约束。

通知与媒体刷新 outbox 和本地结果/业务事件同事务写入，唯一键包含 source_event_id 与 kind；管理事件允许 job_id 为空。outbox 状态为 pending/dispatching/sent/partial_success/unknown/failed/skipped。现有通知 Worker 是内存队列，不能声称已有持久 delivery_id，也不使用 accepted 代表已发送。

native OutboxDispatcher 直接调用新增通用 NotificationDeliveryPort，经 notifier/tracked_delivery.py 复用格式化/分段/anti-loop 和 Telegram transport；不经过提前返回的聚合器或旧 Worker 自动重试。`prepare(content, channel_snapshot) -> DeliveryPlan` 冻结无密钥的渠道/内容/分段，`send_part(part) -> ChannelReceipt` 返回 sent/rejected_before_send/unknown/skipped 和实际 message_id。计划/逐段回执存 payload_json/receipt_json，dispatch_epoch/lease 作发送前 CAS。首期 tracked 仅支持 Telegram 文本/HTML，图片省略；其他渠道须明确具备回执能力。

渠道选择、目的地址、dry-run 和凭据引用仍从现有 notifier 配置组装，不能因 media notify 开关打开而绕过全局设置；保留 Telegram transport 的全局限流。计划冻结目标和凭据版本，热改不能把旧消息发到新目标或换身份发送。

每段 dispatching 持久化后才发送，取得实际响应并落回执才 sent。tracked 调用设置 max_attempts=1、关闭 parse_mode 自动 fallback，并确认底层 HTTP 不重试；已明确拒绝且无发送副作用的项才能自动重试。未知项不重发，已成功分段不随其他分段重发；dummy/dry-run 记 skipped。v1 不提供强制重发 unknown 或人工伪造 sent。Emby 刷新可退避重试，其 sent 仅代表刷新请求已确认；真实入库仍由 Emby webhook 证明。完整投递合同见融合核查第 4 节。

### 5.1 业务日志和事件

复用现有 BizLogger、logctx、JSON formatter、轮转文件。新 business_log.py 只做字段清洗和上下文绑定。Job 持久化 CommandContext，attempt 持久化 span_id/触发上下文；恢复时重新绑定 contextvars 并在结束 reset。actor 表示操作者，owner 表示媒体库，不能混用。

mw_job_events 增加 owner/actor/origin/request/trace/backend、level、attempt、step、code、operation、subscription 等可查询字段。关键状态事件与业务变更同事务；日志投影在提交后输出，输出失败不能导致已完成操作重跑。没有状态变化的关键诊断使用 log.recorded；分页/逐文件成功仅 detail 采样，关键错误不依赖 BIZ_DETAIL。

每个阶段显式 set_result，区分 queued/waiting_external/reconciling/partial_success；业务数量来自回执和库存，放 counts，不拿 BizLogger 调用计数当文件数量。关键 warn 使用 code 避免 phase/reason 的跨任务限流。日志/事件白名单禁止 Cookie、密码、完整带密码链接、token、CDN URL 和原始 SDK 响应；现有字符串正则只是最后兜底。HTTP `/api/media` 纳入请求日志识别。API 提供事件字段过滤，不让前端解析日志文本恢复状态。

## 6. 扫描、识别与整理

目录扫描用数据库保存待访问目录和分页 cursor，每页事务写快照条目，避免将整个网盘树常驻内存。文件以 `(binding_id,file_id)` 去重，快照保存当时 metadata 和 scope_json（root、recursive、过滤条件、规则版本）。目录完结且无失败才标记该 scope 的快照 complete；超时、风控、缺页一律 incomplete，不推进删除判断。生成/清理必须核对 scope 覆盖 profile 根目录，不能用非递归或过滤快照判断整棵树缺失。

目录内文件变化可能让 offset 分页重复/遗漏。重复以身份合并；计数或目录版本异常时重扫该目录并记录不稳定。完整分页快照只表示本轮遍历结束，不承诺云盘原子快照；普通缺失清理还必须对每个拟移除文件 `stat` 确认不存在；对同一文件 ID 改名或经父链证实移出根的情形，执行第 8 节的路径交接/撤销规则，网络失败不能视为不存在。

v1 扫描范围是用户选定的自己 115 目录；来源分享通过现有 lister 单独展开，不允许误当成自有文件修改。文件读取分页默认 500，上限由适配器收敛到 SDK 支持值；API 结果分页默认 50，最大 200。

解析顺序：人工覆盖 > 明确 TMDB 标记 > 文件名/父目录证据 > TMDB 搜索。低置信度或标题冲突保留 unknown/review，不自动移动。建议自动匹配阈值 0.90、候选差距至少 0.10；阈值是可配置策略，不能声称已针对现有数据校准。

一文件多集用多条 `mw_episode_files` 表达，例如 S01E01-E02，不只登记第一集；S00 合法。综艺日期/绝对集数若不能映射到确定季集，留待人工。字幕跟随已确定主视频 basename；无法确定归属的字幕保持原位。

继承附件的人工重分类和资源/TMDB 季集区分：保留原始媒体类型、原始季集和文件名证据，人工匹配另存 canonical 结果。既有 matches PATCH 支持电影→剧集、剧集→电影、S02E03→S01E15 等明确纠正；电影 episodes 必须为空，剧集必须给出合法季集。一次纠正同事务更新 match/analysis revision 与分组、撤销旧季集关联并使依赖计划过期；未 verified 文件不因纠正而算已交付。首期不新增跨运行的全局自动季集规则库，连续多个单文件 PATCH 分别提交，显式批量端点使用同一个 analysis revision；旧映射规则导入保持 paused 并提示 EPISODE_MAPPING_REQUIRES_REVIEW。

质量准入和偏好通过共享纯函数 `evaluate_quality(evidence, policy) -> QualityDecision`，输出 allowed/reason_codes/rank_components/policy_revision。订阅和目录分析显式传入同一策略快照，不依赖 scorer 的全局配置或空 update_config 接口。分辨率、来源、编码、HDR/音频等按证据排序；缺少证据明确表达，文件大小不单独证明质量，质量分量不能当媒体身份概率。候选获取成本与来源顺序仍按第 9 节规则，不因复用评分改变优先级。

整理为不可变计划：先保存 before/after、依赖、冲突、配置版本和 digest，再执行，默认有效期 24 小时。确认 body 必须包含 expected_revision 和 digest；过期、人工修正或云盘当前元数据不匹配时拒绝执行。mkdir/rename/move/copy 每项均有持久化 operation_key 和 before/after；失败保留已完成项，重试只补未完成项。v1 遇到同名目标返回冲突，不覆盖。

命名支持受控变量 `title/year/tmdb_id/season/episode/resolution/video_codec`；不使用 eval/Jinja 执行任意表达式。保存模板时校验变量、路径分隔符和保留文件名；缺必需字段时标记待确认，原样模式不要求 TMDB。

分类可按 TMDB 类型、genre、国家/地区、原语言、年份及关键词匹配，priority 降序、同级按稳定 rule_id。按分类→作品→季→文件渲染各级受控模板，预览存选中规则、配置版本和完整目标路径。复制独立核验来源仍在、目标新身份、父目录与内容，后续整理/STRM 只对目标操作；复制结果未知只读对账。

同 canonical 类型/TMDB 合并作品，各季和同片多个物理版本可下钻。用地区别名、原名、年份和按唯一集去重的季容量辅助消歧，半季保留候选。汇总按叶子身份计质量分布与字节，未知质量单列。解绑清 canonical 和库存映射，保留原始证据；批量变更用 analysis revision 和稳定文件身份。确认把 confirmed_revision 固定于本版；纠正同事务递增 revision、清确认并作废旧计划。列表/跨页全选/预览共用谓词，计划序列化冻结的叶子；动作核验后回填整理状态，预览不会冒充已经整理。

## 7. 转存桥接

其他网盘 → 115：用新的 Rapid `submit_native_entry_idempotent(request_key, payload_digest, ...)` 能力。该接口通过现有 `netdisk_rapid_kv` 中新增 kind 保存业务键与预分配 task_id；凭据/任务记录与键绑定必须原子完成或可依据 reservation 恢复。两个并发请求只能入队一次；进程在提交成功、上层未保存回执时崩溃，重试同 key 必须返回原 task_id。

不能只在新库记录 `external_task_id` 后宣称解决了幂等，因为两个库之间没有原子事务。新库 operation_receipt 先记录提交意图；Rapid 侧负责 durable dedupe；上层重启查询同 key 回填引用。Rapid 内部保留原状态机，上层只读进度、请求取消/重试，不直接 update_task。

115 分享 → 115：新接收器先展开选中条目，确定源 file_id/name/size/SHA1。每次操作使用受管 staging 目录和已落库所有权。`share_receive` 发出前写 dispatched；随后读取 staging 中实际文件，唯一匹配并核验后登记目标回执。返回超时且查不到时保留 unknown；由于远端可延迟生效，不能凭一次“暂未看到文件”重复接收。存在歧义进入 waiting_review。

staging 目录创建本身也要记录意图和结果。重启只能根据专属 parent、operation_key 和无歧义的目录事实认领；不能删除同名但没有所有权回执的目录。成功内容进入最终目录后可清理已确认空的受管 staging；不自动删除用户源分享或已交付文件。

一次性工作台单独注册 share.analyze。分享凭据入 vault，分享键按源实例/分享身份/源文件 ID 限域。分页清单分段存 mw_job_steps.checkpoint_json，Job.result_json 只放索引、完整性与汇总。自有 mw_snapshot_entries/mw_media_matches 仍只接受已绑定文件。raw 保留相对路径，tmdb 给作品/季选组。share_receive 计划在服务层验证来源 Job 的 kind=share.analyze、owner 与终态，引用该 Job 和完成版本，冻结叶子并在确认时复查；只有取得独立自有目标回执后才允许进入库存、整理和播放。

115 分享和跨盘秒传路径都只有拿到真实目标 file_id、目标 parent、size 和可验证摘要后才计为 verified。核验条件不能满足时保持待核验，不按 API HTTP 200 计算成功。

磁力作为第三条获取路径：新增 Pan115OfflineAdapter 实现 CloudDownloadPort，复用 integrations/cloud115/client.py 的 add_magnet_task/fetch_task_list；使用同一 jobs/operation_receipts/external_tasks 存储。按目标绑定+infohash 幂等提交，明确 staging/wp_path_id；提交成功进入 waiting_external，分页轮询、完成后扫描输出并再次匹配媒体/季集、核验真实文件，才继续整理和 STRM。一个磁力可能对应多文件，不复用单目标 TransferReceipt；BTIH 不当文件 SHA1。未知提交不能重发，取消不隐式删除云下载或文件，整季包未选中内容保留 staging。完整状态及归属合同见本轮修订第 7 节。

跨盘 Rapid 新媒体任务固定 allow_ordinary_upload=false，并持久化到 Rapid 任务；旧入口 null 继承原全局行为。不得临时改共享 executor 的 ordinary_upload_enabled，且重启/checkpoint 恢复也必须消费任务限制。enable_rapid=false 时选取和执行阶段均禁止跨盘提交。

## 8. STRM、产物与播放

STRM profile 保存 binding、cloud_root_id、output_root、mode、模板、扩展名、base_url、play_mode；路径映射通过明确目录 ID 和快照相对路径计算，不对原始云路径做无边界字符串替换。已有 artifact 后 binding/cloud_root/output_root/mode/template 不可原地变更，需新建 profile；name、schedule、extensions、min_file_size_bytes、analysis_ref、task_timeout_seconds、postprocess、base_url、play_mode 可更新，旧任务使用旧快照，base_url 更新后显式 repair。禁用 profile 不删除产物或自动撤销播放授权。

输出根目录必须在 `MEDIA_STRM_ALLOWED_ROOTS` 中；解析真实父路径、拒绝 `..`、绝对路径注入和 symlink 越界。目标路径归属由 artifact 唯一约束控制，名字碰撞直接冲突。普通生成、修复和清理保留所有未登记文件。存量原位接管使用第 11 节独立、可回滚的预览确认流程。

写入顺序：事务保存 artifact 的 writing 状态、目标路径、预期内容摘要及 operation receipt → 创建同目录独占临时文件 → fsync → 原子替换受管目标 → 登记 committed。重启后核对内容摘要完成登记；已有文件不同则 waiting_review。临时文件名含本操作 ID，仅回收有所有权证据的文件。

增量输入来自已 verified 的转存/整理回执；全量生成基于 complete 快照；repair 只修复受管产物。缺失清理生成明确清理计划，经过完整扫描和逐文件核验；不直接删除云盘文件。

全量、增量、repair 共用同一 generator 和 artifact 身份/路径归属合同。同一 binding/file/profile 被并发任务处理时只能登记一个产物；相同内容复用，不重复写入或重复产生交付通知。继承附件批量处理及增量避免全盘重扫的优点；v1 使用已核验新增文件＋周期全量核对，不引入 Life Monitor 的隐式接管。后续若接入监控，必须等待持久依赖的实际产物，不能把 generated=0/failed=0 当作交付完成。

同一旧任务拆出的映射保留共同 mapping_set_id，独立 profile 缺省单独成组，禁用与归档以 enabled/archived_at_ms 区分。全量和增量选最深的启用祖先映射，再校验后缀与 min_file_size_bytes；同深歧义待审。嵌套映射切换不会给新 profile 直接授予别人的产物。organized 取显式或 profile 固定的已确认 analysis_ref；将快照、绑定、命名规则、每个选中文件的身份和相关命名证据一起校验。新扫描可复用相同证据；纠正、超出确认清单或目标回执不匹配时 waiting_review 并展示缺项；重做确认后显式恢复。

raw 改名或移入新目录时，用同一 artifact_id/grant 和 relocate_strm 回执占用旧、新 path_key。所有写者在 BEGIN IMMEDIATE 中检查现存映射和未决路径意图。写新路径→校验新摘要→事务切换唯一映射→核对旧内容并清理→确认回执，各段重启均按摘要和检查点继续。遇用户文件或无归属侧车原位保留。对 stat 加父链证实已移出根的文件，输出可确认的清理计划；确认时重查，撤销 grant 与旧映射，保留云文件。

独立 full/incremental/repair 在确有已提交路径变更时生成唯一 strm.changed 业务事件，按 profile 开关写 emby.refresh/notify outbox，job_id 非空、subscription_id 为空。用稳定动作回执去重，重启不重复建行；空跑无事件。订阅发起的子任务只回报变化，最终由父轮交付事件收尾。

播放地址形如 `https://host/media/play/artifact_01?grant=grant_01&token=<opaque>`。grant 是独立可撤销的只读能力，不接受调用方指定网盘 URL。token 使用 32 随机字节；数据库保存 SHA256 与加密 token，生成 STRM 时通过现有 CredentialVault 解密。媒体模块使用新库同目录的独立 `keyring.json`，通过显式 CLI 初始化，不读取或重写 Rapid key；启动/绑定校验不隐式创建密钥。缺少 key 明确失败，已有密文时拒绝重新初始化。请求摘要的 HMAC 用模块 key 派生独立用途子密钥。token、Cookie、临时 CDN URL 不进入事件、日志或公开详情。

每次请求先核验 grant、artifact、binding 和文件身份，再取当前 URL。需要 Cookie 或无法满足客户端 UA 约束时使用 streaming proxy；其他情况可 302。仅允许访问适配器返回并校验的 HTTPS 目标，重定向逐跳校验，拒绝本地/私网目标，移除调用方 Authorization/Cookie；代理只向经过验证的下载目标传递 SDK 明确给出的必要授权头，跨源重定向不转发敏感头。

GET/HEAD 分开处理，透传合法单 Range 和必要条件头；代理正确传递 200/206/416、Content-Length/Content-Range/Accept-Ranges，HEAD 不读取视频体。多 Range v1 返回 416，避免假支持。客户端断开立即关闭上游连接；代理并发和总带宽限制独立于任务 worker。302 不宣称已经验证 CDN 后续响应，真实播放器需专门验收。

所有播放响应（含 302、206、416 和错误）带 Referrer-Policy: no-referrer 与 Cache-Control: private,no-store；入站 Referer 与本服务带 grant 的 URL 不转发给上游。

## 9. 订阅与定时

订阅唯一身份包括 owner、媒体类型/TMDB、目标绑定/目录、variant；更新季集和质量使用 revision。v1 固定共享媒体库 `owner_key=library:default`，由服务端在验证已有入口权限后赋值；actor_key/origin 独立表示操作者/入口，created_by/created_origin 记录创建人。同一媒体跨 TG/Forward/Rex/管理 API 共用一个订阅，不因入口用户名不同创建多份。不同目标或 variant 显式区分；查询仍必须验证 scope，不继承缺 owner 默认可见的旧 fallback。此语义不等于建立完整多租户系统。

季选择规范结构：`{"mode":"all","seasons":[],"include_specials":false}` 或 `{"mode":"explicit","seasons":[0,1],"include_specials":true}`。explicit 必须非空、去重排序；include_specials 在 explicit 下由是否含 0 归一化。旧空数组转换 all，旧 0 必须保留。

TV 可带按季键映射的 episode_ranges，从该季的已播候选取含端点的交集后再排除 exclude_episodes。未配置范围的已选季沿用整季，电影不接受非空范围。订阅文件后缀、单文件字节上下界和 variant 的质量硬条件用于新候选、磁力落盘、已有库存的复用；未知证据待核验。已有 1080p 可保留且只满足合格版本，多集文件跨允许/排除边界不得自动入库。已在自有盘的文件仅为允许且合格的集记账。

状态分离：订阅 lifecycle=active/paused/archived；completion=unknown/incomplete/complete；Job 表示本轮执行。ongoing 连载即使当前已播集数齐全也继续定时，ended 且目标全集 verified 才可按策略自动暂停。未知未来集数不能等同 complete。

原生执行步骤固定：`inventory → metadata → search → select/resolve → acquire → verify → organize → strm → finalize`；这是新实现策略，不冒称附件执行顺序。已交付媒体以 verified 文件和 episode 映射为准。search 先发现 ResourceHit，select/resolve 再按预算解析并核验分享文件或磁力证据；发现和候选核验均完整且无可用候选才记 no_update。部分来源失败保留 outcomes；媒体库不可读时不盲目获取。零候选但搜索未完成记 search_incomplete，全部不可用记配置/来源错误。已获取文件还必须经过 verify，远端受理/完成不代替本地媒体核验。

搜索独立于订阅入口，来源为 tg_public/tg_private/pansou/re0/dian115/crawler/manual。全局 search.sources 是有序 {id,enabled} 数组；每订阅 policy.search_sources=null 继承，显式数组覆盖顺序/子集，[] 不回退默认。全局停用/移除优先于订阅覆盖；Job 保存有效来源/排名/配置版本，普通变更下一轮生效，凭据撤销立即生效。具体配置、冲突和验收见本轮修订第 3 节。

QueryPlanner 用自定义词→标题→原名→有辨识度季名/电影年份召回；点115 与 re0/HDHive 按 TMDB 身份各查询一次结果集合，不跟每关键词重复请求。TG 公开编码 q/before 并解析消息配对，私密用用户会话；Pansou 读取 data.merged_by_type/res=merge；点115 调合法 SDK 的 list-shares，链接获取走受预算约束的 resolve；re0 采用已有 HDHive OpenAPI 的 TMDB 查询/OAuth 线索，实际新域名合同待联验，不把旧网页登录 Cookie 当 OAuth。详见 [re0 / HDHive 接入核查](/Users/dala/Desktop/项目/SubNotifyHub/docs/research/2026-11-28-re0-hdhive-integration-audit.md)。

搜索类型与目标盘分离：默认 resource_kinds=[share,magnet]，share provider 只允许 pan115，magnet 无 provider；enable_rapid=true 扩展到已支持的其他来源。先在站点过滤（若支持），返回后本地再筛。磁力不因云盘类型为空被丢弃，锁定候选不自动解锁。顺序决定来源调用和同类候选优先级，合格候选获取优先级为 115 分享→磁力→跨盘秒传；质量/身份不合格不因排序靠前而保存。

ResourceHit 是发现证据，SourceCandidate 是分享文件候选，MagnetCandidate 是待云下载候选；二者最终都必须核验自己的 115 文件。手工/crawler 也执行同一策略，不绕过开关。发现与解析/下载副作用分开：preview 不扣积分、不提交；subscription.run 才按显式解锁预算/媒体策略执行。无候选且发现与文件核验均完整才 no_update；未解锁、限额截断、验证失败、未知云下载分别记录，不报空结果成功。

搜索结果挂 Job.result_json，终态冻结分页快照；每轮最多 2000 hits、5000 文件/磁力候选、2MiB JSON，超限 truncated。保存规范引用、provenance 和 secret_ref，GET 仅输出脱敏视图；部分来源失败保留已找到结果和来源回执，临时错误不永久拉黑分享。已有 pending/unknown 获取操作先对账，不重复下载缺集。

自选来源在订阅 manual_sources_json 维护 source_id、enabled、版本、脱敏身份和 secret_ref；正负/临时核验记录按版本失效，保留到期复查、手工重验和退避。空间保护是可选的目标盘最低可用字节数，等值通过，查询失败明确挂起。受理全部启用订阅时注册 subscription.batch_run，以 mw_job_steps 的独立子项存清单与结果，固定授权库 active 清单、版本和批次身份；在受理事务中以 INSERT…SELECT 固定叶子身份和观察版本，逐批处理，逐条调用原 run 用例，子回执与该项状态同事务。重启读取 durable 游标，已受理/复用项不再调度；冻结后新增的不进入当批。

调度保存 cron、timezone、next_run_at_ms。每次 tick 在一个事务中创建唯一 `(schedule_id,due_at_ms)` occurrence、Job 和下一次时间。misfire 固定 coalesce：重启错过多轮合并执行一次，不补发全部历史。一个订阅已有活动 Job 时合并触发，不并行补同一批集。所有本地时间先通过 zoneinfo 转 UTC；DST 不存在时间跳过，重复时间按 cron 生成的 UTC occurrence 去重并锁定测试。

## 10. 配置默认值与生效方式

启动配置放新增 `settings/media_workflows.py` 并混入 `settings/all.py`：

| 启动字段 | 默认值 | 生效 |
| --- | --- | --- |
| MEDIA_WORKFLOWS_ENABLED | false | 重启；disabled 时不建库、不启动 worker |
| MEDIA_SUBSCRIPTION_BACKEND | mediahelp | 重启；native 必须 enabled 且迁移完成 |
| MEDIA_WORKFLOWS_DB_PATH | /data/media_workflows/runtime.db | 重启；经项目回退机制 |
| MEDIA_STRM_ALLOWED_ROOTS | 空列表 | 重启；未配置时可分析，不能写 STRM |

业务配置保存在新库版本记录，由 `/api/media/config` 维护：

| 配置 | 默认/约束 |
| --- | --- |
| worker_concurrency / scan_concurrency / account_write_concurrency | 2 / 2 / 1；最大 8 / 4 / 1 |
| lease_seconds / heartbeat_seconds | 120 / 20；lease 至少 heartbeat 的 3 倍 |
| network_timeout_seconds / retry_max_attempts | 30 / 3；仅明确可重试无副作用错误自动重试 |
| jobs.default_timeout_seconds / jobs.timeout_seconds_by_kind | 3600；subscription.run=3600、strm.generate=10800、plan.execute 的 organize=7200，优先取对象覆盖值；正整数秒，冻结在 attempt |
| subscription_defaults.file_filter / space_guard | 后缀继承视频配置、大小上下限 null；空间保护默认关闭、min_free_bytes=0 |
| subscription_defaults.quality | 默认分辨率下限为 null，排除词、HDR 和编码偏好均为空。目录分析冻结这一版策略，新订阅由此继承并可覆盖。 |
| subscription_defaults.target | 默认 null。选择后持久保存已验证的 binding_id 与 root_id，兼容入口创建订阅时使用该目录。 |
| subscription_defaults.search_keywords / search_sources | 默认为空关键词数组和 null 来源。关键词最多 5 项，每项最多 100 字。null 来源继承全局顺序，空数组显式停用搜索。 |
| organization.rules / strm.min_file_size_bytes | 分类规则默认空，沿用既有根及模板；最小文件字节数默认 0 |
| retry_delays_seconds | [10,30,120]，尊重更长 Retry-After |
| scheduler_tick_seconds / timezone / cron | 5 / Asia/Shanghai / `0 */6 * * *` |
| search.sources | []；有序 {id,enabled} 列表，支持 tg_public/tg_private/pansou/re0/dian115/crawler/manual；空列表不回填默认 |
| search.max_keywords / max_pages / request_timeout_seconds / budget_seconds | 5 / 3 / 30 / 120；max_pages 对 TG 每频道每关键词、点115 每媒体生效；Pansou 不虚构分页 |
| search.max_hits / max_candidates / max_result_bytes | 2000 / 5000 / 2097152；达到上限显式 truncated |
| search.validation.max_attempted / max_valid_discovered / interval_seconds | 受每轮总预算限制，默认 20 / 5 / 1；导入支持显式旧值；到达上限记录 truncated 和未检查数 |
| search.tg.base_url / channel_concurrency / channels | https://t.me/s / 3 / []；channel_id/name/access/cloud_tags/enabled/priority；不包含登录信息 |
| search.re0.base_url / protocol / credential_ref | https://re0.me / hdhive_openapi_oauth / null；protocol 是本项目适配器类型，新域名合同待联验 |
| search.re0.client_id / redirect_uri | null / null；应用配置，用户 OAuth 账号另经专用服务，旧 HDHIVE_ACCOUNTS 不自动替代 |
| search.re0.unlock.enabled / max_points_per_run / max_unlocks_per_run | false / 0 / 0；积分和免费解锁次数均限额，与点115分别预算 |
| search.dian115.base_url / credential_ref / sdk_binding_ref | https://m.dian115.com / null / null；正式 API Key 和获准 SDK |
| search.dian115.unlock.enabled / max_points_per_run / max_unlocks_per_run | false / 0 / 0；preview 不解锁，未知扣费结果不重试 |
| subscription_defaults.enable_rapid / source_providers | false / null；关闭只允许 pan115 分享＋magnet，开启再按能力和显式子集扩展 |
| offline.poll_seconds / max_poll_seconds / review_after_seconds | 30 / 300 / 86400；限流遵循更长 Retry-After；持续未知转 waiting_review |
| search.pansou.base_url / src / plugins / channels / refresh | 空 / all / [] / [] / false；只允许管理员配置的服务地址 |
| search.tg_private.api_id / credential_ref / session_ref | 均默认 null。API Hash 与可选 proxy_auth 通过凭据入口加密保存。账号服务独立存储加密会话，管理员从 `GET /api/media/search/telegram/session` 读取 `state`、`masked_identity` 和 `session_revision`。配置中的 `session_ref` 为保留字段。 |
| search.tg_private.proxy | {enabled:false,scheme:"socks5",host:null,port:null,rdns:true}；启用需合法 host/port，scheme=socks5/http；公开 HTTP/私密 Telethon 分别适配，失败不静默直连 |
| match.confidence / match.margin | 0.90 / 0.10 |
| strm.base_url / strm.play_mode | 空 / auto；启用写入前必须显式配置可达地址 |
| playback.max_streams / max_total_bytes_per_second | 4 / 0（0 表示不额外限速；仍受并发限制） |
| retention.job_days / event_days / snapshot_days | 90 / 7 / 30；仅清理未被活动任务、映射、审计引用的数据 |
| postprocess.emby_refresh / notify | false / false；显式配置后开启 |

配置 PATCH 使用 revision，合并后全量校验；immutable 快照随 Job 保存。网盘凭据沿用现有渠道；搜索凭据经专用 API 加密写入 mw_secrets（search_credential，T12G 的 telegram_user_session），配置仅存引用与状态。凭据更新创建新引用，不修改活动快照的密文；撤销立即使旧引用不可用并记录来源错误。普通 GET/日志不能返回 API Key/API Hash/session。变更账号身份不能靠热重载静默接管旧任务。

订阅启用/run 前验证至少一条允许且可用来源；paused 草稿可保存空来源/不可用项并返回 warnings。全局/单订阅排序、过滤和 enable_rapid 在 Job 快照保存。所有来源的未配置、停用、受限、失败状态明确输出，不静默忽略。上述预算是新设计建议。

四个启动字段还须注册到 services/admin_config/field_registry.py 和 schema.py 的公开/导出投影，标记 restart_required；新增 settings mixin 本身不足以接入现有配置 API。业务策略只存新库，不再镜像到旧 MH 默认参数。native health 返回实际 backend/instance/readiness，不用 MEDIAHELP_BASE/Token 推断 bridge_ok。

## 11. 旧入口切换与回滚

新增 application/usecases/subscription_entrypoints.py 与 ports/media_subscription_backend.py，selector 只选择注入的后端。legacy adapter 包住完整旧 SubscriptionWorkflow；native adapter 直接调用新用例，不经过旧 receipts、SUB_CACHE 或 mediahelp_target。canonical `/api/media/*` 始终为 native，selector 只控制旧入口。旧 facade 名称可保留薄 wrapper，旧 workflow 实现不能回调 wrapper 形成递归。

替换创建/更新、列表/状态、defaults、执行/暂停/退订和链接追加全部调用链。实际范围包含 forward_bridge/jobs.py、subscriptions_tasks/subscription_api/sub_cache；TG features/mediahelp/handlers.py 的菜单、/run、/search；share_usecase/share_mh/callback_commit_stages/callback_deps 的所有确认/追加/重建分支；features/account/handlers/views。能力判断改用 backend capability，native 不读取 have_token；旧“重建远端订阅”分支不进入 native。

热榜实际执行在 douban_hotlist/resolver_subscription_ops.py、pending_flow/pending_store、instance_state、store_seen_auto_ops、poller_flow。保留规则/generation/baseline/seen/ignore/暂停/回补和 12 次真实提交预算；backend identity 替代硬编码远端实例。native 许可落现有热榜存储后，用稳定 command_key 幂等提交新库，再回填；失败重放原 key，不重新消耗许可。预算耗尽只读对账；规则/暂停在发许可前复核，已受理工作不虚假撤销。规则 owner 仍为 TG_CHAT_ID，与媒体库 owner 分离。不得清空历史重新触发全榜。

登录也必须切换：当前 Forward 的 `routes_auth.py` 调用 MediaHelp 登录，Rex 的 `auth.py/service.py` 绑定远端账号与登录状态。native 模式改用现有 AdminAuthUsecase 校验本地管理员账号；Forward 保留现有桥接 Token 校验；Rex 独立 native 会话绑定本地 username/session_version，密码重置与 backend 切换使旧会话失效。客户端切换时改用本地账号，不迁移或假定 MediaHelp 密码与本地一致。尚需更改初始密码的本地账号不能签发桥接会话。

native 模式下跳过不再需要的 `_init_mediahelp_runtime`、后台续登、dashboard 探活、runtime token 热更新和 smoke 中的 MH 初始化；同步修正 Forward status、bootstrap auth-state 绑定和 TG account readiness。旧历史可读，但不因本地失败自动请求远端；从 MH 同步 Cookie 仅可选 legacy 工具。`/notify/mediahelp` 作为旧外部通知入口可以保留，不能修改 native Job/库存。native 通知来源为 native_media，不经过该回调、不重复广播。权限判断继续经过原入口，不新增匿名订阅能力。

搜索兼容还需转换旧 search_keywords 逗号词和 search_sources=tg；按频道 access 展开 public/private 并保留 pansou；nullbr 显式 SOURCE_REMOVED 后剔除，未知或不可用来源返回 warnings。原 TG /search 的 TMDB 元数据入口复用现有实现，不经过资源 SearchCoordinator。

存量导入采用用户提供的脱敏导出，先 preview：字段校验、账号绑定、目录映射、订阅冲突、旧 UUID 映射；commit 默认导入 paused，导入 profile 默认禁用。import_id 等于 preview Job 的 job_id，规范输入与结果保存于 input_json/result_json，revision 使用该 Job 的最终 revision，有效期 24 小时；旧新映射存 mw_legacy_links。扫描 115 核对实际库存后逐条开启。切换前停旧 MH 调度、热榜 poll/backfill 的新提交和兼容入口写命令，验证无旧活跃执行/未决许可，再启 native；不允许两边同时自动转存。

搜索配置导入包含 search_config/tg_channels/secret_bindings，只接非敏感配置及本项目已有凭据引用；不复制外部 API Key/session。剔除 nullbr 且保留剩余来源顺序，enable_rapid 默认 false。预览锁定 config revision 并列出来源/频道冲突；commit 不覆盖原配置，新频道 disabled，幂等检查点与配置合并同事务。私密会话需要在本项目另行建立。

回滚先暂停 native 新调度并等待正在执行的写动作收尾；关闭新 worker 不删除新库/映射/STRM。需要恢复旧执行时再切 selector；旧系统不会自动知道新交付进度，必须先同步库存。schema 不执行自动降级，禁止用 DROP TABLE 作为回滚。

原位接管需要独立 strm_adopt 计划（direction=adopt/rollback）。锁定旧实例、账号、参数名映射、pickcode 或 file_id、自有目录、旧映射与原文件。旧映射没有内容摘要时，先用受信旧配置和自有身份重建预期单 URL，比对内容，记录实际字节摘要；执行前再读本地字节核验。只有证据完整才用同一文件路径写原生 URL。artifact 的接管回执固定该文件的原相对路径与命名来源，repair 保留旧名；远端日后改名或移动需要独立迁移路径。原文件字节存 mw_secrets 的 legacy_strm_backup，回滚前固定引用，不让 retention 提前清掉。回滚要求路径仍归本操作且当前摘要与接管后相同，恢复旧字节、撤销原生授权。旧系统停用期间恢复旧 URL 不证明旧服务可播放；切回旧后端再验。未知归属、用户手改、外链、来源分享直放均保留。

旧任务按 path_mappings 拆分保留原启用意图，统一 disabled 导入；逐项比较旧时区、表达式和五个后续 UTC 触发点，取秒/年份、跨 DST、精度不足样例。无等价证据保留原文和暂停原因。导入只接受明确凭据引用。独立自动转存定义、全库 Emby 缺集报告/导出、多服务器反代和旧 Bot 自动写入留作单列能力；首期仅接管本方案明确的用例。

## 12. 验收与证明边界

最低后端验收：持久化任务和中断恢复；115 全量/增量扫描；原样及规范 STRM；播放 GET/HEAD/Range；人工纠正与整理；115 分享接收及其他来源 Rapid；电影/剧集/S00/多集文件补齐；TG 公开/私密、Pansou、点115/re0 分别记录真实接入证据及组合部分失败，re0/HDHive 的新域名/OAuth 合同待联验明确缺口；搜索配置、候选查询、旧入口 native 切换；停止 MediaHelp 后闭环仍成立。完整 TG 登录由 T12G 验收；磁力云下载、默认关闭/开启秒传和来源排序/移除必须纳入交付。

外部效果测试使用临时库/目录和 fake HTTP；在最终用户授权的 115 测试目录再进行真实读写及 Emby 播放。假服务测试通过不代表网盘协议、凭据和播放器均可用；必须单独记录真实结果。

方案完成标准是所有任务的行为验收和合同测试，不以文件数量、界面存在或历史恢复测试数量代替。本轮对 SQL 草案和文档合同的检查也不等于生产实现已通过测试。
