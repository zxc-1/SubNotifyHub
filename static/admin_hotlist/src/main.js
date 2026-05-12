// main.js —— admin_hotlist 应用入口
// 职责: 主题 / 同步条 / ⌘K / Tab 路由 / 快捷键 / Hero KPI / 数据加载

import { $, $$, on } from './utils/dom.js';
import { initTheme, getTheme, toggleTheme } from './components/theme.js';
import { Icons } from './components/icons.js';
import { toast } from './components/toast.js';
import { bindGlobalCloseHandlers } from './components/modal.js';
import { initDrawer, closeDrawer } from './components/drawer.js';
import { initCmdPalette, registerCmd, unregisterCmd, open as openCmd } from './components/cmdPalette.js';
import { initSyncStatus, markSynced, markLoading, markError } from './components/syncStatus.js';
import { initHeroStatus, update as updateHero } from './components/heroStatus.js';
import { state } from './store/state.js';
import { getListTitle } from './utils/listMeta.js';
import * as SubsAPI from './api/subscriptions.js';
import * as MySubs from './pages/mysubs.js';
import * as Builtins from './pages/builtins.js';
import * as Defaults from './pages/defaults.js';

const TABS = {
    mysubs:   { panel: '#page-mysubs',   context: 'MY-SUBS',  label: '我的订阅' },
    builtins: { panel: '#page-builtins', context: 'DISCOVER', label: '发现榜单' },
    defaults: { panel: '#page-defaults', context: 'DEFAULTS', label: '默认规则' },
};

// ============ Tab 路由 ============
function setBrandContext(text) {
    const el = $('#brandContext');
    if (!el) return;
    if (el.textContent === text) return;
    el.classList.remove('is-flipping');
    void el.offsetWidth;
    el.classList.add('is-flipping');
    setTimeout(() => { el.textContent = text; }, 110);
}

function showPanel(tab) {
    Object.entries(TABS).forEach(([key, def]) => {
        const el = $(def.panel);
        if (!el) return;
        if (key === tab) {
            el.style.display = '';
            el.classList.remove('is-leaving');
            void el.offsetWidth;
            el.classList.add('is-entering');
            setTimeout(() => el.classList.remove('is-entering'), 240);
        } else {
            el.classList.add('is-leaving');
            setTimeout(() => { if (el.classList.contains('is-leaving')) el.style.display = 'none'; }, 220);
        }
    });
}

function switchTab(tab, { silent } = {}) {
    if (!TABS[tab]) tab = 'mysubs';
    if (state.tab === tab && !silent) return;
    const prevTab = state.tab;
    state.tab = tab;
    $$('.tab-seg-btn').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
    showPanel(tab);
    setBrandContext(TABS[tab].context);
    closeDrawer();
    if (tab === 'mysubs') MySubs.render();
    else if (tab === 'builtins') Builtins.render();
    else if (tab === 'defaults') Defaults.render();
    try {
        const url = new URL(location.href);
        url.searchParams.set('tab', tab);
        // silent=true 仅写当前 URL 不入栈（首次 boot 用）；用户切换时 push 进历史，
        // 这样浏览器 Back 能回到上一个 tab；同 tab 重复点击在前面已 return，不会污染历史。
        if (silent || prevTab === tab) {
            history.replaceState(null, '', url);
        } else {
            history.pushState({ tab }, '', url);
        }
    } catch {}
}

// ============ 数据加载 ============
async function loadData() {
    markLoading();
    if (!state.ready) showSkeletons();
    const data = await SubsAPI.fetchList();
    if (data.ok) {
        state.subs = data.subs;
        state.builtins = data.builtins;
        state.snapshots = data.snapshots;
        state.ignoreCounts = data.ignore_counts;
        state.defaultRules = data.default_rules || state.defaultRules;
        state.prefChatId = Number(data.pref_chat_id ?? 0) || 0;
        // dirty 状态: defaultRules 变化时同步 original (未编辑过的情况)
        if (!state.dirty.active) {
            state.dirty.original = JSON.parse(JSON.stringify(state.defaultRules || {}));
            state.dirty.current = JSON.parse(JSON.stringify(state.defaultRules || {}));
            state.dirty.initialized = true;
        }
        markSynced();
        updateHero();
        MySubs.render();
        Builtins.render();
        Defaults.render();
        registerBackfillCmds();
        if (data.detail) toast(data.detail, 'warning');
    } else {
        markError();
        toast(data.detail || '加载失败', 'error', { actionFn: () => loadData() });
    }
}

