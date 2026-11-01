# Rapid 转存配置页重设计

基线：`codex/python-rapid-20261026`（`62adfb49`，Python 九来源 → 115 Cookie）；分支 `feat/rapid-config-ui-redesign`，独立工作树 `.worktrees/rapid-config-ui`。第一轮只改前端配置页；第二轮按反馈补了后端：来源扫码登录（见 `specs/2026-10-26-rapid-source-login-design.md`）、spool 限额配置字段、清除凭据后不再当默认账号。

## 现状问题

- 九个来源在「状态网格」和「凭据折叠列表」里各出现一次；`x/9` 计数在头部胶囊和网格头重复。
- 凭据是九个原生 `<details>` 平铺，十余个裸字段直接暴露；来源没有视觉身份。
- 115 目标是否就绪只有一行文字；秒传优先 → 普通上传兜底的链路没有表达。
- 批量与清理参数折叠在底部，均为裸数字输入（TTL 以秒填写）。

## 设计

1. 链路总览（`RapidSourceFlow`）：分享来源（已配置计数 + 九段品牌色计量条）→ 秒传优先（命中秒传／未命中普通上传）→ 115 网盘（读已保存 Cookie 与既有健康状态，未就绪时一键跳 115 配置）。计数只在这里出现一次。
2. 来源卡片网格（`RapidSourceGrid` + `RapidProviderLogo`）：官方 logo（加载失败回落品牌色字形）、状态徽章（已配置／可匿名读取／未配置）、所需凭据摘要；整卡可点。
3. 凭据抽屉（`RapidSourceDrawer`）：可扫码的来源默认「扫码登录」，其余手动填写；手动页带「如何获取」步骤（`RapidSourceGuide`）；基础字段 + 折叠高级字段、密钥显隐；只写入不回显，留空保留原值；已配置可二次确认清除凭据；失败就地提示且不回显后端错误。
4. 运行参数（`RapidRuntimeTuning`）：并发滑杆（1–8）、TTL 预设 + 自定义、后台清理间隔与批大小、本地缓存上限与预留空间；仍写 config store，经 DirtyDock 保存。
5. 删除被取代的 `RapidCapabilityStatus.vue`、`RapidSourceCredentials.vue` 及其单测；品牌／字段文案集中到 `rapidSourceMeta.ts`。

不变量：「已配置」只表示凭据已保存，不写成可用或已连接；不新增总开关、不暴露 OpenList 字段。

## 验证

逐组件 RED → GREEN（vitest）；`vue-tsc`、`eslint --max-warnings 0`、`vite build`；Playwright 新增配置页 Rapid 交互用例并跑 config/mobile 相关 e2e；桌面、320px、浅色主题截图核对。
