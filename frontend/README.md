# SubNotifyHub Frontend

Vue 3 + TypeScript + Vite + Pinia + Vue Router 实现的单页管理后台。

P1–P8 已上线：从原 5 套独立 admin 子页 + iframe 外壳整体重写为 SPA，
后端仅保留 API + 1 个 HTML 入口 (`templates/index.html.j2`)。

架构总览与 ADR 见 [ARCHITECTURE.md](./ARCHITECTURE.md)。

## 快速开始

```bash
cd frontend
pnpm install --frozen-lockfile

# 开发态：Vite dev server :5173，自动 proxy /admin/api → :18001
pnpm dev

# 构建产物：dist/assets/<hash>.{js,css} + dist/.vite/manifest.json
# 后端 admin/_spa_html.py 读取 manifest 把 hashed 文件名注入 index.html.j2
pnpm build

# 单元测试 (Vitest + jsdom)
pnpm test:unit

# E2E 测试 (Playwright)
pnpm test:e2e

# 类型检查
pnpm typecheck

# 同步后端 OpenAPI fixture（默认 BACKEND_URL=http://127.0.0.1:18001）
pnpm dump:openapi

# 根据 openapi.json 生成 src/types/api.ts
pnpm generate-types
```

## Git hooks（可选）

`package.json` 中声明了 `simple-git-hooks` 配置：

- `pre-commit`：跑 `lint-staged`（ESLint + Prettier）
- `pre-push`：跑 `pnpm typecheck`

项目根目录已存在自定义 `pre-push`（后端 PR gate），`simple-git-hooks`
不会自动覆盖。如需启用前端 pre-push typecheck，可在本地手动追加：

```bash
# 在仓库根目录
cat >> .git/hooks/pre-push <<'EOF'
( cd frontend && pnpm typecheck ) || exit $?
EOF
```

CI 已强制 typecheck，无 hook 也不会让坏代码进 main。

## 目录结构

```
frontend/
├── index.html                ← Vite 入口（开发态）
├── vite.config.ts            ← base: '/'；proxy /admin/api, /static 到后端
├── vitest.config.ts          ← jsdom 环境，include: tests/unit/**
├── src/
│   ├── main.ts               ← 应用引导：ApiClient + Pinia + Router + provide
│   ├── App.vue               ← TopBar + SideNav + RouterView + 浮层
│   ├── router.ts             ← 路由表 + auth 守卫 (未登录 → /login)
│   ├── design/               ← tokens.css / base.css / utilities.css
│   ├── composables/          ← useTheme / useApi / useToast / useModal /
│   │                            useConfirm / useCmdPalette / useSync /
│   │                            useDebounce / useKeyboard / useLocalStorage
│   ├── components/           ← 通用 UI：Button / IconButton / Modal /
│   │                            ConfirmDialog / TopBar / SideNav / Toast / …
│   ├── features/
│   │   ├── auth/             ← LoginPage / PasswordPage + api.ts
│   │   ├── dashboard/        ← 总览 (ServiceCard / HotlistMini / 2 charts)
│   │   ├── crawler/          ← 海报墙 + 任务 (api/store/utils + 2 charts)
│   │   ├── config/           ← 集成总线 (ServiceRail + DirtyDock + 8 panels)
│   │   │                       含 fieldRegistry.ts (扁平 id ↔ 嵌套 group 映射)
│   │   ├── dedup/            ← 重复清理 / 入库监控两页 + GroupCard / MonitorPendingCard / …
│   │   └── hotlist/          ← MySubsPage / BuiltinsPage / DefaultsPage
│   ├── api/                  ← ApiClient + errors + cache
│   ├── stores/               ← Pinia: app（主题/sync） + auth（user）
│   ├── types/                ← openapi-typescript 自动生成
│   └── utils/                ← format / escape / debounce
└── tests/
    ├── unit/                 ← Vitest：API 客户端 / utils / 配置 fieldRegistry
    └── e2e/                  ← Playwright（计划中）
```

## 关键设计

### 1. ApiClient（src/api/client.ts）

20 行的薄 fetch 封装：
- base: `/admin/api`（auth endpoint 走 absolute path `/admin/login` 绕过 base）
- 401 → 调用 `opts.onUnauthorized()`，路由跳 `/login?redirect=…`
- 内置 in-memory 缓存（GET）+ AbortController 取消
- 错误归一化：`ApiError / NetworkError / TimeoutError / AbortError / UnauthorizedError`

### 2. 嵌套 ↔ 扁平字段映射 (features/config/fieldRegistry.ts)

后端 `/admin/api/config/get` 返回 nested
`{ config: { settings: {...}, telegram: {...}, cloud115: {...}, hdhive: {...} } }`。
前端为方便 v-model 用扁平 id (`telegram_bot_token`, `cloud115_cookie` 等)。

- `flattenConfig(nested)`：load 时把嵌套拍平到 `{ id: value }`
- `unflattenPayload(flat)`：save 时把 dirty 字段重新嵌成 nested 提交
- `normalizeListFields(flat)`：list 类型字段从 string 转 array
- `serviceForFieldId(id)`：用于 ServiceRail 计算每个 service 的 dirty 计数

### 3. Phantom 值（features/config/utils.ts）

后端把已设置但敏感的字段返回为 `***` / `__SECRET_UNCHANGED__`。
`isPhantom()` + `diffKeys()` 保证：用户没改 secret 时，phantom ↔ 真值
不被视为 dirty，不会被错误回写覆盖。

### 4. Auth 流程

- 路由守卫：`meta.public` 之外的路由要求 `auth.isLoggedIn`
- `/login` → `useAuthApi().login()` → 写 session cookie → 跳 redirect 或 /dashboard
- `must_change_password` → 强制跳 `/password?must=1`
- 401 → `ApiClient.onUnauthorized` → `auth.logout()` + 跳 /login

### 5. 切流量

P8 起 `/admin/*`、`/dashboard`、`/login`、`/password` 全部由后端
`admin/_spa_html.py:render_spa_html()` 渲染同一份 `index.html.j2`，
Vue Router 接管客户端路由。后端的 7 个老 HTML 模板 + 5 套 admin 子页
已经在 P8c 一次性删除。

## 与后端集成

| 后端文件 | 角色 |
|---|---|
| `admin/_spa_html.py` | 读 `frontend/dist/.vite/manifest.json` → 注入 hashed 资源名 |
| `bootstrap/bootstrap_app_factory.py` | mount `/assets` 到 `frontend/dist/assets/` |
| `admin/routes_pages.py` | `/admin/login` `/admin/password` `/admin/config` 等都走 SPA |
| `admin/routes_dedup.py` `routes_crawler.py` `routes_hotlist.py` | 同上 |
| `templates/index.html.j2` | SPA 唯一入口模板 |

## 已知约定

- 不引入 Tailwind（design tokens 已成形）
- 不引入 axios（fetch 足够）
- 不引入 Nuxt / SSR（管理后台无 SEO 需求）
- 暂不做 i18n（单中文）
- 路由模式：`history`（createWebHistory，需要后端配合 SPA fallback）
