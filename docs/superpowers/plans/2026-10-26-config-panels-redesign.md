# 配置页九个面板重设计：实施计划

设计见 `docs/superpowers/specs/2026-10-26-config-panels-redesign-design.md`。用户已确认 4 个决策点全部按建议执行：去掉 Webhook「安全自检」按钮；新登记 5 个字段；FieldSecret 删光输入不等于删除；CD2 gRPC 测试改名「检查配置」并用 warn 色。

工作树 `.worktrees/config-panels-redesign`，分支 `feat/config-panels-redesign`。只在本分支本地提交，推送和开 PR 等用户要求。

## 和 Rapid 工作树的边界

- 不改 `RapidPanel.vue`、`RapidCapabilityStatus.vue`、`RapidSourceCredentials.vue`。
- 共享文件只做追加式改动：`store.ts`（`facts` 持久化、HDHive 签到结果同步）、`fieldRegistry.ts`（5 个新字段、`notifier_types` 提交格式）、`api.ts`（类型）、`ServiceRail.vue`（只改 4 个副标题）。
- 面板级样式放在新文件 `config-panels.css`，选择器限定在 `.cfg-panel` 下，不影响 Rapid 面板。`PanelHeader.vue` 不改，各面板通过 props 关掉内建胶囊和测试按钮。

## 步骤

1. **RED**：为已核实的 bug 写失败测试，确认失败原因正确。
   - `notifier_types` 提交逗号分隔字符串（`fieldRegistry.test.ts`）。
   - TMDB 召回来源、Webhook 可信代理 IP 能登记并按正确格式提交（`fieldRegistry.test.ts`）。
   - Webhook 开了信任代理头但没有可信代理时，侧栏状态为 warn（`store.test.ts`）。
   - `FieldSecret`：已保存的密钥不把脱敏串放进输入框；删光输入不算改动；点「清除」才算（新 `FieldSecret.test.ts`）。
   - CD2 测试成功显示成功、请求不带脱敏密码（新 `Cd2Panel.test.ts`）。
   - HDHive 手动签到后不出现「未保存」，卡片显示签到结果（新 `HdhivePanel.test.ts`）。
   - 115 扫码失败原因不丢失（`api.test.ts`），status 1 显示「已扫码，请在手机上确认」（新 `cloud115Qr.test.ts`）。
   - Forward 头部有总开关（`ForwardPanel.test.ts`）。
   - 数值下限和后端一致（新 `panelBounds.test.ts`）。
2. **共享组件**：`FieldSwitch`、`FieldChoice`、`FieldTags`、`FieldInput` 扩展、`FieldSecret` 重写、`ProbeCard`、`CfgSection`（第四轮起每个面板的主体单独设计，共用 `CfgHero`、`CfgField`、`CfgSection`、`FieldTune`，见设计文档末节）、`CfgNote`、`CfgCopy`，后台检查 `useServiceHealth`，`ServiceState.facts`。各自补单测。
3. **面板**：按 Emby → TMDB → Webhook → CD2 → 通知器 → Telegram → 115 → Forward → HDHive 的顺序重写，每个面板完成后跑 config 单测。
4. **验证**：`vitest run`（全量）、`pnpm typecheck`、`pnpm lint`、`pnpm build`、e2e（config / config-deep / rapid / mobile，先清 4173/5173 端口）、暗色和亮色在 1440/1024/390 截图。
5. **收尾**：删 `/tmp/snh-shots`；`git status --short`、`git diff --check`；分步本地提交（设计和计划文档要 `git add -f`）。

## 回滚

所有改动在本分支；回到 main 即可。没有后端、数据或配置文件改动。
