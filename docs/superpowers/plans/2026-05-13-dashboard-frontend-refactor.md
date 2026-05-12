# Dashboard 前端重构实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 dashboard home 页前端代码从散落的全局脚本重构为独立模块化子页面，对齐 `admin_crawler`/`admin_dedup`/`admin_config` 的架构模式。

**Architecture:** 新建 `static/admin_dashboard/` 模块，采用 ES Module + 领域拆分 + 集中状态管理。home 页改为独立 HTML 子页面，通过 iframe 加载，与 `admin_crawler`/`admin_dedup`/`admin_config` 完全一致。导航壳（`static/js/dashboard.js`）仅负责 tab 切换和 iframe 管理。海报墙背景移入 iframe 内部或改为壳层独立装饰组件。

**Tech Stack:** Vanilla JS (ES Module)、Chart.js、CSS Custom Properties (Design Tokens)、localStorage 缓存。

---

## Summary

- 将 `static/js/dashboard.js`（1024 行巨石）和 `static/js/dashboard-api.js` 拆分为模块化结构。
- 新建 `static/admin_dashboard/` 目录，遵循 `admin_crawler` 的 `src/{api,components,pages,store,styles,utils}` 分层。
- home 页改为独立 HTML（`templates/admin_dashboard.html`），通过 iframe 加载，与 config/dedup/crawler 完全一致。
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
└── admin_dashboard.html         # iframe 入口 HTML（Jinja2 模板，SSR 骨架屏）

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
- 新建 `templates/admin_dashboard.html` 作为 iframe 入口 HTML
- 导航壳通过 `ensureSubpageLoaded()` 懒加载 iframe
- 主题通过 `ThemeManager.syncToIframes()` 从壳同步到 iframe

海报墙背景处理：
- 方案：海报墙移入 iframe 内部，作为 home 页自身的背景装饰
- 壳层 `dashboard.html` 不再承载海报墙，仅保留纯导航壳
- 首屏加载延迟通过 SSR 预渲染 iframe HTML + 骨架屏缓解

### 2. API 层：独立 client + 内置缓存

```js
// src/api/client.js
const BASE = '/admin/api/dashboard';
const CACHE_TTL = 5 * 60 * 1000;

function _unwrap(payload) { /* envelope 解包，同 admin_crawler */ }

export async function get(path, params = {}) { /* fetch + unwrap */ }
export async function getWithCache(path, cacheKey, opts = {}) {
    // stale-while-revalidate 内置于 client 层
}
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

### 5. 导航壳精简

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
import { getWithCache } from './client.js';
export function fetchRecent(limit = 12, opts = {}) {
    return getWithCache('/recent', `recent_${limit}`, { params: { limit }, ...opts });
}
export function fetchPosters(limit = 24, opts = {}) {
    return getWithCache('/recent', `posters_${limit}`, { params: { limit }, ...opts });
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

在浏览器 DevTools 中执行：
```js
import('/static/admin_dashboard/src/api/stats.js').then(m => console.log(m));
```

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

- [ ] **Step 1: 从 dashboard.css 提取 tokens**

提取 CSS 变量定义（颜色、间距、字体、z-index）到 `tokens.css`，参照 `admin_crawler/src/styles/tokens.css` 格式。包含 light theme 覆盖（`[data-theme="light"]`）。

- [ ] **Step 2: 按功能域拆分样式（对齐 admin_crawler 的 styles 目录）**

从 `static/css/dashboard.css` 按选择器前缀拆分：
- CSS 变量、`:root`、`[data-theme]` → `tokens.css`
- reset、layout、topbar、page-fade、a11y → `base.css`
- `.btn-*`、`.icon-btn`、switch → `buttons.css`
- form controls、input、select → `forms.css`
- `.hero-*`、greeting → `hero.css`
- `.service-*` → `services.css`
- `.chart-*`、`.pie-*`、canvas 容器 → `charts.css`
- `.poster-*`、`#posterWall`、`.recent-*` → `posters.css`
- `.modal-*`、`.toast-*` → `modals.css`
- `@media` 规则 → `responsive.css`

- [ ] **Step 3: 验证样式无回归**

启动 dev server，对比重构前后 home 页视觉效果。

## Task 6: 创建 iframe 入口 HTML + 后端路由

**Files:**
- Create: `templates/admin_dashboard.html`
- Create: `admin/routes_dashboard_page.py`（或复用 `routes_pages.py`）
- Modify: `templates/dashboard.html`
- Modify: `static/js/dashboard.js`

- [ ] **Step 1: 创建 iframe 入口 HTML**

创建 `templates/admin_dashboard.html`，参照 `admin_crawler` 的 iframe 页面结构：

