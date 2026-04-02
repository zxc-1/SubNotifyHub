# SubNotifyHub 兼容债务治理实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在冻结当前外部兼容契约、strict hotspot 和既有 contract test 的前提下，系统收口 SubNotifyHub 的兼容债务，建立“唯一真相源 + 边界适配 + 证据驱动删除”的长期治理机制。

**Architecture:** 复用现有 `docs/GOVERNANCE_LEDGER.md`、`docs/MODULE_STRUCTURE.md`、`tests/contract/test_no_deprecated_imports.py` 等护栏，把兼容治理拆成四层：协议/API、shim/export、schema/storage、parser/behavior。每一层都遵守“先立台账与观测，再边界收口，再契约比对，最后删除”的顺序，禁止把兼容分叉重新塞回领域内核。

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLite, pytest, ruff, existing contract/property tests, governance docs

---

## 现状摘要

当前仓库不是“没有治理”，而是已经进入“第二阶段治理”了：很多旧入口已经被薄化为 facade / shim，但还保留了大量兼容职责。结合现有代码和文档，兼容债务主要集中在以下四类：

1. **协议层兼容仍然分散**
   - `forward_bridge/routes.py`
   - `forward_bridge/mh_api.py`
   - `forward_bridge/endpoints.py`
   - `admin/routes_dedup_api.py`
   - `admin/routes_base.py`
   - 典型症状：`/api/v1/*` 路由、旧路径 alias、旧字段名兼容、模块级 wrapper 仍散落在路由层。
2. **shim / re-export 规模较大**
   - `core/logging_setup.py`
   - `core/bizlogger_adapter.py`
   - `core/env_store.py`
   - `settings/_legacy_all.py`
   - `notifier/config.py`
   - `notifier/models.py`
   - `notifier/services.py`
   - `tg_bot/app/text_handlers.py`
   - 典型症状：旧 import path 仍可用，但“兼容入口在哪一层结束”并不总是清晰。
3. **存储与 schema 迁移逻辑已经变成真正的兼容内核**
   - `tg_bot/storage/schema.py`
   - `tg_bot/storage/tables/share_map.py`
   - `integrations/webhook_outbox_shadow.py`
   - `services/dedup/stores/scan_store.py`
   - 典型症状：旧表结构、旧列、`v1/v2/v3` 签名、自动补列、自动回填、fallback upsert 并存。
4. **行为分叉与旧语义兼容仍有渗透**
   - `settings/parsers.py`
   - `crawler/subscriptions/loop.py`
   - `application/usecases/share_resolver/hints/*`
   - `tg_bot/features/hdhive/service.py`
   - `notifier/metadata/mediainfo.py`
   - 典型症状：旧格式输入兼容、legacy 行为 fallback、双解析 / 双策略共存。

## 当前优先级矩阵

评分约定：

- `影响面`：对业务正确性、线上稳定性、团队理解成本的综合影响，1 到 5 分。
- `污染广度`：兼容逻辑扩散到多少目录、多少调用链，1 到 5 分。
- `证据成熟度`：当前是否已有文档、测试、日志、迁移样本支持治理，1 到 5 分。
- `实施复杂度`：迁移难度、回归成本、回滚复杂度，1 到 5 分，越高越难。
- `建议顺序` 不是纯数学排序，而是结合“风险可控 + 收益可见 + 当前证据够不够”给出的执行顺序。

