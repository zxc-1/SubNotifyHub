# PR-A / CD-011 可直接复制文案包（2026-03-31）

## 1. PR 描述（完整版）

```md
# PR-A / CD-011

## 这次主要完成了什么

- `share_resolver` 主链 owner 已回正，`integration.py / snapshot.py / pre_resolve_support.py` 这类 compat facade 已退成 runtime delegate。
- `hints_core / hints_support / hints_pack_flow / hints_parts` 的 helper owner / facade 边界已经收顺，不再一边扛 canonical、一边继续挂 compat 壳。
- 被同名包目录彻底遮蔽的 `application/usecases/share_resolver/hints.py` shadow module 已删除，避免继续制造假入口幻觉。
- `tg_bot/features/share/resolver/__init__.py` 与 11 个 module shim 已统一改成 direct import live package / live submodule，不再经父包或包根 alias 二传。
- deprecated import guardrail 已补到动态导入场景：
  - 现在不只抓静态 `import`
  - 也抓直写字符串的 `importlib.import_module("...")` 和 `__import__("...")`
  - 同时豁免专门验证 deprecated shim 的合法 contract 边界测试，避免门禁误伤自己人
- deprecated shim retire gate 也已自动化：
  - `runtime / tools / scripts` 的真实旧 shim 导入继续锁定为 `0`
  - tests 侧只允许 shim boundary contract 的 `6` 处动态导入

## 验证结果

- 已通过：
  - `tests/contract`
  - `tests/property`
  - `tests/integration`
  - 全仓 `pytest -q`
  - `tools.run_guardrails`
  - `tools.build_release --out dist`
- 本地打包产物：
  - `dist/emby_notifier_tg_bot_v1.6.1.14_nopyc.tar.gz`

## 当前需要明确说清楚的点

- 这轮兼容债治理已经通过功能、契约、集成、guardrail 和打包门槛。
- 当前仓库级静态风格门禁也已经全绿：
  - `ruff check .` 已全绿
  - `ruff format --check .` 已全绿
- 也就是说，这轮已经不仅过了功能门槛，连全仓 Ruff / format 门槛也一起过了。
- deprecated shim retire gate 也已经落成自动化 contract，不再停留在“后续补门禁”的状态。

## 兼容性承诺

- 旧 import path 继续保留。
- 旧 facade / shim 继续保留 runtime delegate 行为，不在这轮硬删。
- 这轮没有改 schema、没有删旧路由、没有重写协议行为，只做 owner 边界回正、compat 壳变薄和 guardrail 锁门。

## 外部迁移提示

- 建议外部调用方尽快从以下旧入口迁出：
  - `settings._legacy_all`
  - `core.logging_setup`
  - `core.bizlogger_adapter`
  - `core.env_store`
  - `notifier.config`
  - `notifier.models`
  - `notifier.services`
  - `notifier.security`
- 迁移对照见：
  - `docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`
- 外部调用方追踪和 import-hit 观察执行资料见：
  - `docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
  - `docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md`
```

## 2. PR 描述（精简版）

```md
## Summary

- 收口 `share_resolver` 近线 compat facade / shim，回正 canonical owner 边界
- 为 deprecated import guardrail 补动态导入检测
- 把 deprecated shim retire gate 落成自动化 contract
- 完成全仓 `contract / property / integration / pytest`、guardrail 和本地打包验证

## Validation

- `pytest -q tests/contract`
- `pytest -q tests/property`
- `pytest -q tests/integration`
- `pytest -q`
- `tools.run_guardrails`
- `tools.build_release --out dist`

## Notes

- 功能、契约、集成、guardrail、打包已过
- `ruff check .` 与 `ruff format --check .` 均已绿
- 当前没有仓库级静态风格阻塞
```

## 3. 群公告 / 站会播报

```md
`PR-A / CD-011` 这轮兼容债治理已经收口到可发布口径了。

当前结果：
- `share_resolver` 主链 owner 已回正，外层 resolver shim 已从包根二传收成 direct import live submodule
- deprecated import guardrail 已补到动态导入场景
- deprecated shim retire gate 已自动化
- 全仓 `contract / property / integration / pytest`、guardrail 和本地打包都已通过

需要单独说明的是：
- 目前全仓 `ruff check .` 与 `ruff format --check .` 都已通过
- 这轮已经是完整发布口径，不只是功能口径

如果按功能、契约、集成和打包门槛看，这轮已经具备发布条件。
```

## 4. 发布说明短版

```md
本版主要完成 `share_resolver` 近线兼容债收口，回正 canonical owner 边界，并强化 deprecated import guardrail，对直写字符串的动态旧导入也能识别。全仓测试、guardrail 和本地打包均已通过。

