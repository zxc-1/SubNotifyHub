# Engineering Guardrails And Local Developer Experience Spec

## 背景

当前仓库并不缺工程门禁，而是缺一份把“哪些门禁已经生效、哪些只是回归观察、哪些变更该触发哪些验证”说清楚的独立 spec。

现状里已经存在多套工程护栏资产：

- `.github/workflows/ci.yml`
- `.github/workflows/ci-full.yml`
- `.github/workflows/ci-nightly.yml`
- `.pre-commit-config.yaml`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/GOVERNANCE_LEDGER.md`
- `tools/check_layering.py`
- `tools/check_modularity.py`
- `tools/scan_swallowed_exceptions.py`
- `tools/baselines/check_layering.txt`
- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_governance_guardrails_contract.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`

但这些资产当前仍存在几个明显问题：

1. `PR Gate / Main Full / Nightly / pre-commit` 的职责边界还没有被单独钉成域级真相源。
2. `docs-only / tests-only / baseline-only / guardrail-truth-source-only` 的分类语义没有被统一定义成上位口径。
3. 本地开发入口仍过度绑定 `.venv/bin/...`，Git 基线异常时也缺少更高层的回退规则。
4. guardrail 真相源变更容易把不相干的验证也一起拽进来，导致 plan 和 PR 写集越界。

一句人话：这份 spec 不是为了再发明一套新 CI，而是把“工程门禁域到底谁说了算、什么时候该拦、什么时候该显式验证”这件事单独钉死，免得后续 plan 继续串味。

## 目标

这份 spec 的目标是：

1. 定义 `工程门禁与本地开发体验` 的治理边界，和 `热点治理`、`运行交付` 明确拆开。
2. 定义 `PR Gate / Main Full / Nightly / Local pre-commit` 的职责分工与优先级。
3. 定义 guardrail 真相源、变更分类与 blocking 验证之间的映射关系。
4. 定义 Git 基线异常和本地环境异常时的回退策略，避免把 `changed-only` 和 `staged-only` 当万能真相源。
5. 为后续独立 implementation plan 提供上位口径，并约束后续 PR 不得再引入第二套机器真相源。

## 非目标

这份 spec 不负责：

1. 直接调整业务 owner、热点 owner 或 parser/share/crawler 的实现边界。
2. 统辖 `部署姿势 / probes / 运行交付 baseline / fail-open 可观测性` 等运行交付议题。
3. 直接给出 workflow 逐行改法、脚本实现步骤或 PR 切分清单。
4. 宣布当前 live workflow、baseline、contract 立即失效。
5. 在正文里长期维护某个具体 strict hotspot 路径清单或 broad-exception allowlist 条目。

## 真相源关系与生效条件

这份 spec 是 `工程门禁域补充 spec`，用于定义工程护栏的上位边界、职责和验证口径。

它的职责不是立刻取代当前 live 配置，而是收拢该治理域的判定标准。对应关系如下：

- `.github/workflows/ci.yml`
  - 继续作为当前 `PR Gate` 的机器真相源。
  - 在本 spec 对应规则同步落地前，PR 阶段的实际 blocking 逻辑仍以 live workflow 为准。
- `.github/workflows/ci-full.yml`
  - 继续作为 `main / full` 的机器真相源。
  - 本 spec 只定义它的职责边界，不把目标态直接写成现状。
- `.github/workflows/ci-nightly.yml`
  - 继续作为 nightly/manual 回归的机器真相源。
  - 本 spec 不把 nightly 升格成 merge gate。
- `.pre-commit-config.yaml`
  - 继续作为本地提交护栏的机器真相源。
  - 本 spec 只约束它与 CI、docs、contract 的关系。
- `docs/CI_LAYERED_STRATEGY.md`
  - 继续作为面向人的现状说明文档。
  - 只有在与 workflow / pre-commit / contract 同步后，才可反映新的现行口径。
- `docs/GOVERNANCE_LEDGER.md`
  - 继续作为审批、现行门禁、例外与台账记录。
  - 若 ledger 记录与 live workflow 冲突，以 live workflow 为准；若 plan 想改变 ledger 定义的工程门禁事实，必须先回到本 spec review。
- `tests/contract/*` 与 `tools/baselines/*`
  - 继续作为对应 guardrail 的机器真相源组成部分。
  - 本 spec 不替代它们，只约束“触碰什么，就显式验证什么”。

