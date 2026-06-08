# mobile-ultra-narrow-landscape TDD Evidence

- Behavior: 移动端 UI 在 320 超窄屏与横屏(667×375)下不应横向溢出；dashboard/crawler/hotlist/rapid 四类页面 + 共享 TopBar 抽屉均覆盖。
- RED test: `frontend/tests/e2e/mobile.spec.ts` 内 `mobile ultra-narrow & landscape` describe 下 4 个用例
- RED command: `cd frontend && pnpm exec playwright test --project=mobile-chrome`
- RED failure: `expect(horizontalOverflow).toBeLessThanOrEqual(1)` 实际收到 60（hotlist）等——`.topbar-actions` 在 320 宽下右缘 380，溢出正好 60px；4 个新用例失败、3 个原有通过。
- Implementation files: `frontend/src/styles/shell.css`
- Root cause: 共享 TopBar 的 `.topbar-actions` 在 ≤480 仍保留 sync-pill + 三个 44px 按钮，叠加不可收缩的 `.brand`，在 320 宽溢出 60px（三页通用，因 TopBar 为壳层共享）。
- Fix: ≤480 让 `.brand` 可收缩并截断标题；新增 ≤360 断点隐藏 sync-pill、收紧 actions 间距与 topbar 内边距。
- GREEN command: `cd frontend && pnpm exec playwright test --project=mobile-chrome`
- GREEN result: 7 passed（4 新增 + 3 原有）。
- Broader verification: `cd frontend && pnpm exec playwright test --project=chromium` → 37 passed；`pnpm typecheck` 通过。
- Notes: ESLint 报错全部来自 `playwright-report/trace/` 生成的压缩 JS（stash 改动后报错数不变=2905，为既有基线噪音）；prettier 格式 warn 为两文件改动前就存在的全文件风格偏差，新增块已匹配文件既有缩进，未跑 --write 以避免重排无关行。
