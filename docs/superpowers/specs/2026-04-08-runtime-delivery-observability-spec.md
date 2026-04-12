# Runtime Delivery And Observability Spec

## 背景

当前仓库并不是没有运行交付能力，而是“默认交付姿势、角色合同、探针语义、fail-open 可观测性、运行基线”还没有被收成一份独立 spec。

现状上已经存在以下运行交付资产：

- `docker-compose.yaml`
- `docker-compose.split.yaml`
- `Dockerfile`
- `docker-entrypoint.sh`
- `docs/docker-build.md`
- `docs/day1_baseline.md`
- `scripts/day1_baseline.py`
- `.github/workflows/ci-nightly.yml`
- `core/roles.py`
- `core/metrics.py`
- `core/suppress.py`
- `core/logging/logging_setup.py`
- `core/services/*` 中的健康与可选服务管理逻辑
- `application/usecases/ingest_emby_webhook.py` 中的 fail-open 语义

但当前最主要的问题不是“能不能跑”，而是“外部合同没拧成一根绳”：

1. `APP_ROLE` 的代码回退默认值、entrypoint 默认值、compose 默认值与文档口径并不一致。
2. 当前只有 `/health` 这一个兼容探针，尚未形成 role-aware 的 `live / ready / startup` 合同。
3. 仓内虽然还留着 `docker-compose.split.yaml`，但多容器姿势并不是当前正式交付目标，文档里仍残留会把人带偏的升级口子。
4. `Day 1 baseline` 主要覆盖通知主链功能稳定性，不等于运行交付基线。
5. fail-open 信号分散在 logging、suppress、optional service、dashboard fallback 和 webhook ingress 里，没有统一的最低外部可见保证。

一句人话：这份 spec 不是为了上来就重写 logging 或 health owner，而是先把“对外到底怎么交付、探针怎么看、降级时外部至少能看到什么”说成一套明白话。

## 目标

这份 spec 的目标是：

1. 定义 `运行交付与可观测性` 的治理边界，并与 `热点治理`、`工程门禁` 明确拆开。
2. 定义当前唯一正式交付姿势、镜像角色与 `APP_ROLE` 合同。
3. 定义 `health / readiness / startup / degraded` 的外部合同，而不是让不同入口各说各话。
4. 定义 fail-open 与 best-effort 场景下的最小可观测性合同。
5. 定义运行交付基线、nightly/manual 留证与验收门槛，为后续 plan 提供上位口径。

## 非目标

这份 spec 不负责：

1. 统一 `CI / pre-commit / contract / baseline` 的工程门禁真相源。
2. 调整 strict hotspot、broad-exception 或业务 owner 的治理边界。
3. 直接给出 `api/health.py`、`metrics.py`、`logging_setup.py` 的实现步骤。
4. 为 `split`、多容器或仓外编排姿势建立正式对外交付合同。
5. 直接承诺外部 deploy 仓、Kubernetes、Helm、cron 系统的详细模板。
6. 把 logging、dedup、parser、share resolver 等热点 owner 重构偷渡成运行交付任务。

## 真相源关系与生效条件

这份 spec 是 `运行交付域补充 spec`，用于定义交付姿势、探针、可观测性和运行基线的上位口径。

当前 live truth source 关系如下：

- `docker-compose.yaml`
  - 继续作为当前默认单容器交付姿势的机器真相源。
- `docker-compose.split.yaml`
  - 仅视为仓内历史样例资产，不构成当前正式交付姿势的现行 truth source。
- `Dockerfile`
  - 继续作为镜像角色、基础依赖和 `HEALTHCHECK` 的机器真相源。
- `docker-entrypoint.sh`
  - 继续作为运行时角色启动方式和当前单进程假设的机器真相源。
- `docs/docker-build.md`
  - 继续作为面向人的交付说明文档。
