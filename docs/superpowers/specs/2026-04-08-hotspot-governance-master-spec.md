# Hotspot Governance Master Spec

> 状态说明（2026-04-12）：本文档作为热点治理的上位补充 spec 正式入库，用于收敛真实热点判定、边界定义与阶段顺序。
> 其中部分约束已被吸收到当前 `ledger / CI / pre-commit / contract` 真相源，但这不代表正文涉及的 `Phase B / Phase C / Phase D` 或相关 follow-up 已全部实现。
> 凡属“当前已生效门禁 / 现状”的判断，仍以仓库现行配置与 active docs 为准，不能把目标态直接当成现状。

## 背景

当前仓库的主要矛盾已经不是“有没有治理规则”，而是“真实热点、过渡结构、guardrail 口径、默认交付姿势”之间还没有完全对齐。

现状上，仓库已经具备较强的治理资产：

- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/MODULE_STRUCTURE.md`
- `docs/EXCEPTION_HANDLING.md`
- `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
- `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
- `tools/check_layering.py`
- `tools/check_modularity.py`
- `tools/scan_swallowed_exceptions.py`
- `tests/contract/test_governance_guardrails_contract.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`

但仓库中的真实复杂度中心已经继续前移，典型表现包括：

- 高热点 owner 仍集中在少数超长文件中，如：
  - `tg_bot/features/share/callbacks.py` 约 `1132` 行，约 `20` 处 broad catch
  - `services/crawler/usecases.py` 约 `1070` 行，约 `8` 处 broad catch
  - `application/usecases/share_resolver/tmdb_lookup_parts.py` 约 `953` 行，约 `22` 处 broad catch
  - `tg_bot/common/parser_share.py` 约 `851` 行，约 `25` 处 broad catch
  - `core/logging/logging_setup.py` 约 `718` 行，约 `18` 处 broad catch
- 部分过渡结构仍在承载真实业务 owner，而不只是兼容导出：
  - `compat facade`
  - `lazy wrapper`
  - `barrel export`
  - `function bag handler`
- 现有热点治理文档和门禁口径总体方向正确，但对“当前真实热区”的覆盖还不完全一致。

一句人话：这份 spec 不是为了再发明一套新治理体系，而是把“当前真实热点该怎么认、该怎么锁、该怎么排顺序”这件事钉成上位真相源。

## 目标

这份 spec 的目标是：

1. 定义热点簇的判定模型，而不是继续按单文件坏味道零散补洞。
2. 定义真实 owner、过渡结构、共享写集和边界规则，避免“拆了一半又长回去”。
3. 明确热点治理与 `guardrail / CI / 台账` 的联动原则，防止多套真相源并存。
4. 明确阶段顺序、准入门槛、例外审批和停止条件，约束后续 plan 和 PR 的施工顺序。
5. 为后续热点治理相关 implementation plan 提供上位口径，并为相邻治理域的独立 spec 提供边界参照。

## 非目标

这份 spec 不负责：

1. 直接给出未来 `2-4` 周的施工排期表。
2. 直接生成可执行代码任务或 PR 清单。
3. 做全仓一次性重构。
4. 取代现有 `0405 / 0406` 文档中的现行生效门禁说明。
5. 统辖 `工程门禁与本地开发体验`、`运行交付与可观测性` 两个相邻治理域的全部细节。
6. 在正文中长期维护文件级施工步骤。

## 真相源关系与生效条件

这份 spec 是“热点治理总控补充 spec”，用于收敛当前真实热点判定、边界定义与阶段顺序。

它的职责不是立刻取代现有 `0405 / 0406 / ledger` 真相源，而是提供一份经 review 后可逐步吸收进现行体系的补充口径。

与现有文档的关系如下：

- `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - 继续保留，作为当前仍然生效的热点治理总纲与主线背景来源。
  - 本 spec 继承其“热点簇治理、过渡结构管理、broad-exception 政策”的主方向，但不直接宣布取代它。
