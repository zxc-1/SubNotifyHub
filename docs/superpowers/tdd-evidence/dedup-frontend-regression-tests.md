# dedup-frontend-regression-tests TDD Evidence

- Behavior: dedup 设置页白名单新增弹窗必须可见，提交文件白名单时保留用户填写的 reason；模板激活 E2E mock 对齐当前 `PUT /templates/active` 契约。
- RED test: `frontend/tests/e2e/dedup-deep.spec.ts::admin_dedup 深度交互 重复组抽屉可加白/推荐/清理，设置页列表可写入`
- RED command: `cd frontend && pnpm test:e2e -- tests/e2e/dedup-deep.spec.ts --project=chromium`
- RED failure: first failed because old test mocked `POST /templates/{name}/activate` and never saw template activation; after aligning the test to current contract, it failed because `#wl-add-modal` stayed hidden after clicking `＋ 文件`.
- Implementation files: `frontend/src/features/dedup/components/WhitelistTable.vue`, `frontend/src/features/dedup/api.ts`
- GREEN command: `cd frontend && pnpm test:e2e -- tests/e2e/dedup-deep.spec.ts --project=chromium`
- Broader verification: `cd frontend && pnpm test:unit -- tests/unit/features/dedup/api.test.ts`; `cd frontend && pnpm typecheck`