冲突处理规则：

1. 若问题属于“当前已经生效的 blocking 逻辑”，以 live workflow / pre-commit / baseline / contract 为准。
2. 本 spec 只有在对应规则同步进入它实际影响的 truth-source surface 以及对应现状文档后，才对该范围形成新的现行口径。
3. 若后续 plan 想扩大或缩小 blocking 验证集合、改变变更分类、或者新增第二套机器真相源，必须先回到本 spec review。

## 工程门禁域的定义与边界

### 1. 这个治理域包含什么

`工程门禁与本地开发体验` 包含以下对象：

- merge 前的自动门禁
- merge 后和定时回归的职责划分
- 本地提交前的最小护栏
- 变更分类与验证映射
- guardrail 真相源同步规则
- Git 基线异常、本地环境异常时的显式回退策略

### 2. 这个治理域不包含什么

以下内容不属于本 spec 的范围：

- strict hotspot 里具体该纳入哪些业务路径
- broad-exception 的业务级清理顺序
- runtime health / readiness / startup 探针语义
- split 部署、镜像角色、资源模板
- logging、dedup、parser、share resolver 等热点 owner 的实现治理

### 3. 工程门禁域中的机器真相源单元

工程门禁域按机器真相源可拆为以下单元：

| 单元 | 机器真相源 | 主要职责 |
| --- | --- | --- |
| 静态质量门 | `ruff / format / compile / pyright` 所在 workflow 与本地 hook | 阻止基础语法、风格和显式类型回退 |
| 分层门 | `tools.check_layering --baseline tools/baselines/check_layering.txt` | 阻止依赖边界回退 |
| 热点复杂度门 | `tools.check_modularity --paths ...` + hotspot contract | 约束高回归热点复杂度 |
| 静默异常探测 | `tools.scan_swallowed_exceptions` | 发现新增静默吞异常模式 |
| broad-exception 增量控制 | `tools/baselines/broad_exception_paths.txt` + contract | 控制 broad catch 增量与例外范围 |
| contract guardrails | `tests/contract/*` 中的治理合同 | 锁定 docs / workflow / baseline / hotspot 同步 |
| 本地入口 | `.pre-commit-config.yaml` 与后续统一入口 | 提前阻断最容易回归的问题 |

原则上，每个单元只能有一套机器真相源。人类说明文档可以解释，但不能并行裁决。

补充说明：

- `docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` 属于同步载体与说明文档，不属于独立机器真相源。
- 它们的职责是反映当前 active gate，而不是和 workflow、baseline、contract 并列裁决。

## Workflow 职责划分

### PR Gate：`.github/workflows/ci.yml`

`PR Gate` 是唯一的 merge 前 blocking 护栏。

它的职责是：

- 在 `pull_request / merge_group` 阶段执行快速且确定性的阻断验证
- 负责 live merge safety，而不是承担所有趋势分析
- 承载当前 active 的 `lint / compile / unit-fast / targeted integration / relevant contract guardrails`

它不负责：

- 兜底所有长耗时回归
- 承担 nightly 的趋势分析职责
- 因为其它治理域历史欠账而无限扩容 blocking 范围

### Main Full：`.github/workflows/ci-full.yml`

`Main Full` 是 merge 后的广覆盖回归，不是第二套 merge gate。

它的职责是：

- 在 `main push / manual` 阶段做更广的回归覆盖
- 检查 PR 阶段不适合全量承担的分类逻辑与回归范围
- 在不改变 live merge truth source 的前提下补充回归面

它不应：

- 改写 `PR Gate` 的 live blocking 定义
- 用“main 上能发现问题”去替代“PR 阶段应该拦住的问题”
- 继续容忍 `tests-only` 误分类成漏跑

### Nightly：`.github/workflows/ci-nightly.yml`

`Nightly` 是趋势、漂移和冷门回归的观察层，不是 merge blocker。

它的职责是：

- 运行更慢、更宽的回归集合
- 为人工复盘提供趋势证据和失败样本
- 捕捉 `property / integration / contract` 的周期性漂移

它不应：

- 作为缺失 PR gate 的补锅工具
- 承担对 live blocking truth source 的定义权
- 让“nightly 会跑”成为 PR 省略验证的理由

### Local pre-commit：`.pre-commit-config.yaml`