- `docs/day1_baseline.md` 与 `scripts/day1_baseline.py`
  - 继续作为当前通知主链功能基线的 truth source。
  - 在新的 runtime baseline 落地前，它们不能被误写成“完整运行交付基线”。
- `.github/workflows/ci-nightly.yml`
  - 继续作为当前 nightly/manual 回归入口，但它并不自动等于 runtime release gate。

冲突处理规则：

1. 对“正式交付姿势”这一上位合同而言，本 spec 一经通过 user review 就立即生效；当前唯一正式交付姿势就是 `single-container + APP_ROLE=all`。
2. 若 compose、Docker、entrypoint、runtime docs、baseline 产物里仍残留与本 spec 冲突的旧文本，它们只视为待清理冲突源，不得再被下游 plan、baseline 或验收当作路径依据。
3. 机器真相源仍可描述当前实现细节，但不得与“正式交付姿势”争夺解释权；一旦出现冲突，必须优先按本 spec 判定为异常并回送 review。
4. 若后续 plan 想改变默认交付姿势、`APP_ROLE` 合同、probe 语义或 baseline 验收门槛，必须先回到本 spec review。

## 运行交付域的定义与边界

### 1. 这个治理域包含什么

`运行交付与可观测性` 包含以下对象：

- 默认交付姿势与唯一正式部署拓扑
- 镜像角色与 `APP_ROLE` 合同
- `/health` 与后续 role-aware probes 的外部语义
- fail-open / best-effort 场景的最小可观测性合同
- 运行交付基线与 nightly/manual 留证

### 2. 这个治理域不包含什么

以下内容不属于本 spec 的范围：

- CI 分类与 merge blocking 规则
- strict hotspot bundle、baseline、contract guardrails 的工程门禁口径
- logging / dedup / parser / share resolver 的 owner 拆分
- 业务域错误恢复策略的内部实现细节
- 外部 deploy 仓和仓外编排系统的细节模板

## 部署姿势、镜像角色与 APP_ROLE 合同

### 1. 当前唯一正式交付姿势

当前本 spec 只承认一种正式交付姿势：

- `single-container`
- 使用 `docker-compose.yaml`
- `APP_ROLE=all`
- `runtime-browser` 镜像
- 由单个运行单元自身对外暴露 probes

`docker-compose.split.yaml` 可以继续留在仓内作为历史样例或人工实验资产，但它不再构成：

- 正式支持的部署拓扑
- 推荐路径
- runtime baseline 目标
- nightly/manual 的默认留证目标
- 后续 plan 的默认推进方向

若未来有人想恢复 `split` 或任何多容器姿势，必须先回到本 spec review，重新定义部署资产、probe 合同、baseline 与留证边界。

### 2. 当前单容器姿势的口径

在新的交付资产、probe 语义和 runtime baseline 完整落地前，当前对外默认姿势仍应被定义为：

- 单容器
- `APP_ROLE=all`
- `runtime-browser` 镜像

理由很简单：

- 当前默认 compose 明确写的是 `APP_ROLE=all`
- entrypoint 默认也是 `APP_ROLE=all`
- `Day 1 baseline` 当前也依赖 `APP_ROLE=all`

因此，不允许把任何多容器姿势写成“默认推荐路径”，也不允许把代码里的 fallback 默认值误写成部署默认值。

### 3. `APP_ROLE` 的两层语义

`APP_ROLE` 必须区分为两个层面：

- `交付合同默认值`
  - 面向运维、交付文档、compose 示例
  - 当前有效默认值是 `all`
- `代码级兜底默认值`
  - 面向未显式设置环境变量时的内部 fallback
  - 当前可保留 `api` 作为代码兜底

约束规则：

1. 部署资产必须显式设置 `APP_ROLE`，不能依赖隐式 fallback。
2. 面向人的交付文档不得把代码 fallback 冒充成对外交付默认值。
3. 若未来要切换默认交付姿势，必须同步 compose、entrypoint、文档和 baseline 口径。

