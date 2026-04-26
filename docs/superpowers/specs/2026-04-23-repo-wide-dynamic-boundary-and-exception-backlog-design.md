# Repo-Wide Dynamic Boundary and Exception Backlog Design

## 背景

`2026-04-23` 当前主线设计已经把最危险的 `P0` 主灶钉住了：

- `services/dedup/__init__.py`
- `services/dedup/services/__init__.py`
- `services/dedup/core/__init__.py`
- `services/dedup/emby_gateway.py`
- `services/pages/dashboard_service_loader.py`
- `services/runtime/usecases.py`

这一步是对的，而且必须先做；不先把主灶摁住，后面全仓治理只会变成“数字体操”。

但同一轮核查也说明了另一个事实：仓库里剩余的 `import_module / __getattr__ / warn_once / except Exception` 绝大多数并没有平均散落，而是集中在少数几个战区持续回流。真正的问题不是“仓库里还有很多类似语法”，而是：

1. 一些 facade / barrel 已经不再是薄兼容层，而是在主调用链上承载真实 owner。
2. 一些 `warn_once` 和 broad catch 不是单纯多，而是 `site / key / owner / recovery boundary` 失真。
3. 现有治理资产已经足够支持继续推进，但缺一份“全仓余量治理总图”，导致后续很容易再次陷入“看见一个清一个”的局部修补。

一句人话：当前 `P0` 方案是在根治主灶，但仓库层面的彻底治理还缺“下一步该打哪几个战区、哪些可以留、哪些绝不能乱砍”的上位 backlog 设计。

## 问题陈述

结合用户截图中的全仓扫描数量，以及本轮对生产代码的复核，当前仓库里四类问题的规模如下。

### 1. 全仓扫描数量（用户截图）

- `import_module()`：约 `941`
- `__getattr__`：约 `112`
- `warn_once()`：约 `907`
- `except Exception`：约 `1637`

这组数字可以反映债务规模，但不能直接作为治理优先级。因为里面混有测试、工具、合理边界 catch、兼容 facade 与真实主灶。

### 2. 生产代码命中数量（排除 `tests/**` 后）

- `import_module()`：约 `402`
- `__getattr__`：约 `105`
- `warn_once()`：约 `886`
- `except Exception`：约 `1600`

### 3. 生产代码目录分布

按当前扫描结果，四类问题的主战区如下：

1. `import_module()`
   - `tg_bot`：约 `304`
   - `services`：约 `36`
   - `application`：约 `25`
2. `__getattr__`
   - `tg_bot`：约 `66`
   - `services`：约 `12`
   - `integrations / core / notifier / web_access`：零散分布
3. `warn_once()`
   - `application`、`tg_bot`、`core`、`services`、`bootstrap` 为主
4. `except Exception`
   - `tg_bot`、`services`、`core`、`crawler` 为主

### 4. 当前最需要澄清的误区

1. 不是所有 `import_module()` 都该删。
   - 有些只是薄兼容或可接受的延迟导入。
   - 真正危险的是主调用链依赖它来隐藏真实 owner。
2. 不是所有 `__getattr__` 都该一刀切。
   - 有些 facade 仍有短期兼容价值。
   - 真正危险的是通过 `__getattr__` 暴露大量业务对象，导致包边界失真。
3. 不是所有 `warn_once()` 都表示设计错误。
   - 对降级、回收、能力探测类边界，`warn_once` 本身可能合理。
   - 真正危险的是 `key / site / owner` 失真，或者错误地伪装成初始化失败。
4. 不是所有 `except Exception` 都应该被机械替换。
   - `best-effort` 与某些 capability fallback 可以保留 broad catch。
   - 真正危险的是配置真相源、状态变更、关键业务决策被 broad catch 吞掉。

## 目标

这份 design 的目标是：

1. 在当前 `P0` 设计之上，补一份仓库级余量治理总图。
2. 把剩余四类问题按“必须治理 / 条件保留 / 后续专项”分档，而不是继续按计数打补丁。
3. 定义 repo-wide 的下一阶段主战区、波次顺序、共享写集与停止条件。
4. 明确哪些 facade / barrel 仍可短期保留，哪些已经是必须去代理化的真实 owner。
5. 明确剩余 `warn_once / except Exception` 中哪些是合理边界，哪些属于 owner 失真或错误降级。
6. 为后续 follow-up spec / rollout plan 提供统一上位口径。

