# Dashboard 前端重构实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 dashboard home 页前端代码从散落的全局脚本重构为独立模块化子页面，对齐 `admin_crawler`/`admin_dedup`/`admin_config` 的架构模式。

**Architecture:** 新建 `static/admin_dashboard/` 模块，采用 ES Module + 领域拆分 + 集中状态管理。home 页改为独立 HTML 子页面（[templates/pages/admin_dashboard.html](templates/pages/admin_dashboard.html)，与 `admin_config.html`/`admin_crawler.html`/`admin_dedup.html` 目录约定一致），通过 iframe 加载，与 `admin_crawler`/`admin_dedup`/`admin_config` 完全一致。导航壳（`static/js/dashboard.js`）仅负责 tab 切换和 iframe 管理。海报墙背景移入 iframe 内部。

**Tech Stack:** Vanilla JS (ES Module)、Chart.js、CSS Custom Properties (Design Tokens)、localStorage 缓存。

---

## Summary

- 将 `static/js/dashboard.js`（1024 行巨石）和 `static/js/dashboard-api.js` 拆分为模块化结构。
- 新建 `static/admin_dashboard/` 目录，遵循 `admin_crawler` 的 `src/{api,components,pages,store,styles,utils}` 分层。
- home 页改为独立 HTML（`templates/pages/admin_dashboard.html`，与现有 `pages/admin_*.html` 同级），通过 iframe 加载，与 config/dedup/crawler 完全一致。后端路由复用 [admin/routes_pages.py](admin/routes_pages.py)，新增 `/admin/dashboard-home`（避开既有 `/admin` 壳页路由，参见 [admin/routes_pages.py:133](admin/routes_pages.py#L133)）。
- API 层独立封装，内置 stale-while-revalidate 缓存，不再依赖 `window.adminApi.dashboard`。
- 集中状态管理替代散落的闭包变量。
- CSS 按功能域拆分到 `src/styles/`，通过入口 `style.css` 聚合。
- 导航壳（`static/js/dashboard.js`）精简为纯 tab 切换 + iframe 管理，所有 home 页业务逻辑移入 iframe 内部。
- 后端 API 路由不变，其他子页面不受影响。

## Current State (问题分析)

| 问题 | 现状 | 目标 |
|------|------|------|
| 非模块化 | IIFE + `window.*` 全局挂载 | ES Module import/export |
| 单文件巨石 | `dashboard.js` 1024 行混合所有逻辑 | 按职责拆分到 pages/components |
| CSS 散落 | 6 个全局 CSS 文件混合 | `src/styles/` 按功能域隔离 |
| API 不一致 | 通过 `window.adminApi.dashboard.*` | 独立 `api/client.js` + 领域文件 |
| 状态散落 | 闭包变量 `dynamicPosters`、`trendChart`、`currentTheme` | 集中 `store/state.js` |
| 架构不统一 | home 页嵌在全局 `static/js/` | 独立 `static/admin_dashboard/` 模块 |

## File Structure (目标)

```
templates/
└── pages/
    └── admin_dashboard.html      # iframe 入口 HTML（与 admin_config.html 等同级）

static/admin_dashboard/
├── style.css                    # 入口 CSS（@import src/styles/*）
├── src/
│   ├── main.js                  # 入口：boot、tab 切换、全局快捷键、命令面板
│   ├── api/
│   │   ├── client.js            # HTTP 客户端 + envelope 解包 + 缓存
│   │   ├── stats.js             # 统计数据 + 图表数据
│   │   ├── services.js          # 服务状态
│   │   ├── recent.js            # 最近入库 + 海报列表
│   │   └── hotlist.js           # 热榜预览
│   ├── charts/
│   │   ├── trendBar.js          # 入库趋势柱状图（Chart.js）
│   │   └── libraryDonut.js      # 媒体库分布饼图（Chart.js）
│   ├── components/
│   │   ├── cmdPalette.js        # 命令面板（⌘K）
│   │   ├── heroStatus.js        # Hero 区域状态展示
│   │   ├── icons.js             # SVG 图标集
│   │   ├── modal.js             # 通用 Modal
│   │   ├── syncStatus.js        # 同步状态指示器
│   │   ├── theme.js             # 主题切换 (light/dark + accent 色系)
│   │   └── toast.js             # Toast 通知
│   ├── pages/
│   │   ├── overview.js          # 概览页组装（stats + services + hotlist + charts）
│   │   ├── overview/
│   │   │   ├── serviceCards.js  # 服务状态卡片
│   │   │   └── hotlistMini.js   # 热榜预览列表
│   │   ├── recent.js            # 最近入库海报卡片网格
│   │   └── posterWall.js        # 海报墙背景 + 随机切换动画
│   ├── store/
│   │   └── state.js             # 集中状态对象
│   ├── styles/
│   │   ├── tokens.css           # 设计令牌（颜色、间距、字体、z-index）
│   │   ├── base.css             # 基础重置 + 布局骨架
│   │   ├── buttons.css          # 按钮变体 + icon-btn
│   │   ├── charts.css           # 图表区域
│   │   ├── forms.css            # 表单控件
│   │   ├── hero.css             # Hero 区域（stats + greeting）
│   │   ├── modals.css           # Modal 覆盖层
│   │   ├── posters.css          # 海报墙 + 海报卡片
│   │   ├── services.css         # 服务状态卡片
│   │   └── responsive.css       # 响应式断点（最后加载）
│   └── utils/
│       ├── dom.js               # $、$$、on
│       ├── escape.js            # HTML 转义
│       └── format.js            # 时间格式化、数字动画
```

### 与 admin_crawler 的结构对照

| 层级 | admin_crawler | admin_dashboard | 说明 |
|------|--------------|-----------------|------|
| `style.css` | 入口 @import | 入口 @import | 一致 |
| `src/main.js` | boot + tab 切换 + 快捷键 | boot + 快捷键 | 一致 |
| `src/api/` | `client` + 领域文件 | `client` + 领域文件 | 一致 |
| `src/charts/` | `areaChart`、`horizontalBars` | `trendBar`、`libraryDonut` | 一致：独立 charts 目录 |
| `src/components/` | `cmdPalette`、`heroStatus`、`icons`、`modal`、`rangeSwitch`、`syncStatus`、`theme`、`toast` | `cmdPalette`、`heroStatus`、`icons`、`modal`、`syncStatus`、`theme`、`toast` | 一致（无 rangeSwitch，dashboard 不需要） |
| `src/pages/` | `wall.js`、`tasks.js`、`tasks/` 子目录 | `overview.js`、`recent.js`、`posterWall.js`、`overview/` 子目录 | 一致：顶层页面 + 子目录拆分 |
| `src/store/` | `state.js` | `state.js` | 一致 |
| `src/styles/` | `tokens`、`base`、`buttons`、`forms`、`charts`、`modals`、`responsive` + 领域 CSS | `tokens`、`base`、`buttons`、`forms`、`charts`、`modals`、`responsive` + 领域 CSS | 一致 |
| `src/utils/` | `dom`、`escape`、`format`、`sourceMap` | `dom`、`escape`、`format` | 一致（无 sourceMap，dashboard 不需要） |

## Key Design Decisions

### 1. Home 页加载方式：iframe 子页面（与 crawler/dedup/config 完全一致）

Home 页改为独立 HTML 子页面，通过 iframe 加载，与其他三个子页面架构完全对齐：
- 新建 `templates/pages/admin_dashboard.html` 作为 iframe 入口 HTML（路径与 [templates/pages/admin_config.html](templates/pages/admin_config.html) 等同级，遵循既有约定）
- 后端路由复用 [admin/routes_pages.py](admin/routes_pages.py)，新增 `admin_dashboard_page()`，URL 为 `/admin/dashboard-home`（**不要** 用 `/admin/dashboard`，会与 [admin/routes_pages.py:133](admin/routes_pages.py#L133) 的壳页 `/admin` 形成歧义；也不要新建 `routes_dashboard_page.py`）
- iframe 入口路由 **必须** 与壳页一样注入相同的 SSR 上下文（见 §6），保证 Hero 区首屏不闪
- 导航壳通过 `ensureSubpageLoaded()` 懒加载 iframe（[static/js/dashboard.js:121](static/js/dashboard.js#L121)）
- 主题通过 `ThemeManager.syncToIframes()` 从壳同步到 iframe（[static/js/common.js:646](static/js/common.js#L646)，能力已具备无需新增）

海报墙背景处理：
- 方案：海报墙移入 iframe 内部，作为 home 页自身的背景装饰
- 壳层 `dashboard.html` 不再承载海报墙，仅保留纯导航壳
- 首屏空白通过两层缓解：(a) 后端 SSR 把 hero stats + featured_pick + upcoming_items 直出到 iframe HTML；(b) 壳层 `iframe-loading` loader（已实现，[static/js/dashboard.js:124-141](static/js/dashboard.js#L124-L141)）显示骨架屏直到 iframe load 事件触发

### 2. API 层：独立 client + 内置缓存

实际后端路由前缀 `/admin/api/dashboard`（[admin/routes_dashboard_api.py:23](admin/routes_dashboard_api.py#L23)），可用端点：

| 端点 | 参数 | 行号 |
|------|------|------|
| `GET /stats` | — | [routes_dashboard_api.py:53](admin/routes_dashboard_api.py#L53) |
| `GET /services` | `refresh=0\|1` | [routes_dashboard_api.py:63](admin/routes_dashboard_api.py#L63) |
| `GET /hotlist` | — | [routes_dashboard_api.py:77](admin/routes_dashboard_api.py#L77) |
| `GET /recent` | `limit=1..48`（默认 12） | [routes_dashboard_api.py:87](admin/routes_dashboard_api.py#L87) |
| `GET /chart` | `range=week\|month`（FastAPI 别名，实际入参 `time_range`） | [routes_dashboard_api.py:99](admin/routes_dashboard_api.py#L99) |

注意：
- envelope 形式为 `{code, message, data, partial, degraded_components}`（`_success_response` / `_error_response`），`_unwrap()` 需读 `data` 字段，并保留 `partial`/`degraded_components` 用于 UI 降级提示。
- `/chart` 错误时返回 400 + `{error: {code, message}}`，client 需识别并 throw。
- `/recent` 与"海报墙"共用同一端点，但 limit 不同（12 vs 24），缓存 key 必须包含 limit 以避免覆盖。

```js
// src/api/client.js
const BASE = '/admin/api/dashboard';
const CACHE_PREFIX = 'snh_dash_';      // 与旧 dashboard-api.js 保持一致，可继承用户既有缓存
const CACHE_TTL = 5 * 60 * 1000;

function _unwrap(payload) {
    // envelope: { code, message, data, partial, degraded_components }
    // 与 admin_crawler client 不同：dashboard 需要保留 partial 标志给 syncStatus UI
    if (payload && typeof payload === 'object' && 'data' in payload) {
        return { data: payload.data, partial: !!payload.partial, degraded: payload.degraded_components || [] };
    }
    return { data: payload, partial: false, degraded: [] };
}

export async function get(path, params = {}) { /* fetch + unwrap，400 抛错带 error.code */ }
export async function getWithCache(path, cacheKey, opts = {}) { /* stale-while-revalidate */ }
export function getCacheTimestamp(cacheKey) { /* 暴露给 syncStatus 显示"X 分钟前" */ }
export function clearCache() { /* 清除 snh_dash_* */ }
```

### 3. 状态管理：集中 state 对象

```js
// src/store/state.js
export const state = {
    stats: null,           // { media_total, weekly_additions, hotlist_count }
    services: null,        // { emby, telegram, cloud115, mediahelp }
    recent: [],            // 最近入库 items
    hotlist: [],           // 热榜订阅列表
    chart: { range: 'week', data: null },
    posters: [],           // 海报墙 URL 列表
    accentTheme: { index: 0, name: '沙漠金' },
};
```

### 4. 组件复用策略

短期：`theme.js`、`toast.js`、`icons.js` 各模块保持独立副本（与 admin_crawler/dedup/config 一致）。
长期：可抽到 `static/shared/` 公共层，但不在本次重构范围内。

注意：`syncStatus` 显示"X 分钟前"依赖 `getCacheTimestamp()`（替代旧 `DashboardCache.getTimestamp`，[static/js/dashboard-api.js:99](static/js/dashboard-api.js#L99)），不要遗漏此能力。

### 5. Accent 主题持久化策略

现状：`posterThemes` + `switchTheme` 在 [static/js/dashboard.js:788-844](static/js/dashboard.js#L788-L844) 中**不持久化**到 localStorage，每次刷新都从 index=0 开始自动轮换。本次重构**保持现状**，不引入持久化；如未来需要，再额外加 key（命名建议 `snh_dash_accent`，复用 `snh_dash_` 前缀）。

`POSTER_WALL_SNAPSHOT_KEY='snh_poster_wall_snapshot_v1'`（[static/js/dashboard.js:850](static/js/dashboard.js#L850)）继续保留，迁移到 `pages/posterWall.js` 内部。

### 6. SSR 上下文迁移

壳页 [templates/dashboard.html:119-160](templates/dashboard.html#L119) 的 Hero 区当前由 Jinja SSR 直出 `stats.recent_count` / `weekly.total` / `stats.hotlist_count` / `featured_pick` / `upcoming_items` 等变量（数据由 [admin/routes_pages.py:151](admin/routes_pages.py#L151) 的 `dashboard.html` 渲染上下文提供）。

迁移后 iframe 入口路由 `/admin/dashboard-home` **必须** 传入同一组上下文，确保首屏 Hero 区不出现 "0/0/0" 闪烁：

```python
return templates.TemplateResponse(
    request,
    "pages/admin_dashboard.html",
    {
        "request": request,
        "stats": stats,                 # 复用现有 _build_dashboard_context
        "weekly": weekly,
        "featured_pick": featured_pick,
        "upcoming_items": upcoming_items,
        "is_authed": True,
        "active_nav": "home",
        **get_app_info(request),
    },
)
```

实施时优先把现有 `dashboard.html` 路由中构造上下文的逻辑抽成 `_build_dashboard_context(request)` helper，由壳页和 iframe 入口共用。

### 7. 导航壳精简

`static/js/dashboard.js` 保留：
- `initDashboardNav()`、`switchPage()`、`ensureSubpageLoaded()`
- iframe 管理、URL query 同步
- 用户下拉菜单、移动端导航

移除（迁移到 `admin_dashboard`）：
- `loadDashboardStats()`、`renderStats()`
- `loadServiceStatus()`、`renderServiceStatus()`
- `loadHotlistPreview()`、`renderHotlistPreview()`
- `loadChartData()`、`updateChartData()`、`initCharts()`、`initLibraryChart()`
- `loadRecentEntries()`、`renderRecentEntries()`
- 海报墙全部逻辑（`loadPosterWall`、`shufflePoster`、`renderPosterWall`）
- 主题色切换（`posterThemes`、`switchTheme`）
- `animateValue()`、`escapeHtml()`

---

## Task 1: 创建目录结构和基础骨架

**Files:**
- Create: `static/admin_dashboard/style.css`
- Create: `static/admin_dashboard/src/main.js`
- Create: `static/admin_dashboard/src/store/state.js`
- Create: `static/admin_dashboard/src/api/client.js`
- Create: `static/admin_dashboard/src/utils/dom.js`
- Create: `static/admin_dashboard/src/utils/escape.js`
- Create: `static/admin_dashboard/src/utils/format.js`

- [ ] **Step 1: 创建目录和入口文件**

创建 `static/admin_dashboard/style.css`（对齐 admin_crawler 的 @import 结构）：

```css
/* ============================================================
   Dashboard Home · 入口样式表
   ------------------------------------------------------------
   实际规则按职责拆分到 src/styles/ 各模块文件中。

   层级（z-index 规范，统一在 tokens.css 中定义为 CSS 变量）：
     1     base content              --z-base
     10    cards 内部装饰            --z-card
     100   topbar                    --z-topbar
     200   popover                   --z-popover
     1200  modal                     --z-modal
     1300  cmd-palette               --z-cmd-palette
     1500  toast                     --z-toast
   ============================================================ */

@import url('src/styles/tokens.css');     /* CSS 变量 + light theme */
@import url('src/styles/base.css');       /* reset / layout / a11y / page-fade */
@import url('src/styles/buttons.css');    /* btn variants / icon-btn */
@import url('src/styles/forms.css');      /* form controls */
@import url('src/styles/hero.css');       /* hero stats + greeting */
@import url('src/styles/services.css');   /* 服务状态卡片 */
@import url('src/styles/charts.css');     /* 图表区域 */
@import url('src/styles/posters.css');    /* 海报墙 + 海报卡片 */
@import url('src/styles/modals.css');     /* modal-overlay / modal / toast */
@import url('src/styles/responsive.css'); /* @media 断点合集（最后） */
```

- [ ] **Step 2: 创建 state.js**

```js
// src/store/state.js
export const state = {
    stats: null,
    services: null,
    recent: [],
    hotlist: [],
    chart: { range: 'week', data: null },
    posters: [],
    posterSnapshot: [],
    accentTheme: { index: 0, name: '沙漠金' },
};
```

- [ ] **Step 3: 创建 api/client.js**

从 `admin_crawler/src/api/client.js` 复制基础结构，修改 `BASE = '/admin/api/dashboard'`，并增加 localStorage 缓存层：

```js
const BASE = '/admin/api/dashboard';
const CACHE_PREFIX = 'snh_dash_';
const CACHE_TTL = 5 * 60 * 1000;

function _unwrap(payload) { /* 同 admin_crawler */ }

export async function get(path, params = {}) { /* 基础 fetch */ }

export async function getWithCache(path, cacheKey, opts = {}) {
    // stale-while-revalidate
}

export function clearCache() { /* 清除所有 dashboard 缓存 */ }
```

- [ ] **Step 4: 创建 utils（dom.js、escape.js、format.js）**

直接复制 `admin_crawler/src/utils/` 对应文件，`format.js` 额外加入 `animateValue()` 和 `formatCacheAge()`。

- [ ] **Step 5: 创建 main.js 入口（对齐 admin_crawler/src/main.js 结构）**

```js
// 应用入口：全局快捷键 + 命令面板 + 同步状态 + 滚动反馈
import { $, $$, on } from './utils/dom.js';
import { bindGlobalCloseHandlers } from './components/modal.js';
import { initTheme, getTheme, toggleTheme } from './components/theme.js';
import { Icons } from './components/icons.js';
import { initCmdPalette, toggle as toggleCmd } from './components/cmdPalette.js';
import { initSyncStatus, markSynced, markLoading } from './components/syncStatus.js';
import { toast } from './components/toast.js';
import { state } from './store/state.js';
import * as Overview from './pages/overview.js';
import * as Recent from './pages/recent.js';
import * as PosterWall from './pages/posterWall.js';

function syncThemeIcon() { /* 同 admin_crawler */ }

function bindScrollFeedback() { /* 同 admin_crawler */ }

async function globalRefresh() {
    markLoading();
    try {
        await Promise.all([Overview.refresh(), Recent.refresh(), PosterWall.refresh()]);
        markSynced();
    } catch (err) { console.error(err); }
}

async function boot() {
    initTheme();
    syncThemeIcon();
    document.addEventListener('themechange', syncThemeIcon);
    bindGlobalCloseHandlers();
    bindScrollFeedback();

    // 命令面板
    initCmdPalette({
        commands: [
            { label: '刷新数据', icon: Icons.checkCircle, shortcut: 'R', action: globalRefresh },
            { label: '切换主题', icon: Icons.sun, shortcut: 'T', action: toggleTheme },
        ],
    });

    // 同步状态
    initSyncStatus({ onClick: globalRefresh });

    // 全局快捷键
    on(document, 'keydown', (e) => {
        const inForm = /INPUT|TEXTAREA/.test(document.activeElement.tagName);
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
            e.preventDefault(); toggleCmd(); return;
        }
        if (inForm) return;
        if (e.key.toLowerCase() === 't') toggleTheme();
        if (e.key.toLowerCase() === 'r') globalRefresh();
    });

    await Promise.all([Overview.init(), Recent.init(), PosterWall.init()]);
    markSynced();
}

boot();
```

- [ ] **Step 6: 验证文件结构**

```bash
find static/admin_dashboard -type f | sort
```

预期：所有骨架文件就位。

## Task 2: 迁移 API 层

**Files:**
- Create: `static/admin_dashboard/src/api/stats.js`
- Create: `static/admin_dashboard/src/api/services.js`
- Create: `static/admin_dashboard/src/api/recent.js`
- Create: `static/admin_dashboard/src/api/hotlist.js`

- [ ] **Step 1: 创建各领域 API 文件**

每个文件只暴露一个领域的方法（对齐 admin_crawler 的 `posters.js`、`tasks.js`、`stats.js` 拆分方式）：

```js
// src/api/stats.js — 统计 + 图表（对应 admin_crawler 的 stats.js + taskDash.js）
import { get, getWithCache } from './client.js';
export function fetchStats(opts = {}) {
    return getWithCache('/stats', 'stats', opts);
}
export function fetchChart(range = 'week', opts = {}) {
    // 后端 alias 接受 range 参数（routes_dashboard_api.py:102）
    return getWithCache('/chart', `chart_${range}`, { params: { range }, ...opts });
}
```

```js
// src/api/services.js
import { get, getWithCache } from './client.js';
export function fetchServices(opts = {}) {
    return getWithCache('/services', 'services', opts);
}
export function refreshServices() {
    return get('/services', { refresh: 1 });
}
```

```js
// src/api/recent.js — 最近入库 + 海报列表（对应 admin_crawler 的 posters.js）
// 注意：fetchRecent 与 fetchPosters 共用 /recent 端点，但 limit 不同，
// 缓存 key 必须包含 limit 以避免 12-items 与 24-items 互相覆盖。
import { getWithCache } from './client.js';
export function fetchRecent(limit = 12, opts = {}) {
    return getWithCache('/recent', `recent_${limit}`, { params: { limit }, ...opts });
}
export function fetchPosters(limit = 24, opts = {}) {
    return getWithCache('/recent', `recent_${limit}`, { params: { limit }, ...opts });
    // ↑ key 改为 recent_${limit}（不再用 posters_*），同 limit 共享缓存避免重复请求
}
```

```js
// src/api/hotlist.js
import { getWithCache } from './client.js';
export function fetchHotlist(limit = 3, opts = {}) {
    return getWithCache('/hotlist', `hotlist_${limit}`, { params: { limit }, ...opts });
}
```

- [ ] **Step 2: 验证 API 模块可被 import**

在 main.js 中临时插入一次性 fetch 验证（验证完即删）：

```js
// boot() 入口加入：
fetchStats({ noCache: true }).then(r => console.log('[verify] stats envelope:', r));
fetchServices().then(r => console.log('[verify] services envelope:', r));
fetchRecent(12).then(r => console.log('[verify] recent envelope:', r));
fetchChart('week').then(r => console.log('[verify] chart envelope:', r));
fetchHotlist(3).then(r => console.log('[verify] hotlist envelope:', r));
```

打开 `/admin/dashboard-home`，DevTools Network 面板确认 5 个请求都返回 200，Console 5 行日志的 envelope `data` 字段不为空。完成后删除验证代码。

不要用 `import('/static/...')` 在 DevTools 单独验证：模块是纯函数，仅 import 不会触发 fetch；必须在真实 boot 流程内验证才有意义。

## Task 3: 迁移组件层

**Files:**
- Create: `static/admin_dashboard/src/components/cmdPalette.js`
- Create: `static/admin_dashboard/src/components/heroStatus.js`
- Create: `static/admin_dashboard/src/components/icons.js`
- Create: `static/admin_dashboard/src/components/modal.js`
- Create: `static/admin_dashboard/src/components/syncStatus.js`
- Create: `static/admin_dashboard/src/components/theme.js`
- Create: `static/admin_dashboard/src/components/toast.js`

- [ ] **Step 1: 复制 admin_crawler 的公共组件**

从 `static/admin_crawler/src/components/` 复制：
- `cmdPalette.js` — 命令面板（⌘K 触发）
- `heroStatus.js` — Hero 区域状态展示
- `icons.js` — SVG 图标集
- `modal.js` — 通用 Modal + bindGlobalCloseHandlers
- `syncStatus.js` — 同步状态指示器
- `theme.js` — 主题切换
- `toast.js` — Toast 通知

注意：不需要 `rangeSwitch.js`（dashboard 无时间范围切换组件）。

- [ ] **Step 2: 扩展 theme.js 支持 accent 色系切换**

在 `theme.js` 中增加 accent 主题切换逻辑（从 `dashboard.js` 的 `posterThemes` + `switchTheme` 迁移）：

```js
export const ACCENT_THEMES = [
    { accent: '#e85d04', accent2: '#ffba08', name: '沙漠金' },
    { accent: '#f97316', accent2: '#fb923c', name: '爆炸橙' },
    { accent: '#3b82f6', accent2: '#60a5fa', name: '星空蓝' },
    { accent: '#10b981', accent2: '#34d399', name: '阴郁绿' },
    { accent: '#06b6d4', accent2: '#22d3ee', name: '梦境青' },
    { accent: '#8b5cf6', accent2: '#a78bfa', name: '自由紫' },
];

export function switchAccent(index) { /* 更新 CSS 变量 + 派发事件 */ }
export function initAccentCycle(intervalMs = 15000) { /* 自动轮换 */ }
```

- [ ] **Step 3: 适配 cmdPalette.js 命令列表**

修改命令面板注册的命令为 dashboard 场景：刷新数据、切换主题、跳转最近入库等。

## Task 4: 迁移 Charts 和 Pages 层

**Files:**
- Create: `static/admin_dashboard/src/charts/trendBar.js`
- Create: `static/admin_dashboard/src/charts/libraryDonut.js`
- Create: `static/admin_dashboard/src/pages/overview.js`
- Create: `static/admin_dashboard/src/pages/overview/serviceCards.js`
- Create: `static/admin_dashboard/src/pages/overview/hotlistMini.js`
- Create: `static/admin_dashboard/src/pages/recent.js`
- Create: `static/admin_dashboard/src/pages/posterWall.js`

- [ ] **Step 1: 迁移 charts/trendBar.js**

从 `dashboard.js` 提取 `initCharts()`、`loadChartData()`、`updateChartData()`、图表主题响应逻辑。
对齐 admin_crawler 的 `src/charts/areaChart.js` 模式：导出 `init()`、`update(data)`、`destroy()`。

- [ ] **Step 2: 迁移 charts/libraryDonut.js**

提取 `initLibraryChart()`。对齐 admin_crawler 的 `src/charts/horizontalBars.js` 模式。

- [ ] **Step 3: 迁移 pages/overview.js + overview/ 子目录**

对齐 admin_crawler 的 `pages/tasks.js` + `pages/tasks/` 子目录模式：
- `overview.js` — 组装入口，调度 heroStatus、serviceCards、hotlistMini、charts 初始化
- `overview/serviceCards.js` — 服务状态卡片渲染 + 刷新按钮
- `overview/hotlistMini.js` — 热榜预览列表

```js
// src/pages/overview.js
import * as ServiceCards from './overview/serviceCards.js';
import * as HotlistMini from './overview/hotlistMini.js';
import * as TrendBar from '../charts/trendBar.js';
import * as LibraryDonut from '../charts/libraryDonut.js';
import { initHeroStatus } from '../components/heroStatus.js';

export async function init() {
    initHeroStatus();
    await Promise.allSettled([
        ServiceCards.init(),
        HotlistMini.init(),
        TrendBar.init(),
        LibraryDonut.init(),
    ]);
}

export async function refresh() {
    await Promise.allSettled([ServiceCards.refresh(), HotlistMini.refresh()]);
    TrendBar.update();
}
```

- [ ] **Step 4: 迁移 pages/recent.js**

对齐 admin_crawler 的 `pages/wall.js` 模式：
提取 `loadRecentEntries()`、`renderRecentEntries()`，导出 `init()`、`refresh()`。

- [ ] **Step 5: 迁移 pages/posterWall.js**

提取海报墙全部逻辑：`loadPosterWall()`、`renderPosterWall()`、`shufflePoster()`、`fillPosters()`、snapshot 读写、resize 响应。导出 `init()`、`refresh()`。

## Task 5: 迁移 CSS 到 src/styles/

**Files:**
- Create: `static/admin_dashboard/src/styles/tokens.css`
- Create: `static/admin_dashboard/src/styles/base.css`
- Create: `static/admin_dashboard/src/styles/buttons.css`
- Create: `static/admin_dashboard/src/styles/forms.css`
- Create: `static/admin_dashboard/src/styles/hero.css`
- Create: `static/admin_dashboard/src/styles/services.css`
- Create: `static/admin_dashboard/src/styles/charts.css`
- Create: `static/admin_dashboard/src/styles/posters.css`
- Create: `static/admin_dashboard/src/styles/modals.css`
- Create: `static/admin_dashboard/src/styles/responsive.css`

**Scale 提示：** [static/css/dashboard.css](static/css/dashboard.css) 共 **4925 行**，本任务工作量约占整体重构的 40%。每个 Step 完成后必须截图对比，禁止整体迁完再统一验。

- [ ] **Step 1: 划定壳/子页边界清单**

先用 grep 列出每类选择器在 `dashboard.css` 的行号区间，输出 `docs/dashboard-css-partition.md` 作为拆分映射表（任务期临时产物，Task 7 完成后删除）：

```bash
grep -nE "^(\.|#|@|:root|\[data-theme)" static/css/dashboard.css | head -200
```

**壳层保留**（仍留在 `static/css/dashboard.css`，不迁移）：
- `.nav-*`、`.sidebar`、`.topbar-*`、`#dashboard-nav` 等导航壳骨架
- `.page-content`、`.page-iframe`、`.iframe-loading`、`.iframe-error`
- 用户下拉菜单 `.user-dropdown`、移动端汉堡菜单
- 全局 `@font-face`、`html`/`body` 复位（如果存在）

**子页迁出**（迁入 `static/admin_dashboard/src/styles/`）：
- `.hero-*` → hero.css
- `.service-*` → services.css
- `.chart-*`、`.pie-*`、`canvas` 容器 → charts.css
- `.poster-*`、`#posterWall`、`.recent-*` → posters.css
- `.modal-*`、`.toast-*`、`.cmd-palette-*` → modals.css
- `.btn-*`、`.icon-btn`、`.switch` → buttons.css
- `input`、`select`、`.form-*` → forms.css
- `@media` 规则 → responsive.css（最后加载）

**冲突检查：**
- 与 [static/css/theme-light.css](static/css/theme-light.css) 重复定义 → 由 tokens.css `[data-theme="light"]` 接管，旧文件中 home 页相关变量删除。
- 与 [static/css/animations.css](static/css/animations.css) 共享 keyframes → 复制到 `base.css` 内，子页不再依赖全局动画库。

**验证：** `wc -l docs/dashboard-css-partition.md` 至少应覆盖 90% 的 4925 行（剩余为空行/注释）。

- [ ] **Step 2: 抽取 tokens.css 并独立验证**

按映射表第 1 步只迁 CSS 变量（`:root`、`[data-theme="light"]`），不动其他规则。

iframe 入口模板临时只引 `tokens.css`，启动 dev server 打开 `/admin/dashboard-home` 直接访问（不走壳），检查页面是否能加载完整变量集（DevTools Computed → 看 `--accent`、`--bg`、`--text` 是否存在）。

```bash
# 验证命令
curl -s http://localhost:8000/admin/dashboard-home | grep -c "style.css"  # 应为 1
```

- [ ] **Step 3: 按域批量迁出（hero → services → charts → posters → modals → buttons → forms → base → responsive）**

**逐域执行，每域完成后截图对比 home 页**：

每个域的 done 标准：
1. `dashboard.css` 中对应选择器删除（用 `git diff` 验证）；
2. 新文件中规则数与删除数一致（`grep -c "^\." new-file.css` 对照）；
3. home 页视觉无差异（截图对比 hero 区、服务卡片、图表、海报墙、模态四个关键区域）；
4. DevTools Console 无 404、无 CSS 解析告警。

**禁止跨域迁移**：例如 hero.css 内不允许包含 `.service-*` 规则，避免后续维护混乱。

- [ ] **Step 4: 验证样式无回归**

启动 dev server，逐项检查重构前后 home 页视觉效果。关键截图对比清单：
- [ ] Hero 区数字+greeting+面板
- [ ] 服务状态卡片（含 hover 态）
- [ ] 入库趋势柱状图 + 媒体库饼图
- [ ] 最近入库海报网格
- [ ] 海报墙背景（含切换动画第一帧）
- [ ] light/dark 主题切换
- [ ] 移动端断点 < 768px

## Task 6: 创建 iframe 入口 HTML + 后端路由 + 骨架屏

**Files:**
- Create: `templates/pages/admin_dashboard.html`
- Modify: `admin/routes_pages.py`（**复用现有文件**，不要新建 `routes_dashboard_page.py`）
- Modify: `templates/dashboard.html`
- Modify: `static/js/dashboard.js`

- [ ] **Step 1: 创建 iframe 入口 HTML（含 SSR 骨架屏 + Chart.js 单一加载点）**

创建 `templates/pages/admin_dashboard.html`，结构对齐 [templates/pages/admin_config.html](templates/pages/admin_config.html)：

```html
<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Dashboard Home</title>
    <link rel="stylesheet" href="{{ static_url('admin_dashboard/style.css') }}">
    <!-- Chart.js 在 iframe 内单一加载（不再放在壳 dashboard.html 中） -->
    <script src="{{ static_url('vendor/chart.umd.min.js') }}" defer></script>
</head>
<body>
    <!-- ====== 骨架屏（main.js boot 完成后通过 .is-ready 显示真实内容、隐藏骨架）====== -->
    <div class="skeleton-root" data-skeleton>
        <!-- Hero 骨架：SSR 已注入真实 stats，仅为占位防闪 -->
        <section class="hero">
            <div class="hero-content">
                <div class="hero-left">
                    <h1>你的<span>私人</span>影视库</h1>
                    <p>自动追踪 Emby 入库，实时推送 Telegram 通知。</p>
                    <div class="hero-stats">
                        <div class="hero-stat">
                            <div class="hero-stat-value">{{ stats.recent_count if is_authed else 0 }}</div>
                            <div class="hero-stat-label">媒体总数</div>
                        </div>
                        <div class="hero-stat">
                            <div class="hero-stat-value">{{ weekly.total if is_authed else 0 }}<span>+</span></div>
                            <div class="hero-stat-label">本周入库</div>
                        </div>
                        <div class="hero-stat">
                            <div class="hero-stat-value">{{ stats.hotlist_count if is_authed else 0 }}</div>
                            <div class="hero-stat-label">热榜订阅</div>
                        </div>
                    </div>
                </div>
                <!-- 右侧双面板（featured_pick / upcoming_items 同样 SSR 注入）-->
                <!-- 完整 DOM 从 templates/dashboard.html#L119-L344 迁移 -->
            </div>
        </section>

        <!-- 服务状态、图表、最近入库、海报墙的骨架占位 -->
        <div class="services-grid skeleton-placeholder"></div>
        <div class="chart-area skeleton-placeholder"></div>
        <div class="recent-grid skeleton-placeholder"></div>
        <div id="posterWall" class="poster-wall skeleton-placeholder"></div>
    </div>

    <script type="module" src="{{ static_url('admin_dashboard/src/main.js') }}"></script>
</body>
</html>
```

`main.js` 的 `boot()` 在 `await Promise.all([Overview.init(), Recent.init(), PosterWall.init()])` 完成后给 `<html>` 加 `.is-ready` class，CSS 控制 `.skeleton-placeholder` 隐藏、真实内容显示。

- [ ] **Step 2: 添加后端路由（复用 routes_pages.py）**

在 [admin/routes_pages.py](admin/routes_pages.py) 中新增（参照同文件 [L212-L233](admin/routes_pages.py#L212) `admin_config_page` 写法），并把现有 `/admin` 壳路由（[L133](admin/routes_pages.py#L133)）的上下文构造抽出共享 helper：

```python
# 在文件顶部或 admin_page 上方
def _build_dashboard_context(request: Request) -> dict:
    """构造 dashboard 壳页 + iframe 入口共用的 SSR 上下文。"""
    # 复用现有 admin_page() 中的 stats/weekly/featured_pick/upcoming_items 计算
    ...
    return {"stats": stats, "weekly": weekly, "featured_pick": featured_pick,
            "upcoming_items": upcoming_items, "is_authed": True}


@router.get("/admin/dashboard-home")
async def admin_dashboard_home_page(request: Request, user: str = Depends(get_admin_user)):
    """Dashboard home iframe 入口，与壳页共享 SSR 上下文以避免首屏闪烁。"""
    log_fetch(logger, "📄 打开页面：dashboard home iframe")
    ctx = _build_dashboard_context(request)
    return templates.TemplateResponse(
        request,
        "pages/admin_dashboard.html",
        {
            "request": request,
            "active_nav": "home",
            **ctx,
            **get_app_info(request),
        },
    )
```

同时把 `admin_page()` 改为也调用 `_build_dashboard_context()`，保证两路 SSR 输出完全一致。

**路径取舍说明：** 用 `/admin/dashboard-home` 而非 `/admin/dashboard`，避免与现有 `/admin` 壳路由（[L133](admin/routes_pages.py#L133) 同时映射 `/` 和 `/admin`）以及前端 query `?page=dashboard` 形成歧义。

- [ ] **Step 3: 修改 dashboard.html 壳层**

将 `#page-home` 从内联 DOM 改为 iframe 容器：

```html
<!-- 原来的内联 home 内容全部移除（L119-L344 整段） -->
<div id="page-home" class="page-content" data-src="/admin/dashboard-home" style="display:block;"></div>
```

移除 `dashboard.html` 中所有 home 页相关的内联 HTML（hero stats、服务状态卡片、热榜、图表、海报墙、最近入库等）。

移除 `<head>` 中 home 页专用的 CSS/JS 引用：
- 移除 `dashboard-api.js` 的 `<script>` 标签
- **移除 Chart.js**（无论是 `loadChartJS()` 函数还是 `<script src>`，统一只在 iframe 入口加载，避免壳与子页双重加载导致内存中两个 Chart 实例）
- 保留 `admin-api.js`、`common.js`、`dashboard.js`（壳层导航）

**Chart.js 单一来源决议：** 壳层完全不加载 Chart.js；iframe 入口模板的 `<head>` 用 `<script defer>` 加载本地 vendor 文件。本条覆盖原 Assumptions 中"保留 loadChartJS()"的旧说法。

- [ ] **Step 4: 精简 static/js/dashboard.js**

移除所有 home 页业务逻辑，仅保留：
- `initDashboardNav()`
- `switchPage()` + `ensureSubpageLoaded()`
- URL query 同步（`resolveDashboardEntryFromQuery`、`updateDashboardQuery`）
- 用户下拉菜单事件
- `updateTime()` + 时钟定时器

home 页现在和 config/dedup/crawler 一样，通过 `ensureSubpageLoaded()` 懒加载 iframe（壳层 loader [L124-L141](static/js/dashboard.js#L124-L141) 自动承担 iframe 首次加载的过渡屏，无需新增代码）。

- [ ] **Step 5: 确保主题同步到 home iframe**

验证 [static/js/common.js:646](static/js/common.js#L646) `ThemeManager.syncToIframes()` 能正确同步 `data-theme` 到新 home iframe（该方法已遍历所有 iframe，无需改动），手动验证：

```js
// 浏览器 Console
document.documentElement.dataset.theme = 'light'; ThemeManager.apply('light');
// 切换到 home tab，检查 iframe.contentDocument.documentElement.dataset.theme === 'light'
```

## Task 7: 清理旧文件

**Files:**
- Delete: `static/js/dashboard-api.js`
- Modify: `static/css/dashboard.css`（移除已迁移到 admin_dashboard 的规则）

- [ ] **Step 1: 删除 dashboard-api.js**

确认 `window.DashboardLoader`、`window.DashboardCache`、`window.fillPosters` 等全局引用已无使用方后删除。

- [ ] **Step 2: 精简 dashboard.css**

移除已迁移到 `admin_dashboard/src/styles/` 的规则，仅保留导航壳相关样式（`.nav`、`.sidebar`、`.page-content`、iframe 相关）。

- [ ] **Step 3: 验证其他子页面不受影响**

逐一切换到 config/dedup/crawler tab，确认 iframe 加载正常。

## Task 8: 端到端验证

- [ ] **Step 1: 启动 dev server**

```bash
PYTHONPATH=. .venv/bin/python3.12 -m uvicorn admin.app:app --reload --port 8000
```

- [ ] **Step 2: 验证 home 页功能（带量化判定）**

逐项检查（每项给可执行判定，不靠人眼"感觉对"）：
- [ ] **统计数字加载 + 动画**：首屏 SSR 数字立刻可见（无 0 闪烁）；2 秒内 API 覆盖刷新；`localStorage.getItem('snh_dash_stats')` 非空。
- [ ] **服务状态卡片**：4 张卡片渲染（emby/telegram/cloud115/mediahelp）；点刷新按钮触发 `GET /admin/api/dashboard/services?refresh=1`（Network 面板验证）。
- [ ] **热榜预览**：渲染 ≥1 条（或显示"暂无订阅"占位，避免空白）。
- [ ] **入库趋势图表**：周/月切换分别触发 `GET /chart?range=week` / `?range=month`，缓存 key 分别为 `snh_dash_chart_week` / `snh_dash_chart_month`。
- [ ] **媒体库分布饼图**：canvas 渲染完成，图例 ≥1 项。
- [ ] **最近入库**：12 张海报卡片，缓存 key `snh_dash_recent_12`。
- [ ] **海报墙**：24 张图，缓存 key `snh_dash_recent_24`；切换动画 15s 触发一次。
- [ ] **主题色自动轮换**：默认 15s 切换一次 accent；DevTools `getComputedStyle(document.documentElement).getPropertyValue('--accent')` 值会变化。
- [ ] **暗色/亮色主题切换**：点击切换按钮后 `document.documentElement.dataset.theme` 与 iframe 内的同步一致。
- [ ] **键盘快捷键**：`/` 聚焦命令面板触发、`T` 切主题、`R` 触发 globalRefresh（Network 面板看请求重发）。
- [ ] **骨架屏 → 真实内容**：boot 完成时 `<html>` 添加 `is-ready` class；骨架元素 display:none。

- [ ] **Step 3: 验证导航和子页面**

- [ ] home → config 切换正常：URL `?page=config`；iframe 加载 `/admin/config`。
- [ ] home → dedup 切换正常。
- [ ] home → crawler 切换正常。
- [ ] URL query 同步正确：刷新页面后 `?page=xxx` 保持。
- [ ] 主题同步到所有 iframe：DevTools 在每个 iframe 内执行 `document.documentElement.dataset.theme` 应一致。

- [ ] **Step 4: 验证缓存和降级**

- [ ] **首次加载走 API**：清空 `snh_dash_*` 后刷新，Network 面板看到 5 个 dashboard API 请求。
- [ ] **TTL 内走缓存**：5 分钟内再次刷新，Network 面板无（或仅 SWR 后台刷新）dashboard API 请求；UI 立即显示。
- [ ] **断网 stale**：DevTools Offline 模式下刷新，UI 仍显示最近一次缓存数据；syncStatus 显示"X 分钟前"。
- [ ] **过期 SWR**：把 localStorage 中 `snh_dash_stats` 的 `ts` 字段改为 10 分钟前，刷新页面：先看到旧数据 → 后台请求完成后悄默切换为新数据。

- [ ] **Step 5: 响应式验证**

- [ ] 桌面端（>1200px）布局正常
- [ ] 平板端（768-1200px）hero 区面板折叠正确
- [ ] 移动端（<768px）卡片单列、海报墙不溢出

- [ ] **Step 6: 回归其他子页面 + 后端 contract**

- [ ] 切换到 config/dedup/crawler 各 1 次，iframe 加载成功（HTTP 200）。
- [ ] `grep -rn "DashboardLoader\|DashboardCache\|fillPosters" static/ templates/` 输出为空（确认旧符号已无引用）。
- [ ] 运行 `pytest tests/admin/test_routes_dashboard_api.py -x`（若存在）确认后端 contract 未破。

## Rollback

- [ ] 恢复 [templates/dashboard.html](templates/dashboard.html) 中的旧 script/link 引用、`#page-home` 内联 DOM（L119-L344）。
- [ ] 恢复 [static/js/dashboard.js](static/js/dashboard.js) 与 [static/js/dashboard-api.js](static/js/dashboard-api.js) 到重构前状态（`git checkout <prev-commit> -- static/js/dashboard.js static/js/dashboard-api.js`）。
- [ ] 删除新增文件：
  - `static/admin_dashboard/`（整个目录）
  - `templates/pages/admin_dashboard.html`
  - `docs/dashboard-css-partition.md`（任务期临时产物）
- [ ] 还原 [admin/routes_pages.py](admin/routes_pages.py)：移除 `_build_dashboard_context` 抽离、`admin_dashboard_home_page` 路由，把 `admin_page` 改回内联构造上下文。
- [ ] 恢复 [static/css/dashboard.css](static/css/dashboard.css) 到重构前状态。
- 所有变更均为前端静态文件 + 一条新路由 + 一处后端 helper 抽离，不涉及数据库或共享服务，回滚无副作用。
- 验证回滚成功：访问 `/admin` 看到完整 home 页（含海报墙），且 `/admin/dashboard-home` 返回 404。

## Assumptions

- 后端 API 路由（`routes_dashboard_api.py`）路径、参数、envelope 形态不变（已在 Key Design Decisions §2 锚定行号）。
- `window.adminApi` 全局客户端保留供导航壳和非 home 页代码使用。
- [static/js/common.js](static/js/common.js) 中的 `ThemeManager`（L618）、`showToast`、`syncToIframes`（L646）等全局工具保留并向后兼容。
- **Chart.js 单一来源**：仅在 iframe 入口 `templates/pages/admin_dashboard.html` 的 `<head>` 加载；壳页 `templates/dashboard.html` 移除所有 Chart.js 引用。此条覆盖原"loadChartJS 保留在壳层"的设想。
- **Hero SSR 上下文**：iframe 入口路由复用壳页的 `stats/weekly/featured_pick/upcoming_items` 渲染上下文（通过抽离 `_build_dashboard_context` helper），保证首屏不闪。
- **Accent 主题不持久化**（与现有 [static/js/dashboard.js:788-844](static/js/dashboard.js#L788-L844) 行为一致）；如未来需要持久化，再加 `snh_dash_accent` 键。
- **缓存 key 命名**：统一 `snh_dash_` 前缀（继承 [static/js/dashboard-api.js:15](static/js/dashboard-api.js#L15)），既保留用户已有缓存，又方便 `clearCache()` 批量清理。
- 其他子页面（admin_config、admin_dedup、admin_crawler、admin_hotlist）不受影响。
- 本次不抽取公共组件到 `static/shared/`，各模块保持独立副本。
- 不引入构建工具（webpack/vite），保持原生 ES Module 直接加载。

## Out of Scope

- 公共组件抽取（`static/shared/`）— 后续独立计划。
- hotlist 页重构 — 当前已是独立 JS 文件，暂不动。
- 后端 API 变更。
- 引入前端框架（React/Vue/Svelte）。
- 引入构建工具链。