本地 pre-commit 是开发者反馈层，不是第二套策略中心。

它的职责是：

- 在提交前尽早暴露最容易回归的静态问题
- 复用 repo-local 环境，减少反馈延迟
- 与 live workflow 共享同一套 guardrail 定义，而不是自创规则

它不应：

- 独立定义另一套 hotspot、baseline 或 contract 语义
- 在缺少环境时静默跳过关键检查
- 继续把 `.venv/bin/...` 扩散成到处都要手敲的用户入口

## 变更分类与 Blocking 验证规则

### 1. 分类原则

工程门禁域内的变更分类必须服务于“触碰什么真相源，就显式验证什么”，而不是服务于“尽量少跑”。

### 2. 分类定义

#### docs-only

满足以下条件时才算 `docs-only`：

- 只改文档文本
- 且没有触碰 live machine truth source 的现状说明章节
- 且没有改到会描述当前 active gate 的 docs 同步面

纯 `docs-only` 可以继续按轻量口径跳过测试。

#### guardrail-truth-source-only

当变更触碰以下任一对象时，不得继续按普通 docs-only 处理：

- `.github/workflows/*.yml`
- `.pre-commit-config.yaml`
- `tools/check_layering.py`
- `tools/check_modularity.py`
- `tools/scan_swallowed_exceptions.py`
- 上述 guardrail 脚本直接依赖、且会改变 live 判定语义的 shared helper
- `tools/baselines/*`
- `tests/contract/*` 中的治理合同
- `docs/CI_LAYERED_STRATEGY.md` 与 `docs/GOVERNANCE_LEDGER.md` 中描述当前 active gate 的对应章节

`guardrail-truth-source-only` 的规则是：

- 必须运行被触碰 surface 自身的显式验证
- 若该 surface 已有现成 contract，则对应 contract 也必须通过
- 不能自动把不相干治理域的验证一起拖进来
- 不能用“只改了文档”逃掉 sync contract

这里的 guardrail 脚本改动同样视为 truth-source surface：

- 改脚本实现，不等于“只是内部代码重构”
- 只要会改变 live gate 的判定结果，就必须按 `guardrail-truth-source-only` 处理

#### baseline-only

当变更只触碰 baseline 文件时，必须按 baseline 所属 guardrail 走显式验证。

例如：

- 改 `broad_exception_paths.txt`，就显式验证 broad-exception contract 与对应扫描器口径
- 改 `check_layering.txt`，就显式验证 layering baseline 模式

baseline-only 不是 docs-only，也不是普通 CI-only。

#### strict hotspot bundle 变更

当变更触碰以下任一 active strict hotspot 面时，视为 `strict hotspot bundle 变更`：

- `.github/workflows/ci.yml` 中当前 live strict hotspot 的 fixed-path 定义
- `.pre-commit-config.yaml` 中 strict hotspot hook 的 `files` / `args`
- `tests/contract/test_governance_guardrails_contract.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `docs/CI_LAYERED_STRATEGY.md` 与 `docs/GOVERNANCE_LEDGER.md` 中记录当前 active strict hotspot bundle 的对应章节

它的 canonical 判定口径不是“某个路径在全文出现过”，而是：

- live fixed-path 定义
- 对应 hotspot sync contract
- 当前 active bundle 的同步章节

三者共同定义“当前 bundle 被触碰了没有”。说明文档只承担同步面，不单独裁决。

### 2.1 受控同步面的章节边界

为了避免把普通文档改动一股脑升级成 guardrail 变更，当前只把以下内容视为受控同步面：

`docs/CI_LAYERED_STRATEGY.md`

- `### 1) PR Gate：.github/workflows/ci.yml`
- `## 本地提交护栏`
- `## 本地热点治理`
- `### 2) Main Full：.github/workflows/ci-full.yml`
- `### 3) Nightly Regression：.github/workflows/ci-nightly.yml`
- 明确声明当前 active merge gate、strict hotspot bundle、baseline truth source 的段落

`docs/GOVERNANCE_LEDGER.md`

- 开头声明“当前已生效门禁 / 现行 PR gate / guardrail truth source”的段落
- `## strict hotspot bundle`
- 明确记录 broad-exception baseline、current active gate、现行例外审批事实的章节

以下内容默认不算受控同步面：

