# Repo Ruff / Format 历史债 Backlog（2026-03-31）

## 1. 目的

这份文档不是给 `PR-A / CD-011` 补锅，而是把当前仓库级 Ruff / format 历史债单独摘出来，避免后面继续把两件事搅成一锅：

- `PR-A` 解决的是 compat / shim / canonical owner 边界问题
- 这份 backlog 解决的是全仓代码卫生问题

换句话说，别再拿“`ruff check .` 还没全绿”去否定 `PR-A` 的功能收口，也别把全仓卫生债硬塞回这轮兼容治理。

## 2. 最新快照

基于 `2026-03-31` 当天最新实跑结果：

- `ruff check .`
  - 已全绿（从同日更早快照的 `54` 个问题清到 `0`）
- `ruff format --check .`
  - 已全绿（从同日稍早快照的 `73` 个待重排文件清到 `0`）

### 当前判断

- repo-wide Ruff / format 历史债已经在当天完成收口。
- 这份 backlog 现在更适合作为“怎么拆账、怎么收尾”的历史记录，而不是待办列表。

### 已完成进展

- `PR-R1` / `PR-R2` 已落地，`F822 / I001 / F601 / F401 / B009 / B010 / B905 / E501 / F821 / F841` 这批 lint 债已清零。
- 同日稍晚又按剩余文件集完成了定向 `format-only` 清理，repo-wide `ruff format --check .` 已转绿。
- 这说明“脏工作区下先缩小文件集、再分批 format”这条策略是可行的，没有必要一开始就全仓硬抡。

### 启动快照（供追溯）

| 规则 | 数量 | 含义 |
| --- | --- | --- |
| `F822` | 21 | `__all__` / 动态导出相关的 undefined-export |
| `I001` | 13 | import block 未排序 |
| `F601` | 7 | dict 重复 key |
| `F401` | 4 | 未使用 import |
| `B009` | 2 | `getattr(..., \"const\")` |
| `B010` | 2 | `setattr(..., \"const\")` |
| `F841` | 2 | 未使用变量 |
| `B905` | 1 | `zip()` 未显式 `strict=` |
| `E501` | 1 | 行过长 |
| `F821` | 1 | 未定义名称 |

### 按热点目录分布

| 目录桶 | 数量 |
| --- | --- |
| `tg_bot/features` | 21 |
| `tests/unit` | 12 |
| `tg_bot/app` | 9 |
| `integrations/share115` | 3 |
| `application/usecases` | 2 |
| `tests/contract` | 2 |
| `tg_bot/common` | 2 |

## 3. 当前最值得先清的热点

### A 组：动态导出 / `__all__` 历史债（已完成）

这一组已经在 `PR-R1` 中清零，保留在此主要是为了追溯“当时为什么先动它”。

| 文件 | 问题数 | 主要问题 |
| --- | --- | --- |
| `tg_bot/app/text_handlers.py` | 6 | `__all__` 引用了运行时导出名，但静态检查看不到 |
| `tg_bot/features/http_other/views.py` | 6 | `__all__` 里的 helper 名未显式静态绑定 |
| `tg_bot/features/cloud115/offline_submit.py` | 3 | `__all__` 暴露的运行时导出未做静态保活 |
| `tg_bot/features/http_other/service.py` | 3 | `__all__` 暴露的运行时导出未做静态保活 |
| `tg_bot/features/http_other/http_other_const.py` | 1 | 常量经运行时 helper 暴露，静态检查看不到 |
| `tg_bot/features/mediahelp/service.py` | 1 | `kb_back_to_link` 通过 facade 暴露，未静态保活 |
| `tg_bot/features/mediahelp/views.py` | 1 | 同上 |

**判断：**

- 这批问题和 `PR-A` 很像，都是“动态导出 / facade / compat”带来的静态检查落差。
- 当前已经完成，后续不用再在这组上反复兜圈子。

### B 组：import 排序 / format 历史债（已完成）

这组后来成为最后主战场，但技术风险仍然最低，最终已通过定向 `format-only` 收口。

典型热点包括：