- `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - 继续保留，作为 follow-up 波次与后续细分治理的背景文档。
  - 本 spec 不重写其细分 task，只抽取对后续治理仍有效的边界和顺序原则。
  - 其中已生效的 `Parser gate`、follow-up exception 与共享写集限制，在未显式同步迁移前仍保持有效。
- `docs/GOVERNANCE_LEDGER.md`
  - 继续作为审批、例外、门禁现状和治理台账的落地记录。
  - 在本 spec 对应内容同步落账前，ledger 里的“当前已生效门禁现状”继续优先。
- `docs/CI_LAYERED_STRATEGY.md`
  - 继续作为 CI / pre-commit / contract 护栏的现状说明。
  - 其 hotspot、baseline、truth source 口径应逐步与本 spec 对齐，但在同步变更落地前，仍按现行配置执行。

冲突处理规则：

1. 若问题属于“当前已经生效的 CI / pre-commit / contract / gate 现状”，以仓库当前配置、`0405 / 0406` 文档和 `ledger` 为准，不把目标态写成现状。
2. 本 spec 只有在对应内容同步进入 `ledger / CI / pre-commit / contract` 后，才对相关范围形成新的现行口径。
3. 若后续 implementation plan 想改变本 spec 规定的阶段顺序、共享写集边界或例外审批规则，必须先回到本 spec review。

## 热点判定模型

### 1. 热点簇定义

热点簇不是“单文件行数大”就自动成立，而必须同时满足以下至少两项：

1. 处于高频入口、主调用链或用户主路径上。
2. 同时承担编排、回退、外部调用、输出组装中的两项及以上职责。
3. 存在明显共享写集，多个 PR 很容易改到同一入口链或同一 owner。
4. 仍大量依赖 broad catch、compat facade、lazy wrapper、barrel export 等过渡结构来承载真实逻辑。

### 2. 热点等级

- `P0`
  - 高频入口。
  - 共享写集大。
  - 回归半径大。
  - 对后续治理有前置锁门意义。
- `P1`
  - 不一定是第一刀，但在前置行为锁补齐后应该尽快治理。
  - 典型是 runtime seam、payload 真相源、parser/decision owner。
- `P2`
  - 允许机会式 piggyback。
  - 只有在相关 owner 已经被触碰时才建议收口。
  - 默认不应抢跑。

补充说明：

- `P0 / P1 / P2` 是“治理优先级”维度。
- `Phase A / B / C / D` 是“实施顺序 / 准入门槛”维度。
- 二者不是一一映射关系：同为 `P0` 的热点，也可能因为 gate 依赖不同而落在不同 phase。

### 3. 真实 owner 定义

真实 owner 指满足以下条件的模块：

- 真实决定业务分支、错误分类、外部调用顺序、降级语义或输出 shape。
- 修改它会显著影响回归面。

以下结构默认不算真实 owner：

- 仅做兼容导出
- 仅做惰性 import
- 仅做 re-export
- 仅做简单委派

### 4. 过渡结构政策

以下结构统一定义为“过渡结构”，不是目标边界：

- `compat facade`
- `lazy wrapper`
- `barrel export`
- `function bag handler`

治理规则：

1. 允许短期保留。
2. 禁止继续吸入新业务逻辑。
3. 必须能指出未来收口到哪个真实 owner。
4. 若过渡结构重新承载主业务编排，视为治理回退。

## 边界判定规则

### Entry / Router / Facade

允许：

- 入口分发
- 轻量权限校验
- 参数归一化
- 调用 workflow

禁止：

- 继续承载主业务编排
- 直接手拼复杂输出 shape
- 长期保留 fallback owner

### Workflow / Orchestrator

允许：

- 阶段编排
- 顺序控制
- 错误聚合
- side-effect 协调

禁止：

- 直接揉原始文本解析
- 直接读 env/file/db 细节
- 用 catch-all 掩盖业务语义

### Policy / Parser / Decision

允许：

- 纯规则判断
- 结构化结果构造
- 候选筛选
- 评分与决策

禁止：

- HTTP / DB / 文件 IO
- 读取全局运行时状态
- broad catch 掩盖真实错误语义

### Gateway / Runtime / Repository

允许：

- 外部 API
- 数据库
- 文件系统
- 缓存
- 运行时状态访问

必须：

- 把底层异常映射成显式错误语义

禁止：

- 反向承载业务入口决策
- 偷渡业务 owner 到 runtime/gateway 层

## Guardrail / CI / 台账联动规则

### 1. 单一机器真相源原则

每类治理规则只能有一套机器真相源，禁止双轨：

- `strict hotspot`
  - 固定路径清单 + contract test
- `broad-exception`
  - baseline 文件 + contract test
- `layering`
  - `check_layering` + baseline
- `swallowed exceptions`
  - 扫描器只负责探测新增静默异常，不替代 broad-exception 政策

### 2. 热点名单变更同步规则

任何热点名单、strict bundle、baseline 真相源变更，必须同步更新以下四处：

1. `docs/GOVERNANCE_LEDGER.md`
2. `docs/CI_LAYERED_STRATEGY.md` 或对应 CI 现状文档
3. `pre-commit`
4. `contract tests`

缺任意一处，视为治理未完成。

### 3. baseline-only 变更规则

- `docs-only` 变更可以继续按轻量口径处理。
- 但 `baseline-only`、`guardrail-truth-source-only` 变更不能按普通文档处理。
- 只要触碰：
  - strict hotspot 清单
  - broad-exception baseline
  - guardrail contract 真相源
  - 对应验证就必须显式运行。

### 4. 新热点纳入 strict bundle 的准入条件

只有同时满足以下条件时，才建议纳入 strict bundle：

1. 高频修改
2. 回归代价高
3. 单文件复杂度或共享入口复杂度明显失控

### 5. 行为锁优先

guardrail 不能替代行为测试。

任何热点治理在进入 owner 收口前，必须至少具备一种稳定锁：

- contract test
- corpus test
- workflow test
- baseline 回放

没有行为锁，不允许宣称进入“结构治理”阶段。

## 阶段顺序与准入门槛

说明：

- 本节描述的是“热点治理波次顺序”，不是相邻治理域的完整排期。
- `工程门禁与本地开发体验`、`运行交付与可观测性` 仍需各自独立 spec。
- 但凡直接影响热点治理可信度的 guardrail 对齐工作，可作为本节的前置条件引用。

### Phase A：锁门层

范围：

- hotspot guardrail
- hotspot 相关台账同步
- hotspot truth source 对齐

准入条件：

- 能直接影响后续治理可信度
- 属于“先锁门再动刀”的基础条件

未完成 Phase A 前，不应宣称后续热点已经进入稳定治理。

### Phase B：Parser gate 前置层

范围：

- parser corpus / contract 锁
- parser 相关输出契约
- 与 parser 直接耦合的入口前置冻结

准入条件：

- 目标必须直接决定 parser-dependent 入口的解锁条件
- 必须先补 corpus / contract / 输出 shape 锁

额外规则：

- `TG 分享入口`、`Cloud115 / dispatcher`、share resolver 深水区等 parser-dependent 入口或 owner，不得早于 `Parser gate` 解锁。

### Phase C：高频入口 / runtime seam / 决策中心层

范围：

- 高频入口链
- runtime seam
- payload 真相源
- parser gate 解锁后的 decision owner

准入条件：

- 入口行为已经冻结，且如属 parser-dependent 路径，必须已满足 `Phase B` 前置条件
- 预算、输出 shape、降级语义已可验证

### Phase D：横切热点 / 机会式治理层

范围：

- Dedup Factory
- Logging
- 其他横切 owner

准入条件：

- 不影响前面阶段的可信度
- 原 owner 已被相关任务触碰
- 不以“顺手”名义扩大写集

## 例外审批与停止条件

### 1. 例外审批规则

任何试图跳阶段、扩大写集、提前治理非当前阶段热点的动作，都必须显式审批。

审批记录至少包含：

- `task name`
- `approval type`
- `approved by`
- `approval date`
- `owner write set`
- `ancillary write set`
- `stop condition`
- `evidence link`

审批记录统一落到 `docs/GOVERNANCE_LEDGER.md`。

### 2. 必须停回 review 的情况

出现以下任一情况，必须暂停并回到 spec / ledger review：

1. 写集扩张到未申报共享入口。
2. facade / compat surface 重新吸入主业务逻辑。
3. 行为锁不足却想直接重构 owner。
4. hotspot 边界与本 spec 冲突。
5. 原本串行的共享写集被误当成可并行任务。

### 3. 并行规则

以下情况默认串行：

- 同一真实 owner
- 同一入口链
- 同一共享写集

只有在以下条件同时成立时，才允许并行：

- owner 分离明确
- 写集不重叠
- 验证面互不依赖

## 附表 A：热点簇现状表

| 热点簇 | 主热点文件 | 现状症状 | 共享写集 / 回归半径 | 当前验证面 | 建议阶段 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| TG 分享入口链 | `tg_bot/features/share/callbacks.py`、`tg_bot/app/router.py`、`tg_bot/app/dispatcher.py`、`tg_bot/features/share/resolve_no_tmdb.py` | 高频入口、函数多、broad catch 密度高、入口/回退/回执混编 | 高 | unit + integration workflow 锁已部分存在，但 owner 仍分散 | `Phase C` | 受 `Parser gate` 约束，属于 parser-dependent 入口 |
| Crawler Admin | `services/crawler/usecases.py` | config/status/query/HTTP response 混编 | 高 | admin/crawler 相关 unit 测试已存在 | `Phase C` | 入口高频，但不受 parser gate 限制 |
| Crawler Pipeline | `crawler/pipeline/run_job.py` | stage/cursor/fallback/reporting 交错，catch-all 分散 | 中高 | run_job 相关 unit 锁已存在 | `Phase C` | 应视为 runtime seam，不是单纯长函数 |
| Share Resolver | `application/usecases/share_resolver/tmdb_lookup_parts.py`、`flow_candidate_helpers.py`、`decision_rules.py` | payload 真相源不集中、wrapper 仍遮蔽胖 owner | 高 | detail budget / payload contract 锁部分存在 | `Phase C` | share resolver 深水区同样受 parser gate 影响 |
| Parser | `tg_bot/common/parser.py`、`tg_bot/common/parser_share.py` | heuristic、compat、脏输入处理糊在一起 | 高 | corpus 与 share workflow 锁已部分存在 | `Phase B` | 属于 parser gate 的前置治理对象 |
| Dedup Factory | `services/dedup/factory.py` | 伪 factory，混 client lifecycle / stats / fallback | 中 | 定向验证不足，消费面分散 | `Phase D` | 只允许机会式 piggyback |
| Logging | `core/logging/logging_setup.py` | fail-open、formatter、handler、runtime policy 混编 | 中 | fallback 定向 unit 锁部分存在 | `Phase D` | 不抢跑，避免影响系统可用性 |

## 附表 B：当前门禁现状表

| 门禁类别 | 机器真相源 | 当前是否生效 | 生效位置 | 覆盖范围 | 已知缺口 | 后续收口方向 |
| --- | --- | --- | --- | --- | --- | --- |
| strict hotspot bundle | fixed paths + contract | 是 | CI + pre-commit + contract | 当前热点的一部分 | 与最新真实热区仍有错位 | 由独立工程门禁 spec 收口 |
| broad-exception baseline | baseline + contract | 是 | contract / CI | broad catch 增量控制 | 与热点分级的联动仍可加强 | 由独立工程门禁 spec 收口 |
| layering | `check_layering` + baseline | 是 | CI + pre-commit | 分层依赖回退 | 只防边界回退，不替代行为锁 | 保持现状并同步 hotspot 口径 |
| swallowed exceptions | 扫描器 | 是 | CI + pre-commit | 新增静默异常探测 | 不能替代 broad-exception 政策 | 保持辅助角色 |
| contract guardrails | contract tests | 是 | PR Gate | docs / hotspot / baseline 同步 | contract 目录与 marker 语义仍不统一 | 由独立工程门禁 spec 收口 |
| pre-commit local gates | `.pre-commit-config.yaml` | 是 | 本地提交 | staged 路径和热点路径 | 本地入口仍过度依赖 `.venv/bin/...` | 由独立工程门禁 spec 收口 |
| PR Gate | `.github/workflows/ci.yml` | 是 | PR / merge queue | lint / unit-fast / integration / contract | strict 重跑偏重，部分口径仍可收紧 | 由独立工程门禁 spec 收口 |
| main / full | `.github/workflows/ci-full.yml` | 是 | main push | 分层执行与更广回归 | tests-only 分类存在漏跑风险 | 由独立工程门禁 spec 收口 |
| nightly | `.github/workflows/ci-nightly.yml` | 是 | nightly / manual | unit / integration / contract / property | 覆盖率等能力仍未接入 | 由独立工程门禁 spec 收口 |

## 落地方式与后续衔接规则

这份 spec 是后续“热点治理相关 plan”的上位口径，并为相邻治理域的独立 spec 提供边界参照。

约束规则如下：

1. 这份 spec 不直接产出代码任务。
2. 这份 spec 完成后，仍必须分别完成后续独立 spec。
3. 后续 implementation plan 必须遵守：
   - 一个 plan 只处理一个真实 owner 或一个共享写集
   - 不允许把热点治理、工程门禁改造、运行交付改造混成一个 plan
4. 允许维护附表中的“现状”和“缺口”，但不允许不断往正文里追加施工排期。
5. 若正文开始承载 PR 顺序、文件级步骤或实现指令，说明文档越界，应把内容下沉到 plan。

## 结论

这份 spec 的职责不是代替后续所有计划，而是定义：

- 什么叫热点
- 什么叫真实 owner
- 什么叫允许变薄的过渡结构
- guardrail / CI / 台账应该如何联动
- 哪些阶段可以先做，哪些阶段必须排后
- 在什么情况下必须停回 review

后续所有热点治理相关 spec、plan、PR，都必须服从这份总控 spec 的边界与顺序定义。