### 4. 镜像角色合同

当前镜像角色合同如下：

- `runtime-browser`
  - 当前唯一正式交付镜像，面向 `APP_ROLE=all`
- `runtime-lite`
  - 保留为非默认、非正式交付路径的兼容镜像，不得在本 spec 下游 plan 里被写成新的默认部署方案
- `runtime`
  - 兼容别名，不单独定义新语义

在新的 spec review 明确放开前，不允许文档宣称 `runtime-lite` 已可覆盖默认场景，也不允许把它当成“顺手切到更轻量单容器”的隐性目标。

### 5. 单进程假设

当前 entrypoint 把 `uvicorn --workers 1` 作为默认启动方式的一部分。

这意味着：

- 当前交付合同默认假设仍是单进程模式
- 后续若引入多 worker、额外 supervisor 或不同进程模型，必须回到本 spec review
- 不允许在未更新 probes、baseline、文档的前提下偷偷改变进程模型

## Probes、Health 与 Degraded 外部合同

### 1. `/health` 的当前定位

`/health` 当前是兼容健康探针入口，应继续保留。

但它当前只能回答“服务大体活着没有”，还不能独立承担：

- readiness 判定
- startup 完成判定
- role-aware 健康语义

### 2. 角色感知探针合同

本 spec 定义后续 probe 语义必须满足以下分层：

- `GET /livez`
  - 只回答进程和最基本事件循环是否活着
- `GET /readyz`
  - 回答当前角色是否已准备好对外提供其职责
- `GET /startupz`
  - 回答启动期是否完成必要初始化
- `GET /health`
  - 在兼容期内继续保留，但不得与上述语义互相矛盾

URL 约束规则：

1. 对外交付合同固定使用 `/livez`、`/readyz`、`/startupz` 三个全局 endpoint。
2. `role` 是 payload 字段，不通过 `/api/readyz`、`/worker/readyz` 这类 role-scoped URL 再造第二套合同。
3. `/health` 只作为兼容入口保留；新文档、新 smoke、新监控接入不得再把它当成唯一正式 probe URL。
4. 当前正式交付姿势下，probe 必须由单容器运行单元自身暴露并可被独立探测。
5. 当前正式交付合同以 `role=all` 为准，不要求也不承诺 `split`、`api-only`、`worker-only` 这些非目标姿势的独立容器级 probe 合同。
6. 若未来有人想把 probe 合同扩展到新的运行单元拓扑，必须先回到本 spec review，而不是在下游 plan 里偷着加。

消费方分工如下：

| Probe | 主要消费方 | 主要用途 |
| --- | --- | --- |
| `/livez` | 进程/容器级重启机制 | 判断是否需要重启当前运行单元 |
| `/readyz` | 流量接入、任务接入、发布验收 | 判断当前角色是否可以安全接流量/接任务 |
| `/startupz` | 启动 smoke、启动期验收 | 判断启动流程是否完成 |
| `/health` | 兼容期内的现有 Docker/compose healthcheck 与历史监控 | 兼容映射，不再承载新合同 |

`/health` 的兼容期退出条件：

- 一旦 Docker/compose healthcheck、nightly smoke、运行基线都已切到正式 probes，`/health` 就应退回兼容层，不再作为正式验收依据。

### 3. Probe 状态与兼容期合同

后续 planning 和实现必须以以下最小外部合同为准：

| Probe | `200` 条件 | `503` 条件 | 最低外部字段 |
| --- | --- | --- | --- |
| `livez` | 进程仍存活，且当前角色的最小事件循环/主线程仍可响应 | 进程不可用、主循环不可响应、角色已进入致命停摆 | `role`、`status` |
| `readyz` | 当前角色可承担其声明职责；若为 `degraded`，仍可安全提供受限服务 | `startup` 未完成、关键依赖未就绪、当前角色不能安全接流量/接任务 | `role`、`status`、`degraded`、`reasons` |
| `startupz` | 启动期必要初始化已完成 | 启动中、初始化失败、关键 bootstrap 未完成 | `role`、`status`、`phase`、`reasons` |
| `/health` | 兼容期内至少与 `readyz` 保持同级别 HTTP status 语义 | 兼容期内不得比 `readyz` 更宽松 | `role`、`status`、`degraded`、`reasons` |

