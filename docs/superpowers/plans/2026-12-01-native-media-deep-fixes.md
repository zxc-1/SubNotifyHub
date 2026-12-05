# Native Media Deep Fixes Implementation Plan

**Goal:** 闭环修复 H1–H9 和 R1。

**Architecture:** 沿用持久任务、冻结查询、操作回执和现有 JSON 证据；不迁移数据库。按失败证据逐组修改并验证。

**Tech Stack:** Python 3.12、SQLite、pytest、FakeDrive。

## Global Constraints

仅当前 worktree；不接触生产和真实外部服务；不加依赖、不改变部署；不提交；保留原有未提交修改。执行方式为当前会话串行，用户已经授权修复，不再请求计划批准。

## Tasks

- [x] 保存文件 hash / Git status，正式收录 `tests/integration/media_workflows/test_deep_workflow_parity.py`，运行全部探针：13 failed / 2 passed。
- [x] H2/H3：修复 `services/media_workflows/subscriptions/analysis.py` 的快照选择和选季范围；运行 `-k 'scan or unselected_season'`，检查既有冻结范围拒绝测试。
- [x] H1：检查 `subscription_pipeline.py`、`subscription_library.py`、`stores/jobs.py` 和 transfer/plan 控制；补独占、共享、已派发取消用例，再修取消传播和派发 fence。
- [x] H4/H5/H8：贯通 `domain/.../search.py`、parser、matcher、normalizer、selector、search usecase、订阅 metadata；先补季年份、多个标签和目录冲突用例，再运行 query/parser/matcher/candidate 回归。
- [x] H6：按 attempt 隔离明确失败的 acquire 选择和 transfer key，保留成功/unknown 回执；验证 partial retry 不重复获取。
- [x] H7：在 `stores/analysis.py` 与订阅分析中保存/读取 correction 来源与替代谱系；验证多轮继承修订和独立冲突。
- [x] H9：修复 finalize 通知条件和用户可见部分失败标题，验证开关、幂等、无变化不刷新。
- [x] R1：扩展 `jobs/retention.py` 安全候选和删除顺序；对 preview/apply、FK、人工证据和库存保护做实际 SQLite 验证。
- [x] 运行全部深审探针、相邻回归、完整媒体工作流/契约/rapid 回归；全仓 ruff check / format check、`git diff --check`、临时产物检查。
- [x] 依据基线 hash 记录本轮改动；保留脱敏 RED/GREEN 证据和验收报告，清理本轮临时库、keyring、STRM、合同导出。

定向测试统一命令：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -o addopts='' -q --tb=short --disable-warnings tests/integration/media_workflows/test_deep_workflow_parity.py`。

## 审查补充

- 已完成：取消后阻止经已完成 plan.build 创建新后代；重试 attempt 中的共享依赖持久记录。
- 已完成：离线下载 intent 保留冻结查询中的季年份；重复四位 TMDB 标签不作为年份。
- 已完成：整理时将已核验新目录投影到库存；每个 attempt 处理本轮新文件的整理。
- 定向验证：48 项深度用例与 46 项兼容用例通过；89 项相邻回归通过。最终全量结果记录于交付验收文档。

最终全量：2885 passed / 2 skipped / 8 warnings；接口契约逐字一致；ruff、format、diff 与 transients 通过。隔离测试临时产物已清理，验收见 `docs/evidence/2026-12-01-native-media-deep-fixes-acceptance.md`。