- 单个 task 的 owner write set 记录
- 历史 PR 台账
- 不声明当前 active gate 的普通说明文字

若新增章节想承担 active gate 同步职责，必须在 heading 或正文里显式写出“当前 active / 现行 / truth source”标记；否则按普通 docs 处理。

#### tests-only

`tests-only` 变更必须服务于“改了哪类测试，就跑哪类测试”，不能因为分类粗糙而漏跑本应触发的 suite。

原则上：

- 只改 unit tests，至少跑 unit
- 改 contract tests，至少跑 contract
- 改 property tests，至少跑 property
- 不允许出现“tests-only 却没有任何有效回归覆盖”的状态

#### workflow-only / pre-commit-only

只改 workflow 或本地 gate 配置，不等于低风险。

`workflow-only / pre-commit-only` 至少要保证：

- 相关分类逻辑仍可达
- 相关 contract guardrail 没被绕开
- 最小 smoke 或最小对应验证仍然存在

### 2.2 术语表

为避免同一类变更被不同人起不同名字，本 spec 统一使用以下术语：

- `docs-only`
  - 普通文档改动，不触碰 active gate 同步面
- `guardrail-truth-source-only`
  - 触碰 workflow、pre-commit、guardrail 脚本、baseline、contract 或 active gate 同步面
- `baseline-only`
  - 只触碰 baseline 面
- `strict hotspot bundle 变更`
  - 触碰 active strict hotspot 定义面
- `tests-only`
  - 只触碰测试代码
- `workflow-only`
  - 只触碰 `.github/workflows/*.yml`
- `pre-commit-only`
  - 只触碰 `.pre-commit-config.yaml`

若某次变更同时命中多个术语，仍按后文“多标签变更的裁决顺序”收口，不允许另起新标签名。

### 3. 多标签变更的裁决顺序

同一次变更可能同时命中多个标签。后续 planning 必须按“触碰到的 truth-source surface 累积最低必跑验证”裁决，而不是强行只认一个主标签。

固定优先级只用于识别“最具体的分类名”，不用于丢弃其它已触碰 truth-source surface 的必要验证：

裁决规则如下：

1. 先识别变更实际触碰了哪些 truth-source surface。
2. 对每一个被触碰的 surface，累积其最低必跑验证。
3. 只排除与本次变更完全无关的治理域验证，不排除已经触碰到的其它 surface 的必要验证。
4. 若无法判断某个 docs 章节是否属于 active gate，同步面一律按更严格的 `guardrail-truth-source-only` 处理。

示例：

- 只改 `tools/baselines/broad_exception_paths.txt`
  - 同时命中 `baseline-only` 与 `guardrail-truth-source-only`
  - 必跑 broad-exception 对应 contract 与 baseline 验证，不额外拖入 hotspot 或 layering 的无关验证
- 只改 `.github/workflows/ci-full.yml`
  - 同时命中 `guardrail-truth-source-only` 与 `workflow-only`
  - 必跑 workflow 分类可达性或最小 smoke；若该改动同时改了某个 contract step，还要补对应 contract 执行
- 只改 `tests/contract/test_governance_guardrails_contract.py`
  - 同时命中 `guardrail-truth-source-only` 与 `tests-only`
  - 必跑该 contract 自身执行；若同时触碰 strict hotspot bundle 定义面，还要补 strict hotspot 对应显式验证
- 同时改 `.github/workflows/ci.yml` 与 `tools/baselines/broad_exception_paths.txt`
  - 同时触碰 workflow surface 与 broad-exception baseline surface
  - 必跑 workflow 分类/可达性验证 + broad-exception 对应 contract 与 baseline 验证；不得因为“主标签更具体”漏掉其中一面

### 4. Blocking 验证映射

| 变更类型 | 最低要求 |
| --- | --- |
| docs-only | 可继续轻量处理，但不得触碰 active gate 章节 |
| guardrail-truth-source-only | 必跑被触碰 surface 的显式验证；若已有现成 contract，则 contract 也必须通过 |
| broad-exception baseline-only | broad-exception baseline 显式验证；若已有对应 contract，则 contract 也必须通过 |
| layering baseline-only | `check_layering --baseline`；若已有对应 contract 或同步章节，则一并验证 |
| strict hotspot bundle 变更 | 显式 `check_modularity --paths <bundle>`；若已有 hotspot sync contract，则 contract 也必须通过 |
| tests-only | 至少跑被改动测试所属的 suite，不允许漏跑 |
| workflow-only / pre-commit-only | 配置可解析 + 对应 surface 的最小 smoke/可达性验证；若已有现成 contract，则 contract 也必须通过 |

