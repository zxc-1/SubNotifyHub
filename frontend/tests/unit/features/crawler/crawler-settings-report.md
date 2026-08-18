# crawler quick settings closure report

## Goal

收口 crawler 快捷设置弹窗：只保留默认投递目标、115 默认目录选择、通知开关和外部搜索站点；移除浏览器类型与 CloudDrive2 路径编辑；115 目录选择改为 downpaths + folders 懒加载，并按后端新合同保存 `directory_cid_115` / `directory_label_115`。

## Changed files

- `frontend/src/features/crawler/api.ts`
  - 新增 `/admin/api/dedup/sources/115/downpaths` 与 `/admin/api/dedup/sources/115/folders` API 封装。
  - 新增 115 downpaths / folders 响应类型，并对目录浏览请求设置 2 分钟缓存。
- `frontend/src/features/crawler/components/CrawlerSettingsModal.vue`
  - 移除 browser type 与 raw `save_path*` 编辑/保存。
  - 保留 `115` / `cd2` 默认投递目标；CD2 改为配置页统一管理提示。
  - 新增 115 目录树：根目录由 downpaths 加载，点击目录后按 cid 懒加载 folders；保存 cid 与前端展示 label。
  - 外部搜索站点默认显示图标 + 名称，URL 模板收进“高级编辑”。
- `frontend/tests/unit/features/crawler/api.test.ts`
  - 覆盖 115 downpaths / folders API 路径、查询参数和缓存参数。
- `frontend/tests/unit/features/crawler/crawler-settings-modal.test.ts`
  - 覆盖快捷设置收口 UI、115 懒加载目录树、CID 保存合同、搜索站点高级编辑，以及不再回写 `browser_type` / `save_path*`。
- `frontend/tests/unit/features/crawler/crawler-settings-report.md`
  - 记录本次快捷设置收口的目标、TDD 证据、验证命令与剩余风险。

## RED evidence

在实现前先补了失败用例并验证到预期失败：

- `crawlerApi.sources` 尚不存在。
- Settings modal 仍渲染旧 browser/path UI。
- 115 tree `data-test` 节点不存在。
- 搜索 URL 默认直接显示。
- 后续补充 CID 保存合同后，观察到保存 payload 中 `directory_cid_115` 为 `undefined`，未满足 `null` / `202` 预期。

## GREEN / regression verification

已通过以下验证：

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/crawler-settings/frontend && CI=true pnpm test:unit tests/unit/features/crawler/crawler-settings-modal.test.ts tests/unit/features/crawler/api.test.ts
# Test Files  2 passed (2)
# Tests       20 passed (20)
```

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/crawler-settings/frontend && CI=true pnpm test:unit tests/unit/features/crawler
# Test Files  24 passed (24)
# Tests       306 passed (306)
```

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/crawler-settings/frontend && CI=true pnpm build
# vue-tsc --noEmit && vite build passed
```

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/crawler-settings/frontend && pnpm exec eslint src/features/crawler/api.ts src/features/crawler/components/CrawlerSettingsModal.vue tests/unit/features/crawler/api.test.ts tests/unit/features/crawler/crawler-settings-modal.test.ts --max-warnings 0
# passed
```

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/crawler-settings && git diff --check -- frontend/src/features/crawler/api.ts frontend/src/features/crawler/components/CrawlerSettingsModal.vue frontend/tests/unit/features/crawler/api.test.ts frontend/tests/unit/features/crawler/crawler-settings-modal.test.ts frontend/tests/unit/features/crawler/crawler-settings-report.md
# passed
```

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub/.worktrees/crawler-settings && npm run clean
# [OK] transients is clean
```

## Remaining risks / not covered

- 未改后端；依赖后端已支持 `target`、`directory_cid_115`、`directory_label_115` 新保存合同。
- `directory_label_115` 由前端根据已点击目录名拼接，后端实际执行应以 `directory_cid_115` 为准。
- 旧 settings 中只有 `save_path_115` 且没有 cid 时，仅作为展示 fallback；保存会按新合同发送 `directory_cid_115: null`。