| 治理簇 | 代表文件 | 债务类型 | 影响面 | 污染广度 | 证据成熟度 | 实施复杂度 | 建议顺序 | 原因 |
|--------|----------|----------|--------|----------|------------|------------|----------|------|
| 协议层收口 | `forward_bridge/routes.py`、`forward_bridge/mh_api.py`、`admin/routes_base.py` | `v1` 路由、alias、wrapper | 5 | 4 | 4 | 3 | P0 | 对外契约最敏感，但边界明确、收益立竿见影 |
| 存储迁移闭环 | `tg_bot/storage/schema.py`、`tg_bot/storage/tables/share_map.py`、`services/dedup/stores/scan_store.py` | schema migration、旧列/旧表、`v1/v2/v3` 签名 | 5 | 5 | 4 | 5 | P0 | 这是兼容债务里最危险的真家伙，不先立住容易长期双真相 |
| shim / 导出退场 | `settings/_legacy_all.py`、`core/logging_setup.py`、`notifier/*.py` | shim、re-export、旧 import path | 3 | 5 | 5 | 2 | P1 | 风险相对可控，适合在 P0 完成后批量清主干依赖 |
| 行为分叉治理 | `settings/parsers.py`、`crawler/subscriptions/loop.py`、`tg_bot/features/hdhive/service.py` | 旧格式兼容、legacy fallback、双解析 | 4 | 4 | 3 | 4 | P1 | 需要先明确 canonical policy，再收口分支 |
| verified-dead 清理 | `docs/GOVERNANCE_LEDGER.md` 中的 dead-candidate 对象，以及未来补证后的兼容壳 | dead code / orphan shim | 2 | 2 | 2 | 2 | P2 | 不能抢跑，得等上面几层台账和证据链完整后再删 |

## 推荐治理路线

### Phase 0：冻结边界，先把债记清楚

目标：

- 建立统一的兼容债务主台账。
- 为每类兼容对象补“当前真相源、外部依赖、删除条件、验证命令”。
- 确保后续治理不会借口优化顺手改坏现有契约。

建议输出：

- `docs/compatibility-debt-ledger.md`
- 基于 [docs/compatibility-debt-ledger-template.md](../../compatibility-debt-ledger-template.md) 建立首版台账

建议纳入首批台账的对象：

- `forward_bridge/routes.py` 内所有 `/api/v1/*` 路由
- `forward_bridge/http_client.py` 的动态 legacy 属性
- `settings/_legacy_all.py`
- `core/logging_setup.py`
- `core/bizlogger_adapter.py`
- `admin/routes_base.py` 中保留的 backward-compat wrappers
- `tg_bot/storage/schema.py` 中的 legacy schema/migration 入口
- `tg_bot/storage/tables/share_map.py` 中的 legacy upsert / fallback path
- `services/dedup/stores/scan_store.py` 的历史列自动补齐与 `summary_json` 兼容职责

退出条件：

- 每条兼容对象都写清 `当前真相源`。
- 每条兼容对象都至少有一条 `当前证据`。
- 每条兼容对象都能归类到 `keep / remove-later / dead-candidate`。

### Phase 1：协议层收口，禁止路由层继续长分叉

目标：

- 把 `forward_bridge`、`admin`、`api` 里的旧路由 / 旧字段兼容，收口到 adapter / presenter 边界。
- 业务服务层只接受 canonical request / response 结构，不再自己分 `v1/v2`。

重点文件：

- `forward_bridge/routes.py`
- `forward_bridge/mh_api.py`
- `forward_bridge/endpoints.py`
- `forward_bridge/models.py`
- `forward_bridge/http_client.py`
- `admin/routes_base.py`
- `admin/routes_dedup_api.py`

执行要点：

- 建一个明确的“协议兼容边界”模块，统一放旧路由 alias、旧字段名容错、旧响应投影。
- 把 `forward_bridge/routes.py` 中的 `/api/v1/*` 路径定义与真实 handler 逻辑解耦，旧路由只做委托。
- `forward_bridge/http_client.py` 这种动态 legacy 属性 facade 继续保留，但内部调用主干不得再直接依赖这些 legacy 名称。
- `admin/routes_base.py` 里的 wrapper 保留为表现层兼容入口，真实副作用统一经 `services/runtime/usecases.py` 或 ports 层完成。

