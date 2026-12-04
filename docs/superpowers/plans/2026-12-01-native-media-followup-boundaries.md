# 原生媒体后续边界修复 Implementation Plan

> 在当前已隔离工作树串行执行，沿用用户授权。保留每项 RED/GREEN 证据，不提交。

**Goal:** 修复本轮已复现的跨 attempt 读取、取消和历史身份边界。

**Architecture:** 沿用持久任务、版本化纠正和 operation receipt，不引入新状态表。恢复证据按 attempt 隔离；历史纠正仅按可证明来源衔接。

**Tech Stack:** Python 3.12、pytest、SQLite、现有 FakeDrive。

## Global Constraints

- 生产、真实外部副作用、schema、依赖、部署保持现有授权边界。
- 每项实现前有正式逻辑复现；保留其他工作树改动。
- 仅本轮 scratch 临时库/密钥可清理，日志和报告保留。

## Task 1：搜索重试

文件：`services/media_workflows/search/checkpoints.py`、`application/usecases/media_workflows/subscription_pipeline.py`、`tests/integration/media_workflows/test_followup_state_boundaries.py`。

- [x] RED：来源返回 `SourceOutcome("manual", "failed", ..., "UPSTREAM_ERROR")` 或展开抛出临时读取错误；正式 retry 后应收到一次文件并成功。
- [x] 新 attempt 重试未完成的来源或选取，沿用完整来源、第一次成功冻结的查询身份和解锁回执，重新分配读取期限。
- [x] GREEN：新测试，以及搜索恢复、分页、解锁和跨轮工作流定向回归。

## Task 2：取消后 retry

文件：`services/media_workflows/stores/jobs.py`、同一测试文件。

- [x] RED：独占 transfer failed、父订阅 cancel，再 retry 子任务当前未拒绝。
- [x] retry 拒绝已取消祖先的独占任务并隐藏动作。新建与重试共用祖先检查，共享转存按仍活动的订阅决定。
- [x] GREEN：取消祖先、共享订阅、排队依赖和已派发回执相关定向集。

## Task 3：历史纠正

文件：`services/media_workflows/stores/analysis.py`、`services/media_workflows/subscriptions/analysis.py`、同一测试文件。

- [x] RED：旧版 JSON 缺少来源，重新纠正后下轮待审。
- [x] 识别初始 revision 的旧继承。通过相同内容、决定和唯一匹配的旧版来源建立替代关系。升级后产生的独立决定继续参与冲突判断。
- [x] GREEN：旧版继承、独立冲突、原记录及继承记录的更正、下一轮扫描。

## Task 4：自动事实的新身份矛盾

文件：`services/media_workflows/subscriptions/analysis.py`、同一测试文件。

- [x] RED：父目录从 `{tmdb-99}` 改到 `{tmdb-100}`，旧核验导致自动成功。
- [x] 在复用自动 verified 之前检查路径 ID、年份与季集。单集订阅保留当前能够完整识别的双集文件映射。
- [x] GREEN：新路径矛盾进入待审，更正季集或忽略错误文件后恢复补缺。

## 追加的恢复场景

- [x] RED → GREEN，父任务自动重试时复用同一冻结请求的排队中转存，FakeDrive 只接收一次。修改 `application/usecases/media_workflows/transfer_jobs.py`。
- [x] RED → GREEN，维护 apply 保留 failed/partial_success 原输入及检查点引用的快照。同一批中的无引用旧快照仍被回收，重试可重新执行分析。修改 `services/media_workflows/jobs/retention.py`。
- [x] RED → GREEN，人工忽略当前内容后移除旧分析留下的集数映射，恢复后可获取正确资源。修改 `services/media_workflows/stores/analysis.py`。
- [x] RED → GREEN，第二次尝试保存部分搜索结果后中断，按当前资源对账。已确认回执允许从已就绪的结果继续选择。两种窗口均从持久队列恢复到 queued。

## Task 5：交付

- [x] 完成相邻回归和全量媒体测试，ruff check/format、git diff --check、transients。
- [x] 对照本轮基线核实 7 个已有实现文件修改、2 个新增源码与测试文件，并记录验证范围。
- [x] 清理本轮 21 个测试目录和 2 个临时契约导出，保留日志、基线和验收报告。

定向命令：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -o addopts='' -q --tb=short --disable-warnings tests/integration/media_workflows/test_followup_state_boundaries.py`。
