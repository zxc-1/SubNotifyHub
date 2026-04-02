# Compatibility Debt PR-A Release Checklist

**Goal:** 给 `PR-A / CD-011` 当前这条 `share_resolver + share feature + 外层 resolver shim` 近线收口，补一份能直接执行的发布前回归清单和可复用发布摘要，避免“代码其实已经收完了，但没人说得清还差哪一步”。

**Architecture:** 本文档不新增任何运行时代码，不改变 compat 行为，不删除 shim；只做三件事：一是把“当前已经完成的近线验证”写成 ready-state；二是给出按风险分层的 `A / B / C` 三档回归清单；三是给出一份可以直接贴到 PR / 群公告 / 发布说明里的摘要草案与模板。

**Tech Stack:** Markdown, pytest, ruff, compileall, `tools.check_layering`, `tools.check_layering_imports`, `tools.check_modularity`, `tools.scan_swallowed_exceptions`, `tools.prepack_check`, `tools.build_release`

---

## 1. 当前 Ready State

### 已经完成

- `share_resolver` 近线代码收口已经落地：
  - `integration.py / snapshot.py / pre_resolve_support.py` 已退成 compat facade / runtime delegate
  - canonical owner 已回到 `integration_support.py / snapshot_scan_flow.py / pre_resolve_support.py`
  - `hints_core / hints_support / hints_pack_flow / hints_parts` 边界已经收顺
  - 被同名包目录遮蔽的 `application/usecases/share_resolver/hints.py` shadow module 已删除
  - `tg_bot/features/share/resolver/__init__.py` 与 11 个 module shim 已统一改成 direct import live package / live submodule
- 文档与台账已经收口：
  - `docs/compatibility-debt-evidence-pr-a.md`
  - `docs/compatibility-debt-ledger.md`
  - `progress.md`
- 已完成一轮近线定向验证：
  - `tests/unit/test_share_resolver_hotspots_pr16.py`
  - `tests/unit/test_share_resolver_flow_types.py`
  - `tests/unit/test_share_resolver_shims_delegate_pr56.py`
  - `tests/unit/test_share_package_delegate_pr21.py`
  - `tests/unit/test_share_package_and_handlers_direct_submodules_pr143.py`
  - `tests/unit/test_share_callbacks_pr2.py`
  - `tests/unit/test_share_handlers_delegate_pr17.py`
  - `tests/unit/test_share_handlers_delegate_pr20.py`
  - `tests/unit/test_crawler_package_delegate_pr41.py`
  - `tests/unit/test_hdhive_package_delegate_pr39.py`
  - `tests/unit/test_type_hub_package_delegate_pr40.py`
  - `tests/unit/test_share_callbacks_service_delegate_pr55.py`
  - `tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py`
  - 定向 `ruff check`
  - 定向 `git diff --check`

### 后续未收口项

- 技术门禁层面已经没有未收口项。
- 后续主要是 PR 合并沟通、发布说明落版，以及外部迁移提示收尾。

### 当前判断

- 对 `PR-A / CD-011` 当前这条近线来说，剩余工作已经不是继续拆 compat 壳。
- 真正剩下的是：
  - 把“全仓 A / B / C 档门禁已绿”的最新口径写给人看
  - 输出最终 PR / release 文案
  - 决定是否进入下一阶段的 retire / migration 推进

### 2026-03-31 实跑结论

- `A` 档：
  - 已完成。
- `B` 档：
  - `B1` 已全绿。
  - 已通过：
    - `ruff check .`
    - `ruff format --check .`
    - `compileall -q .`
    - `tools.prepack_check`
    - `tools.check_layering --baseline`
    - `tools.check_layering_imports`
  - `B2 / B3` 虽未逐条单独重跑，但已被 `C1` 全量 `pytest` 实跑覆盖。
  - `B4` 已通过：
    - `tools.check_modularity --paths ...`
    - `tools.scan_swallowed_exceptions --brief --paths ...`
- `C` 档：
  - 已实跑通过：
    - `tests/contract`
    - `tests/property`
    - `tests/integration`
    - 全仓 `pytest -q`
    - `tools.run_guardrails`
    - `tools.build_release --out dist`
  - 产物：
    - `dist/emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz`
