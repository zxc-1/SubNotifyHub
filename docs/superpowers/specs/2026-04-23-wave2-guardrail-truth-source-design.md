# Wave 2 Guardrail Truth Source Design

> 状态说明（2026-04-23）：本文档是 `Governance Reliability Wave 2` 的 `Spec A`，负责定义 guardrail 真相源收口方案。
> 本 spec 目前描述的是目标态与迁移策略；在对应改动真正进入 `CI / pre-commit / contract / active docs` 之前，仓库现行门禁仍以当前实现为准。

## 背景

当前仓库的主要问题已经不是“有没有 guardrail”，而是“同一套 guardrail 规则由多份文本和多段逻辑同时表达”。

现状上，仓库已经具备较强的治理资产：

- `tools/guardrail_targets.py`
- `.github/workflows/ci.yml`
- `.pre-commit-config.yaml`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/GOVERNANCE_LEDGER.md`
- `tests/contract/test_governance_guardrails_contract.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`

但这些资产目前仍存在明显分裂：

1. `strict hotspot paths` 已部分收口在 `tools/guardrail_targets.py`。
2. `guardrail truth source surface` 的 changed-file 分类逻辑仍主要内嵌在 `ci.yml` 的 shell case 中。
3. `active docs marker` 仍以文档字面串匹配形式存在于 workflow 中。
4. contract 测试仍在同时校验多份文件里的硬编码副本。
5. `docs/CI_LAYERED_STRATEGY.md` 与 `docs/GOVERNANCE_LEDGER.md` 还承担了过多“规则副本”职责。

一句人话：现在不是缺规则，而是规则到处都有影分身。

## 目标

本 spec 的目标是：

1. 定义 guardrail changed-file 分类域的单一机器真相源，统一承载 guardrail 相关共享数据。
2. 统一 `CI / pre-commit / contract` 的消费方式，禁止继续新增手抄规则副本。
3. 明确文档瘦身边界，让 active docs 回到“解释规则与记录决议”的职责。
4. 保持现有分类语义和门禁可达性不退化，尤其不能把 `baseline-only / workflow-only / pre-commit-only / active docs surface` 误降为普通 `docs-only`。
5. 定义可回滚、可 shadow compare 的迁移路径，避免一次切换把主干 CI 炸穿。
6. 明确 Wave 2 的机器治理面落点，避免 Spec B / Spec C 再各起一摊“自称主源”的新 registry。

## 非目标

本 spec 不负责：

1. 重新发明新的 guardrail taxonomy。
2. 重写 `check_layering`、`check_modularity`、`scan_swallowed_exceptions` 的业务逻辑。
3. 引入第二套 YAML 主源或数据库主源。
4. 改写当前所有 contract 的测试风格。
5. 一次性消灭所有 docs 中的热点路径与 contract 名称。
6. 把 runtime policy 或 typecheck scope 强行塞进 guardrail 领域模型里。

## 真相源关系

### 当前事实

- `tools/guardrail_targets.py` 已经是 `strict hotspot paths` 的共享真相源。
- CI 与 pre-commit 已通过 CLI 方式消费该模块的部分能力。
- contract 测试已经直接 import 该模块中的共享路径集合。

### 目标事实

Guardrail changed-file 分类域的唯一机器真相源应扩展为一个统一 registry，承载至少四类共享数据：

1. `STRICT_HOTSPOT_PATHS`
2. `GUARDRAIL_TRUTH_SOURCE_SURFACES`
3. `ACTIVE_GUARDRAIL_DOC_MARKERS`
4. `CLASSIFICATION_SURFACE_PRECEDENCE`

本 spec 推荐继续以 `tools/guardrail_targets.py` 为根，不新增独立 YAML 主源。理由：

- 当前消费者已经部分围绕该模块收口。
- Python 模块更容易做路径规范化、marker 匹配和 CLI 适配。
- 在 GitHub Actions `changes` job 里可以保持 stdlib-only，不引入额外依赖。

### Wave 2 机器治理面落点

为避免跨 spec 再长出新的“影分身主源”，本 spec 额外约束：

1. Wave 2 的机器可执行治理配置统一落在 `tools/*_targets.py` 这条 Python registry 面上。
2. `tools/guardrail_targets.py` 只负责 guardrail changed-file 分类与 strict hotspot 相关真相源。
3. Spec B 若引入 runtime policy registry，应作为并列模块落在 `tools/runtime_policy_targets.py` 一类位置，而不是回写进 docs、workflow shell 或散落常量。
4. Spec C 若引入 typecheck strict scope registry，应作为并列模块落在 `tools/typecheck_targets.py` 一类位置，并通过 contract 校验与 CI / 本地入口一致。
5. 不允许再出现“CI shell 一份、文档一份、测试里再抄一份”的第三类来源。

## 推荐方案

### 方案 A：扩展现有 `tools/guardrail_targets.py` 为统一 registry

这是推荐方案。

设计上将 `tools/guardrail_targets.py` 从“只承载 strict hotspot 路径的脚本”升级为“统一 registry + CLI adapter”。

它需要同时提供：

1. 共享数据常量
2. 路径规范化与匹配逻辑
3. changed-file 分类逻辑
4. 为 GitHub Actions 输出 `key=value` 的 CLI
5. 为 pre-commit 和 contract 提供统一入口

### Registry 结构

推荐至少包含以下字段：

- `STRICT_HOTSPOT_PATHS`
- `GUARDRAIL_TRUTH_SOURCE_SURFACES`
- `ACTIVE_GUARDRAIL_DOC_MARKERS`
- `CLASSIFICATION_SURFACE_PRECEDENCE`
- `DOC_ONLY_PATTERNS`

其中：

- `STRICT_HOTSPOT_PATHS` 是热点 bundle 的唯一机器真相源。
- `GUARDRAIL_TRUTH_SOURCE_SURFACES` 定义哪些路径类型会触发 `guardrail_truth_sources=true`。
- `ACTIVE_GUARDRAIL_DOC_MARKERS` 定义 active docs surface 在哪些文档、哪些 marker 上被视为真相源。
- `CLASSIFICATION_SURFACE_PRECEDENCE` 定义 changed-file 分类时各 surface 的累积与优先顺序。

说明：

- 本 spec 不再把 contract 测试文件名清单本身定义成 truth source。
- 测试选择器属于验证编排层，而不是 guardrail 领域模型；它可以由 workflow 显式维护，或在后续演进为 marker/selector，但不应反向主导 registry 结构。

### CLI 结构

推荐暴露三类子命令：

1. `check-modularity`
2. `pre-commit-check-modularity`
3. `classify-changes`

其中：

- `check-modularity` 与 `pre-commit-check-modularity` 继续复用现有角色。
- `classify-changes` 负责替代 `ci.yml` 中大段 shell case 分类逻辑。

### 分类优先级矩阵

`classify-changes` 必须采用“累积 surface + 明确优先级”的固定规则，而不是实现时自由发挥。推荐顺序如下：

1. `merge_group` 与空 diff 是特殊短路分支，直接输出保守结果。
2. 先判断 `docs_only`：
   - 命中非文档文件，立即 `docs_only=false`
   - 纯文档变更先保留 `docs_only=true`，等待 active docs marker 复核
3. 再累积 machine surface：
   - `.github/workflows/*` -> `workflow_surface=true`
   - `.pre-commit-config.yaml` -> `pre_commit_surface=true`
   - `tools/check_*` / `tools/scan_swallowed_exceptions.py` -> `guardrail_script_surface=true`
   - `tools/baselines/*` -> `baseline_surface=true`
   - `tests/contract/*` -> `contract_surface=true`
4. 只有文档 patch 命中 `ACTIVE_GUARDRAIL_DOC_MARKERS` 时，才允许把文档变更升级为 `active_guardrail_docs_surface=true` 并同步令 `docs_only=false`。
5. 任一 surface 命中后，都必须累积到 `guardrail_truth_sources=true`；后续命中的其他 surface 只能追加，不能覆盖或降级已有结果。
6. `python_code`、`ci_files`、`guardrail_truth_sources` 是并行维度，不互斥，也不得相互清空。

一句话定规矩：changed-file detect 不是“挑一个主标签拍板”，而是“把命中的最低必跑验证面全都累起来”。

### 消费边界

CI：

- `.github/workflows/ci.yml` 的 `changes` job 不再手抄多段 marker 匹配逻辑。
- `changes` job 只负责：
  - checkout
  - 计算 diff 范围
  - 调用 `python -m tools.guardrail_targets classify-changes`
  - 将输出写入 `$GITHUB_OUTPUT`

pre-commit：

- `.pre-commit-config.yaml` 不再内嵌热点路径集合。
- pre-commit 仍通过 CLI 调用 registry，而不是直接复制路径表。

contract：

- `tests/contract/test_governance_guardrails_contract.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`

后续主要职责从“校验多份文件字面串是否完全同步”转向：

1. 校验统一 registry 是否完整。
2. 校验消费者是否都通过 registry 消费。
3. 校验现行门禁语义是否保持不变。

额外约束：

- Spec A 的 contract 不负责把“测试文件名列表”本身固化成新的真相源。
- 若 CI contract step 需要显式指定测试文件，这属于 workflow 编排细节；contract 应验证“编排是否覆盖所需语义”，而不是反过来要求 registry 维护一串测试路径。

docs：

- `docs/CI_LAYERED_STRATEGY.md`
- `docs/GOVERNANCE_LEDGER.md`

只保留：

1. 规则解释
2. 进入 truth-source surface 的判定标准
3. 回退策略
4. 验证矩阵
5. 当前 active gate 的说明

不再长期维护完整热点路径和完整 contract 名单副本。

## 备选方案

### 方案 B：新增 `config/guardrails.yaml` 作为主源

备选方案允许把共享数据抽到 YAML 中，再由 `tools/guardrail_targets.py` 作为 adapter 读取。

优点：

- 人眼可读性好
- 非 Python 消费者理论上更容易接入

缺点：

- 当前仓库已有 Python 模块消费链，新增 YAML 只是再加一层漂移面
- active docs marker 和路径规范化逻辑放进纯数据文件后更难约束正确性
- 需要再维护“YAML 主源 + Python adapter + contract”的三层同步

结论：

除非未来明确出现多个非 Python 消费端，否则不推荐现在就引入 YAML 主源。

## 迁移策略

### Phase 1：Registry 扩展但不切换消费者

目标：

- 先把共享数据收入口径统一的 registry。
- 保持现有 workflow、pre-commit、contract 仍可工作。

要求：

- 先让 contract 能校验 registry 完整性。
- 现有 CLI 行为不得回归。

### Phase 2：CI changed-file detect 双轨运行

目标：

- 让 `classify-changes` CLI 与现有 shell detect 同时输出。
- 比对新旧分类结果。

要求：

- 新旧结果不一致时，不能直接切主。
- 需要记录差异样本并定位是 marker、路径规则还是 docs-only 判定偏差。

### Phase 3：切换 CI / pre-commit / contract 到统一消费

目标：

- 把 shell 大段逻辑收掉。
- 改为 registry CLI 单点输出。

要求：

- `tests / unit-fast` 对 `guardrail_truth_sources` 的可达性必须保持不变。
- `baseline-only / workflow-only / pre-commit-only / contract surface / active docs surface` 不能退化为普通 `docs-only`。
- `CLASSIFICATION_SURFACE_PRECEDENCE` 必须先通过 shadow compare 验证后才能切主。

### Phase 4：文档瘦身

目标：

- docs 从“规则副本”降级成“规则解释”。

要求：

- 仍然保留 active gate、回退策略、验证矩阵说明。
- ledger 继续保留审批、例外和现行口径说明，但不再承载全量副本。

## 风险与回滚

### 主要风险

1. `changes` job 分类语义漂移
2. active docs marker 迁移不完整
3. `tests_fast` 对 `guardrail_truth_sources` 的 reachability 被意外破坏
4. 文档瘦身过度，导致人类读者看不出当前生效门禁
5. 把验证编排细节错误吸进 truth source，导致 registry 维护面反而变大

### 回滚策略

1. 在 CI 切换前保留旧 bash detect 影子路径
2. 如果新旧输出不一致，优先回滚到现行 shell 逻辑
3. registry 数据结构扩展不应破坏现有 `check-modularity` 和 `pre-commit-check-modularity`
4. 文档瘦身失败时，可以暂时保留解释性列表，但不得恢复为新的机器副本

## 验证策略

必须覆盖以下几层：

1. registry 完整性 contract
2. CI changed-file 分类 contract
3. pre-commit 消费 contract
4. `tests_fast` reachability contract
5. broad-exception baseline-only / workflow-only / active docs surface 的分类样例验证
6. `CLASSIFICATION_SURFACE_PRECEDENCE` 的顺序样例验证

## 完成定义

只有同时满足以下条件，Spec A 才算完成：

1. guardrail changed-file 分类域只有一个机器真相源。
2. CI、pre-commit、contract 都通过统一 registry/CLI 读取。
3. 文档不再承担完整规则副本职责。
4. 现有分类语义和门禁 reachability 没有退化。
5. 回滚路径清晰且已验证。
6. Wave 2 其他机器治理配置已明确必须落在同一 `tools/*_targets.py` 治理面，而不是回流到 docs / shell / test 副本。
