# Dedup 与 Crawler 根因修复落地计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development（或 superpowers:executing-plans）逐任务执行。每个任务必须先留下 RED 测试证据，再实现 GREEN。

**目标：** 让 Dedup 页面从物化索引读取、清理 STRM 时按已验证 provenance 处理 115 源文件并安全隔离本地文件，同时让 Crawler 设置和投递流程只保留一个真实配置入口，并严格使用用户选中的候选。

**架构：** 扫描完成时一次构建 STRM catalog，并在同一生命周期写入 result index；GET 只读 SQLite 物化索引。清理采用 preview 冻结计划、execute 只接受 plan_id，远端操作成功后才执行本地 quarantine，所有权无法验证时 fail closed。Crawler 的投递目标在入队时冻结 provider/CID/path，详情页显式候选不允许隐式切换。

**技术栈：** Python 3.12、FastAPI、SQLite/aiosqlite、pytest/pytest-asyncio、Vue/TypeScript。

## 全局约束

- 不在 GET 请求中调用 scanner、FileOps 或 STRM 文件系统扫描。
- `shareCode` 只是播放引用，不能单独证明 115 账号所有权；未验证身份时远端动作必须为 blocked。
- 远端成功前不得移动或删除本地 `.strm`；本地只允许受限根目录内的 quarantine。
- 单文件 clean 不得在 provenance 服务不可用时回退到 legacy `FileOps.clean_file()`。
- 详情投递 `mode=explicit` 只执行指定 `selected_article_id`，失败不得自动换候选。
- 115 未选保存目录使用默认离线目录；CloudDrive2 缺少路径返回稳定错误码。
- 不新增生产依赖，不修改用户已有工作区改动，不删除真实依赖目录。

## 根因证据

1. `/groups`、详情和缩略图历史上在请求路径触发 scanner/STRM resolver，导致每次递归 `find`、读取文件和海报探测；物化 index 已加入但必须保证生产者和运行时状态完整。
2. `CleanPlanService` 与 `CleanExecutor` 只有 setter/getter，应用 bootstrap 没有注入，真实请求得到 `*_unavailable`；单文件接口仍保留 `FileOps.clean_file()` fallback，绕过 provenance 安全边界。
3. `StrmCatalogStore` 只有存储没有扫描 finalize 生产者，`ProvenanceResolver` 因而拿不到 `.strm` 的 target、115 file id 和验证事实。
4. `IndexService` 只有 `get_file_detail()`，计划服务需要完整 `MediaFile`（含 `parent_id`、provenance）；清理后也没有从 ready index 移除已处理文件。
5. Crawler 侧已完成候选冻结、显式投递和设置页收敛；剩余交付以现有测试合同和 rollout/preflight 作为回归门禁。
6. Emby 扫描结果常保存 MediaHelp URL，不是本地 `.strm` 路径；provenance 必须先从 URL 提取 playback identity，再查物化 catalog，不能只调用 `get_by_path()`。
7. result index 是唯一 GET 读模型，因此 resolved media id/episode key、poster 和展示路径必须在 scan finalize 阶段物化；不得把旧的 STRM 解析重新放回 GET。
8. 未指定 `task_id` 的读取/清理必须绑定最新 `ready` snapshot；更新的 `building/failed` 任务不能遮蔽上一份可用结果。
9. clean plan 的 `expires_at` 是破坏性操作硬门禁；过期计划必须持久化为 `expired`，且不得触发 remote/local/index 副作用。

## 实施任务

### Task 1：Dedup 运行时 bootstrap 与安全 API

**文件：**
- 修改 `services/dedup/bootstrap.py`、`services/dedup/services/__init__.py`、应用 bootstrap hook 注册位置。
- 修改 `services/dedup/api/files.py`，删除不可用时的 legacy clean fallback。
- 测试 `tests/unit/dedup/test_clean_runtime_bootstrap.py`、`tests/unit/test_dedup_files_api.py`。

**验收：** 默认 runtime getter 返回同一组已装配的 plan service/executor；无 115 客户端时 preview 可生成 blocked 远端计划，execute 返回稳定 503/失败合同；单文件服务不可用时返回 `dedup.files.plan_service_unavailable`，绝不调用 `FileOps.clean_file()`。

### Task 2：IndexService 完整文件还原与清理后更新

**文件：**
- 修改 `services/dedup/services/index_service.py`、`services/dedup/stores/result_index_store.py`。
- 测试 `tests/unit/dedup/test_index_service_api.py`、`tests/unit/dedup/test_clean_executor.py`。

**验收：** `get_file(task_id, file_id)` 从 SQL row 还原完整 `MediaFile`，包含 `parent_id`、`provenance` 和 payload 字段；`mark_file_cleaned` 在事务内删除文件、重算组计数/可回收大小，只有仍满足重复条件的组保持 ready。

### Task 3：STRM catalog builder 与 scan finalize 接入