额外约束：

1. `degraded` 不等于 `not ready`，但只允许在“仍可安全承担当前角色的受限职责”时返回 `200`。
2. 只要返回 `degraded=true`，就必须带至少一个机器可读的 `reason`。
3. `startup incomplete` 一律不得伪装成 ready；`startupz` 与 `readyz` 在启动期都必须显式体现未完成状态。
4. `/health` 在兼容期内可以保留旧字段，但不得把 `not ready / startup incomplete / degraded` 抹平成单一 `ok`。

每个 probe 允许的 `status` 集合如下：

| Probe | 允许的 `status` | 状态含义 |
| --- | --- | --- |
| `/livez` | `ok`、`failed` | `ok` 表示进程/主循环仍活；`failed` 表示已进入致命停摆 |
| `/readyz` | `ok`、`degraded`、`not_ready`、`failed` | `degraded` 仅表示“仍可安全承担受限职责”；`not_ready` 表示不可接流量/接任务但未致命停摆 |
| `/startupz` | `starting`、`ok`、`failed` | `starting` 表示启动未完成；`failed` 表示启动或 bootstrap 已失败 |
| `/health` | `ok`、`degraded`、`not_ready`、`failed` | 兼容期按 `/readyz` 映射，不再自造独立状态机 |

归类规则：

- `startup incomplete` -> `startupz.status=starting`
- 启动失败 / bootstrap 失败 -> `startupz.status=failed`
- 依赖未就绪、当前角色不可安全对外服务 -> `readyz.status=not_ready`
- 关键故障导致角色不可继续服务 -> `readyz.status=failed`，`/livez` 最终也应转为 `failed`
- 非关键可选能力降级、但角色仍可安全承担受限职责 -> `readyz.status=degraded`

最小 payload 词表统一如下：

| 字段 | 类型 / 允许值 | 必填条件 | 说明 |
| --- | --- | --- | --- |
| `status` | `ok` \| `degraded` \| `not_ready` \| `starting` \| `failed` | 必填 | 统一状态词表，是健康合同的唯一主状态字段 |
| `degraded` | `boolean` | 仅 `readyz` 与 `/health` 必填 | 兼容字段；其值必须等于 `status == "degraded"`，不得拥有独立语义 |
| `phase` | `bootstrap` \| `dependency_init` \| `role_init` \| `steady` | 仅 `startupz` 或启动相关留证必填 | 启动阶段词表 |
| `reasons` | `string[]` | 当 `status != "ok"` 时必填；`status == "ok"` 时可省略或为空数组 | 机器可读原因码数组 |
| `role` | `api` \| `worker` \| `all` | 必填 | 当前探针对应角色；正式交付合同当前固定为 `all`，`api/worker` 不构成新的独立部署承诺 |

额外约束：

- 历史兼容字段若存在单数 `reason`，只允许作为兼容映射到 `reasons[0]`，不得形成新的长期词表。
- `partial` 不再作为独立状态值；若历史路径仍输出 `partial`，统一视为 `status=degraded` 的兼容别名。
- `reasons` 中的原因码必须使用稳定、可比较的机器码，不允许把 free-text 直接塞进核心词表。
- 在独立 registry 文档通过新一轮 spec review 前，原因码统一使用小写 `snake_case`，并以本 spec `附录 A：原因码注册表（当前最小集）` 为唯一真相源；日志、probe、baseline 产物必须复用同一套 reason codes。

### 4. 单容器 `all` readiness 规则