脚本 / workflow / hook 的最低证据进一步约束如下：

| 触碰面 | 最低显式验证 |
| --- | --- |
| `tools/check_layering.py` 或其 live helper | 至少一次 `check_layering --baseline ...` 真实执行；若已有对应 contract，则 contract 也必须通过 |
| `tools/check_modularity.py` 或其 live helper | 至少一次显式 `check_modularity --paths ...` 真实执行；若已有 hotspot sync contract，则 contract 也必须通过 |
| `tools/scan_swallowed_exceptions.py` 或其 live helper | 至少一次显式扫描执行；若已有对应说明同步 contract，则 contract 也必须通过 |
| `.github/workflows/*.yml` | 配置可解析 + 至少一个目标 job 的可达性/最小 smoke 证据；若已有绑定 contract，则该 contract 也必须通过 |
| `.pre-commit-config.yaml` | 配置可解析 + 至少一个目标 hook 可被调用的证据；若已有绑定 contract，则该 contract 也必须通过 |

这里的“最小 smoke / 最小对应验证”最低标准是：

1. 配置能被解析，不存在语法级错误。
2. 对应 contract 仍能命中当前 active truth-source surface。
3. 至少一个受影响 job / hook / script 能被真实调用，或有等价的 dry-run 可达性证据。

原则上，plan 和 PR 只能要求与其写集直接相关的 blocking 验证。若因为验证集合定义不清导致写集扩张，说明应先回到本 spec 修口径。

## 本地开发入口与回退策略

### 1. 本地入口原则

本地开发入口必须满足以下条件：

1. 对人类使用者是单一、可解释、可复现的。
2. 对机器护栏复用 repo-local 环境，避免额外拉第二套环境。
3. 环境缺失时要显式失败并给出准备步骤，而不是静默绕过。

### 2. `.venv/bin/...` 的定位

当前 `.pre-commit-config.yaml` 复用 `.venv/bin/python`、`.venv/bin/ruff` 属于实现细节，不等于用户级入口合同。

本 spec 的口径是：

- 在统一入口落地前，允许 pre-commit 暂时复用 `.venv/bin/...`
- 但不允许继续把 `.venv/bin/...` 扩散成多套面向人的“标准命令”
- 若后续引入 `Makefile`、`scripts/dev-check` 或其它 repo-local 入口，应由独立 plan 收口为唯一入口

### 2.1 本地环境异常的受控回退

除了 Git 基线异常之外，以下场景都属于 `本地环境异常`：

- `.venv` 缺失
- repo-local 工具不可导入或不可执行
- 统一入口尚未落地，当前只剩历史直调命令
- Python 版本或依赖环境明显不满足当前仓库约定

处理规则如下：

| 异常场景 | 允许的受控回退 | 何时必须停止 |
| --- | --- | --- |
| `.venv` 缺失或未 bootstrap | 只允许显式提示 bootstrap 步骤；不允许把缺环境当成验证通过 | 若计划想引入新的长期入口或系统级兜底，必须停回 spec review |
| hook 二进制不可用，但对应 `python -m ...` 可直接执行 | 允许临时改用 repo-local 的 `python -m` 直调做显式验证 | 不允许把这类临时直调扩散成新的长期用户入口 |
| 统一入口未就绪 | 允许继续使用当前仓库已记录的 repo-local 命令集合作为过渡 | 若计划想同时引入第二套新入口和迁移策略，必须停回 spec review |
| Python 版本或依赖明显不符 | 只允许显式失败并要求回到仓库约定环境 | 不允许临时降级到任意系统 Python 或第三套环境 |

一句人话：环境坏了可以显式回退，但不能借机再造一套新的长期入口。

### 3. Git 基线异常时的显式回退

若出现以下任一情况，视为 `Git 基线异常`：

- `git status` 大面积异常
- `git ls-files` 结果明显不可信
- linked worktree 与 Git 元数据不一致
- `changed-only` / `staged-only` 的命中集合无法证明可靠

最低触发样例如下：

