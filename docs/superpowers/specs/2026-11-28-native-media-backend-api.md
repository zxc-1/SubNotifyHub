# 原生媒体工作流后端 API 合同与 Claude 交接

> 2026-12-06 起：MediaHelp 存量导入（`/api/media/imports/*`）、旧 STRM 原位接管（`strm_adopt`）和 `cutover-check` 已删除；库和密钥由服务启动时自动准备，001–019 合成了 `001_baseline.sql`。以[独立完整设计](2026-12-06-native-media-standalone-design.md)为准，本文相关章节只作历史记录。

## 2026-12-04 增补合同（前端接入前修整）

本节覆盖后文和 12-03 增补里写法不同的地方，以导出的合同为准。改动来自 12-04 审计整改和前端设计查出的 P0，逐条有回归测试。[整改计划](../plans/2026-12-04-native-backend-audit-remediation.md) · [P0 合同测试](../../../tests/integration/media_workflows/test_frontend_p0_contract.py) · [路由风格契约](../../../tests/contract/test_native_media_route_style_contract.py)

- **事件流首连。** `GET /api/media/events` 不带 `Last-Event-ID` 和 `after_event_id` 时，从连接时的最后一个事件之后开始推送，不重放保留期内的旧事件；起点不低于保留水位。带游标时行为不变。
- **列表的事件游标。** `/jobs`、`/subscriptions`、`/deliveries`、`/task-center`（汇总页）和 `/health` 的响应增加 `event_cursor`：读列表之前已提交的最大事件 ID。前端先读列表，再以 `after_event_id=event_cursor` 订阅，中间提交的变化都会推到。`/task-center/{engine}` 单页不带这个字段，保持与汇总页里各引擎分页的模型一致。
- **状态多选。** `/jobs`、`/task-center`、`/task-center/{engine}` 的 `state` 接受逗号分隔的多个状态，空格忽略；未知状态、空串或只有逗号返回 422 `VALIDATION_ERROR`，`details.unknown` 列出未知值。汇总页按各引擎自己的状态名取交集，交集为空的引擎返回空页。
- **任务名称。** 全部任务类型都有中文 `task_name`，`strm.repair` 显示「STRM 修复」；维护任务优先用定义里的名称，其次按维护类型显示。
- **列表带进度。** `/jobs` 各视图、`/task-center` 汇总页和 `/task-center/media` 的任务项都带 `progress`，取值与该任务详情相同：最近更新的步骤，结构 `{phase, processed, total, unit}`；还没有步骤时为 null。每页一次批量查询，不逐项读详情。
- **历史搜索。** `GET /jobs?view=history` 接受 `q`（1～200 字符，首尾空白去掉）：不区分大小写匹配列表显示的 `task_name` 子串，或与 `job_id` 完全相等。可与 `state`、`kind`、`origin` 一起用；`next_cursor` 绑定 `q`，换了 `q` 再用旧游标返回 422。其他视图带 `q`、或 `q` 只有空白，返回 422 `VALIDATION_ERROR`。
- **秒传任务显示名。** `/task-center` 和 `/task-center/rapid` 的秒传项新增可空的 `display_name`：秒传任务记录的文件名，与秒传页一致。任务只记录了分享链接时为 null，不返回分享链接或提取码。
- **上游登录失败不回 401。** `TELEGRAM_LOGIN_INVALID` 由 401 改为 409，与 `TELEGRAM_CHALLENGE_EXPIRED` 同一处理方式；`/api/media/*` 只在后台会话失效时返回 401，见 §8。[状态码契约](../../../tests/contract/test_native_media_status_codes_contract.py)
- **capabilities.features。** 改为固定字段：`tasks`、`directory_scan`、`strm`、`strm_modes`、`organization`、`playback`、`subscriptions`、`telegram_commands`、`acquisition`、`automations`、`maintenance`、`life_events`、`strm_conversion`、`share_playback`、`notifications`。每项都有 `available`、`reason`、`actions`；`notifications` 另有 `tracked_channels`、`unsupported_channels`、`supports_images`（v1 为 false），按 §2 报告。
- **自动任务和 TG 指令任务分页。** `/automation-tasks`、`/telegram-command-tasks` 和 `/telegram-command-tasks/{task_id}/history` 改用 `cursor` / `next_cursor`，不再有 `offset` / `next_offset`；游标绑定筛选条件，换了 `kind` 再用旧游标返回 422。时间改成 ISO：`next_run_at`、`started_at`、`finished_at`，不再返回对应的 `*_at_ms`。
- **DELETE 统一带版本。** 有版本的对象删除或归档时，一律用必填查询参数 `expected_revision`（正整数），不带请求体：`/maintenance-tasks/{id}`、`/strm-tasks/{id}`、`/strm-profiles/{id}`、`/subscriptions/{id}`、`/subscriptions/{id}/sources/{sid}`、`/organization/rules/{id}`、`/organization/templates/{id}`、`/cloud-accounts/{id}`（另有查询参数 `force`）。两处不带版本：`DELETE /share-playback/grants/{source_id}` 撤销是单向且幂等的，重新签发产生新授权；`DELETE /rename-tools/history` 整体清空一份只追加的日志。版本不符返回 409 `REVISION_CONFLICT`。
- **资源式路由。** STRM 批量转换改为 `POST /strm-conversion/tasks`（202）、`GET /strm-conversion/tasks`、`GET /strm-conversion/tasks/{task_id}`、`POST /strm-conversion/tasks/{task_id}/cancel`、`POST /strm-conversion/tasks/cleanup`（请求体 `max_age_hours`，默认 24）、`GET /strm-conversion/samples`（原 parse-strm-params）、`GET /strm-conversion/directories`（原 list-directories）、`POST /strm-conversion/previews`（原 test-convert）。生活事件监控去掉 `POST /life-monitor/{action}`，启停用 `PATCH /life-monitor` 的 `enabled`，重启用 `POST /life-monitor/restart`（带 `expected_revision`）。
- **模型名。** 导出的 schema 名不再出现模块前缀（`模块__路径__Name`）或 `___N` 去重后缀；生活事件账号模型改名 `LifeMonitorAccountView`，其余撞名的内部模型各自改名。
- **Emby 单服务器。** 地址和 API Key 只认集成总线 `EMBY_BASE_URL` / `EMBY_API_KEY`。接口为单数 `/api/media/emby/server`：`GET`、`PATCH`（`expected_revision`，首次保存为 0）、`POST /verify`、`POST /sync-items`、`POST /deletions/{job_id}/reconcile`；没有新增、删除服务器。[单一真相源设计](2026-12-04-native-media-single-source-design.md)
- **网盘账号不收凭据。** 115 只读集成总线 `CLOUD115_COOKIE`，夸克、UC、天翼只读秒传凭据库；新建只收 `provider_id`、`name`，`PATCH` 不收 `credentials`，账号返回 `credential_source`。
- **热榜。** 只保留 douban_hotlist。新增 TMDB 内置榜、每轮新建上限、已在 Emby 跳过、按 TMDB ID 拉黑和运行历史，接口在 `/admin/api/hotlist/automation`（不属于 `/api/media`）。
- **迁移。** 正向迁移 `018_single_source.sql` 删除原生 Emby Key 与网盘凭据密文，不改已发布的 001–004。

## 2026-12-03 增补合同