// ============ 主题图标 ============
function renderThemeIcon() {
    const el = $('#themeIcon');
    if (!el) return;
    el.innerHTML = getTheme() === 'dark' ? Icons.sun : Icons.moon;
}

// ============ 加载骨架 (Quick Reference §3 progressive-loading) ============
// 仅在首次 boot (state.ready=false) 时调用；此时 silent switchTab 可能已渲染
// 空状态占位，所以这里无条件覆盖三大区域，让骨架屏总能露出。
function showSkeletons() {
    const subsGrid = $('#subsGrid');
    if (subsGrid) {
        subsGrid.innerHTML = Array.from({ length: 4 }, () =>
            '<article class="sub-card is-skeleton" aria-hidden="true" style="min-height:200px"></article>'
        ).join('');
    }
    const bGrid = $('#builtinsGrid');
    if (bGrid) {
        bGrid.innerHTML = Array.from({ length: 6 }, () =>
            '<article class="builtin-card is-skeleton" aria-hidden="true" style="min-height:140px"></article>'
        ).join('');
    }
    const dWs = $('#defaultsWorkspace');
    if (dWs) {
        dWs.innerHTML = '<div class="defaults-main is-skeleton" aria-hidden="true" style="min-height:260px"></div>';
    }
}

// ============ 命令注册 (8 条) ============
function registerCommands() {
    registerCmd({ id: 'tab.mysubs',   section: '导航', icon: 'bookmark', label: '跳转: 我的订阅', keywords: ['mysubs', '订阅', '我的'], hint: '1', run: () => switchTab('mysubs') });
    registerCmd({ id: 'tab.builtins', section: '导航', icon: 'fire',     label: '跳转: 发现榜单', keywords: ['builtins', '发现', '内置'], hint: '2', run: () => switchTab('builtins') });
    registerCmd({ id: 'tab.defaults', section: '导航', icon: 'settings', label: '跳转: 默认规则', keywords: ['defaults', '规则'], hint: '3', run: () => switchTab('defaults') });
    registerCmd({ id: 'subs.add',     section: '操作', icon: 'plus',     label: '添加订阅',       keywords: ['add', '新增'], hint: 'N', run: () => { switchTab('builtins'); $('#btnAddSub')?.click(); } });
    registerCmd({ id: 'subs.refresh', section: '操作', icon: 'refresh',  label: '刷新数据',       keywords: ['refresh', '刷新'], run: () => loadData() });
    registerCmd({ id: 'subs.backfill-all', section: '操作', icon: 'refresh', label: '补抓全部订阅', keywords: ['backfill', '补抓', 'all', '全部'], run: () => backfillAll() });
    registerCmd({ id: 'theme.toggle', section: '外观', icon: 'moon',     label: '切换主题',       keywords: ['theme', 'dark', 'light'], hint: 'T', run: () => { toggleTheme(); renderThemeIcon(); } });
    registerCmd({ id: 'help.search',  section: '帮助', icon: 'search',   label: '聚焦筛选搜索',   keywords: ['search', '搜索'], hint: '/', run: () => focusFilterSearch() });
}

// 为每个订阅动态注册一条"补抓 <key>"命令 (计划 §6.1)
const _backfillCmdIds = new Set();
function registerBackfillCmds() {
    for (const id of _backfillCmdIds) unregisterCmd(id);
    _backfillCmdIds.clear();
    for (const sub of state.subs) {
        const id = `subs.backfill:${sub.chat_id}:${sub.list_key}`;
        const title = getListTitle(sub.list_key, state.snapshots[sub.list_key], state.builtins);
        registerCmd({
            id,
            section: '补抓',
            icon: 'refresh',
            label: `补抓: ${title}`,
            keywords: ['backfill', '补抓', sub.list_key, title],
            run: () => backfillOne(sub.chat_id, sub.list_key, title),
        });
        _backfillCmdIds.add(id);
    }
}

