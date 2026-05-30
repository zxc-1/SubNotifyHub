# Frontend Architecture

> Vue 3 SPA 替换 5 套独立 admin 子页 + iframe 外壳的完整重写。

## 高层视图

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Browser                                                                  │
│                                                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │ index.html.j2  (注入 main_js / main_css from .vite/manifest.json) │  │
│  │   ↓                                                                │  │
│  │ Vue 3 App                                                          │  │
│  │ ┌─────────────────────────────────────────────────────────────┐   │  │
│  │ │ App.vue                                                      │   │  │
│  │ │  TopBar  SideNav  <RouterView/>  ToastStack  Modal  CmdPal  │   │  │
│  │ │                       │                                      │   │  │
│  │ │     ┌─────────────────┼──────────────────────┐               │   │  │
│  │ │     ↓                 ↓                      ↓               │   │  │
│  │ │ DashboardPage   ConfigPage           DuplicatesPage  …       │   │  │
│  │ │  - api.ts        - api.ts             - api.ts               │   │  │
│  │ │  - store.ts      - store.ts (Pinia)   - store.ts             │   │  │
│  │ └─────────────────┴───────────────────────────┴───────────────┘   │  │
│  │       │                  │                                          │  │
│  │       └──── ApiClient (inject API_KEY) ────────┐                   │  │
│  └───────────────────────────────────────────────┼───────────────────┘  │
│                                                  ↓                       │
└──────────────────────────────────────────────────┼───────────────────────┘
                                                   │
                                                   │ fetch
                                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│ FastAPI Backend                                                          │
│                                                                          │
│   /admin/api/*  →  routes_config.py / routes_dedup.py / routes_crawler  │
│   /admin/login  →  routes_auth.py (POST, set session cookie)            │
│                                                                          │
│   /admin, /dashboard, /admin/config, /admin/dedup, /admin/crawler,      │
│   /admin/hotlist, /admin/login, /admin/password                         │
│      ↓                                                                   │
│   admin/_spa_html.py: render_spa_html(request)                          │
│      - 读 frontend/dist/.vite/manifest.json                              │
│      - 注入 hashed main_js / main_css                                   │
│      - 注入 app_config (csrf + 当前 user)                                │
│      - 返回 templates/index.html.j2                                      │
│                                                                          │
│   /assets/<hash>.{js,css}  →  StaticFiles(frontend/dist/assets/)        │
└─────────────────────────────────────────────────────────────────────────┘
```

## 关键决策记录 (ADR)

### ADR-1: 选 Vue 3 而非 React / Svelte / Nuxt

- 模板 (`<template>`) 与原 Jinja `.html` + 内嵌 `<script>` 心智近似，
  迁移成本最低；
- 官方路由 / 状态管理 / SFC 一体化；
- 没有 SSR 需求 → Vue 比 Nuxt 更精简；
- React JSX 心智跨度大、Svelte 生态窄。

### ADR-2: TypeScript strict（noImplicitAny: false 起步）

- 大重构期间编译期就抓 API 字段错配；
- 起步保留 implicit any 容忍度，避免阻塞；
- 后续 PR 单独把 `noImplicitAny: true` 全打开。

### ADR-3: Pinia 而非自研 reactive store

- Vue 官方推荐；
- 组合式 API 体感与 composables 一致；
- 跨组件状态（main 路由跳转后还要保留 dirty 状态、active service）必须有。

### ADR-4: ApiClient 自研而非 axios

- 20 行 fetch 封装够用；
- 减少 1 个三方依赖；
- 内置缓存 / abort / 401 跳转更贴合本项目语义。

### ADR-5: CSS 变量 + SFC scoped 而非 Tailwind

- 现有 design tokens（暗/亮 + 6 套强调色 + z 阶梯）已成形；
- Tailwind 学习曲线 + 与 tokens 冲突；
- scoped 避免组件间样式污染。

### ADR-6: 嵌套 ↔ 扁平字段映射放在前端

后端 `config/get` 返回 nested `{ config: { settings: {...}, ... } }`，
前端为方便 v-model 用扁平 id `settings_emby_base_url`。

替代方案：让后端拍平。否决理由：
- 后端 `field_registry.py` 还有 sensitive / restart_required 等 metadata，
  与 group/field 路径强耦合；
- save 时后端要按 group dispatch encoder，不能丢路径信息；
- 前端 `fieldRegistry.ts` 来源就是后端 `field_registry.py`，单点改动可对齐。

### ADR-7: Phantom 值由前端 diff 算法识别

后端 `***` / `__SECRET_UNCHANGED__` 占位符的处理放在前端 `diffKeys()`：
- phantom ↔ persisted 不视为 dirty；
- 用户编辑 phantom 字段 → 真实新值 → 视为 dirty → 保存；
- 用户清空 phantom 字段 → 空串 vs phantom → 视为 dirty。

### ADR-8: 路由 mode = history（createWebHistory）

- URL 反映真实路由，浏览器前进/后退正常；
- 老 admin URL 不变（`/admin/config` 在 SPA 中仍指向 ConfigPage）；
- 要求后端 SPA fallback：未匹配路径 → 返回 SPA HTML。

### ADR-9: P8 之前用 /spa-next/ 双轨（已结束）

- P1–P7 老页面在 `/dashboard` `/admin/*` 正常跑，新 SPA 临时挂在 `/spa-next/*`，
  每个 PR 独立可回滚；
- P8 一次性切流后 `/spa-next/*` 入口与 `routes_spa.py` 已整体下线，
  仅留此 ADR 记录历史决策。

### ADR-10: P8c 删除 contract 测试而非"改造"

- 14 个 contract / unit / node 测试硬编码 legacy 文件路径；
- 改造成本 > 重写；
- SPA 时代的测试目标已变（API 契约、路由守卫、字段映射），
  这些测试由 P9a 的 Vitest 单测 + 未来的 Playwright E2E 覆盖。

## 数据流：保存配置

1. 用户在 `EmbyPanel` 编辑 `<FieldInput id="settings_emby_base_url">`
2. FieldInput 的 v-model `computed get/set` 写入 `store.current['settings_emby_base_url']`
3. `dirtyKeys` 计算变化（用 `diffKeys` 排除 phantom）
4. `DirtyDock` 显示「保存 / 丢弃」按钮
5. 用户点保存 → `store.saveConfig()`：
   - 收集 `dirtyKeys` 对应的扁平字段
   - 用 `unflattenPayload()` 转成 `{ group: { field: value } }`
   - POST `/admin/api/config/save`
   - 成功后调 `loadConfig()` 重新拉一次（拿到后端归一化后的 phantom）
6. ServiceRail / DirtyDock 自动更新（reactive）

## 测试覆盖

| 模块 | Vitest | E2E |
|---|---|---|
| api/client.ts | ✓ | — |
| utils/{format,debounce} | ✓ | — |
| features/config/utils.ts | ✓ | — |
| features/config/fieldRegistry.ts | ✓ | — |
| features/crawler/utils.ts | ✓ | — |
| 业务页面流程 (login → ConfigPage → save) | — | 计划 |
| Cloud115 QR 扫码 | — | 计划 |
| HDHive 账号 CRUD | — | 计划 |

## 后续工作（不在 P9 范围）

- `noImplicitAny: true` 全开
- Playwright E2E 覆盖 5 个主路由
- 路由级 code-splitting 收紧（按 feature 拆 chunk）
- Sentry / OpenTelemetry 接入
- PWA / i18n（如需）
- 大 admin form 引入 `vee-validate` 或同类校验库（目前手写）