本版仍保留旧 shim / facade 以保证兼容，但建议外部调用方尽快迁移到 canonical 入口。迁移对照见 `docs/superpowers/specs/2026-03-31-deprecated-shim-migration-map.md`；发布后的持续跟进可直接按 `docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md` 与 `docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md` 执行。
```

## 5. 风险说明短版

```md
当前主要剩余风险已经不在仓库级静态风格门禁，而更多是外部调用方是否及时从 deprecated shim 迁到 canonical 入口，以及 `deprecated_shim_import_hit` 观察窗口是否持续归零。
```

## 6. 后续治理链接

```md
如果需要继续清全仓 Ruff / format 历史债，建议直接按：
`docs/superpowers/plans/2026-03-31-repo-ruff-format-debt-backlog.md`
里的 `PR-R1 ~ PR-R4` 拆分顺序推进，不要再把这批卫生债和 `PR-A / CD-011` 兼容治理混在一起。
```

## 7. Owner 认领催办文案

```md
`deprecated shim` 这条线仓内门禁已经做完了，后面不是再补测试，而是请你认领对应外部调用方盘点。

- 责任域：`<Settings owner / Core owner / Notifier owner>`
- 认领截止：`2026-04-01`
- 需要填写：
  - `docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
  - “首轮 owner 认领模板”
  - “外部调用方追踪表”

如果本周没有实际调用方，也请明确写 `未发现`，别留空。

推荐直接跑对应命令，把输出贴回 tracker：

- `Settings owner`
  - `python -m tools.sweep_external_deprecated_shims /path/to/workspace --owner-group settings --as-of 2026-03-31 --tracker-markdown`
- `Core owner`
  - `python -m tools.sweep_external_deprecated_shims /path/to/workspace --owner-group core --as-of 2026-03-31 --tracker-markdown`
- `Notifier owner`
  - `python -m tools.sweep_external_deprecated_shims /path/to/workspace --owner-group notifier --as-of 2026-03-31 --tracker-markdown`
```

## 8. 首周 Review 催办文案

```md
提醒补 `deprecated shim` 首周 review。

- 周期：`2026-03-31 ~ 2026-04-06`
- 需要回填：
  - `deprecated_shim_import_hit` 检索结果
  - 新增 `caller_file / caller_module`
  - 外部调用方当前状态
  - 下周动作

填写位置：
- `docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`
  - “import-hit 周报区”
  - “首周 review 记录模板”
```

## 9. 命中后催迁移文案

```md
本周 `deprecated_shim_import_hit` 仍有命中，且来源已经定位到 `<caller_file / caller_module>`。

- shim：`<shim_module>`
- canonical：`<canonical_target>`
- 当前结论：`继续观察 / 催迁移`

请在 `<日期>` 前完成迁移，或明确说明无法迁移的阻塞原因；否则这条 shim 暂不进入 retire 评审。
```

## 10. 未发现外部调用方回填文案

```md
本轮盘点截至 `<YYYY-MM-DD>`，暂未发现 `<shim_module>` 在仓外脚本、插件、cron 或下游仓库中的活跃消费。

- 当前状态：`待验证`
- 计划迁移时间：`无需迁移，待观察窗口验证`
- 最新证据：`<写清本次盘点范围>`

后续仍按观察窗口继续看 `deprecated_shim_import_hit`，不是现在就宣布可以删。
```

## 11. 请求下游仓库自查文案

```md
麻烦协助自查是否仍在使用以下 deprecated shim：

- `<shim_module>`
- 建议迁移目标：`<canonical_target>`

建议直接在仓库里运行：
`<rg 命令>`

如果有命中，请反馈：
- 命中文件
- 当前用途
- 计划迁移时间

如果没有命中，也请明确回复“截至 `<YYYY-MM-DD>` 未发现使用”，方便我们关闭这轮盘点。
```

## 12. 本周任务派发文案

```md
这周 deprecated shim 治理不是再补仓内测试，而是各 owner 把首轮盘点做完。

- `Settings owner`
  - 认领 `settings._legacy_all`
  - 搜外部仓库 / 脚本目录
  - 回填 tracker 和首周 review
- `Core owner`
  - 认领 `core.logging_setup / core.bizlogger_adapter / core.env_store`
  - 搜外部仓库 / 集成仓
  - 回填 tracker 和首周 review
- `Notifier owner`
  - 认领 `notifier.config / models / services / security`
  - 搜旧配置脚本 / 处理链脚本
  - 回填 tracker 和首周 review

统一落点：
`docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md`

推荐直接运行对应 owner 命令，扫完把 markdown 原样贴回：

- `Settings owner`
  - `python -m tools.sweep_external_deprecated_shims /path/to/workspace --owner-group settings --as-of 2026-03-31 --tracker-markdown`
- `Core owner`
  - `python -m tools.sweep_external_deprecated_shims /path/to/workspace --owner-group core --as-of 2026-03-31 --tracker-markdown`
- `Notifier owner`
  - `python -m tools.sweep_external_deprecated_shims /path/to/workspace --owner-group notifier --as-of 2026-03-31 --tracker-markdown`
```