- 当前最准确的判断不是“所有清单都绿了”，而是：
  - `PR-A` 这轮兼容债治理已经过了功能、契约、集成、guardrail、打包与全仓 Ruff / format 门槛
  - 当前技术门禁已经没有阻塞项

---

## 2. 回归清单分档

### A 档：最低可合并门槛

**适用场景：**

- 只准备继续推进当前治理主线
- 还不是正式版本发布
- 目标是先证明“近线 live path 没回归”

**判定标准：**

- 下面这些定向套件通过即可
- `share_resolver` 近线代码和文档台账已经一致

**当前状态：**

- [x] 已完成，详见 `docs/compatibility-debt-evidence-pr-a.md` 中 `2026-03-31 PR289-302 收口复核`

---

### B 档：推荐的 Release Candidate 门槛

**适用场景：**

- 准备合到 `main`
- 准备对外发一个包含本轮治理结果的版本
- 想把“近线没回归”升级成“仓级 guardrail 也没退化”

#### B1. 全仓静态门禁

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check .`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m compileall -q .`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.prepack_check`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering_imports`

#### B2. 兼容治理 / 架构契约门禁

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_plan3_alignment_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py tests/contract/test_governance_phase_d_contract.py tests/contract/test_no_deprecated_imports.py tests/contract/test_import_path_equivalence.py tests/contract/test_submodule_api_properties.py tests/contract/test_bootstrap_module_independence.py`（已被 `C1` 全量 `pytest` 覆盖）

#### B3. `share_resolver` 近线 smoke 复跑

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_integration_direct_hints_detection_pr292.py tests/unit/test_integration_main_direct_support_pr293.py tests/unit/test_integration_detection_direct_support_pr296.py tests/unit/test_pre_resolve_support_helper_owner_pr295.py tests/unit/test_pre_resolve_support_cache_helper_owner_pr297.py`（已被 `C1` 全量 `pytest` 覆盖）
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_share_resolver_flow_types.py tests/unit/test_share_resolver_shims_delegate_pr56.py tests/unit/test_share_package_delegate_pr21.py tests/unit/test_share_package_and_handlers_direct_submodules_pr143.py tests/unit/test_share_callbacks_pr2.py tests/unit/test_share_handlers_delegate_pr17.py tests/unit/test_share_handlers_delegate_pr20.py`（已被 `C1` 全量 `pytest` 覆盖）
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_service_delegate_pr55.py tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py tests/unit/test_crawler_package_delegate_pr41.py tests/unit/test_hdhive_package_delegate_pr39.py tests/unit/test_type_hub_package_delegate_pr40.py`（已被 `C1` 全量 `pytest` 覆盖）

#### B4. Git 基线脏时的显式路径门禁

> 当前仓库长期偏脏，别拿 `changed-only` 当免死金牌。
> Git 基线不可信时，按治理文档改走显式 `--paths`。

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths application/usecases/share_resolver tg_bot/features/share tg_bot/features/crawler/__init__.py tg_bot/features/hdhive/__init__.py tg_bot/features/type_hub/__init__.py`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief --paths application/usecases/share_resolver tg_bot/features/share`

**推荐结论：**

- 当前已经是完整门禁全绿的 `release candidate` 状态。
- 如果没有额外业务阻塞，可以直接按发布口径推进。

---

### C 档：最强全仓发布门槛

**适用场景：**

- 准备打 tag
- 准备发 release 包
- 想把“近线收口”升级成“全仓没明显反弹”

#### C1. 全量测试

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration`
- [x] `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q`

#### C2. 本地 guardrail 总跑

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails`

#### C3. 发布打包前确认

- [x] `PYTHONPATH=. .venv/bin/python3.12 -m tools.build_release --out dist`

**推荐结论：**

- `C` 档这轮已经实跑通过。
- 后续若继续推进，重点不是“还要不要补跑测试”，而是“要不要为了 `ruff format --check .` 再开一刀仓库卫生清理”。

---

## 3. 推荐执行顺序

1. 先看 `A` 档结果是否已经齐活
   一句话：当前这步已经完成。
2. 再跑 `B1 + B2`
   一句话：先证明仓级静态门禁和 compat 契约没回退。