## 非目标

这份 design 不负责：

1. 一次性清空全仓所有 `import_module / __getattr__ / warn_once / except Exception`。
2. 替代当前已经存在的 `P0` 动态边界与异常治理设计。
3. 直接给出全仓单一 implementation plan。
4. 立即删除所有兼容 facade。
5. 把测试文件、工具扫描器本身、历史兼容 contract 一并纳入“必须清零”的范围。

## 方案比较

### 方案 A：按计数全仓一次性清扫

做法：

- 继续按数量把 `import_module / __getattr__ / warn_once / except Exception` 从高到低全仓推进。

优点：

- 表面数字下降最快。

缺点：

- 多个独立子系统会被强行揉进一份计划。
- 风险极高，极易把合理边界 catch 和兼容 facade 一并误伤。
- 共享写集巨大，几乎不可能并行稳定推进。
- 最后得到的通常不是“根治”，而是“很多文件都动了，但没人敢合”。

### 方案 B：只做当前 `P0` 主线，不补全仓 backlog 总图

做法：

- 只完成当前 `services/dedup + dashboard + runtime` 主线，剩余问题以后遇到再说。

优点：

- 当前交付最聚焦。

缺点：

- 下一轮还是会重新讨论“全仓剩余到底该怎么分波次”。
- 很多明显集中在 `tg_bot`、`application`、`bootstrap` 的余量战区仍没有上位口径。
- 容易再次滑回“单点修补”。

### 方案 C：保留当前 `P0` 主线，并补一份 repo-wide backlog design

做法：

- 当前主线继续按既有设计推进。
- 额外产出一份仓库级余量治理总图，明确后续战区、优先级、保留边界与专项治理顺序。

优点：

- 不推翻当前 `P0` 主线。
- 能为后续至少 `4` 份 follow-up spec / plan 提供共同上位口径。
- 既控制风险，又把“彻底治理”的路线写实。

缺点：

- 需要承认“彻底”是分波次的，不是一次性清空。

结论：

- 推荐方案 C。

## 真相源关系

这份 design 是仓库级 backlog 补充设计，不替代以下真相源：