建议验证：

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_unified_config_api.py tests/property/test_unified_config_properties.py tests/property/test_forward_properties.py tests/unit/test_admin_legacy_page_redirects.py`
- 如新增协议契约测试，再跑对应 `tests/contract/test_*forward*` 或新建 contract 文件
- `PYTHONPATH=. .venv/bin/python3.12 -m ruff check forward_bridge admin api`

退出条件：

- 路由层不再直接承载业务分支。
- 旧路由仍能通，但逻辑只剩薄委托。
- 对外字段兼容只出现在 adapter / presenter 层。

### Phase 2：存储层闭环，结束“长期双真相”

目标：

- 把 schema 迁移、旧列兼容、旧签名兼容从“到处兜底”改成“有版本边界的迁移闭环”。
- 明确哪些旧列 / 旧表 / 旧签名仍是 live path，哪些只是历史修复逻辑。

重点文件：

- `tg_bot/storage/schema.py`
- `tg_bot/storage/tables/share_map.py`
- `tg_bot/storage/db.py`
- `integrations/webhook_outbox_shadow.py`
- `services/dedup/stores/scan_store.py`
- `docs/GOVERNANCE_LEDGER.md`
- `docs/MODULE_STRUCTURE.md`

执行要点：

- 把 `tg_bot/storage/schema.py` 里的迁移职责按对象拆开，至少区分：`share_map`、`auto_state_v2`、`offline_seen`、`pending_offline_dup`。
- `tg_bot/storage/tables/share_map.py` 里的 `CURRENT_*` 和 `LEGACY_*` upsert 应按“canonical write + legacy fallback”组织，禁止让业务调用方理解多套 schema。
- `services/dedup/stores/scan_store.py` 保持显式列为查询真相源，`summary_json` 只保留兼容快照职责，不能再被新查询引用。
- `integrations/webhook_outbox_shadow.py` 这种旧列补齐逻辑要补“迁移触发次数 / 旧 schema 命中次数”观测，否则永远不知道旧库是不是已经消失。

建议验证：

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_storage_schema_pr5.py tests/unit/test_webhook_outbox_shadow_migration.py tests/unit/test_dedup_scan_store_pr8.py`
- 如调整 share signature 规则，再跑 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_cache_signature_properties.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/storage integrations/webhook_outbox_shadow.py services/dedup/stores/scan_store.py`

退出条件：

- 每个迁移点都明确“何时触发、如何校验、何时退场”。
- 关键查询路径只认显式列或 canonical schema。
- 旧 schema 兼容命中率可观测。

### Phase 3：shim / 导出退场，清掉主干内部偷懒路径

目标：

- 让旧 import path 只对外存在，对内主干完全改走 canonical module。
- 兼容入口继续保留，但必须进一步变薄，且不能被新代码继续引用。

重点文件：

- `settings/_legacy_all.py`
- `core/logging_setup.py`
- `core/bizlogger_adapter.py`
- `core/env_store.py`
- `notifier/config.py`
- `notifier/models.py`
- `notifier/services.py`
- `notifier/security.py`
- `tg_bot/app/text_handlers.py`

执行要点：

- 盘点所有 shim 的“外部契约价值”，没有真实外部价值的先记 `dead-candidate`，别急着删。
- 内部导入链全部切到 canonical 模块，例如 `settings.all` / `settings.runtime`、`core.logging.*`、`ports.*`。
- 维持 `tests/contract/test_no_deprecated_imports.py` 为基本门禁，必要时扩充禁止 import 的兼容入口列表。
- 对 `notifier/*.py` 这类 shim，明确每个 shim 对应的新入口，避免“新旧两套 API 都在 README / 文档里活着”。

建议验证：

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_deprecated_imports.py tests/contract/test_submodule_api_properties.py tests/contract/test_bootstrap_module_independence.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m ruff check core settings notifier tg_bot`

退出条件：

- 内部主干不再引用 deprecated import path。
- 对外兼容入口只剩 facade / `__getattr__` / re-export，不再承载额外逻辑。
- contract test 能拦住新兼容债回流。

### Phase 4：行为分叉收口，结束双解析 / 双策略蔓延

目标：

- 统一旧格式兼容和新格式规范的边界。
- 让解析器、formatter、resolver、订阅规则逻辑只认一种 canonical 中间结构。

重点文件：

- `settings/parsers.py`
- `crawler/subscriptions/loop.py`
- `application/usecases/share_resolver/hints/__init__.py`
- `application/usecases/share_resolver/hints/hints_parts.py`
- `application/usecases/share_resolver/hints/hints_validation.py`
- `tg_bot/features/hdhive/service.py`
- `notifier/metadata/mediainfo.py`

执行要点：

- `settings/parsers.py` 保持“读时兼容、写时唯一”的原则，禁止业务模块自行复制 legacy token split 逻辑。
- `crawler/subscriptions/loop.py` 里的 `legacy_source / legacy_section` 兼容，应在规则归一化后一次性转为 canonical subscription shape。
- `share_resolver/hints/*` 里的 legacy fallback 要收口到一个明确的 compatibility policy，不要让每个子模块都自己决定何时回退旧 hints。
- `tg_bot/features/hdhive/service.py` 里新 flow 和 legacy Go API fallback 需要明确“谁是默认、谁是补救”，并为 fallback 命中率补观测。

建议验证：

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_tg_link_routing_policy_v8.py`
- 若涉及 HDHive 分支，再补对应 `tests/unit/tg_bot/...` 或新增单测
- `PYTHONPATH=. .venv/bin/python3.12 -m ruff check settings crawler application/usecases/share_resolver tg_bot/features/hdhive notifier/metadata`

退出条件：

- 输入兼容只发生一次。
- 业务与领域层只认 canonical 中间模型。
- fallback 命中率可见，且没有继续向外扩散。

### Phase 5：verified-dead 清理，真正开始拆垃圾

目标：

- 把已经完成证据闭环的 dead-candidate 对象从仓库里移除。
- 同步收紧 contract、文档和 CI，防止旧对象重新被引回。

重点文件：

- `docs/GOVERNANCE_LEDGER.md`
- `docs/PATCH_NOTES.md`
- 对应 dead-candidate 所在源码文件
- 相关 contract / unit / property tests

执行要点：

- 严格走 `dead-candidate -> verified-dead -> removed` 三段式。
- 每次删除只动一类对象，别把删除、重命名、架构重排混成大礼包。
- 删除后要同步清文档、contract、导入路径、测试基线，不然仓库会出现“源码没了，幻影契约还活着”的二次污染。

建议验证：

- 与对象相关的定向 `pytest`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract`
- `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .`

退出条件：

- 对象从台账进入 `removed`。
- 相关 contract / docs / CI / import path 一并完成收口。

## 第一批建议先做的对象

如果只做一轮 1 到 2 周的试点，我建议按下面顺序推进：

1. `forward_bridge` 协议层收口
   - 因为 `/api/v1/*` 这类兼容路径最容易继续蔓延，也最容易定义清楚 adapter 边界。
2. `tg_bot/storage` + `services/dedup/stores/scan_store.py`
   - 因为这部分已经是“真兼容内核”，不先治理，后面所有业务都要继续背历史 schema。
3. `settings/_legacy_all.py` + `core/*` + `notifier/*.py` shim 盘点
   - 这批适合在 P0/P1 之后打一轮“内部主干断旧路”的快仗。

## 不该做的事

- 不要一边做兼容治理，一边顺手重写 unrelated 功能。
- 不要把“旧入口继续保留兼容”误解成“旧入口还可以继续长新逻辑”。
- 不要在没有观测和 contract 的情况下硬删 fallback。
- 不要让 `v1 / v2` 判断继续下沉到 service / domain 内核。

## 交付物清单

本计划落地时，至少应该持续维护以下文档与资产：

- `docs/compatibility-debt-ledger-template.md`
- `docs/compatibility-debt-ledger.md`
- `docs/GOVERNANCE_LEDGER.md`
- `docs/MODULE_STRUCTURE.md`
- 对应的 contract / unit / property tests

## 执行建议

这份计划适合拆成连续的小 PR，每个 PR 只解决一种债务切片：

- `PR-A`：台账与证据链
- `PR-B`：协议层收口
- `PR-C`：存储迁移闭环
- `PR-D`：shim / re-export 退场
- `PR-E`：行为分叉收口
- `PR-F`：verified-dead 删除

每个 PR 都要在描述里写清楚：

- 这次动的是哪一类兼容债
- 当前唯一真相源是什么
- 哪些旧入口还会继续保留
- 这次为什么还不能删
- 删的条件是什么