3. 再复跑 `B3 + B4`
   一句话：证明 `share_resolver` 近线 live path 还是绿的，且 dirty git 场景下也没藏雷。
4. 真要对外发版，再补 `C1 + C2 + C3`
   一句话：到这一步才叫“全仓口径的发布前回归”。

---

## 4. 发布摘要草案（按当前现状预填）

> 这版可以直接拿去改成 PR 描述、群公告或内部发布说明。

```md
# PR-A / CD-011 发布摘要

## 这次主要完成了什么

- `share_resolver` 主链 owner 已回正，`integration.py / snapshot.py / pre_resolve_support.py` 这类 compat facade 已退成 runtime delegate。
- `hints_core / hints_support / hints_pack_flow / hints_parts` 的 helper owner / facade 边界已经收顺，不再一边当 canonical、一边继续挂 compat 入口。
- 被同名包目录彻底遮蔽的 `application/usecases/share_resolver/hints.py` shadow module 已删除，避免继续制造“是不是还有另一条导出链”的错觉。
- `tg_bot/features/share/resolver/__init__.py` 与 11 个 module shim 已统一改成 direct import live package / live submodule，不再经父包或包根 alias 二传。

## 兼容性承诺

- 旧 import path 继续保留。
- 旧 facade / shim 继续保留 runtime delegate 行为，不在这轮硬删。
- 这轮没有改 schema、没有删旧路由、没有重写协议行为，只做 owner 边界回正与 compat 壳变薄。

## 已完成验证

- 已完成 `share_resolver` 近线定向 unit 回归。
- 已完成 `share / crawler / hdhive / type_hub` 相关 package shim smoke。
- 已完成全仓 `contract / property / integration / pytest`、`tools.run_guardrails`、`tools.build_release --out dist`、`ruff check .` 与 `ruff format --check .`。

## 还没做 / 建议后续做

- 可以直接整理 PR 描述、发布说明和外部迁移提示。
- 如果要继续推进 compat 治理，下一步应切到外部迁移完成度与 import-hit 观察窗口，而不是再纠缠仓库风格债。
- deprecated shim 这条线后续不要再靠口头同步：
  - 迁移对照按 `docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
  - owner 认领与周报按 `docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
  - 日志检索与结论口径按 `docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md`

## 已知风险

- 当前主要风险已经不在静态风格门禁，而在外部调用方是否及时从 deprecated shim 迁到 canonical 入口。
- retire gate 已自动化；如果后续要推进 remove-later，需要继续结合 tracker、runbook、观测与审计结果评估真实消费面。
```

---

## 5. 空白模板（给后续 PR 复用）

```md
# <PR 名称 / CD 编号> 发布摘要

## 这次主要完成了什么

- <结构收口 1>
- <结构收口 2>
- <兼容边界变化 3>

## 兼容性承诺

- <保留了哪些旧入口>
- <没有动哪些高风险行为>
- <这轮明确不做什么>

## 已完成验证

- <定向 unit>
- <contract / property / integration>
- <lint / guardrails / packaging>

## 还没做 / 建议后续做

- <建议补跑的测试或门禁>
- <建议补的文档或监控>

## 已知风险

- <已知但本轮不处理的点>
- <后续需要观察的点>

## 可选：迁移提示

| 旧入口 | canonical owner | 是否必须迁移 | 备注 |
| --- | --- | --- | --- |
| `<old import path>` | `<new owner>` | `<yes/no>` | `<note>` |
```

---

## 6. 非阻塞但建议记账的文档缝隙

- `docs/PATCH_NOTES.md` 里仍提到 `tests/README_regression.md`，但仓里当前不存在这个文件。
- 如果后续发布说明要引用回归 runner，建议直接引用真实存在的入口：
  - `tools/run_tmdb_regression.py`
  - `tg_bot/regression_min.py`
- 这个问题目前属于文档口径偏旧，不阻塞 `PR-A / CD-011` 当前近线收口，但别等发版时再踩这个坑。
- deprecated shim 相关治理文档目前已经形成 migration map + tracker + runbook 执行包。
- 后续别再新起 Excel、飞书表或临时 markdown 台账，优先复用仓内这三份真相源。