本节对应 schema 012。后文中的日期、端点数和样例描述保留原设计时点。读取当前挂载接口的完整请求体、状态码、枚举和响应类型，可从仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.export_media_workflows_contract --output-dir docs/contracts
```

- **绑定与目录。** `/api/media/cloud-accounts` 管理 115、夸克、UC 和天翼的绑定、核验和默认账号。绑定 ID 是目录与文件身份的一部分。目录操作先向 `/api/media/directory-actions/preview` 提交预览 Job，读取 `/{preview_job_id}` 的冻结动作，再向 `/{preview_job_id}/confirm` 提交预览版本和摘要。归属变化、内容变化及结果不明均可在 Job 或逐项回执中读取。[账号路由](../../../admin/routes_media_cloud_accounts.py) · [目录路由](../../../admin/routes_media_directory_actions.py)
- **自动任务与订阅。** `/api/media/automation-tasks` 的 `kind` 为 `auto_save` 或 `organize`，公开定义位于 `definition`，分享凭据只回报配置状态。运行入口返回 202 和 Job 回执，结果从运行历史或 Job 详情读取。`/api/media/subscriptions/{subscription_id}/refetch` 接收季及可选集号。归档清理支持 `cleanup/previews` 和 `cleanup/confirm`。预览显式选项优先，其余使用 `subscription_defaults.cleanup` 的账号或全局策略。订阅详情的 `last_saved_at` 可为空。[自动任务](../../../admin/routes_media_automations.py) · [订阅生命周期](../../../admin/routes_media_subscription_lifecycle.py)
- **播放与通知。** `/api/media/share-playback/grants` 和天翼专用 `cloud189/manifest`、`cloud189/grants` 管理分享播放授权。回收使用 `/api/media/share-playback/cleanup`。客户端消费签发的播放 URL，账号及分享凭据由服务端读取。Emby 地址和凭据来自集成设置，原生只按服务器 ID 保存核验、事件和聚合窗口等行为设置（12-04 起为单数 `/api/media/emby/server`）。[播放管理](../../../admin/routes_media_share_playback.py) · [Emby 管理](../../../admin/routes_media_emby.py)
- **管理配置与名称生成。** `/api/media/config-tools` 下载频道 v2、季集映射 v1 原始 JSON 附件，支持 JSON 请求和 multipart 文件导入；`telegram-proxy/test`、`telegram-proxy/detect` 和 `pansou/test` 检查管理员已配置的服务。`/api/media/organization` 管理分类与模板版本。`/api/media/rename-tools/preview` 仅计算名称，`generate` 将成功行登记在最近 1000 条操作历史；`DELETE /api/media/rename-tools/history` 独立清空名称历史。写入的幂等键和对象版本要求见各路由。[配置工具](../../../admin/routes_media_config_tools.py) · [分类与模板](../../../admin/routes_media_organization_settings.py) · [重命名](../../../admin/routes_media_rename_tools.py)

- **Telegram 指令任务。** `/api/media/telegram-command-tasks` 管理可调度的指令定义。读取 `/{task_id}/history` 查看运行与投递结果。发送结果未知时，通过 `/{task_id}/runs/{job_id}/resolve` 提交人工核验。[指令路由](../../../admin/routes_media_telegram_commands.py)

- **订阅默认配置与智能目录。** `GET /api/media/subscription-defaults` 增加 `cleanup`、`organization`。新建订阅的 `policy.organize` 缺省/null 表示按每次受理时适用的 TMDB 规则自动整理，true/false 显式覆盖；已受理任务冻结结果与配置版本。`cleanup.upgrade_accounts` 按账号控制低清替换；`mode=per_account` 的 `accounts` 同时控制该账号云盘/STRM 归档清理。两组账号映射都按整份替换，`{}` 清空覆盖，未列账号跟随全局值。`GET/PUT /api/media/organization/legacy-rules` 读写原表单，`GET /organization/export?format=mediahelp` 导出旧格式，默认导出为原生完整格式；旧来源失配或未知模板返回 422。保存、导入和通用配置 PATCH 统一校验模板。详见[字段与流程核查](../../evidence/2026-12-03-subscription-tmdb-audit.md)。

用户明确排除 OpenList、OpenList STRM、FN 和企业微信。本轮接口验收覆盖临时 SQLite、模拟网盘和受控 HTTP 对端。正式环境操作条件见[运行手册](../runbooks/native-media-backend.md)。

本设计记录 2026-11-28 规划的 v1 合同。2026-11-29 的工作树已从已注册路由导出 89 个路径及 99 个操作。前端可按生成合同中的参数、状态码与媒体类型接入，通过运行实例的 capabilities 和 actions 决定可用操作。任务中心的 cancel、retry 共用一个枚举路径参数。各来源的实机前置条件见验收记录。[OpenAPI](../../contracts/native-media-backend-v1.openapi.json) · [已验证示例](../../contracts/native-media-backend-v1.examples.json) · [验收记录](../../evidence/native-media-backend-acceptance.md)

本轮交付位于分支 `codex/native-media-backend` 的独立工作树。[架构设计](2026-11-28-native-media-backend-design.md) · [实施计划](../plans/2026-11-28-native-media-backend.md)

本次修订包含 [模块化、日志与旧入口融合合同](2026-11-28-media-backend-modularity-logging-integration.md)，尤其是 owner/actor、事件字段和真实通知回执。搜索部分已根据 [源码专项复核](../../research/2026-11-28-mediahelp-subscription-search-audit.md) 记录附件真实搜索行为；当前建设范围已按 [最新来源与获取策略](2026-11-28-media-search-policy-and-acquisition-design.md) 移除 NullBr，增加 re0/点115、来源管理、完整 Telegram 登录、磁力和每订阅秒传开关。

## 1. 通用合同

- 所有管理接口前缀 `/api/media`，复用 `admin.routes_base.get_admin_user` 和当前会话/权限；匿名访问保持现有 401/403 合同，不增加匿名写入口。
- 普通 JSON 复用 `ApiResponse[T]`，字段固定 `success,data,error,timestamp,trace_id`。异步操作返回 202 表示受理，不能显示为执行完成。
- 所有 ID 使用字符串；网盘目录 ID 包括合法根目录 `"0"`。时间统一 UTC ISO 8601 `Z`，大小单位 bytes；结果总数未知使用 null，不返回伪造 100%。
- 写接口要求 `Idempotency-Key`，建议 UUID。更新已有对象 body 包含整数 `expected_revision`；同 key 不同请求返回 409。DELETE 不带请求体，有版本的对象用必填查询参数 `expected_revision`；不带版本的两个例外见 12-04 增补。
- task-center 的跨引擎动作是上述版本字段的唯一例外，使用引擎返回的 `expected_version` 不透明字符串；不能把 Rapid run_no 伪装为 media Job revision。
- 管理 API 的完整 URL、密码等敏感字段输入后立即规范化和加密。GET 只输出 provider、脱敏标识、secret_configured，不返回凭据、完整带密码链接或播放 token。
- 资源列表使用 `limit`（默认 50、1~200）和不透明 `cursor`；普通列表按 created_at DESC/id DESC 稳定排序；队列、完成历史和分析分组使用各节规定的顺序，cursor 绑定过滤条件和初次读取 watermark。对象状态仍可更新；列表不是历史状态快照。
- 分页体固定 `{items:[],next_cursor:null,total:null}`；total 只有实际可准确计算时才返回整数。分析分组按稳定 group_key 排序。
- handler 声明明确 Pydantic request/response_model，禁止只返回未声明的任意 dict 让 OpenAPI 丢失类型。JSONResponse 使用现有 envelope，SSE 与播放响应除外。
- feature disabled 时 `/capabilities` 仍可查询，其余新管理端点返回 503 `MEDIA_WORKFLOWS_DISABLED`。缺依赖是具体能力 unavailable，不以空列表冒充成功。
- v1 媒体库作用域固定由服务端赋 `owner_key=library:default`；TG/Forward/Rex/admin 通过现有权限后映射同一库。actor_key/origin 单独用于操作者/入口审计，客户端不得通过 body 的 owner/actor/source_tag 获得权限。GET 不在已授权 scope 内的对象返回 404。

成功示例：

```json
{
  "success": true,
  "data": {"job_id":"job_example","state":"queued","attempt_no":1,"revision":1,"created":true},
  "error": null,
  "timestamp": "2026-11-28T08:00:00Z",
  "trace_id": "example-trace"
}
```

冲突示例：

```json
{
  "success": false,
  "data": null,
  "error": {
    "code":"REVISION_CONFLICT",
    "message":"对象已发生变化，请刷新后重试",
    "details":{"current_revision":4,"retryable":false}
  },
  "timestamp":"2026-11-28T08:00:00Z",
  "trace_id":"example-trace"
}
```

## 2. 能力、配置、目标绑定

| 方法和路径 | 请求/响应核心字段 | 状态 |
| --- | --- | --- |
| GET `/capabilities` | enabled、contract_version、subscription_backend、backend_instance_id、owner_key、features、search_sources、source_providers、target_bindings、limits；每项 feature 有 available/reason/actions | 200 |
| GET `/config` | revision、values、secret_status；仅新模块配置，不复制现有凭据 | 200 |
| PATCH `/config` | 提交 expected_revision、patch。响应包含新 revision、values、secret_status。转换旧搜索字段时可返回 warnings，每项有 source 和 code。未知配置字段返回 422。 | 200 |
| GET `/bindings` | 默认 115 绑定列表、状态、脱敏账号提示、能力；不回传 Cookie | 200 |
| POST `/bindings/verify` | `{}`；验证现有 CLOUD115_COOKIE，创建/更新同身份绑定；身份不同返回 409 并保留旧绑定 | 200 |
| GET `/directories` | binding_id、parent_id、cursor、limit；返回文件夹和可选文件 metadata | 200 |
| GET `/health` | subscription_backend、backend_instance_id、backend_ready、backend_reason、db、worker、scheduler、queue_paused、scheduler_paused、queue_revision、oldest_queued_at、stale_lease_count、pending_unknown_count、scheduler_last_tick_at、scheduler_idle_seconds、outbox；含 unavailable 原因 | 200/503 |
| PATCH `/queue` | expected_revision，paused/scheduler_paused 至少一个；分别停止新领取/新 cron 触发，正在执行和对账继续安全收尾；返回两种状态及 revision | 200 |

业务配置字段和默认值以架构文档第 10 节为准；`/config` 不修改启动 env、账号 Cookie 或密钥文件。独立模块 keyring 由部署 CLI 显式初始化，`/bindings/verify` 不创建或替换它，也不接受前端传入加密密钥。

capabilities.actions 表达实际可用动作；字段例子：`{"directory_scan":{"available":true,"reason":null},"acquisition":{"pan115_receive":{"available":true,"reason":null},"pan115_offline":{"available":true,"reason":null},"rapid":{"available":false,"reason":"RAPID_DISABLED"}}}`；三条获取路径各自报告，Rapid 不可用不能把直接115保存/磁力标不可用。单一来源未配置不会阻止已有 115 内容生成 STRM。

backend_instance_id 在 native 迁移初始化时生成并持久化，重启不变化；disabled/缺 schema 时为 null，不为返回能力而创建库。notify 能力单独报告 tracked_channels、unsupported_channels、supports_images（v1=false）及原因；Telegram 凭据缺失、仅 dummy、未支持插件不能标为真实通知可用。

## 3. 任务和任务中心

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET `/jobs` | kind、state（可逗号分隔多选）、subject_ref、origin、trace_id、limit、cursor；view=created/queue/delayed/history，原生任务按授权库过滤；view=history 另收 q（task_name 子串或 job_id）；列表项带 progress；响应带 event_cursor |
| GET `/jobs/{job_id}` | JobView，含 steps、attempts 摘要、result、actions |
| GET `/jobs/{job_id}/events` | after_event_id、limit、level、step_key、attempt_no、code、event_type；分页读取结构化脱敏事件 |
| GET `/events` | SSE；可选 job_id/subscription_id、level、code、event_type，支持 Last-Event-ID 或 after_event_id；过滤条件重连必须一致 |
| POST `/jobs/{job_id}/cancel` | expected_revision；202 返回 cancelled（未派发）或 cancel_requested/取消回执，重复取消幂等 |
| POST `/jobs/{job_id}/retry` | expected_revision；仅 failed/partial_success，202；新 attempt 保留 operation_key 与已确认步骤 |
| POST `/jobs/{job_id}/resume` | expected_revision、reason、可选 analysis_ref；仅修正过对应对象的 waiting_review，202；不用于强制确认未知云盘写入 |
| PATCH `/jobs/{job_id}/priority` | expected_revision、priority(0~100)；仅 queued/waiting_retry，200 |
| GET `/task-center` | 返回 media/rapid/dedup 三组首屏和各自 cursor、totals、warnings；不伪造一个跨库总分页 |
| GET `/task-definitions/summary` | subscription、strm_profile 各返 total/enabled，按库统计未归档定义，订阅 enabled 为 lifecycle=active、STRM 为 profile.enabled；running 另取 Job；旧 auto_transfer 未接管时返 available=false、counts=null |
| GET `/task-center/{engine}` | engine=media/rapid/dedup，独立过滤和 cursor；旧引擎不支持游标时适配成该引擎已有分页并显式给分页方式 |
| POST `/task-center/{engine}/{task_id}/cancel` | body expected_version 为该引擎返回的不透明版本串；请求交给唯一执行方；不支持的引擎动作返回 409 ACTION_NOT_SUPPORTED |
| POST `/task-center/{engine}/{task_id}/retry` | 同上；校验该引擎原生版本/状态，不在聚合层修改其任务表 |

Rapid 与去重命令保留原请求键、管理员、引擎、目标、动作及版本。原请求可跨重启取回已确认回执。复用请求键更改内容时返回 409 `IDEMPOTENCY_CONFLICT`，跨库写入结果待核实时返回 409 `OPERATION_OUTCOME_UNKNOWN`。批量订阅命令保留整个选区和顺序，重试可取回同一组逐项结果。[跨库回执](../../../tests/integration/media_workflows/test_task_center_idempotency.py) · [批量变更](../../../tests/integration/media_workflows/test_subscription_api.py)

队列 view=queue 仅返回本次可领取且到期的项，使用领取查询同一资格条件，按 priority DESC、created_at ASC、job_id ASC；view=delayed 按 available_at ASC、job_id ASC；view=history 仅终态，按 finished_at DESC、job_id DESC。cursor 绑定 view、筛选和初次读的基准时刻，queue_position 为当时观察值，并发变化后刷新。JobView 含 started_at、finished_at、active_duration_ms、wall_duration_ms、timeout_seconds；运行中 finished_at=null。wall_duration_ms 从 created_at 算到 finished_at 或查询时间，等待时间计入墙钟时长，仅实际占槽时间计入业务时限。queued 取消在无派发事实时可直接 cancelled，running 发取消请求后等待核验。

JobView 必需字段：

```json
{
  "job_id":"job_example",
  "kind":"strm.generate",
  "subject_ref":"profile_example",
  "state":"running",
  "attempt_no":1,
  "revision":3,
  "priority":50,
  "parent_job_id":null,
  "context":{"owner_key":"library:default","actor_key":"admin:example","origin":"admin_api","request_id":"request_example","trace_id":"trace_example","backend_instance_id":"native:example"},
  "progress":{"phase":"write","processed":10,"total":20,"unit":"files"},
  "steps":[{"key":"write","state":"running","processed":10,"total":20,"error":null}],
  "effects":{"verified_files":20,"committed_artifacts":10,"unknown_operations":0},
  "actions":{"cancel":true,"retry":false,"resume":false,"reprioritize":false},
  "result":null,
  "error":null,
  "created_at":"2026-11-28T08:00:00Z",
  "updated_at":"2026-11-28T08:01:00Z",
  "started_at":"2026-11-28T08:00:10Z","finished_at":null,
  "active_duration_ms":50000,"wall_duration_ms":60000,"timeout_seconds":10800
}
```

任务状态完整枚举与含义以设计第 5 节为准。`waiting_external` 表示等待转存子任务，释放当前执行槽；`reconciling` 表示写入结果尚待核实；`partial_success` 必须展示已完成项及失败项；取消不会自动删掉已保存的文件。JobView 对启用收尾的任务增加 postprocess，分别列 emby_refresh/notify 的 pending/dispatching/sent/partial_success/unknown/failed/skipped 状态、event_id、counts、actions；媒体交付状态与通知状态分开展示，不因通知失败显示“媒体未保存”。Emby sent 表示刷新请求确认，仍非实际入库。task-center item 额外包含 engine、version、native_state、actions；跨引擎动作使用 expected_version，原生 `/jobs` 仍使用 expected_revision。

任务列表和详情都返回 `effects` 的三个非负整数。订阅按满足本轮选集的物理文件计 `verified_files`，同一文件包含多集只计一次。STRM 的 `committed_artifacts` 包含已核对并复用的产物。运行中按最近持久化的检查点和回执显示绝对数，重试沿用此前证据，后续核验可更新计数。`unknown_operations` 统计本任务仍为 `dispatched` 或 `unknown` 的操作。[文件计数合同](../../../tests/contract/test_native_media_api_contract.py)

待审任务有未决写入时，取消返回 `cancel_requested`。原账号仍无法核验时，任务回到 `waiting_review`。补齐证据后，按最新 revision 和 `actions.cancel` 使用新的幂等键再请求取消，执行器只对账。历史 `cancelled` 任务若仍有未决回执，等同订阅当前活动任务收尾后也可用这个入口复核。[取消与历史回执](../../../tests/unit/media_workflows/test_job_recovery.py)

任务列表和详情都返回 `postprocess.emby_refresh[]` 及 `postprocess.notify[]`。每条回执包含 `event_id`、`revision`、`state`、分段计数 `counts` 和 `actions.retry`，与同一投递详情一致。数组为空表示该任务尚无对应回执。同类回执按来源事件顺序排列。前端用回执的 revision 调用投递重试接口。[任务与收尾示例](../../contracts/native-media-backend-v1.examples.json)

SSE 使用数据库递增事件 ID，提交事务后发布；更新数据包括对象 revision，客户端只接受更大的版本：

```text
id: 42
event: job.updated
data: {"event_id":42,"event_type":"job.updated","level":"INFO","owner_key":"library:default","actor_key":"admin:example","origin":"admin_api","request_id":"request_example","trace_id":"trace_example","backend_instance_id":"native:example","job_id":"job_example","subscription_id":null,"attempt_no":1,"step_key":"scan","operation_key":null,"code":null,"created_at":"2026-11-28T08:01:00Z","payload":{"revision":3,"state":"running","message":"目录扫描进行中","progress":{"phase":"scan","processed":320,"total":null,"unit":"files"}}}