当前正式交付只覆盖 `single-container + APP_ROLE=all`。因此本 spec 下的 `readyz` 正式合同只要求对外回答 `role=all`；`api` 与 `worker` 只作为 `all` 的内部判定维度存在，不构成独立容器或独立发布面。

一句人话：虽然内部仍能区分 API 面和 worker 面，但对外交付只认一个容器、一个运行单元、一个 `all` 合同。

`all` 的 ready 判定不得只看其中一半，最低矩阵如下：

| 判定维度 | 最低职责 | 不满足即 `not_ready/failed` 的关键项 | 允许作为 `degraded` 的可选降级项 | 最低 `degraded` 边界 |
| --- | --- | --- | --- | --- |
| API 面 | 暴露 HTTP 服务面，并能处理其声明的最小请求路径 | 进程未完成启动、HTTP surface 不可达、核心配置未装载、关键内部依赖不可用 | metrics、诊断增强、非关键外部 enrich、可选管理能力 | 只要 API 主服务面还能安全响应最小职责，就可视为整体 `degraded` 的必要条件之一；不能把“完全不能接流量”包装成 `degraded` |
| Worker 面 | 启动后台 loop，并能进入最小任务消费 / 调度待命状态 | worker loop 未起、任务消费通道不可进入、角色关键配置未装载、关键内部依赖不可用 | metrics、诊断增强、非关键 enrich、可选通知或旁路能力 | 只要 worker 面仍能安全承担最小职责，才可视为整体 `degraded` 的必要条件之一；不能把“完全不能消费任务”包装成 `degraded` |
| `all` 聚合结果 | API 面与 worker 面同时达到最低职责 | 任一面关键项失败都不得宣称整体 ready | 任一面仅出现可选降级，且另一面仍满足最低职责 | 只有 API 与 worker 两面都仍能提供各自受限职责时，整体才允许 `degraded` |

判定语义补充如下：

- `关键 bootstrap` 指运行单元要进入 steady-state 前不可缺的初始化，如配置加载、角色主循环创建、角色主服务面绑定。
- `关键依赖` 指一旦缺失就会让单容器 `all` 无法承担最低职责的依赖；它必须映射为 `not_ready` 或 `failed`。
- `最小依赖` 是单容器 `all` 承担最低职责所需的最小集合，不能把可选增强能力偷偷塞进最小依赖里抬高门槛。
- `受限职责` 指降级后仍允许继续提供的那部分最小职责；若 API 面或 worker 面任一已经完全失去最低职责，就必须退出 ready。
- 首个下游 plan 必须把这张矩阵实例化为 repo 内的具体依赖清单，并逐项标明哪些是关键项、哪些是可选项；实例化结果只能更严格，不能更宽松。
- 下游 plan 只需要实例化单容器 `all` 的 API 面 / worker 面依赖清单，不再为 `split + api`、`split + worker` 单独立项。

### 5. degraded / partial 语义

后续外部合同必须保证：

1. `degraded / partial` 不得被静默折叠成普通 `ok`。
2. `configured`、`fallback`、`best-effort` 这类状态不得直接冒充 readiness 成功。
3. dashboard 为 UI 做的兼容 fallback，不得替代真实运行健康合同。

一句人话：能勉强跑，不等于 ready；配置上看着像在线，也不等于真的健康。

## Fail-open 与最小可观测性合同

### 1. 最低外部可见保证

凡是 fail-open、best-effort、suppressed error 这类“服务没直接死，但已经降级”的路径，至少必须对外暴露以下信号中的一种：

- 结构化日志事件
- 健康状态中的 degraded reason
- 指标计数器或显式异常计数

不允许出现“内部吞掉、外部完全看不见”的长期合同。

### 2. 本 spec 约束的信号类型

本 spec 关注的是合同，不是 owner 内部实现。当前至少应纳入统一口径的信号类型包括：