async function backfillOne(chatId, listKey, title) {
    toast(`正在补抓「${title}」`, 'info');
    const r = await SubsAPI.backfillNext(chatId, listKey);
    if (r.ok) {
        toast(`已触发: ${title}`, 'success');
        await loadData();
    } else {
        toast(`补抓失败: ${r.detail || ''}`, 'error');
    }
}

async function backfillAll() {
    if (!state.subs.length) { toast('没有订阅可补抓', 'info'); return; }
    toast(`正在补抓 ${state.subs.length} 个订阅`, 'info');
    let okCount = 0;
    for (const sub of state.subs) {
        const r = await SubsAPI.backfillNext(sub.chat_id, sub.list_key);
        if (r.ok) okCount += 1;
    }
    toast(`补抓完成 (${okCount}/${state.subs.length})`, okCount === state.subs.length ? 'success' : 'warning');
    await loadData();
}

function focusFilterSearch() {
    if (state.tab !== 'mysubs') switchTab('mysubs');
    setTimeout(() => $('#mysubsSearch')?.focus(), 80);
}

// ============ 全局快捷键 ============
function setupGlobalShortcuts() {
    on(document, 'keydown', (e) => {
        const tag = (e.target.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable) return;
        if (e.metaKey || e.ctrlKey || e.altKey) return; // 让 ⌘K 等组合键交给 cmdPalette
        if (e.key === '1')      { e.preventDefault(); switchTab('mysubs'); }
        else if (e.key === '2') { e.preventDefault(); switchTab('builtins'); }
        else if (e.key === '3') { e.preventDefault(); switchTab('defaults'); }
        else if (e.key === 't' || e.key === 'T') { e.preventDefault(); toggleTheme(); renderThemeIcon(); }
        else if (e.key === 'n' || e.key === 'N') { e.preventDefault(); $('#btnAddSub')?.click(); }
        else if (e.key === '/') { e.preventDefault(); focusFilterSearch(); }
    });
}

// ============ 滚动阴影 ============
function listenScrollShadow() {
    const apply = () => document.body.classList.toggle('scrolled', window.scrollY > 8);
    apply();
    on(window, 'scroll', apply, { passive: true });
}

// ============ 初始 tab ============
function initialTabFromUrl() {
    try {
        const sp = new URLSearchParams(location.search);
        const t = sp.get('tab');
        if (t && TABS[t]) return t;
    } catch {}
    return 'mysubs';
}

// ============ Boot ============
function boot() {
    initTheme();
    renderThemeIcon();
    bindGlobalCloseHandlers();
    initDrawer();
    initCmdPalette();
    initSyncStatus({ onClick: loadData });
    initHeroStatus({ onRangeChange: () => updateHero() });

    // 各 page 初始化
    MySubs.init({ switchTab, reload: loadData });
    Builtins.init({ reload: loadData });
    Defaults.init({ reload: loadData });

    registerCommands();
    setupGlobalShortcuts();
    listenScrollShadow();

    // Tab 切换按钮
    $$('.tab-seg-btn').forEach(btn => {
        on(btn, 'click', () => switchTab(btn.dataset.tab));
        on(btn, 'keydown', (e) => {
            const tabs = ['mysubs', 'builtins', 'defaults'];
            const idx = tabs.indexOf(state.tab);
            if (e.key === 'ArrowRight') { e.preventDefault(); switchTab(tabs[(idx + 1) % 3]); }
            else if (e.key === 'ArrowLeft') { e.preventDefault(); switchTab(tabs[(idx + 2) % 3]); }
        });
    });

    // 主题图标随事件同步
    document.addEventListener('themechange', renderThemeIcon);

    // 浏览器 Back/Forward —— 同步 tab 状态而不再写历史
    on(window, 'popstate', (e) => {
        const tab = (e.state && TABS[e.state.tab]) ? e.state.tab : initialTabFromUrl();
        switchTab(tab, { silent: true });
    });

    // 初始 tab + 数据
    switchTab(initialTabFromUrl(), { silent: true });
    loadData();
    state.ready = true;
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
} else {
    boot();
}