```

事件类型固定为 `job.created,job.updated,job.finished,subscription.updated,analysis.updated,strm.changed,queue.updated,operation.updated,delivery.updated,log.recorded`；15 秒无事件发送注释 `: keepalive`。事件保留默认 7 天；不带 cursor 的首连从当前末尾开始；恢复 cursor 早于保留边界时，在握手阶段返回 409 `EVENT_CURSOR_EXPIRED`，前端重新 GET 列表，用列表返回的 event_cursor 再连接。不支持 EventSource 时可每 2 秒轮询活动任务，终态停止。会话失效/断开终止流，不把数据库错误当成功心跳无限掩盖。

EventView 必含 `event_id,event_type,level,owner_key,actor_key,origin,request_id,trace_id,backend_instance_id,created_at,payload`，可空字段 `job_id,subscription_id,attempt_no,step_key,operation_key,code`。对象 revision 放事件 payload；log.recorded 没有对象更新时不伪造 revision。payload 仅白名单的 message/counts/duration_ms/retryable/remedy 及该事件类型的结果字段。level 为 INFO/WARNING/ERROR；事件按 ID 递增，前端显示结构化消息，不解析磁盘日志文本。

### 3.1 投递状态与安全重试

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET `/deliveries` | job_id、subscription_id、state、kind、cursor、limit；仅已授权 scope 的原生 outbox |
| GET `/deliveries/{event_id}` | revision、source_event_id、job_id、subscription_id、kind、state、attempt_count、channels/parts、counts、error、actions；不返回通知 token、密文或原始请求 |
| POST `/deliveries/{event_id}/retry` | expected_revision；仅 failed/partial_success 中明确 rejected_before_send 且 retryable 的未发送项，202 返回 event_id/revision/state；成功分段不重发 |

上述 retry 同样要求 Idempotency-Key。未知结果返回 409 DELIVERY_OUTCOME_UNKNOWN；v1 不提供强制重发 unknown 或人工修改 sent。pending 可能包含部分已发项和待退避项，UI 按 counts/parts 展示。skipped（dry-run/dummy）必须标“未实际发送”。首期 tracked Telegram 使用文本/HTML 分段；图片和其他插件不宣称支持。服务端实际发送响应及 message_id 才是 sent 证据，入 Worker/聚合器不是 accepted/sent。

订阅选择 `policy.postprocess.notify=true` 后，创建、修改、暂停、恢复及归档会生成管理通知。该投递带有 `subscription_id`，`job_id` 为 `null`，可在投递列表读取。同一次幂等变更复用原回执。媒体交付仍按产生交付事件的 Job 查询。[管理通知 HTTP 回归](../../../tests/integration/media_workflows/test_deliveries_api.py)

## 4. 扫描与目录分析

| 方法和路径 | 输入/行为 |
| --- | --- |
| POST `/scans` | binding_id、root_id、recursive=true；创建 scan Job，202 |
| GET `/snapshots/{snapshot_id}` | 状态、文件/目录数、failed_directories、完整性、revision、scope(root_id/recursive/filters/rules_version) |
| GET `/snapshots/{snapshot_id}/files` | cursor、limit、is_dir、extension；分页 metadata，返回扫描时快照 |
| POST `/analyses` | snapshot_id、mode(raw/tmdb)；只接受 complete 快照，202 |
| GET `/analyses/{analysis_id}` | state、revision、summary、job_id；计数包含 recognized/review/ignored、unique_episodes、version_files、total_bytes、quality_distributions 和 confirmed_revision |
| GET `/analyses/{analysis_id}/groups` | title、tmdb_id、year、media_type、decision、organization_state、cursor、limit；返回 canonical 作品、季、版本数、来源目录 |
| GET `/analyses/{analysis_id}/files` | 共用 groups 的谓词，另可指定 group_key；含稳定 match_id、证据、版本、最近已执行整理的状态及目标引用 |
| PATCH `/analyses/{analysis_id}/matches/{match_id}` | expected_revision、media_type、tmdb_id、episodes、decision(manual/review/ignored)；expected_revision 为 match 版本，更新并增加 analysis revision，200 |
| PATCH `/analyses/{analysis_id}/matches` | expected_revision 为 analysis 版本，selection、decision、媒体身份及按 match_id 的 episode_map；在本版本的冻结集合内执行，返回逐文件变更和新版本 |
| POST `/analyses/{analysis_id}/confirm` | expected_revision；确认该版的已解决文件和身份清单，返回 analysis_id、confirmed_revision；有待审文件不授予其自动生成权限 |
| GET `/catalog/search` | query、media_type、year；直接使用本项目 TMDB gateway |
| GET `/catalog/{media_type}/{tmdb_id}` | 影片详情；TV 可包含季列表，季集明细通过 season 参数获取 |
| POST `/organization-plans` | analysis_id、analysis_revision、selection、target_root_id、operation_mode(none/move/copy)、rename、naming、可选 task_timeout_seconds；202 返回建计划 Job |
| GET `/plans/{plan_id}` | kind、state、revision、digest、expires_at、summary、conflicts |
| GET `/plans/{plan_id}/actions` | 分页展示 kind、before/after、state、error。copy/receive 核验独立目标；relocate_strm 展示旧新位置；adopt_strm 展示接管或回滚方向、依据和摘要；默认 50 |
| POST `/plans/{plan_id}/execute` | expected_revision、digest；仅 ready 且无冲突，202 |
| POST `/share-analyses` | provider=pan115、url、可选 password/root_entry_key、mode(raw/tmdb)；只读 share.analyze，返回 202 JobReceipt，analysis_id 等于 job_id |
| GET `/share-analyses/{analysis_id}` | revision、mode、complete、truncated、summary、job_id；从 /jobs?kind=share.analyze 找回 |
| GET `/share-analyses/{analysis_id}/groups`、`/share-analyses/{analysis_id}/files` | 共用适用的标题、类型、年份、TMDB、group_key 过滤和 cursor；文件返回不透明 entry_key |
| POST `/share-analyses/{analysis_id}/receive-plans` | expected_revision、selection、binding_id、target_root_id；202 生成 share_receive 计划，逐文件预览，使用通用 plans/execute 确认 |

scan Job.result 返回 snapshot_id，analysis Job.result 返回 analysis_id，plan Job.result 返回 plan_id；异步创建响应始终是 JobReceipt，不承诺对象结果提前存在。

单文件 PATCH 以 match revision 校验。组内/批量 PATCH 以 analysis revision 校验并冻结选择，清除用 decision=review、tmdb_id=null、episodes=[]，保留原始证据，既有确认和旧计划失效。转 movie 要求空 episodes，转 tv 需明确合法季集及对应类型的 TMDB。提交后重新 GET 文件、季分组与统计核对修改。全局自动季集映射导入沿用 EPISODE_MAPPING_REQUIRES_REVIEW。

管理员通过 `PATCH /api/media/config` 的 `patch.subscription_defaults.quality` 设置分辨率下限、排除词、HDR 和视频编码偏好。新订阅创建时继承这些字段，可显式覆盖。目录分析在创建任务时冻结当前配置，任务重试使用原版本。此前缺少该字段的快照使用空策略。目录的 `policy_revision` 引用配置版本，订阅候选的同名字段引用订阅版本。

分析 files 的 evidence 与搜索候选结果可返回脱敏 quality_decision（allowed、reason_codes、rank_components、policy_revision）；服务端由共享纯质量函数生成，前端不自行推导评分或交付状态。 已持久化的 `excluded_keywords` 若为完整分辨率、HDR 或编码标签，按对应分量精确核对。`4K` 与 `2160p`、`x264` 与 `AVC` 等价，`HDR10` 与 `HDR10+` 可分别排除。其他标题词继续按子串匹配。返回的 `rank_components` 含 `resolution`、`hdr`、`video_codec`、`release_source`、`audio_codec`。缺失或无法评级的分量为 null。同准入结果、获取方式和搜索来源顺序下，先按 HDR、编码偏好和分辨率，再按片源、音频和稳定候选 ID 排序。媒体识别置信度独立返回。

分析纠正示例：

```json
{
  "expected_revision":2,
  "media_type":"tv",
  "tmdb_id":1396,
  "episodes":[{"season":0,"episode":1}],
  "decision":"manual"
}
```

自有盘 selection 三选一：`{"match_ids":["m1"]}`、`{"group_keys":["g1"]}`、`{"filter":{"year":2025,"organization_state":"pending"}}`。筛选方式显式传 filter，使用同一版本和列表谓词。分享使用 entry_keys、group_keys 或 filter，键限本次分享清单。服务端在一个本地事务冻结去重后的叶子身份、筛选摘要和版本；变更版本返回 PLAN_STALE。空显式数组或超过 5000 个叶子返回 422 并要求缩小范围，绝不截断执行。旧草案 selected_match_ids 等同 match_ids；旧 move 布尔映射 move/none；与新字段冲突则 422。

目录整理 naming 指定已保存的分类规则及模板版本，依次渲染分类目录、作品目录、季目录和文件名。管理配置 PATCH 维护有序规则（rule_id、priority、类型/genre/地区/语言/年份/关键词条件及各层模板）。预览含 rule_id、before/after 和目标相对路径，执行核对源与目标。copy 保源，回执给独立 target_file_id。organization_state=pending/confirmed/partial/failed/unknown 从本文件的整理动作及核验事实计算；只建预览不标 confirmed。

分享清单按目录和分页有界读取，保留 durable 游标；达到扫描预算则 complete=false、truncated=true，提示缩小到显式分享子目录或恢复未读分页。只保存脱敏来源引用、源内身份和分页检查点；raw 保留目录结构且不做 TMDB 归类。分页未完整、身份冲突、源已变化或未选文件不进入接收执行。确认时再核验选中叶子，先经 T11 登记目标 file_id 才可走自有盘整理/STRM。一次性接收不创建订阅。

## 5. STRM profile、生成和播放

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET/POST `/strm-profiles` | 列表/创建，创建 201 |
| GET/PATCH `/strm-profiles/{profile_id}` | 查询/带 expected_revision 修改，200 |
| DELETE `/strm-profiles/{profile_id}` | 必填查询参数 expected_revision；禁用/归档 profile；有活动任务 409，不删除 STRM 或云盘文件 |
| POST `/strm-profiles/{profile_id}/preview` | snapshot_id、可选 analysis_ref；organized 取显式或 profile 已固定的确认版本；202 只读计划 |
| POST `/strm-profiles/{profile_id}/runs` | mode(full/incremental/repair)、snapshot_id 或 file_refs、expected_revision、可选 analysis_ref；202，Job 中记录最终引用与范围 |
| GET `/artifacts` | profile_id、state、cursor、limit；不返回 token/CDN URL |
| GET `/artifacts/{artifact_id}` | 文件关联、路径、content_hash、state、playback configured/revoked 状态 |
| POST `/artifacts/{artifact_id}/playback-grants/rotate` | expected_revision；撤销旧 grant，并创建重写受管 STRM 的任务，202；重写失败保持可修复状态 |
| POST `/strm-profiles/{profile_id}/cleanup-preview` | snapshot_id；核对缺失并生成只清理受管本地 STRM 的计划，202 |
| GET/HEAD `/media/play/{artifact_id}` | 位于管理前缀外；grant/token 专用读取授权；302 或 200/206/416 媒体响应 |

profile 创建完整示例：

```json
{
  "name":"115电视剧",
  "binding_id":"binding_example",
  "cloud_root_id":"123456",
  "output_root":"/media/strm/series",
  "mode":"raw",
  "base_url":"https://sub.example.test",
  "play_mode":"auto",
  "extensions":[".mkv",".mp4",".m2ts"],
  "min_file_size_bytes":0,
  "analysis_ref":null,
  "filename_template":"{title}.S{season:02d}E{episode:02d}",
  "schedule":{"enabled":false,"cron":"0 */6 * * *","timezone":"Asia/Shanghai"}
}
```

raw 模式保留相对目录及 basename，仅替换扩展名；organized 模式读取已确认分析和模板。同 basename 的不同源文件先报 PATH_CONFLICT，不静默覆盖。profile mode=raw 时 template 不参与输出，但保存前仍校验语法。

profile 归档写入 archived_at 并停用，已有产物归属保留。profile 可设 min_file_size_bytes、task_timeout_seconds、postprocess.emby_refresh/notify。GET 暴露 last_job_id、last_run_at、last_outcome、next_run_at（暂停/无定时为 null）。同一导入任务拆出的多个 profile 按启用映射的最深根分工，深度相同且不唯一则等待处理。独立执行真实改变产物产生 strm.changed，启用的刷新/通知各一条，空跑零条；子任务由订阅交付统一出具回执。

organized 的 analysis_ref 形如 `{"analysis_id":"a1","revision":4}`，版本必须已确认且覆盖本批实际目标。手工、cron、增量同验绑定、根、文件及证据；若新快照与已确认文件的身份和命名证据逐一相同可沿用。文件新增、证据变化或确认失效则受理的 Job 进入 waiting_review，预览返回 ANALYSIS_REVIEW_REQUIRED。重新确认后通过 /jobs/{job_id}/resume 提交 reason、expected_revision 和新的 analysis_ref；恢复时再次核验，历史版本保留在步骤事件中。raw 不使用分析引用。

已有 artifact 后，不允许 PATCH binding/cloud_root/output_root/mode/template，返回 409 PROFILE_REQUIRES_NEW；新建 profile 后重新预览。name、schedule、extensions、min_file_size_bytes、analysis_ref、task_timeout_seconds、postprocess、base_url、play_mode 可按 revision 更新；修改 base_url 后需 repair 才重写旧文件。禁用 profile 仅停止生成，不删除产物或自动撤销 grant。

导入接管的 artifact 固定原相对路径和命名来源，repair 保留原文件名。生成参数规则：full 必须指定 complete snapshot，binding/root/recursive/filters 必须覆盖 profile 范围；incremental 必须有非空 verified file_refs 且证明属于该 cloud_root；repair 按已有 artifact 检查，只修复归属明确的产物。首次全量可先调用 `/scans`，待结果再 runs。preview 不执行写入；runs 表示管理员已授权执行保存的配置。范围不匹配返回 409 SCAN_SCOPE_MISMATCH。

播放响应不经过 JSON envelope；错误使用小 JSON `{code,message,trace_id}`，不带内部文件路径或凭据。token 缺失/错误/撤销统一 403，artifact 不存在 404，账号/上游故障 503，非法 Range 416；所有响应设置 `Cache-Control: private,no-store` 和 `Referrer-Policy: no-referrer`，代理不转发入站 Referer 或含 grant 的 URL。HEAD 返回与 GET 对应头但无 body。前端通过受管 STRM 和状态理解播放能力，不提供“返回真实 CDN URL”的管理接口。

## 6. 订阅

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET `/subscription-defaults` | revision、target、policy、schedule。target 为 null 或含 binding_id 与 root_id 的对象。policy 返回当前完整策略，schedule 包含 enabled、cron 和 timezone。 |
| GET/POST `/subscriptions` | 按 title/lifecycle/media_type/binding_id 筛选；创建 201，带 subscription 和可选 initial_job |
| GET/PATCH `/subscriptions/{subscription_id}` | 详情/带 expected_revision 修改；active Job 保持旧快照，新配置下一轮生效 |
| DELETE `/subscriptions/{subscription_id}` | 必填查询参数 expected_revision；归档；有活动 Job 时 409，先取消并收尾；不删文件 |
| POST `/subscriptions/{subscription_id}/run` | expected_revision；202；已有活动轮次返回其回执，不再提交一轮 |
| POST `/subscriptions/{subscription_id}/pause` | expected_revision；停止未来调度；当前 Job 继续；200 |
| POST `/subscriptions/{subscription_id}/resume` | expected_revision；恢复未来调度；200；不隐式启动一次手工运行 |
| GET `/subscriptions/{subscription_id}/items` | season、acquisition_state、cursor、limit；逐集保存与 STRM 状态 |
| POST `/subscriptions/{subscription_id}/sources` | expected_revision、url、password；规范化、加密和去重；200；不自动执行 |
| GET `/subscriptions/{subscription_id}/sources` | source_id、enabled、masked_ref、revision、validation_state、checked_at、next_check_at；无明文 |
| PATCH / DELETE `/subscriptions/{subscription_id}/sources/{source_id}` | expected_revision 采用订阅版本；替换链接/密码、停用或移除引用，返回新订阅版本；DELETE 使用查询参数 |
| POST `/subscriptions/{subscription_id}/sources/{source_id}/revalidate` | 传入 expected_revision，202 返回指定链接的 subscription.search 任务（mode=source_recheck）。可读分享完整列举后为空时，来源为 valid，reason 为 SHARE_EMPTY。预览和正式运行的候选记录为 rejected，原因相同。 |
| POST `/subscriptions/batch-runs` | scope=all_active；202 返回 subscription.batch_run 的 job_id，逐项结果可在重启后查询 |
| GET `/subscriptions/batch-runs/{batch_id}/items` | 下一页 cursor；subscription_id、observed_revision、status(created/reused/skipped/failed)、child_job_id、reason |
| POST `/subscriptions/{subscription_id}/search` | expected_revision；使用订阅和当前配置快照创建 subscription.search，202；不转存；结果由 /search-results/{job_id} 读取 |

创建示例：

```json
{
  "media_type":"tv",
  "tmdb_id":1396,
  "title":"Breaking Bad",
  "target":{"binding_id":"binding_example","root_id":"123456"},
  "selection":{"mode":"explicit","seasons":[1],"include_specials":false,"episode_ranges":{"1":{"min_episode":3,"max_episode":6,"exclude_episodes":[5]}}},
  "policy":{
    "quality":{"min_resolution":"1080p","excluded_keywords":["预告","花絮"]},
    "file_filter":{"extensions":[".mkv",".mp4"],"min_bytes":104857600,"max_bytes":null},
    "space_guard":{"enabled":false,"min_free_bytes":0},
    "enable_rapid":false,
    "source_providers":null,
    "search_sources":null,
    "search_keywords":["绝命毒师","Breaking Bad"],
    "organize":null,
    "generate_strm":true,
    "continue_ongoing":true,
    "pause_when_complete":true
  },
  "strm_profile_id":"profile_example",
  "schedule":{"enabled":true,"cron":"0 */6 * * *","timezone":"Asia/Shanghai"},
  "run_immediately":false
}
```

movie selection 固定 all/空 seasons/include_specials=false；TV explicit seasons 非空，0 合法。generate_strm=true 必须配置匹配 binding 的 profile。重复媒体、目标、owner、variant 返回 409 SUBSCRIPTION_EXISTS；Idempotency-Key 重放则返回原创建响应。owner 是服务端共享库作用域；旧入口 ensure 可复用并按规则合并季集，canonical POST 仍返回明确重复冲突，不暗中替换现有选季。

custom_name 导入可编辑的 display_name，canonical title 保留用于匹配；列表可按任一名称检索。SubscriptionView 额外字段：`owner_key,created_by,created_origin,revision,lifecycle,completion,latest_job_id,next_run_at,progress{wanted,verified,strm_committed,unknown},last_outcome`。last_outcome 包括 no_update/search_incomplete；不是 Job state。未知总集数 wanted 为 null。

TV 的 episode_ranges 按季键（含 "0"）索引，min_episode/max_episode 可省略表示无对应边界，端点含在内，exclude_episodes 优先；缺规则的所选季沿用整季。拒绝 season 不在显式选季、非整数、倒置区间和 movie 的非空范围。库存分母、候选文件、磁力输出、完成判定共用同一选集。跨界物理文件留待审；已在自有盘的文件只可为允许且合格的集记账。

policy.file_filter 的 extensions=null 继承有效视频后缀；min_bytes/max_bytes 可空，含边界，大小未知但设了大小门槛时待核验。policy.space_guard 在启用、可运行创建/提交及获取首次写入前检查绑定盘剩余字节，等于阈值通过；失败区分 TARGET_SPACE_LOW/UNKNOWN。policy.quality 的硬条件同样作用于 variant 的库存满足性，偏好只排序。返回已有文件、满足本版本及未知原因；不同画质可共存。

自选链接按 source_id 保存稳定引用，更新凭据生成新 secret_ref，核验缓存绑定来源版本，返回 valid/invalid/transient/unchecked 和复查时间，管理员可强制重验；在途任务保留原快照，已撤销凭据立即停止新访问。batch-runs 受理时固定授权范围中的 active 身份/版本，后续被暂停的记录 skipped；原已暂停不入清单。部分拒绝列 failed，重复同批重放已受理回执。批量暂停/恢复/归档仅处理客户端明确勾选的 ID，各用单项接口及自己的 expected_revision 和幂等键。

兼容导入：旧 min_file_size_gb/max_file_size_gb/min_free_space_gb 按已核实来源单位换算（GiB=2³⁰ bytes；下限向上取整，上限向下取整），不明单位留待确认。旧 video_extensions 大小写归一并保留明确选择。quality_priority 的分辨率/HDR/编码顺序映到偏好，顶层 `exclude_resolution`、`exclude_hdr`、`exclude_video_codec` 及其别名 `exclude_resolutions`、`exclude_hdr_types`、`exclude_codecs` 中的已知值按所属分量映到硬排除。未知值和填错分量的值在逐字段报告中标记 `LEGACY_QUALITY_EXCLUSION_REQUIRES_REVIEW`。search.validation.max_attempted、max_valid_discovered、interval_seconds 分别限制尝试总数、非自选有效数及请求间隔；手工来源仍服从总预算与文件政策。截断不得报告无更新。

### 6.1 搜索来源与每订阅获取策略

创建订阅前用 `/catalog/search` 搜 TMDB，选定媒体后才找资源。TG 的 `/search` 只展示 TMDB 结果，`/s` 在单命中或选择确认后提交订阅。正式资源来源 ID 为 tg_public、tg_private、pansou、re0、dian115、crawler、manual。

保存默认值时，把搜索字段放在 `PATCH /config` 的 `patch.subscription_defaults`。Forward、Rex 和默认值配置都接受旧逗号字符串。按输入顺序去重，`tg` 按已配置且可用的频道展开，`hdhive` 归一为 `re0`。移除 `nullbr` 返回 `SOURCE_REMOVED`，缺少频道或私密会话返回 `SEARCH_CHANNEL_UNAVAILABLE`，未知项返回 `SEARCH_SOURCE_UNSUPPORTED` 及原输入序号，例如 `#4`。默认目录经 115 核验后持久化，保存时须同时提交绑定和目录 ID。[配置回归](../../../tests/integration/media_workflows/test_system_api.py) · [表单示例](../../contracts/native-media-backend-v1.examples.json)