- logging fail-open 诊断
- `suppressed_exception`
- optional service manager 的降级告警
- webhook ingress 中的 fail-open 语义
- dashboard 的 partial/degraded fallback

### 3. 一致性要求

后续 plan 必须保证：

1. 日志里的 fail-open 语义和 health/metrics 的降级语义不互相矛盾。
2. 同一类降级不允许同时出现两套长期字段体系。
3. 观测合同优先描述“外部至少能看到什么”，而不是先重写内部 owner 边界。

### 4. 最小观测出口与 reason code 真相源

`最小观测出口` 的达标定义必须可验收，不能写成一句虚话。对本 spec 而言，满足以下任一项才算达标：

1. 暴露可访问的 metrics / exporter surface，并且能证明关键降级状态可通过 metrics 或状态指标被外部读取。
2. 在运行单元日志中产出结构化事件，至少带 `role`、`status`、`reason` / `reasons`、时间戳，并且 baseline / nightly / manual 产物能把该事件留证下来。
3. 在 probe payload 或独立 baseline 产物中，留下与同一 reason code 对齐的机器可读状态字段，且可被外部复核。

换句话说，若当前没有 metrics，也必须至少留下一条可结构化检索、可归档、可复核的降级证据；“控制台里肉眼看过一眼”不算最小观测出口。

reason code 的当前唯一真相源定义为本 spec 的 `附录 A：原因码注册表（当前最小集）`。

- 在单独 registry 文档通过新一轮 spec review 之前，日志、probe、baseline 产物只能复用附录 A 中已定义或按附录规则新增的原因码。
- 不允许在 dashboard、脚本、临时日志里另起第二套长期 reason 词表。
- 若某次计划需要新增原因码，必须同时更新附录 A 或其后继 registry，并在留证中体现新旧兼容关系。

## 运行交付基线、Nightly 与留证门槛

### 1. 当前基线的定位

`Day 1 baseline` 当前仍然有效，但它只应被定义为：

- 通知主链功能基线
- 回放与重启演练样本

它当前不是：

- 默认交付姿势的完整 release gate
- 任何多容器或其它非目标拓扑的等价性证明
- role-aware probes 的证明材料

### 2. 目标 runtime baseline 的全量维度

后续 runtime baseline 的目标态至少要覆盖以下维度：

- `docker compose config`
- 角色启动 smoke
- health / readiness / startup smoke
- metrics reachability 或最小观测出口
- 重启恢复样本

这一节描述的是目标全量维度，不等于“当前默认姿势的最小达标线”；当前最低要求以下文“当前默认态的最小 baseline 验证矩阵”为准。

### 3. Runtime baseline 的最小执行环境

runtime baseline 必须满足以下执行边界：

1. 优先使用仓库内可自洽的最小运行环境。
   - 允许使用 repo-local compose、repo-local app startup、repo-local fake/dry-run 模式。
2. 不得把外部真实第三方服务当成 baseline 的硬前置。
   - 如 Telegram、TMDB、Cloud115、浏览器抓取外部站点等，默认都不应成为 baseline 必需依赖。
3. 若某项验证必须依赖外部系统，必须在计划里明确标成补充验证，而不是最小达标线。
4. `single-container` 的证据始终是当前默认姿势的硬要求。
5. 若有人试图把非单容器姿势重新纳入正式合同，必须先回到本 spec review，不能直接沿用本节 baseline 口径。

最小证据强度分层如下：

- 必须来自真实启动的证据：
  - repo-local 真实进程或真实 compose 启动
  - 真实 HTTP probe 调用（至少命中 `/health`，后续若已落地正式 probes，则命中 `/livez`、`/readyz`、`/startupz`）
  - 真实 metrics/观测出口探测
  - 真实重启恢复样本