**文件：**
- 新增 `services/dedup/services/strm_catalog_builder.py`。
- 修改 `services/dedup/services/scanner_finalize.py`、必要的 bootstrap/config provider。
- 测试 `tests/unit/dedup/test_strm_catalog_builder.py`、`tests/unit/test_dedup_strm_resolver.py`、`tests/unit/dedup/test_provenance_resolver.py`。

**验收：** finalize 只递归扫描一次 `.strm` 根目录并冻结 path、target、identity、file id、parent cid、poster、mtime/size；catalog 写入发生在 index 可读前。无 `verified_account_identity` 或只有外部 `shareCode` 时 ownership 为 `unresolved/shared_reference`，不得生成 owned 远端动作。

### Task 4：端到端 clean preview/execute 合同

**文件：**
- 修改 `services/dedup/services/clean_plan_service.py`、`services/dedup/services/clean_executor.py`、`services/dedup/api/clean.py`。
- 测试 `tests/unit/dedup/test_clean_plan_service.py`、`tests/unit/dedup/test_clean_executor.py`、`tests/unit/test_dedup_clean_api.py`。

**验收：** owned STRM 同时生成 remote + quarantine；remote 失败不触碰本地；shared/unverified 只生成 quarantine；execute 只接收 plan_id 且重复执行幂等。清理成功后 GET 不再返回已清理文件。

### Task 5：Crawler 回归与 rollout

**文件：** 仅在回归失败时修改已有 Crawler/frontend 文件；不重新引入重复配置入口。

**验收：** Crawler 定向后端回归与前端全量单测保持通过；rollout/preflight 开关可观测，默认关闭破坏性远端动作并支持回滚。

### Task 6：审查发现的物化与状态安全缺口

**文件：**
- 新增 `services/dedup/services/result_materializer.py`。
- 修改 `scanner_finalize.py`、`scanner_grouping.py`、`provenance_resolver.py`、`result_index_store.py`、`clean_plan_store.py`。
- 补 `test_result_materializer.py`、index-ready/index-failed、URL provenance、plan expiry 与 index state 回归。

**验收：** 同一影片和同一集的 raw groups 在 finalize 合并，不同集不合并；海报和 `.strm` 展示路径来自 catalog/index；MediaHelp URL 能解析到 catalog row；failed index 返回稳定错误；隐式任务选择最新 ready；过期计划及非 ready index 清理均零副作用。

## 最终硬化状态与验收项

### 已落地硬化点

- 一次性 schema migration：`ensure_dedup_index_schema()` 负责 `strm_catalog`、`dedup_result_groups`、`dedup_result_files`、`dedup_index_state` 的幂等建表/补列/索引；`CleanPlanStore` 负责 `dedup_clean_plans`、`dedup_clean_steps` 的幂等建表/索引。上线前必须随启动或 preflight 执行一次，不允许把首次建表成本留给 GET 页面请求，也不得恢复 GET 时扫描文件系统。
- `REMOTE_SOURCE_NOT_FOUND` 数字码 allowlist：115 SDK 异常只在 `_SOURCE_ABSENT_115_ERRNOS = {20018, 50015, 90008, 231011, 430004}` 且异常链能解析到对应 `errno/errNo/errcode/errCode/code/msg_code` 时，才归一为 `REMOTE_SOURCE_NOT_FOUND`；其它远端异常一律保持 `CLOUD115_OPERATION_FAILED`，阻断本地 quarantine 和 index cleaned。
- retry 状态机：plan 只允许 `planned -> running -> completed/partial/remote_failed/local_failed/remote_unknown/expired`；可重试状态限定为 `partial`、`remote_failed`、`local_failed`、`remote_unknown`。phase 级别只重跑 `failed/pending` 的远端或本地步骤，已 `succeeded/blocked/none` 的步骤不重算 provenance、不改 plan、不切换文件。
- quarantine 强校验：preview 固化 `device/inode/size/mtime_ns/sha256` 和目标隔离路径；execute 前必须存在 64 位小写十六进制 SHA256。移动优先 hardlink，同盘路径执行 destination file fsync、destination parent fsync、源文件再校验、unlink、source parent fsync；跨盘 copy 走临时文件、fsync、SHA256 双向校验、发布、再校验源文件后 unlink。
- `pickcode -> numeric fid`：STRM catalog 同时保存 `cloud115_reference`（播放引用/pick_code）与 `cloud115_file_id`（可写数字 fid）；resolver 可用 pick_code 查 catalog，但最终 remote action 只使用 catalog/认证 115 扫描确认过的数字 `cloud115_file_id`，不得把非数字 pickcode 当远端 file id。
- 缺失网盘原文 local-only：preview 阶段无法证明 owned 或缺少数字 fid 时，远端动作固定为 `blocked`，只允许本地 `.strm` quarantine；execute 阶段如果真实 115 返回 allowlist 内源文件不存在，记录 `REMOTE_SOURCE_NOT_FOUND`，只把它视为“远端源已不存在”的幂等语义，用于继续本地 quarantine，不再尝试二次删除或换 file id。
- clean plan 过期硬门禁：`expires_at <= now` 必须持久化为 `expired` 并返回 `dedup.clean.plan_expired`，不得触发 remote/local/index 副作用；`retry()` 同样不能绕过过期门禁。