全局 `search.sources` 有序数组 `{id,enabled}` 由 `/config` PATCH 整体替换；移动数组项就是排序，false 是停用，删除项是移除，重新添加是恢复，均要求 expected_revision/Idempotency-Key。不能自动补齐缺失项或变成无序集合。凭据/历史不随移除删除；若要撤销凭据调用专用接口。

订阅 `policy.search_sources=null` 继承全局有效顺序，显式数组覆盖顺序和子集，`[]` 表示不搜索；active/run 无可用来源报 SEARCH_NOT_CONFIGURED，paused 草稿可保存并返回 warnings。全局停用/移除优先，订阅不能重新开启；返回 effective_sources 和 excluded_sources 说明。Job 保存受理时的来源/策略快照，普通修改下轮生效。

`policy.enable_rapid` 默认 false，关闭时只接受 pan115 分享和 magnet；开启后允许已支持的其他网盘走 Rapid。`policy.source_providers=null` 自动按能力生成，数组进一步限制分享网盘；magnet 不通过 provider 数组表达。开关不影响 115 分享/磁力的直接路径，manual 同样执行策略。新媒体 Rapid 子任务 allow_ordinary_upload=false，秒传未命中不悄悄普通上传。全局 subscription-defaults 的同名值只用于新建默认，不暗中批改现存订阅。