- 允许使用 fake/dry-run 的证据：
  - 外部第三方服务调用替身
  - 非关键通知、外部 API、浏览器抓取等仓外依赖的替身
  - 不影响“进程真的起来了、probe 真的能打通、角色真的能进入声明状态”的补充验证

换句话说，fake/dry-run 只能替代外部系统，不能替代“服务真的启动并对 probe 有响应”。

`真实重启恢复样本` 的当前口径如下：

- 对当前默认姿势 `single-container + all`
  - 重启单位是当前单容器运行单元
  - 恢复完成以兼容期 `/health` 恢复为通过为准；若正式 probes 已落地，则以 `/startupz=ok` 且 `/readyz in {ok,degraded}` 为准

当前默认态的最小 baseline 验证矩阵如下：

| 姿势 / 角色 | 当前是否必须覆盖 | 最低要求 |
| --- | --- | --- |
| `single-container + all` | 是 | `docker compose config`、启动 smoke、兼容 `/health`、最小 metrics/观测出口、重启恢复样本 |
这里的矩阵是“当前默认姿势最低达标线”；任何文档、脚本或基线产物都不得拿历史 split 样例或其它非目标拓扑来冒充正式达标面。

约束规则：

- 当前默认态达标，最少只要求 `single-container + all` 这组证据闭环。
- 任何想把非单容器姿势重新纳入正式合同的计划，都必须先停回本 spec review。

### 4. Nightly / manual 的定位

nightly/manual 在运行交付域里的职责应是：

- 留存更广的运行交付证据
- 持续验证 baseline 没有回退
- 为人工复盘提供结构化产物

它不应：

- 取代 PR 阶段的工程门禁
- 在没有明确基线定义时，被写成“默认已经有 runtime release gate”

### 5. 留证要求

后续运行交付相关 plan 若宣称“默认单容器姿势已切换到新合同形态”，必须同时提供：

- 对应 compose 配置验证证据
- 正式交付姿势 `single-container + all` 的 probe smoke 证据
- 对应 runtime baseline 产物
- 文档与机器真相源同步记录

最低留证格式要求：

- 每次 baseline 至少要留下时间戳、姿势类型、角色、执行命令、结果摘要、关键 reason/状态字段。
- 本地/手动执行可落到 repo 内 baseline 产物目录；CI/nightly 执行应至少上传为 artifacts。
- 若某次验证没有覆盖正式交付姿势 `single-container + all`，产物里必须显式写明覆盖范围，不得用模糊表述冒充正式达标。

最小命名约定示例：

- 本地/手动：`data/baseline/runtime-<posture>-<role>-<timestamp>.json`
- CI/nightly：`artifacts/runtime-baseline-<posture>-<role>.json`

## Stop Condition 与冲突回送规则

出现以下任一情况，必须暂停并回到本 spec review：

1. 部署文档、compose、entrypoint、baseline 对默认姿势的描述相互冲突。
2. `APP_ROLE` 的部署默认值和代码 fallback 被再次混写。
3. `/health`、`readyz`、`startupz`、metrics 与 degraded 语义开始彼此矛盾。
4. 运行交付 plan 开始顺手带上 CI truth source、strict hotspot 或业务 owner 重构。
5. 交付文档开始承诺仓外 deploy 系统细节，而本仓库并没有对应机器真相源。
6. 任一 plan、文档或 baseline 产物试图把 `docker-compose.split.yaml` 或其它多容器姿势重新包装成正式交付目标。
7. 任一存量文档、脚本输出或基线产物仍把 split / 多容器写成 `recommended`、`supported`、`optional` 路径，或把 `APP_ROLE=all` 写成“仅兼容场景”。

若冲突已涉及 `0408 hotspot governance master spec` 的上位边界，则必须先回到 master spec review。

## 附录 A：原因码注册表（当前最小集）

在独立 registry 文档通过 spec review 之前，以下原因码是当前运行交付域允许复用的最小稳定集合：