```html
<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Dashboard Home</title>
    <link rel="stylesheet" href="{{ static_url('admin_dashboard/style.css') }}">
    <script>
        function loadChartJS() { /* Chart.js 按需加载，同主壳 */ }
    </script>
</head>
<body>
    <!-- home 页完整 DOM 结构：hero stats、服务状态、热榜、图表、最近入库、海报墙 -->
    <!-- 从当前 dashboard.html 中的 #page-home 内容迁移过来 -->

    <script type="module" src="{{ static_url('admin_dashboard/src/main.js') }}"></script>
</body>
</html>
```

- [ ] **Step 2: 添加后端路由**

在 `admin/routes_pages.py` 中添加路由，返回 `admin_dashboard.html` 模板：

```python
@router.get("/admin/dashboard-home")
async def dashboard_home_page(request: Request):
    return templates.TemplateResponse("admin_dashboard.html", {"request": request})
```

- [ ] **Step 3: 修改 dashboard.html 壳层**

将 `#page-home` 从内联 DOM 改为 iframe 容器：

```html
<!-- 原来的内联 home 内容全部移除 -->
<div id="page-home" class="page-content" data-src="/admin/dashboard-home" style="display:block;"></div>
```

移除 `dashboard.html` 中所有 home 页相关的内联 HTML（hero stats、服务状态卡片、热榜、图表、海报墙、最近入库等）。

移除 `<head>` 中 home 页专用的 CSS/JS 引用：
- 移除 `dashboard-api.js`
- 移除 Chart.js 加载逻辑（移入 iframe HTML）
- 保留 `admin-api.js`、`common.js`、`dashboard.js`（壳层导航）

- [ ] **Step 4: 精简 static/js/dashboard.js**

移除所有 home 页业务逻辑，仅保留：
- `initDashboardNav()`
- `switchPage()` + `ensureSubpageLoaded()`
- URL query 同步（`resolveDashboardEntryFromQuery`、`updateDashboardQuery`）
- 用户下拉菜单事件
- `updateTime()` + 时钟定时器

home 页现在和 config/dedup/crawler 一样，通过 `ensureSubpageLoaded()` 懒加载 iframe。

- [ ] **Step 5: 确保主题同步到 home iframe**

验证 `ThemeManager.syncToIframes()` 能正确同步 `data-theme` 到新的 home iframe。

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

- [ ] **Step 2: 验证 home 页功能**

逐项检查：
- [ ] 统计数字加载 + 动画
- [ ] 服务状态卡片显示 + 刷新按钮
- [ ] 热榜预览渲染
- [ ] 入库趋势图表（周/月切换）
- [ ] 媒体库分布饼图
- [ ] 最近入库海报卡片
- [ ] 海报墙背景 + 随机切换动画
- [ ] 主题色自动轮换
- [ ] 暗色/亮色主题切换
- [ ] 键盘快捷键（/、T、R）
- [ ] 推送记录滚动

- [ ] **Step 3: 验证导航和子页面**

- [ ] home → config 切换正常
- [ ] home → dedup 切换正常
- [ ] home → crawler 切换正常
- [ ] URL query 同步正确（?page=config&tab=config）
- [ ] 主题同步到 iframe 子页面

- [ ] **Step 4: 验证缓存和降级**

- [ ] 首次加载走 API
- [ ] 5 分钟内再次加载走缓存
- [ ] 断网后显示 stale 缓存数据
- [ ] 缓存过期后后台刷新

- [ ] **Step 5: 响应式验证**

- [ ] 桌面端（>1200px）
- [ ] 平板端（768-1200px）
- [ ] 移动端（<768px）

## Rollback

- 恢复 `templates/dashboard.html` 中的旧 script/link 引用。
- 恢复 `static/js/dashboard.js` 和 `static/js/dashboard-api.js` 到重构前状态。
- 删除 `static/admin_dashboard/` 目录。
- 恢复 `static/css/dashboard.css` 到重构前状态。
- 所有变更均为前端静态文件，不涉及后端或数据库，回滚无副作用。

## Assumptions

- 后端 API 路由（`routes_dashboardapi.py`）不变，响应格式不变。
- `window.adminApi` 全局客户端保留供导航壳和非模块化代码使用。
- `static/js/common.js` 中的 `ThemeManager`、`showToast` 等全局工具保留。
- Chart.js 按需加载机制（`loadChartJS()`）保留在模板 `<head>` 中。
- 其他子页面（admin_config、admin_dedup、admin_crawler）不受影响。
- 本次不抽取公共组件到 `static/shared/`，各模块保持独立副本。
- 不引入构建工具（webpack/vite），保持原生 ES Module 直接加载。

## Out of Scope

- 公共组件抽取（`static/shared/`）— 后续独立计划。
- hotlist 页重构 — 当前已是独立 JS 文件，暂不动。
- 后端 API 变更。
- 引入前端框架（React/Vue/Svelte）。
- 引入构建工具链。