`search_keywords` 为有序数组（最多 5 项，每项 1～100 字），空数组由元数据生成；来源预算不会因前源一个原始命中而提前结束。查询按来源顺序，候选先过质量/媒体门槛，再优先 115 分享→磁力→跨盘秒传，同路径按来源顺序和质量偏好选择。

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET `/search/sources` | 所有注册来源的 id、in_plan、enabled、order、available、reason、resource_kinds、supports_keywords/tmdb_id/pagination、credentials_required、unlock_ready、actions。点115/re0 还返回有效 access_mode 和普通入口 user_entry_url。网页可用性表示本机能够发起查询，站点实际响应记录于任务结果 |
| POST `/search/credentials/{source_id}` | expected_revision=配置版本、secret；支持 dian115/re0/tg_private；tg_private 的 secret 是 api_hash/可选 proxy_auth{username,password} 的字段更新，未提供字段保留；服务端解密合并后写新引用，不回显旧值。re0 的 secret 为应用 app_secret，与 client_id/redirect_uri 绑定；用户 OAuth 走6.4节，不收旧网页登录 Cookie/密码代替。按协议校验 secret 类型；200 返回新版本和 configured，不回显输入 |
| POST `/search/credentials/{source_id}/revoke` | expected_revision、secret_ref；核验引用归属并标失效，解除匹配的当前引用，200；不误删新凭据，活动任务立即感知撤销 |
| GET `/search-results/{job_id}` | complete、job_state、search_status、selection_status、effective_sources、policy_revision、enable_rapid、source_outcomes、counts、truncated、expires_at。普通来源回执带本次搜索的 user_entry_url 和适用的 error_code、retry_at，失败任务也返回已知证据 |
| GET `/search-results/{job_id}/candidates` | decision、resource_kind、cursor、limit；返回 candidate_id、resource_kind=share/magnet/unknown、provider_id（magnet=null）、acquisition_mode、source_hint、provenance、媒体/季集/质量、access_state、decision/reason_code、estimated_unlock_cost、secret_configured |