- `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`
- `docs/superpowers/specs/2026-04-23-dynamic-boundary-and-exception-governance-design.md`
- `docs/superpowers/plans/2026-03-25-compatibility-debt-governance.md`
- `docs/superpowers/plans/2026-04-13-exception-policy-governance-rollout.md`
- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/EXCEPTION_HANDLING.md`

生效规则：

1. 当前 `P0` 主线的 design / rollout 继续有效，不被本 design 回滚或替换。
2. 本 design 只负责定义“当前主线之外的 repo-wide 余量治理总图”。
3. 后续任何 follow-up plan 若想改变本 design 规定的战区顺序、保留边界或 stop condition，必须先回到本 spec review。
4. 因这份 design 涉及多个独立子系统，所以不得直接从本 spec 生成单一 implementation plan；必须先拆成 follow-up design / plan。

## 战区划分

### Battlefront A：`tg_bot` 入口链动态边界战区

代表热点：

- `tg_bot/app/router.py`
- `tg_bot/app/dispatcher.py`
- `tg_bot/app/dispatch_message.py`
- `tg_bot/app/feature_registry.py`
- `tg_bot/app/url_handler_registry.py`
- `tg_bot/features/share/callback_compat.py`
- `tg_bot/features/cloud115/__init__.py`
- `tg_bot/features/share/service.py`
- `tg_bot/common/parser.py`

判定：

- 这是下一阶段最优先的 repo-wide 动态边界战区。
- 原因不是数量高，而是这些文件位于真实入口链、路由链、handler 分发链或 callback 主链上。

目标态：

1. 主干入口不再依赖 `import_module()` 隐藏真实 owner。
2. `__getattr__` / facade 只允许保留在确有兼容价值的薄层。
3. 路由、分发、handler 选择的真实依赖图可静态追踪。
4. 配置驱动的 feature / URL handler registry 必须显式声明：
   - 模块来源
   - allowlist / disable list 合并规则
   - 导入失败语义
   - 行为 contract

### Battlefront B：包级 facade / lazy barrel 余量战区

代表热点：

- `services/dedup/models/__init__.py`
- `services/dedup/utils/__init__.py`
- `domain/tmdb_match/__init__.py`
- `web_access/__init__.py`
- `notifier/templates/__init__.py`
- `tg_bot/storage/__init__.py`
- `core/logging/__init__.py`
- 若干 `tg_bot/features/*/__init__.py`

判定：

- 这批不应再和当前 `P0` 主线混成一锅。
- 需要按“真实 owner / 薄兼容”二分，而不是机械清理。

目标态：

1. 真正承载业务对象的大 barrel 进入下一波治理。
2. 薄兼容 facade 若保留，必须是显式 re-export 或可解释的轻代理。
3. facade 不得继续吸入新逻辑。
4. package `__init__` 若仍承担 callback 注册、runtime 配置、副作用初始化、workflow orchestration，则不得再被归类为薄 facade。

### Battlefront C：`warn_once` owner 归因战区

代表热点：

- `application/usecases/share_resolver/hints/hints_support.py`
- `application/usecases/share_resolver/pre_resolve_support.py`
- `application/usecases/share_resolver/pre_resolve.py`
- `application/usecases/share_resolver/flow_candidate_helpers.py`
- `bootstrap/bootstrap_wiring.py`
- `forward_bridge/state.py`
- `integrations/tmdb_match/search.py`
- `tg_bot/features/http_other/http_other_usecase.py`
- `tg_bot/features/share/callbacks.py`

判定：

- 这批问题的核心不是“warn_once 太多”，而是日志语义不统一、owner 归因不稳定、降级语义未分档。

目标态：

1. `warn_once` 必须具备稳定的 `site / key / reason` 语义。
2. `degrade-with-log` 要能表达谁失败、为何降级、影响范围是什么。
3. 不再出现把运行期错误伪装成初始化或 generic helper 错误的情况。
4. callback / workflow 主链上的 suppress / warn_once 不得继续混淆 UI best-effort 与业务 owner 失败。

### Battlefront D：broad-exception 分档治理战区

代表热点：

- `services/settings/usecases.py`
- `services/dashboard/usecases.py`
- `core/services/dashboard_health.py`
- `crawler/db/sqlite.py`
- `bootstrap/bootstrap_wiring.py`
- `tg_bot/app/dispatch_message.py`
- `tg_bot/app/parse_urls.py`
- `tg_bot/features/share/callbacks.py`
- `tg_bot/common/parser_share.py`

判定：

- 这批问题不能只看数量，需要按 `fail-fast / degrade-with-log / best-effort` 分档。
- 其中部分边界 catch 合理，但必须有明确 policy。

目标态：

1. 配置真相源、schema/状态迁移、关键启动链失败必须 `fail-fast`。
2. 外部依赖、可选 provider、能力探测可 `degrade-with-log`。
3. 回收、stop、cleanup、统计附加信息允许 `best-effort`。
4. dashboard / bootstrap / callback 主链上的 broad catch 必须能直接回答“谁失败了、为什么还能继续、影响哪一层”。

## 战区到波次映射

下表是后续 planning 的唯一权威范围定义。planner 不得自行脑补 “Battlefront 里提到的文件到底属于哪一波”，必须按表执行；若后文 `Wave` 章节只列代表文件或目标说明，也不得覆盖本表。

| Battlefront | 主责波次 | 明确文件 / 模式 | 是否穷举 |
|---|---|---|---|
| A：`tg_bot` 入口链动态边界 | `R1` | `tg_bot/app/router.py`、`tg_bot/app/dispatcher.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/feature_registry.py`、`tg_bot/app/url_handler_registry.py`、`tg_bot/common/parser.py`、`tg_bot/features/share/service.py`、`tg_bot/features/share/callback_compat.py` | 对“入口 root / share 直接入口 seam”是穷举；不自动扩展到整个 `tg_bot/features/*` |
| A：`tg_bot` 入口链动态边界的 cross-feature 伪 facade 子簇 | `R2` | `tg_bot/features/cloud115/__init__.py`、`tg_bot/features/cloud115/service.py`、`tg_bot/features/cloud115/offline_file_confirm.py` | 对 Cloud115 cross-feature 子簇是穷举；不代表 `R2` 吞掉整个 Battlefront A |
| B：包级 facade / lazy barrel | `R2` | `services/dedup/models/__init__.py`、`services/dedup/utils/__init__.py`、`domain/tmdb_match/__init__.py`、`web_access/__init__.py`、`notifier/templates/__init__.py`、`tg_bot/storage/__init__.py`、`core/logging/__init__.py`；其他 `tg_bot/features/*/__init__.py` 只能通过后续 follow-up design 补录并单独列名 | 非全仓穷举；仅覆盖已被 design 明确点名或后续补录的 barrel / facade |
| C：`warn_once` owner 归因 | `R3` | `application/usecases/share_resolver/*`、`bootstrap/bootstrap_wiring.py`、`forward_bridge/*`、`integrations/tmdb_match/*`、`core/services/dashboard_health.py`、`tg_bot/features/http_other/http_other_usecase.py` | 对 owner 归因专项的主责文件是穷举；不自动授权修改 broad-exception 子簇 |
| D：broad-exception 分档 | `R4` | `services/runtime/usecases.py`、`tg_bot/app/dispatch_message.py`、`tg_bot/app/parse_urls.py`、`application/usecases/share_resolver/pre_resolve.py`、`services/settings/usecases.py`、`services/dashboard/usecases.py`、`core/services/dashboard_health.py`、`tg_bot/features/share/callbacks.py`、`tg_bot/common/parser_share.py`、`crawler/db/sqlite.py` | 对当前 broad-exception 专项主责文件是穷举；新增文件必须先补 design / follow-up 例外说明 |
| 当前 `P0` 主线遗留 | `R0` | `services/dedup/emby_gateway.py`、`services/pages/dashboard_service_loader.py`、`services/runtime/usecases.py` 等当前已在 `2026-04-23 dynamic-boundary-and-exception` 主线中的文件 | 由当前 `P0` rollout 优先处理；repo-wide backlog 不得抢跑重定义其主责 |

补充规则：

1. `R1` 只负责入口 root / share 直接入口 seam，不自动吞并 Cloud115 pseudo-facade 子簇。
2. `R2` 可以承接 Battlefront A 的 Cloud115 子簇和 Battlefront B 的包级 facade，但前提是 `R1` 已先把 `tg_bot/app/*` 入口根收紧。
3. `R3` 与 `R4` 对重叠文件采用“主责先行、次责 piggyback-only”规则，不允许 planner 把重叠文件重复展开成两个独立实现任务。
4. 任何不在映射表中的新增文件，都不得因“与某个文件直接耦合”“看起来像同类问题”自动并入同一波次；只能通过新的 follow-up design / spec 补录。

## 共享文件主责规则

以下文件横跨多个战区，必须显式规定主责波次：

1. `bootstrap/bootstrap_wiring.py`
   - `R3` 主责：收口 `warn_once` 的 `site / key / reason / degraded context`。
   - `R4` 次责：只有在 `R3` 完成 owner 归因 contract 后，才允许继续做 broad-exception 分档和收窄。
2. `core/services/dashboard_health.py`
   - `R3` 主责：修正 generic `ignored:*` 类 owner 失真和 dashboard health 的降级语义。
   - `R4` 次责：在 `R3` 后处理剩余 broad catch 分档；不得绕过 `R3` 直接单做 catch 收窄。
3. `tg_bot/features/share/callbacks.py`
   - `R4` 主责：处理 callback 主链的 broad catch / suppress / UI best-effort 分层。
   - `R3` 仅可 piggyback：若 `R4` 已显式触碰该文件，才允许顺手统一 `warn_once` owner；不得为它单开 `R3` 实现任务。
4. `tg_bot/app/dispatch_message.py`
   - `R1` 主责：动态边界、依赖 seam、入口 owner 收口。
   - `R4` 次责：在 `R1` 后处理 broad-exception 分档；不得与 `R1` 并行写。
5. `tg_bot/common/parser.py` 与 `tg_bot/common/parser_share.py`
   - `tg_bot/common/parser.py` 归 `R1`，处理动态边界与入口依赖。
   - `tg_bot/common/parser_share.py` 归 `R4`，处理异常策略和 broad catch 分档。
6. `application/usecases/share_resolver/pre_resolve.py`
   - `R3` 主责：先统一 `warn_once` 的 owner / reason / degraded context 语义，拆清启发式降级与缓存/IO 错误的边界。
   - `R4` 次责：只有在 `R3` owner contract 落地后，才允许继续处理 broad-exception 分档和 catch 收窄。
7. `services/runtime/usecases.py`
   - `R0` 主责：当前 `dynamic-boundary-and-exception-governance` 主线优先处理，不允许 repo-wide backlog 抢跑重开。
   - `R4` 次责：仅在 `R0` 对应 rollout 完成并显式 handoff 后，才允许把剩余 broad-exception 分档纳入 repo-wide follow-up；否则只能 piggyback，不得单开。

## 四类问题的分档规则

### 1. `import_module()`

必须治理：

- 用于主调用链 dispatch / router / handler owner 选择
- 用于绕开真实依赖、隐藏循环依赖
- 被 facade 长期承载为稳定主入口

可保留：

- 局部 optional dependency
- 明确受控的 plugin / backend registry
- 极薄兼容层的最后一跳委托

延期条件：

- 不在主链
- 不承载额外逻辑
- 已有 contract 锁住外部行为

### 2. `__getattr__`

必须治理：

- 包级导出面暴露大量真实业务对象
- facade 同时承担兼容与业务决策
- 通过 `__getattr__` 掩盖真实 owner

可保留：

- 极少量、稳定、对外兼容价值明确的薄 facade
- 只读 alias，不承载额外逻辑

延期条件：

- 当前仍有明确兼容价值
- 内部主干已不依赖该路径

### 3. `warn_once()`

必须治理：

- `key / site / message` 指向假 owner
- 降级失败与主流程失败语义混淆
- 无法判断是 capability fallback、业务退化还是运行期污染

可保留：

- best-effort 回收
- 外部依赖可选能力失败
- 用户无感但需要观测的降级点

延期条件：

- 已有稳定 owner 和 throttle 语义
- 不影响主业务正确性判定

### 4. `except Exception`

必须治理：

- 配置读取 / 配置校验 / schema 迁移 / 启动关键对象
- 关键业务状态切换
- provider 选择与 owner 识别

可保留：

- cleanup / cancel / close / stop
- capability probe
- optional dashboard/statistics enrich

延期条件：

- 已在 baseline / contract 中登记
- 当前 policy 明确且行为锁已存在

## 代表性归类样本

### 必须治理的“伪 facade / 真 owner”

- `tg_bot/app/router.py`
  - 入口路由 owner，不是薄 facade；动态加载 `handlers_share / handlers_cloud115 / share.callbacks / parse_urls / url_handler_registry / bg_tasks / progress` 等真实入口依赖。
- `tg_bot/app/dispatcher.py`
  - 消息分发 owner，不是薄 facade；既做动态导入，又通过 `__getattr__` 暴露旧入口对象。
- `tg_bot/app/dispatch_message.py`
  - 文本消息分发 owner，不是薄 facade；承载 command / parser / session / audit / hotlist 等多个运行期边界。
- `tg_bot/app/feature_registry.py`
  - 配置驱动 plugin registry owner；动态导入是设计机制，但必须进入独立 registry policy 治理。
- `tg_bot/app/url_handler_registry.py`
  - URL handler registry owner；与 feature registry 同类，不能只按“动态导入数量高”去看。
- `tg_bot/features/cloud115/__init__.py`
  - 名义 package facade，实际还承担 callback / command 注册和 public wrapper，属于必须治理的伪 facade。
- `tg_bot/features/cloud115/service.py`
  - 名义 compat facade，实际仍包含 runtime 配置副作用与 legacy export 聚合，不应继续被视为普通薄壳。
- `tg_bot/features/cloud115/offline_file_confirm.py`
  - callback workflow owner，不是 facade；局部动态导入只是避环手段。
- `tg_bot/features/http_other/http_other_usecase.py`
  - 跨 feature orchestration owner；动态调用 Cloud115 / Share 不是薄兼容层。
- `application/usecases/share_resolver/snapshot.py`
  - patch seam owner，不是 facade；`_sync_patch_exports()` 说明它承担真实 patch 同步职责。

### 可保留的薄兼容 facade

- `tg_bot/features/share/callback_compat.py`
  - 可以继续保留为历史代理导出区，但新生产代码不得继续依赖。
- `tg_bot/storage/__init__.py`
  - package root live export facade，当前不承载业务 owner。
- `core/logging/__init__.py`
  - package root live export facade，当前主要承担统一公共 API 暴露。
- `web_access/__init__.py`
  - 当前更像 package root export facade；除非证据表明其继续吸入 owner，再升级优先级。
- `integrations/emby/__init__.py`
- `services/forward/__init__.py`
- `services/admin_auth/__init__.py`
  - 这三者继续遵循当前 `P2` “暂不抢跑”口径。

### 可延期的 follow-up

- `application/usecases/share_resolver/decide.py`
  - 仍有动态导出余量，但已有历史治理记录，不应抢到当前主线前面。
- `notifier/templates/__init__.py`
  - 有 runtime renderer proxy 语义，但风险明显低于 `tg_bot` 入口链。
- `domain/tmdb_match/__init__.py`
  - 已在当前 `P1` 口径中，继续留待下一波 follow-up。

## 异常治理代表性归类样本

### 下一波必须优先治理的 owner 失真区

- `services/runtime/usecases.py`
  - 配置热更入口簇的 live path 主灶；最危险点不是数量，而是最容易制造“配置保存成功、但下游 owner 实际失败”的假成功。
- `tg_bot/app/dispatch_message.py`
  - 入口分发与规则写入混在一起，局部 generic catch 会把 pending / patch / UI 回刷统一兜成“请重试”，owner 容易被抹平。
- `application/usecases/share_resolver/pre_resolve.py`
  - 启发式允许降级和缓存 / IO / 实现 bug 兜底混在一起，属于下一波必须拆分的 live owner。
- `bootstrap/bootstrap_wiring.py`
  - `warn_once` 与 `except Exception` 高密度集中，混合了插件注册、初始化回滚、历史统计、状态绑定等多种边界；需要拆成 startup fail-fast、optional capability degrade、post-send best-effort 三档。
- `services/dashboard/usecases.py`
  - 当前大量 broad catch 用于保住 dashboard 可用性，但 `settings / health / store / emby recent` 的边界混在一起，必须把 owner 和 degraded context 做实。
- `core/services/dashboard_health.py`
  - 既有可接受的 capability fallback，也有 `_init_state / _update_service` 这种 site 语义过粗的问题；应作为 dashboard 异常专项的一部分治理，而不是单独零敲碎打。
- `tg_bot/features/share/callbacks.py`
  - callback 主链上大量 `except Exception` 与 suppress/best-effort 混用，必须把 UI ack、键盘更新、pending choice 装载、commit pipeline 失败分层表达。

### 当前更接近“合理边界，但要显式 policy”的文件

- `services/settings/usecases.py`
  - 配置保存、写入、校验失败、回滚失败都属于强边界，当前很多 broad catch 实际有明确语义；更适合纳入 broad-exception 分档专项，而不是抢跑做“全面去 Exception”。
- `crawler/db/sqlite.py`
  - SQLite capability fallback、WAL pragma、rewrite/open/close 边界有明显 adapter 性质；除非出现 owner 失真证据，否则优先级低于 dashboard / bootstrap / callback 主链。
- `tg_bot/app/parse_urls.py`
  - crash-free parse boundary 本身合理；若后续进入专项，也应以 owner 语义和 degraded contract 为目标，而不是简单减少 catch 数量。
- `tg_bot/app/router.py`
  - job boundary 和用户可见失败回写逻辑整体可解释，优先级低于 dispatch / runtime / pre_resolve。

### 可保留的 best-effort / degrade-with-log 类型

- dashboard 附加统计、recent snapshot、optional provider refresh
- cleanup / stop / cancel / close
- optional plugin / registry 探测失败
- filesystem / SQLite capability fallback
- request / metrics / audit logging
- webhook shadow / outbox 写入

## 目标态设计

### 1. Repo-Wide 动态边界目标态

1. 入口链、router、dispatcher、handler 主干不得继续依赖动态 import 隐藏真实 owner。
2. facade / barrel 保留的前提是：
   - 兼容价值明确
   - 不承载新逻辑
   - 内部主干已经改走 canonical module
3. 所有动态边界 follow-up 都必须先补 canonical import contract，再动生产实现。
4. 动态边界必须分类型治理，而不是混成单一清扫目标。至少区分：
   - plugin registry
   - compat live export
   - patch seam
   - lazy runtime dependency

### 2. Repo-Wide 异常与降级目标态

1. broad catch 的合理性必须由 policy 决定，而不是由历史写法决定。
2. `warn_once` 的价值在于稳定可观测，不在于“吞掉错误不让人烦”。
3. `fail-fast / degrade-with-log / best-effort` 三档矩阵要成为后续全仓治理的统一口径。

### 3. Repo-Wide 护栏目标态

1. `docs / CI / pre-commit / contract / baseline / ledger` 继续作为唯一治理闭环。
2. 新的 repo-wide follow-up 也必须先补行为锁 / contract，再动实现。
3. 不允许把“余量治理”变成“只看扫描数下降”的 KPI 工程。

## 推荐波次

说明：

- 以下 `Wave` 章节只说明该波次的目标、代表文件和执行顺序。
- 实际权威范围以上面的“战区到波次映射”为准。
- 若 `Wave` 章节与映射表存在不一致，以映射表和“共享文件主责规则”为准。

### Wave R0：当前主线 `P0`

说明：

- 即当前已定义的 `dynamic-boundary-and-exception-governance` 主线。
- 本 design 不重写它，只把它视为 repo-wide 治理的起点。

### Wave R1：`tg_bot` 入口链根治

范围：

- `tg_bot/app/router.py`
- `tg_bot/app/dispatcher.py`
- `tg_bot/app/dispatch_message.py`
- `tg_bot/app/feature_registry.py`
- `tg_bot/app/url_handler_registry.py`
- `tg_bot/common/parser.py`
- `tg_bot/features/share/service.py`
- `tg_bot/features/share/callback_compat.py`

性质：

- 下一阶段最高优先级 follow-up design / plan
- 本节只列代表文件；完整范围以上方映射表为准，不授权自动扩展到其他 `tg_bot/app/*` 或 `tg_bot/features/share/*`

前置：

- 先补 router / dispatcher / dispatch_message 的 canonical import 与行为 contract
- 先补 feature registry / url handler registry 的 allowlist、导入失败语义与注册行为 contract

### Wave R2：包级 facade / barrel 第二波治理

范围：

- `services/dedup/models/__init__.py`
- `services/dedup/utils/__init__.py`
- `domain/tmdb_match/__init__.py`
- `tg_bot/features/cloud115/__init__.py`
- `tg_bot/features/cloud115/service.py`
- `tg_bot/features/cloud115/offline_file_confirm.py`
- `tg_bot/storage/__init__.py`
- `core/logging/__init__.py`
- `web_access/__init__.py`
- `notifier/templates/__init__.py`

性质：

- 必须拆成独立 follow-up，不与 `tg_bot` 入口链混做
- 若要纳入其他 `tg_bot/features/*/__init__.py`，必须先通过新的 follow-up design 补录并单独列名

### Wave R3：`warn_once` owner 归因专项

范围：

- `application/usecases/share_resolver/*`
- `bootstrap/bootstrap_wiring.py`
- `forward_bridge/*`
- `integrations/tmdb_match/*`
- `core/services/dashboard_health.py`
- `tg_bot/features/http_other/http_other_usecase.py`

性质：

- 专项治理，不以“删除 warn_once 数量”为目标
- 以 owner 语义统一、degraded context、恢复边界清晰为目标
- 对重叠文件按“共享文件主责规则”执行，不得顺手扩成 broad-exception 清理波次

### Wave R4：broad-exception 分档专项

范围：

- `services/runtime/usecases.py`
- `tg_bot/app/dispatch_message.py`
- `tg_bot/app/parse_urls.py`
- `application/usecases/share_resolver/pre_resolve.py`
- `services/settings/usecases.py`
- `services/dashboard/usecases.py`
- `core/services/dashboard_health.py`
- `tg_bot/features/share/callbacks.py`
- `tg_bot/common/parser_share.py`
- `crawler/db/sqlite.py`

性质：

- 专项治理，不与 R3 混成单一 plan
- 不授权新增“其他同类边界 catch 文件”；如需扩容，必须先补录到映射表

### Wave R5：条件收尾与 burn-down

范围：

- 已证实仅剩薄兼容价值的 facade
- 已补证的 dead-candidate
- 非主链低风险 burn-down

性质：

- 最后执行
- 不进入前几波主 completion gate

## 并行与共享写集规则

1. `Wave R1` 与 `Wave R3` 不建议并行。
   - 二者都高概率改到 `tg_bot` 主入口与共享 contract。
2. `Wave R2` 可以在 `Wave R1` 完成后，与 `Wave R3` 的局部子任务并行。
   - 前提是写集不重叠。
3. `Wave R4` 必须晚于 `Wave R3` 的核心 policy 口径。
   - 否则会先改 broad catch，再改 owner 语义，造成重复返工。
4. `services/pages/dashboard_service_loader.py` 不再作为 repo-wide backlog 的单独主任务。
   - 若后续 dashboard 专项触碰到它，只能作为 dashboard 簇的机会式配套文件，避免与当前主线设计和历史 rollout 口径冲突。
5. 以下仍视为全局共享写集：
   - `docs/GOVERNANCE_LEDGER.md`
   - `docs/CI_LAYERED_STRATEGY.md`
   - `docs/EXCEPTION_HANDLING.md`
   - `.pre-commit-config.yaml`
   - `tools/guardrail_targets.py`
   - `tools/baselines/broad_exception_paths.txt`

## 验证策略

### 静态验证

- 目录级扫描数量只能作为辅助指标
- 必须看 contract / baseline / registry 是否对齐
- 必须看是否还有主干内部依赖 legacy facade

### 行为验证

每个 follow-up 至少需要一种行为锁：

1. 动态边界 follow-up
   - canonical import / stale export / live owner contract
2. owner 归因 follow-up
   - `warn_once` 的 `site / key / reason` contract
3. broad-exception follow-up
   - `fail-fast / degrade-with-log / best-effort` 行为分档 contract

### 验收信号

1. 下一波主线不再由扫描数量主导，而是由战区级 contract 主导。
2. `tg_bot` 入口链的真实 owner 可追踪。
3. 关键 broad catch 的 policy 明确，不再混成“catch 了再说”。
4. 允许保留的 facade 变成显式薄层，而不是半透明业务入口。

## Stop Conditions

出现以下任一情况必须停下并重新评审：

1. 为了降低计数而开始批量替换合理边界 catch。
2. 为了清掉 facade 而破坏现有外部兼容契约，却没有对应行为锁。
3. 在没有 follow-up decomposition 的情况下，试图从本 spec 直接写一份覆盖全部战区的单一 implementation plan。
4. 多个子任务开始争用全局共享写集。
5. 用测试文件数量或工具扫描数字替代“真实 owner 是否已收口”的判断。

## 结果要求

本 design 通过 review 后，下一步不应直接进入全仓单计划实施，而应先拆成 follow-up 设计或计划，至少包括：

1. `tg_bot` 入口链动态边界 follow-up
2. 包级 facade / barrel 第二波治理 follow-up
3. `warn_once` owner 归因专项 follow-up
4. broad-exception 分档专项 follow-up

只有这样，“仓库级彻底治理”才是可执行的，而不是嘴上说彻底、手上搞大扫除。