- 实际已改文件存在，但 `git diff --name-only` 或 `git diff --cached --name-only` 返回空
- 当前是 tracked worktree，却出现异常数量级的 `??` 且与实际改动明显不符
- `git rev-parse --show-toplevel`、`git worktree list` 与当前工作目录关系明显错位

此时必须切换到显式回退模式：

- 对 strict hotspot 用显式 `tools.check_modularity --paths ...`
- 对静默异常扫描用显式 `--paths`
- 对关键 contract 用定向 `pytest`
- 不得再把 diff/staged 结果当唯一真相源

一句人话：Git 基线歪了，就别再拿智能分类装精确制导。

## Stop Condition 与冲突回送规则

出现以下任一情况，必须暂停并回到本 spec review：

1. 同一类 guardrail 出现第二套机器真相源。
2. workflow、pre-commit、baseline、contract 与现状文档之间开始相互矛盾。
3. plan 为了改工程门禁，开始顺手把运行交付或业务 owner 治理也一起带上。
4. blocking 验证集合已经超出该写集应承担的治理域。
5. `tests-only / baseline-only / guardrail-truth-source-only` 的分类语义需要被重新定义。

若冲突已经涉及 `0408 hotspot governance master spec` 的上位边界，则必须先回到 [2026-04-08-hotspot-governance-master-spec.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md) review。

## 附表：当前门禁现状与缺口

| 门禁类别 | 当前机器真相源 | 同步载体 / 说明文档 | 当前角色 | 已知缺口 | 后续收口方向 |
| --- | --- | --- | --- | --- | --- |
| PR Gate | `.github/workflows/ci.yml` | `docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` | 唯一 merge blocker | guardrail 口径和分类语义仍靠多文档拼接 | 由本 spec 下游 plan 收口 |
| Main Full | `.github/workflows/ci-full.yml` | `docs/CI_LAYERED_STRATEGY.md` | merge 后广回归 | `tests-only` 分类存在漏跑风险 | 由本 spec 下游 plan 收口 |
| Nightly | `.github/workflows/ci-nightly.yml` | `docs/CI_LAYERED_STRATEGY.md` | 趋势观察层 | 尚未形成更清晰的 drift/留证约束 | 保持观察层定位 |
| Local pre-commit | `.pre-commit-config.yaml` | `docs/CI_LAYERED_STRATEGY.md` | 本地提交反馈层 | 过度依赖 `.venv/bin/...`，统一入口缺失 | 由本 spec 下游 plan 收口 |
| strict hotspot bundle | live fixed-path 定义 + hotspot sync contract | `docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` | 热点复杂度控制 | 与最新真实热区仍有错位 | 继续服从热点治理 spec，与本 spec 只在工程面同步 |
| broad-exception baseline | `tools/baselines/broad_exception_paths.txt` + 对应 contract | `docs/GOVERNANCE_LEDGER.md`、`docs/EXCEPTION_HANDLING.md`、`docs/CI_LAYERED_STRATEGY.md` | broad catch 增量控制 | 与其它分类语义联动仍不清晰 | 由本 spec 下游 plan 收口 |
| layering | `check_layering` + `tools/baselines/check_layering.txt` | `docs/CI_LAYERED_STRATEGY.md` | 分层回退防线 | 只防边界回退，不替代行为锁 | 保持现状 |
| swallowed exceptions | `tools.scan_swallowed_exceptions` | `docs/EXCEPTION_HANDLING.md` | 辅助探测 | 不能替代 broad-exception 政策 | 保持辅助角色 |
| contract guardrails | `tests/contract/*` 中对应治理合同 | `docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` | 治理同步锁门 | contract 目录和 marker 语义仍未完全收口 | 由本 spec 下游 plan 收口 |

补充说明：

- `docs/EXCEPTION_HANDLING.md` 在这里属于说明文档，不承担 active gate 的独立同步裁决职责。

## 结论

这份 spec 的职责不是让工程门禁无限加码，而是定义：

- 哪些检查属于 live blocking
- 哪些检查属于 merge 后或 nightly 观察
- 什么叫 guardrail 真相源
- 什么叫“触碰什么，就显式验证什么”
- 什么情况下必须放弃智能分类，回到显式路径验证

后续所有 `工程门禁与本地开发体验` 相关 plan，都必须服从这份 spec 的职责边界和验证口径，不能再把 `热点治理`、`运行交付`、`本地入口` 混成一锅。