候选 access_state=ready/locked/unsupported；decision=accepted/rejected/review/unavailable。磁力 accepted 表示可提交云下载，verification_stage=post_download，不虚构完整文件清单；分享文件的 verification_stage=pre_transfer。最终 verified 必须有自己 115 的 file_id。locked 候选在 preview 只展示，不能扣积分解锁或提交云下载。

SourceOutcome 的 status=success/partial/failed/not_configured/unsupported/skipped；skipped 搭配 SOURCE_DISABLED/SOURCE_REMOVED/POLICY_FILTERED 等原因。aggregate search_status=success/partial/failed/not_configured/unsupported；有效配置策略主动排除的源不算失败，原本请求却不可用/超时的源要保留诊断，不能静默吞掉。selection_status=pending/complete/partial/failed；两层完整且零合格候选才 no_update。

结果分页仅对冻结后的终态快照开放；处理中候选页返回 409 SEARCH_RESULT_NOT_READY。游标绑定 Job/终态 revision/过滤条件。GET 不返回磁力全文、tracker/passkey、密码 URL、密文或 session；已清理/不可见对象为 404。

配置示例：

```json
{
  "expected_revision": 4,
  "patch": {
    "search": {
      "sources": [
        {"id":"tg_public","enabled":true},
        {"id":"dian115","enabled":true},
        {"id":"re0","enabled":false},
        {"id":"pansou","enabled":true},
        {"id":"tg_private","enabled":false},
        {"id":"crawler","enabled":true},
        {"id":"manual","enabled":true}
      ],
      "max_keywords":5,
      "max_pages":3,
      "budget_seconds":120,
      "tg":{"base_url":"https://t.me/s","channel_concurrency":3,"channels":[{"channel_id":"example_channel","name":"示例频道","access":"public","cloud_tags":["pan115"],"enabled":true,"priority":10}]},
      "dian115":{"access_mode":"web","base_url":"https://m.dian115.com","unlock":{"enabled":false,"max_points_per_run":0,"max_unlocks_per_run":0}},
      "re0":{"access_mode":"web","base_url":"https://re0.me"},
      "pansou":{"base_url":"http://pansou:8888","src":"all","plugins":[],"channels":[],"refresh":false}
    }
  }
}
```

两站的 `access_mode` 接受 `auto`、`web`、`telegram_bot`、`api`。普通来源使用关键词，返回 `open_website` 或 `manage_telegram_session`、已配置时的 `open_bot` 动作。Bot 模式依赖当前 Telegram 用户会话，re0 默认用户名为 `HDHiveBot`，点115 需要经核实的 `bot_username`。普通入口的 `unlock_ready` 为 false。任务冻结模式和身份，账号更换后在回执中报告 `SESSION_IDENTITY_CHANGED`。[运行手册](../runbooks/native-media-backend.md)

TG 频道继续由 /config 管理（增删、enabled、priority、access），不另建配置中心。dian115 的 API Key/合法 SDK 绑定和 Telegram API Hash 经专用凭据服务保存；普通 config 只返回引用与状态。密钥不存在明确 MEDIA_KEY_MISSING，不隐式创建。re0 即 HDHive：已有模块与公开 OpenAPI 客户端为接入依据，缺配置/缺用户授权/新域名合同未验分别返回 not_configured/SEARCH_AUTH_REQUIRED/SEARCH_PROTOCOL_UNVERIFIED，不把任何占位接口算通过。

点115 的 api 模式调用正式 list-shares，获取链接可能涉及 unlock/积分，解锁由 operation receipt 和显式预算控制。订阅 run 允许的自动解锁依据已保存的 unlock 配置；默认额度 0，不发生扣分。未知费用、超额、验证要求转 waiting_review；POST search 预览永远不解锁。SDK 文件只通过受审部署安装，管理 API 不执行上传的任意脚本或插件。

### 6.2 Telegram 账号登录、扫码和频道访问