| reason code | 适用场景 | 最低语义 |
| --- | --- | --- |
| `startup_incomplete` | `startupz=starting`、启动未完成 | 启动流程仍在进行中，尚未达到 steady-state |
| `bootstrap_failed` | `startupz=failed` | 关键 bootstrap 已失败，运行单元无法进入目标角色 |
| `dependency_unavailable` | `readyz=not_ready/failed` | 关键依赖缺失，角色最低职责无法成立 |
| `api_surface_unavailable` | `api/all` | API 主服务面不可达或未成功绑定 |
| `worker_loop_unavailable` | `worker/all` | worker 主循环、任务消费或调度面不可进入 |
| `optional_capability_degraded` | `readyz=degraded` | 非关键可选能力降级，但最低职责仍成立 |
| `fail_open_active` | fail-open 路径 | 当前通过 fail-open / best-effort 维持服务，必须伴随外部可见证据 |
| `suppressed_exception` | 吞错或抑制异常路径 | 异常被显式抑制，但必须暴露外部可见信号 |
| `metrics_unavailable` | 观测出口异常 | metrics 不可达，需要由其它最小观测出口补位 |

附录使用规则：

1. 原因码继续统一使用小写 `snake_case`。
2. 新增原因码时，优先复用现有最小语义；只有当现有码不足以表达稳定、可比较的长期语义时才允许新增。
3. 新增原因码必须同步说明它对应的 probe / status、适用角色、兼容映射或替代关系。

## 附表：当前交付现状与缺口

| 主题 | 当前机器真相源 | 当前状态 | 已知缺口 | 后续收口方向 |
| --- | --- | --- | --- | --- |
| 默认交付姿势 | `docker-compose.yaml` + `docker-entrypoint.sh` + `docs/docker-build.md` | 当前默认仍是 `single-container + APP_ROLE=all` | 与代码 fallback 默认值冲突 | 由本 spec 下游 plan 收口 |
| 历史 split 样例 | `docker-compose.split.yaml` | 仓内仍留有历史样例文件 | 容易被误读成正式交付目标 | 不纳入本轮 plan；若要恢复必须重新过 spec review |
| 镜像角色 | `Dockerfile` + `docs/docker-build.md` | `runtime-browser / runtime-lite / runtime` 已存在 | 对外推荐路径仍不够清晰 | 保持合同清晰 |
| 健康探针 | `Dockerfile` + compose + `/health` | 兼容探针已存在 | 缺 role-aware probes 与启动语义 | 由本 spec 下游 plan 收口 |
| fail-open 可观测性 | logging / suppress / manager / dashboard / webhook 各自实现 | 已有零散信号 | 最低外部可见合同未统一 | 由本 spec 下游 plan 收口 |
| 功能基线 | `docs/day1_baseline.md` + `scripts/day1_baseline.py` | 通知主链基线已存在 | 不是完整 runtime baseline | 由本 spec 下游 plan 收口 |
| nightly/manual | `.github/workflows/ci-nightly.yml` | 已有测试回归 | 尚未形成 runtime delivery 留证规范 | 与本 spec 对齐 |

补充说明：

- 本 spec 所称“资源边界约定”仅指 repo-local 交付面内可声明的 `compose / Docker / env / volume / shm` 合同。
- 它不等于仓外 deploy 仓、Kubernetes、Helm 或其它编排模板；那些内容继续留在本 spec 非目标范围外。

## 结论

这份 spec 的职责不是立刻把运行交付域大改一遍，而是定义：

- 当前默认交付姿势到底是什么
- `APP_ROLE` 的交付默认值与代码 fallback 应如何区分
- probes、degraded、fail-open 对外至少该说清什么
- 什么叫运行交付基线，什么还只是功能基线

后续所有 `运行交付与可观测性` 相关 plan，都必须服从这份 spec 的边界与合同定义，不能再把 `工程门禁`、`热点治理`、`运行交付` 混成一个大锅项目。