- `core/logging/__init__.py`
- `tg_bot/app/dispatcher_cb_routes.py`
- `tg_bot/app/parse_urls.py`
- `tg_bot/app/router.py`
- `tg_bot/common/parser.py`
- `tg_bot/common/parser_share.py`
- `tg_bot/features/cloud115/extract.py`
- `tg_bot/features/cloud115/templates.py`
- `tg_bot/features/hdhive/callbacks.py`
- `tg_bot/features/hdhive/handlers.py`
- `tg_bot/features/hotlist/ui_format.py`
- 若干 `tests/unit/*`

**判断：**

- 这组更像“机械重排”，适合单独一轮 `format-only` / `imports-only`。
- 不建议和功能改动混 PR，不然 review 体验会烂得像炖糊的白菜。

### C 组：测试夹具 / 假模块字典债（已基本完成）

主要是 `F601` 重复 key 和部分 `F841` 未使用变量，集中在测试文件。

典型点：

- `tests/unit/test_http_other_job_prefix_live_pr89.py`
- `tests/unit/test_http_other_live_prefixes_pr83.py`
- `tests/unit/test_menu_live_prefix_pr88.py`
- `tests/unit/test_menu_live_storage_pr113.py`
- `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- `tests/unit/test_hdhive_package_direct_submodules_pr169.py`

**判断：**

- 这组通常是 fake module map / monkeypatch 夹具演化出来的历史尾巴。
- 当前主要 lint 已清，剩下更多是纯 format 扩散面。

### D 组：零散逻辑性 lint（已完成）

包括：

- `application/usecases/share_resolver/decide.py`
  - `B010`：常量属性的 `setattr`
- `core/services/dashboard_health.py`
  - `B009`：常量属性的 `getattr`
- `integrations/share115/share115_resolve_helpers.py`
  - `F401`：未使用 import
- `tests/contract/test_frontend_route_exists.py`
  - `B905`：`zip(..., strict=...)`
- `tests/contract/test_warn_fail_has_next_steps.py`
  - `F401`
- `web_access/executors/stealth_backends/__init__.py`
  - `F821`

**判断：**

- 数量不大，但有些点属于“带一点行为判断”的 lint。
- 当前已经并入 `PR-R1 / PR-R2` 的实际清理中收完。

## 4. 推荐拆分顺序

### PR-R1：动态导出静态保活（已完成）

**目标：**

- 专清 `F822`
- 只碰 `__all__` / `TYPE_CHECKING` / facade alias 静态保活

**建议范围：**

- `tg_bot/app/text_handlers.py`
- `tg_bot/features/http_other/*`
- `tg_bot/features/cloud115/offline_submit.py`
- `tg_bot/features/mediahelp/{service,views}.py`

### PR-R2：imports / format 机械收口（已完成）

**目标：**

- 专清 `I001`
- 顺手跑 `ruff format` 只处理无行为差异的文件

**建议范围：**

- `core/logging/*`
- `tg_bot/app/*`
- `tg_bot/common/*`
- `tg_bot/features/cloud115/*`
- `tg_bot/features/hdhive/*`
- `tg_bot/features/hotlist/*`
- 配套涉及的 `tests/unit/*`

### PR-R3：测试夹具卫生（剩余主要表现为 format 扩散面）

**目标：**

- 专清 `F601 / F841`
- 把 fake module map 的重复 key 和废变量收干净

### PR-R4：零散逻辑 lint（已完成）

**目标：**

- 专清 `B009 / B010 / B905 / E501 / F821 / 剩余 F401`
- 逐点人工 review

## 5. 对当前发布口径的影响

- 如果发布标准是：
  - 功能通过
  - 契约通过
  - 集成通过
  - guardrail 通过
  - 打包通过
  - 那 `PR-A` 当前已经具备发布条件
- 如果发布标准是：
  - `ruff format --check .` 也必须全绿
  - 那当前这项要求也已经满足
  - 不应再表述成“`PR-A` 还没收完”

## 6. 推荐动作

1. `PR-A` 按当前结果继续走发布 / 合并沟通。
2. 后续若再遇 repo-wide 风格债，优先复用这次“先清 lint、再按剩余文件集定向 format”的拆分策略。
3. 把下一阶段精力切回 deprecated shim retire gate、迁移完成度与真实消费面收口。