T12G 必须交付以下后端流程，前端只展示二维码、收集输入和查询状态。API ID/API Hash/代理（search.tg_private.proxy）配置→二维码或手机号登录→2FA→加密 session→频道访问验证→私密搜索；账号身份与 Bot Token 分离。当前实现前的能力如实 unsupported，不把已有机器人当用户账号会话。

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET `/search/telegram/session` | state、masked_identity、session_revision、reason、retry_at、login_methods；不返回会话/完整手机号 |
| POST `/search/telegram/qr-login` | 传入 expected_revision=session_revision。202 返回 challenge_id、revision、state、expires_at。pending_scan 时还返回 qr_code（可直接显示的 PNG data URI）和 qr_uri。替换 ready 会话需传 replace=true，新会话验证成功后生效。 |
| GET `/search/telegram/challenges/{challenge_id}` | 200 返回 revision、method、state、expires_at、reason。pending_scan 的 expires_at 来自 Telegram。扫码进入 password_required 后，expires_at 改为该密码步骤的五分钟截止时间，输错后保持原截止时间。 |
| POST `/search/telegram/challenges/{challenge_id}/cancel` | expected_revision=challenge revision；200；停止后台等待，后来的扫码不能复活已取消挑战 |
| POST `/search/telegram/challenges/{challenge_id}/password` | expected_revision、password JSON body；200 返回最新状态；不写 query/日志/长期回执 |
| POST `/search/telegram/login` | expected_revision=session_revision、phone、可选 replace；202 返回 challenge_id/revision/state=code_required/expires_at；只显式调用才发验证码 |
| POST `/search/telegram/confirm` | expected_revision=challenge revision、challenge_id、code；200 返回 succeeded/password_required 与新 revision；2FA 统一走 password 接口 |
| POST `/search/telegram/logout` | expected_revision=session_revision；200 返回本地停用及 remote_logout_state；远端超时明确 unknown，不假称已经撤销 |
| GET `/search/telegram/channels` | cursor、limit；列出当前账号已可访问频道，不自动加入 |
| GET `/search/telegram/channel-access` | channel_id；accessible、reason、session_revision；不得把无权限解释为频道不存在 |

只有本地管理员可管理账号，普通 TG/Forward/Rex 权限不等于账号管理权限。私密搜索固定 session generation，替换账号后旧任务报告 SESSION_IDENTITY_CHANGED，不能静默用新账号恢复。challenge 与 session 各有 revision，独立于全局 config；actor/method/generation 绑定、幂等、最多 5 次错误确认。QR 到期以 Telegram 给的 expires 为准，手机号 challenge 本地最多 5 分钟；刷新为新挑战，旧挑战失效。并发登录按账号槽互斥，ready 会话持续加密保存，未完成 challenge 遇重启标 expired/restart_required。

qr_uri 只给发起 challenge 的管理员，Cache-Control:no-store；该路径使用专用幂等投影，只持久 challenge 引用和请求 HMAC，尚有效 token 可从短期密文重取，长期 response_json 不保存二维码/验证码/密码；过期幂等重放返回已过期状态，不能返回假有效二维码。2FA/code 用后丢弃；phone_code_hash/待授权 StringSession 短期加密，已登录 session 用 purpose=telegram_user_session，不能出现在普通 API。主动登出先停用本地 session，远端未知保留对账材料。依据源码/官方文档的完整流程见专项修订第 5 节。

### 6.3 磁力输入、任务回执与完成

`POST /subscriptions/{id}/sources` 扩展接收 resource_kind=share/magnet（可由服务端识别）及 url；磁力校验 BTIH，按 infohash 去重，与密码 URL 一样加密保存。开启秒传也不把磁力交 Rapid。列表只返脱敏摘要和可用状态。

媒体 Job.kind 新增 `acquisition.offline`，任务中心仍归 media 引擎；共用下载 parent_job_id=null，订阅以 dependency_job_ids 关联，避免级联取消；结果包含 infohash 摘要、remote_state、output_state、verified_file_count、unmatched_file_count、last_checked_at、next_check_at、reason。queued/accepted/downloading/remote_complete 都不是订阅完成；须 actual 115 文件核验、季集匹配、STRM 结果分别可查。一个云下载可给多订阅复用，先按 account+infohash 查询 pending/unknown，避免重复 add。

未声明额外删除接口；取消订阅不删除远端云下载或文件。已提交任务保持对账，晚到结果不触发已取消订阅的新整理操作。磁力可能下载整个合集，首期不承诺远端只下载选中集；未匹配内容留 staging 待人工处理。

### 6.4 re0 / HDHive 账号授权与旧来源兼容

source_id 规范值保持 re0；hdhive 是输入兼容别名，归一后新配置重复项返回422，历史导入首次位置保序去重并 warnings。复用证据和实际协议边界见 [re0 / HDHive 接入核查](../../research/2026-11-28-re0-hdhive-integration-audit.md)。旧HDHIVE_ACCOUNTS只属于既有网页登录/签到，不能作为OAuth已就绪证明。

| 方法和路径 | 输入/行为 |
| --- | --- |
| GET `/search/re0/account` | state=unconfigured/disconnected/authorizing/ready/reauth_required/error、account_revision、account_generation、masked_identity、scopes、expires_at、reason；不返回token/Secret |
| POST `/search/re0/authorize` | expected_revision=account_revision；仅本地管理员；202返回challenge_id、authorization_url、expires_at；state绑定actor/redirect_uri/generation，10分钟一次性、no-store |
| POST `/search/re0/confirm` | expected_revision=challenge_revision、challenge_id、code、state，均JSON body；校验绑定后交换并核验账号，200返回脱敏账号状态；已交换但结果未知时明确reauth_required，不盲重试 |
| POST `/search/re0/disconnect` | expected_revision=account_revision；200停用本地授权、失效挑战、递增account_generation，未核实远端撤销接口则remote_revocation=not_requested，不假称远端登出 |

authorize响应另含challenge_revision；状态进展不修改全局配置revision。应用配置为search.re0.client_id/redirect_uri及加密credential_ref；账号槽/挑战使用search_credential密文，普通GET只投影状态。token_revision仅用于刷新CAS，account_generation只随身份/授权替换变化；刷新单飞，不能让自动刷新令正在执行的同账号任务变成新账号。幂等长期回执不保存code/token/state明文，短期材料经加密引用读取。应用身份变化要求重新授权。

re0的unlock配置采用enabled/max_points_per_run/max_unlocks_per_run，默认false/0/0；已解锁直链优先复用，零积分解锁也计免费次数。native旧TG手动确认和订阅自动执行共用source+account+slug操作回执，分别保留授权来源；未知结果不能自动切legacy接口再次unlock。全局enable_rapid策略在解锁前后都校验，不以付费解锁绕过来源盘限制。

## 7. 存量接管

| 方法和路径 | 输入/行为 |
| --- | --- |
| POST `/imports/mediahelp/preview` | `source_instance_id,subscriptions,strm_profiles,binding_mapping`；可选 source_timezone、旧实例及参数名映射、legacy_artifacts（非敏感旧路径/绑定/文件映射）、search_config、tg_channels、secret_bindings；订阅、STRM 任务、频道和旧产物四类原始记录合计最多 1000 条，总大小最多 5 MiB，输入使用脱敏导出；异步 preview Job，202 |
| GET `/imports/{import_id}` | digest、revision、expires_at、字段冲突、可导入数量、definitions 逐字段报告和旧新映射摘要 |
| POST `/imports/{import_id}/strm-plans` | expected_revision、direction=adopt/rollback、已导入 profile_id、允许根内的 relative_paths（显式非空）；rollback 另需 original_plan_id。202 返回独立 strm_adopt 预览 Job，使用 plans/execute 确认 |
| POST `/imports/{import_id}/commit` | expected_revision、digest；异步导入，202；新订阅一律 paused |

`import_id` 等于预览 Job 的 ID。GET 从该 Job 的冻结检查点读取规范目标，从原输入读取旧字段名，返回当前 Job revision。每个 `definitions[].field_report` 以旧字段名为键，`status` 取 `converted`、`requires_review` 或 `not_applicable`。`target` 是目标字段路径，无对应字段时为 `null`。自选来源给出总数、待验数和待重绑数。预览有效期为 24 小时，commit 重新校验摘要与唯一约束，订阅导入为 paused、profile 为 disabled。预览源数据保存在 `mw_jobs.input_json`，导入映射保存在 `mw_legacy_links`。过期前或存在活动 commit 时保留这些证据。[正式响应和示例](../../contracts/native-media-backend-v1.examples.json)

搜索导入仅接收非敏感配置和已在本项目建立的凭据引用映射；原 API Key/API Hash/session 不接受。旧 nullbr 记录 SOURCE_REMOVED 后剔除；导入默认 enable_rapid=false，保留剩余来源相对顺序，不由多盘配置推断开启秒传。preview 报告 source 不可用、tg→public/private 映射、频道冲突和需重建会话；commit 默认新导入频道 disabled，不覆盖已有全局配置，采用预览时固定的配置 revision，变化则要求重新预览。

导入结果中 old UUID 只用于映射；没有来源 proof 的旧播放地址不能当本地文件身份。旧 shareVideoPlayUrl 指向分享资源时，不自动转换为自有 115 文件；先解析核实、必要时执行已授权接收，再新建本地产物。

`EPISODE_MAPPING_REQUIRES_REVIEW` 的 `rules` 列出可识别的资源季、资源集数区间及目标 TMDB 季和区间。`count` 给出总规则数，`unrecognized_count` 给出其余待人工核对的数量。导入后订阅暂停。频道重复、访问类型冲突及新私密频道待重登按 `channel_row` 指向导出清单中从 1 开始的行号。`LEGACY_SOURCE_PLANNED_DISABLED` 包含规范来源 ID 和 `enabled_on_import=false`，用于展示此次导入将新增的停用来源。[导入报告与重开回归](../../../tests/integration/media_workflows/test_legacy_import_report.py)

