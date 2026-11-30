# 热榜复核问题修复计划

以 `a7277228` 为起点，在原可靠性分支完成 N16 至 N32。验收输入、故障注入时点与预期结果见[修复后复核](../reviews/2026-11-21-hotlist-module-audit.md#修复后复核)。在临时 SQLite、内存缓存和模拟网络上取得各项 RED，再修改实现并运行 GREEN。复用当前 schema、依赖和订阅规则。

### Task 1: MediaHelp 实例、拒绝和执行

- [x] N18、N20、N22。复现跨实例回执、HTTP 200 业务拒绝后重试、PUT 后 execute 失败。分别验证 B 收到一次 POST、修正请求可以创建、加季后仅补 execute。[实例隔离](../../../tests/unit/test_forward_bridge_subscription_instances.py) · [创建与执行](../../../tests/unit/test_forward_bridge_subscription_coordination.py)
- [x] 修改 `forward_bridge/subscription_receipts.py`、`subscription_workflow.py`、`subscription_state_repo.py`、`mediahelp_subscription_gateway.py` 及必要的共享模块。提供稳定的实例标识供热榜复用，保留不确定 POST 的防重和确认流程。按实例隔离旧回执，处理重启和并发。

### Task 2: 轮询、基线和历史状态

- [x] N16、N17、N19、N32。复现满队列、抓取中扩窗、升级旧订阅扩页、终态写入前改规则及过期记录。按用户隔离失败，按实际抓取范围和规则版本提交基线。提交拒绝结果时核对规则版本和条目资料，继续执行已见记录的保留期和数量清理。[轮询回归](../../../tests/unit/test_hotlist_poll_isolation.py)
- [x] N18、N21。用 A/B 两个模拟实例及第 12 次 POST 响应丢失复验。热榜按实际实例记录成功和创建次数，重启后按已发送的作品与选季只读核对。升级前只存作品身份的创建许可，可用当前实例的同一电影或明确的全季订阅确认。证据不足时保留待办和次数。见 [N21 整链回归](../../../tests/unit/test_hotlist_reliability_integration.py)。

### Task 3: 匹配与恢复预览

- [x] N23 至 N25。在热榜解析测试覆盖完整榜单线索加缓存 IMDb、唯一同名电影《Amélie》和《9》，并保留同名歧义、错年份、错媒体类型的拒绝。改 `douban_hotlist/resolver.py` 与 `resolver_tmdb_ops.py`。
- [x] N26。用 `store.get_snapshot()` 的原生格式与已有 `items` 导出验证相同的恢复清单。改 `tools/hotlist_recovery_preview.py` 并校验不兼容的输入结构。

### Task 4: 管理界面与 Telegram

- [x] N27 至 N31。对公开游标、旧模板 region、列表响应乱序、保存中继续编辑、冷却时预览分别取得红灯。允许界面读取游标，继续限制系统字段写入。兼容旧模板和列表 API。首次预览可显示上次快照。
- [x] 主要范围为 `douban_hotlist/config_state.py`、`default_rules_store.py`、`frontend/src/features/hotlist/` 与 `tg_bot/features/hotlist/ui_pages.py`，运行热榜 Python 测试、全部热榜 Vitest 与 Vue 类型检查。

### Task 5: 集成与交付

- 自动订阅入口登记并消费待办，由 `pending_store.authorize_pending` 和 `finish_pending` 提交许可与结果。Telegram 单年份输入保存时携带订阅版本和标识。`validate-config` 探测已存在的 `/data/hotlist` 与 `/data/forward_bridge` 目录。[模块归属契约](../../../tests/contract/test_plan3_alignment_contract.py) · [目录探测契约](../../../tests/unit/test_storage_data_fallback_registry.py)
- [x] 热榜、TMDB、MediaHelp 及共享调用方共 242 个 Python 测试文件、1,473 项通过。前端 140 个测试文件、1,537 项通过。Vue 类型检查、ESLint、全仓 Ruff 检查和格式检查通过。[交付记录](../reviews/2026-11-21-hotlist-module-audit.md#复核问题的修复验证)