### 必须保留的真实 115 验收记录

以下记录用于证明“真实 115 源文件清理 + STRM quarantine + index 更新”已经在受控样本上跑通。它是验收记录，不是再次执行清理的指令；若后续补证，只能记录已经发生的一次清理结果，禁止为了补表而再次删除同一批文件。

| 字段 | 验收要求 | 当前状态 |
| --- | --- | --- |
| task id | 记录产生 ready result index 的扫描任务 ID | `ed1101ca-c987-4e85-ad95-19d286e6d818`，当前 index 仍为 `ready` |
| plan id | 记录 `/clean/preview` 生成且 `/clean/execute` 使用的冻结 plan ID | `f6f23460-3639-429f-89c1-31802d1c0a9b`，持久化状态 `completed` |
| file ids | 记录本地 index file id、解析出的数字 `cloud115_file_id`、如存在则记录 pickcode/reference | 清理 `3355516527565602603`；保留推荐 `3355514572072025510`；parent CID `3355533235600751856` |
| 115 文件数 | 执行前后同一目录或同一检索条件从 `24 -> 23`，证明远端只减少 1 个目标文件 | 清理前 `24`，清理后受限 authenticated 115 只读扫描返回 `23`；被清理 fid 不存在，保留 fid 仍存在 |
| quarantine SHA256 | 记录 preview SHA256 与 quarantine 后 SHA256 一致 | 历史样本 quarantine 当前摘要 `f57078a9c8e74b5af3587369115fe9f0f7832cdf7141e2fe988b480493aa6fda`；该 plan 生成于 SHA256 字段上线前，不冒充 preview digest 一致性证据 |
| index 验收 | GET groups/detail 不再返回已清理 file id，组计数/可回收大小重算正确 | 同 task 下清理 fid 计数 `0`，保留 fid 计数 `1`；列表首页返回 8 组 ready 结果 |
| 二次删除保护 | 明确写入“该样本不再次删除，仅作验收记录” | **该样本不再次删除，仅作验收记录** |

2026-08-17 热更后又执行了一次不修改 115 的受限运行态验证：对 CID `3355533235600751856` 调用真实 authenticated `/files` 列表链路，得到 23 个文件、46 个可唯一解析 reference；23 个现存 STRM 均生成 numeric fid 且 parent CID 正确，非数字可写 fid 为 0。未命中 reference 的 resolver 结果为 `cloud115_file_id = null`，仅允许 local-only。验证库保存于 `/data/hotfix-backups/20260817T125627+0800/authenticated-scan-catalog.db`，`PRAGMA quick_check = ok`。

上述数据来自持久化 clean plan/index、quarantine 实体和本轮真实 115 只读响应，不是测试 fixture。历史 plan 的 `source_fingerprint_json` 尚无 SHA256，所以强摘要 preview -> execute 一致性仍以本轮 RED -> GREEN 回归与新 plan 的 fail-closed 实现为证，不用历史样本补造证据。

### 合同与运行态收口

- `/clean/preview`、`/clean/execute`、`/files/{file_id}/clean` 已补齐严格的 plan/ledger `response_model`；`CleanFileResponse` 与单文件 plan 共用同一字段合同，避免成功响应绕过 schema 守门。
- broad-exception 合同已同步当前确有边界语义的 API、executor、quarantine、SQLite rollback owner；`_enrich_group_provenance` 删除静默吞异常分支，并以回归测试证明非法只读 file object 会显式失败。
- warn/fail 文案补齐处置结果与下一步建议；合同组、Dedup 定向单测、Pyright（0 errors）、ruff、compile guardrail 均通过。
- 2026-08-17 13:49 +0800 对运行容器做了 7 个漂移 Python 文件的增量热同步，先备份 `/data/hotfix-backups/20260817T134917+0800/runtime-before.tgz`，随后重启 `subnotifyhub`；容器 health/readyz 和 live OpenAPI schema 均通过。该 overlay 不是正式镜像，重建容器前必须把改动固化到镜像或正式发布包。

## 验证顺序

1. 每个任务的单测 RED→GREEN：
   `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>`
2. Dedup 相关全量测试，再跑 Crawler 后端/前端定向测试。
3. `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache <changed-files>`。
4. `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache <changed-files>`。
5. `npm run clean`、`git diff --check`、`git status --short`，确认无缓存和临时 symlink（只删除 `frontend/node_modules` symlink，不删除其真实目标）。

## 发布与回滚

- 先启用只读物化 index 和 catalog，观察 index build latency、GET latency、clean preview blocked 比例。
- 再按任务开启 clean execute；远端动作保留 recycle/trash，失败状态可 retry，任何 ownership 不确定都保持本地 quarantine-only。
- 发现索引构建失败时回退到只读历史结果并将状态标记 `stale`，不得恢复 GET 时文件系统扫描。
- 发现清理异常时关闭 execute rollout 开关，保留已冻结 plan 和 quarantine 证据，禁止重算路径或自动切换远端文件。