按原任务与 path_mappings 的稳定键拆分 profile，报告旧 enabled、最小字节数、嵌套归属，以及旧/新 cron 和同一基准后的五个 UTC 触发点。第五字段之后沿用已验证的旧解析器位序（第六字段秒、第七字段年）；有限年份不足五次时两边同次耗尽也应一致，已过期显式标无未来触发。源时区未声明、表达式或触发精度无法等价时保留原配置并阻止启用。导出中的自选链接只接收脱敏配置和既有秘密引用，缺密码列需重绑。

strm-plans 在库根本地读取旧文件，公开动作仅含路径、旧/新内容摘要、归属证据、可接管/冲突原因。校验旧实例、可配置参数名、绑定和自有 115 文件身份、可信旧映射及内容摘要；缺历史摘要时以受信旧配置重新生成预期自有 /videoPlayUrl 或 /stream 单 URL，仅在内容一致且确认归属后锁定实际字节摘要。新 grant 从服务器生成。来源分享链接、手改或无可验证旧映射保留原位。回滚核对接管后摘要与 artifact 版本，从 vault 恢复原始字节并撤销新 grant；原始 URL、参数秘密与 token 不进入 API。

重复计划的 `summary.counts_by_kind.skip` 及动作 `kind=skip` 表示已由此前确认的计划处理。动作的 `before.plan_id` 指向该次实际处理的计划。需要回滚时使用最初执行接管的 plan ID。确认后查看逐项 `state` 和任务结果中的 `completed`、`skipped`、`errors`。对已恢复的文件再次接管时须重新预览，取得新授权。[接管与回滚用例](../../../tests/integration/media_workflows/test_cutover.py)

## 8. 错误码与动作

| HTTP | code | 客户端动作 |
| --- | --- | --- |
| 422 | VALIDATION_ERROR | 展示字段路径和可读原因 |
| 422 | PATH_OUTSIDE_ALLOWED_ROOT | 选择允许的输出目录，不显示内部真实路径 |
| 404 | NOT_FOUND | 对象不存在或不在当前访问范围 |
| 409 | IDEMPOTENCY_CONFLICT / REVISION_CONFLICT | 刷新对象；不能用同 key 提交修改后的请求 |
| 409 | SUBSCRIPTION_EXISTS / JOB_ALREADY_ACTIVE | 展示 existing_id 并跳转既有对象；run 的普通重复触发直接返回既有回执 |
| 409 | PLAN_STALE / PLAN_CONFLICT / PATH_CONFLICT | 重新预览或调整目标，不强行执行 |
| 409 | SCAN_INCOMPLETE / SOURCE_CHANGED | 重新扫描；不删除现有产物 |
| 409 | SCAN_SCOPE_MISMATCH / PROFILE_REQUIRES_NEW | 使用覆盖目标范围的快照，或新建 profile 后预览 |
| 409 | ACCOUNT_IDENTITY_CHANGED | 展示账号绑定异常，停止旧任务 |
| 409 | ACTION_NOT_SUPPORTED / INVALID_STATE | 按服务端 actions 刷新按钮 |
| 409 | EVENT_CURSOR_EXPIRED | 重新拉取列表并重建 SSE |
| 409 | DELIVERY_OUTCOME_UNKNOWN / DELIVERY_NOT_RETRYABLE | 展示渠道/分段证据；未知结果不自动重发 |
| 503 | MEDIA_WORKFLOWS_DISABLED / MEDIA_SCHEMA_REQUIRED / MEDIA_SCHEMA_MISMATCH / RAPID_DISABLED | 展示具体不可用原因，配置修复后再试 |
| 503 | CREDENTIAL_UNAVAILABLE / MEDIA_KEY_MISSING | 维护凭据/密钥；不给前端返回密文或密钥路径 |
| 503 | SEARCH_NOT_CONFIGURED / SEARCH_UNAVAILABLE / SEARCH_SCHEMA_UNSUPPORTED / SEARCH_SOURCE_UNSUPPORTED / SEARCH_PROTOCOL_UNVERIFIED / SEARCH_ACCESS_REQUIRED / SEARCH_SDK_REQUIRED / SEARCH_AUTH_REQUIRED | 修复具体来源配置或按能力选择来源，保留订阅 |
| 409 | ANALYSIS_REVIEW_REQUIRED / TARGET_SPACE_LOW | 重新确认分析与覆盖范围，或释放目标空间后重试 |
| 503 | TARGET_SPACE_UNKNOWN | 容量门槛已启用，待恢复绑定读取后重验 |
| 409 | SEARCH_RESULT_NOT_READY / SEARCH_CONFIG_CONFLICT | 等待预览完成，或重新预览配置导入 |
| 409 | TELEGRAM_LOGIN_INVALID / TELEGRAM_CHALLENGE_EXPIRED | 在管理员会话中重新建立有效登录挑战 |
| 503 | NOTIFICATION_RECEIPT_UNSUPPORTED | 当前渠道不支持原生跟踪投递，选择已支持渠道 |
| 429 | PROVIDER_RATE_LIMITED / PLAYBACK_LIMIT_REACHED | 遵循 Retry-After |
| 502/503 | UPSTREAM_ERROR / PLAYBACK_UNAVAILABLE | 不标成功；可按 retryable 建议重试读取 |

401 只表示后台管理员会话缺失或过期，前端据此登出。Telegram 登录码或密码不对、Telegram 会话被吊销、115 / Emby 等上游凭据失效都不返回 401：登录流程类按上表回 409，凭据不可用回 503 `CREDENTIAL_UNAVAILABLE`。[状态码契约](../../../tests/contract/test_native_media_status_codes_contract.py)

分享工作台在 Job 的 `error.code` 中记录快照读取结果。收到 `SHARE_SOURCE_EXPIRED` 时重新选择有效分享。`SHARE_ACCESS_REJECTED` 时核对访问码，`SHARE_ACCESS_REQUIRED` 时核对来源授权。`SHARE_SOURCE_UNAVAILABLE` 表示快照不可读，已判明为临时错误的任务按 `available_at_ms` 等待下一次读取。读取上述 Job 详情的 HTTP 请求返回 200。[正式工作台回归](../../../tests/integration/media_workflows/test_share_workbench.py)

后台候选/获取回执增加 RAPID_DISABLED_BY_POLICY、RAPID_MISS、SOURCE_DISABLED、SOURCE_REMOVED、POLICY_FILTERED、UNLOCK_BUDGET_EXCEEDED、UNLOCK_OUTCOME_UNKNOWN、OFFLINE_OUTCOME_UNKNOWN、OFFLINE_VERIFICATION_REQUIRED、MAGNET_UNSUPPORTED、TARGET_DESTINATION_CONFLICT；由 reason/actions 表示处理方式，不能把它们变成 no_update。

后台来源的 SEARCH_CREDENTIAL_INVALID、SEARCH_BUDGET_EXHAUSTED、SEARCH_CHANNEL_UNAVAILABLE、SEARCH_SOURCE_UNSUPPORTED 记录在 source_outcomes；成功读取这些失败回执的 HTTP GET 仍返回 200。

后台步骤的 `TASK_TIMEOUT`、`ANALYSIS_REVIEW_REQUIRED`、`OPERATION_OUTCOME_UNKNOWN`、`TRANSFER_VERIFICATION_FAILED`、`STRM_MAPPING_PENDING` 记录在 Job.error/step.error，HTTP GET 仍为成功读取任务，不用 500 掩盖正常的失败任务状态。

## 9. 前端可开工的交付门槛

后端任务 T17 必须输出：过滤后的 `/api/media/*` 和 `/media/play/*` OpenAPI JSON；经过 Pydantic 验证的成功/失败示例 JSON；状态与 actions 对照；分页和 SSE 重连用例；认证和配置说明；至少一条扫描→生成→播放和一条订阅→交付的脱敏真实验收记录或明确的未验证限制。

额外交接来源顺序/移除/恢复、null/[] 覆盖语义、秒传默认关闭与三条获取路径、TG QR/手机号/2FA/session/代理/频道访问合同、点115/re0解锁预算、re0的OAuth账号接口与未就绪原因、候选拒绝原因与结果分页；Job/业务事件的 actor/origin/trace 合同、筛选字段、通知各分段状态与 retry 能力；共享媒体库和“受理/保存/STRM/刷新/通知”五类结果必须分别展示。网页前端之外，旧 TG/Forward/Rex/热榜后端适配由 T15 完成，不推给 Claude 通过界面绕过 MH Token 门禁。

导出器写入指定目录中的 `native-media-backend-v1.openapi.json` 和 `native-media-backend-v1.examples.json`。文件名的 v1 表示 API 系列；SQLite 迁移版本使用独立序列。

Claude 的边界：可以实现页面、表单、轮询/SSE、错误展示和调用 SDK；不能推测隐藏状态、拼接网盘直链、修改任务完成条件或绕过 expected_revision。收到新枚举先兼容展示，再由后端合同更新决定操作能力。

旧客户端切换说明：native 模式的 Forward/Rex 登录使用本地管理员账号，不再连接 MediaHelp；Rex 会话绑定本地凭据版本，密码重置或 backend 切换后需要重新登录。管理前端仍复用当前 `/admin/login` 会话，不新增登录页面或要求客户端存储管理员密码。
