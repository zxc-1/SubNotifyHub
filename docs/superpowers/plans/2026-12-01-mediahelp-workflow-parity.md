# MediaHelp 工作流对齐 Implementation Plan

> 执行方式：在已有工作树内串行实施，按 test-driven-development 执行 RED → GREEN；用户本轮已授权修复，审查与阶段验证内联完成。

**Goal:** 修复审查中的 F1–F5 和 D1–D5，使原生订阅日常流程对齐可核验的 MediaHelp 行为。

**Architecture:** 兼容默认值留在 NativeSubscriptionBackend；库存和自动整理复用持久扫描、分析、计划。候选身份和评分保持纯逻辑，失败投递使用既有 outbox。

**Tech Stack:** Python 3.12、现有 FastAPI/Pydantic/SQLite/pytest；不新增依赖、不更改数据库 schema。

## Global Constraints

- 工作树：`/Users/dala/.codex/worktrees/fdcc/SubNotifyHub`；保留既有未提交改动。
- 生产容器、生产库、调度、STRM、网盘和真实通知不操作。
- 无法确定的媒体身份和写入结果必须留待审查/对账。

## 1. 兼容创建（F1/F2）

Files: `integrations/media_workflows/native_subscription_backend.py`、`tests/integration/media_workflows/test_native_workflow_parity.py`。

- [x] RED：复用审查的两个正式 Forward API 探针，断言 schedule.enabled 与 generate_strm/profile；补无映射警告、歧义、显式关闭、暂停旧定义和幂等重放。
- [x] GREEN：在 `_prepare` 解析目标后设置兼容创建默认调度，按目标祖先找到最近且唯一的启用 profile。保留显式字段，缺失/歧义提供 warnings。
- [x] 验证 native entrypoints/TG/热榜相邻用例。

## 2. 搜索、身份、评分（D1/D2/D3）

Files: `services/media_workflows/search/query_planner.py`、`normalizer.py`、`selector.py`、`domain/media_workflows/search.py`、搜索构造链、对应 unit/integration 测试。

- [x] RED：断言自动查询含 `Big Buck Bunny 2008`；catalog 别名/一致显式 ID 可用但错误年份/ID/type 被拒；同来源1GiB2160pDV与20GiB1080pHDR10的legacy电影最终顺序与恢复版相同。
- [x] GREEN：加入有界变体、catalog aliases 和可审计身份原因；电影 legacy_score 后应用 `score*0.8 + min(size_gib*2, 50)`，同分按体积，保留基础分。
- [x] 验证搜索预览和正式run共用冻结查询；重新导出合同，确认接口和示例未变化。

## 3. 失败和追更（F4/F5/D4）

Files: `application/usecases/media_workflows/subscription_pipeline.py`、失败事件/formatter、`tests/integration/media_workflows/test_native_workflow_parity.py`。

- [x] RED：审查的失败通知与候选切换用例；补失败去重、目标不可写/unknown不重发、关闭continue_ongoing后的状态及未来/未知集数。
- [x] GREEN：区分来源拒绝与目标阻塞，按最终剩余缺集计算失败；终态失败创建独立通知；当前已播集满足后按continue_ongoing决定暂停。
- [x] 验证 outbox/runner/订阅状态相邻回归。

## 4. 库存和自动整理（F3/D5）

Files: 新建 `application/usecases/media_workflows/subscription_library.py`；修改 pipeline/runtime、必要的 analysis store接口；测试 `test_native_workflow_parity.py` 及现有 pipeline fixtures。

- [x] RED：审查的未索引同内容文件不得二次获取；新增文件在organize=true下无需人工确认即可完成；歧义、扫描失败、陈旧手动analysis、重复执行和重开仍受保护。
- [x] GREEN：获取前扫描/分析子任务持久化；自动确认可核验匹配并注册库存。为本轮取得文件建立可用于组织计划的新分析，固定引用并执行现有plan。未知身份和不完整范围不派发云写。
- [x] 验证扫描、分析、整理、STRM和订阅的组合行为。

## 5. 收尾

- [x] 跑定向用例与审查探针，确认十项处理结果。
- [x] 运行媒体/Rapid及兼容入口回归，Ruff check/format、git diff --check、合同导出、临时产物检查。
- [x] 内联审查身份信任、事务、幂等及调度语义；仅修复本轮相关回归。
- [x] 更新本计划和验收记录，清理本次临时产物，交付代码变化与验证证据；无部署。

## 验收记录

十项均已完成；主回归 2,835 passed / 2 skipped，兼容入口 380 passed，独立重开测试 3 passed。最终 Ruff check、2,925 个文件的格式检查、Git 差异及临时产物检查通过。详见 [工作流对齐验收](../../evidence/native-media-workflow-parity-2026-12-01.md)。各测试组包含重叠用例，不合计。
