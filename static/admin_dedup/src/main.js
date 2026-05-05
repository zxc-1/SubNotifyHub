// main.js —— admin_dedup 应用入口
// 职责: 主题/同步条/⌘K/Tab 路由/快捷键/全局 KPI 联动

import { $, $$, on } from './utils/dom.js';
import { initTheme, getTheme, toggleTheme } from './components/theme.js';
import { initSyncStatus } from './components/syncStatus.js';
import { bindGlobalCloseHandlers } from './components/modal.js';
import { initDrawer } from './components/drawer.js';
import { initCmdPalette, registerCmd, open as openCmd } from './components/cmdPalette.js';
import { Icons } from './components/icons.js';
import { state } from './store/state.js';
import { initHeroStatus, update as updateHero } from './components/heroStatus.js';
import * as Duplicates from './pages/duplicates.js';
import * as Monitor from './pages/monitor.js';
import * as Settings from './pages/settings.js';

const TABS = {
    duplicates: { panel: '#page-duplicates', context: 'DEDUP', label: '重复清理' },
    monitor:    { panel: '#page-monitor',    context: 'MONITOR', label: '入库监控' },
    settings:   { panel: '#page-settings',   context: 'SETTINGS', label: '设置' },
};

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
            setTimeout(() => {
                if (el.classList.contains('is-leaving')) el.style.display = 'none';
            }, 220);
        }
    });
}

function switchTab(tab, { silent } = {}) {
    if (!TABS[tab]) tab = 'duplicates';
    if (state.tab === tab && !silent) return;
    state.tab = tab;
    $$('.tab-seg-btn').forEach(b => {
        const active = b.dataset.tab === tab;
        b.setAttribute('aria-selected', String(active));
    });
    showPanel(tab);
    setBrandContext(TABS[tab].context);
    if (tab === 'duplicates') Duplicates.init();
    else if (tab === 'monitor') Monitor.init();
    else if (tab === 'settings') Settings.init();
    try {
        const url = new URL(location.href);
        url.searchParams.set('tab', tab);
        history.replaceState(null, '', url);
    } catch {}
}

function setupTopbarBindings() {
    on($('#btnTheme'), 'click', () => {
        toggleTheme();
        renderThemeIcon();
    });
    on($('#cmdBar'), 'click', () => openCmd());
    on($('#btnSettings'), 'click', () => switchTab('settings'));

    $$('.tab-seg-btn').forEach(btn => {
        on(btn, 'click', () => switchTab(btn.dataset.tab));
        on(btn, 'keydown', (e) => {
            const tabs = ['duplicates', 'monitor', 'settings'];
            const idx = tabs.indexOf(state.tab);
            if (e.key === 'ArrowRight') { e.preventDefault(); switchTab(tabs[(idx + 1) % 3]); }
            else if (e.key === 'ArrowLeft') { e.preventDefault(); switchTab(tabs[(idx + 2) % 3]); }
        });
    });
}

function renderThemeIcon() {
    const el = $('#themeIcon');
    if (!el) return;
    el.innerHTML = getTheme() === 'dark' ? Icons.sun : Icons.moon;
}

function refreshActiveTab() {
    if (state.tab === 'monitor') return Monitor.refresh();
    if (state.tab === 'settings') return Settings.refresh();
    return Duplicates.refresh();
}

function setupGlobalShortcuts() {
    on(document, 'keydown', (e) => {
        // 不捕获输入态
        const tag = (e.target.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable) {
            // 唯一例外: ⌘K 已在 cmdPalette 内捕获
            return;
        }
        if (e.key === '1') { e.preventDefault(); switchTab('duplicates'); }
        else if (e.key === '2') { e.preventDefault(); switchTab('monitor'); }
        else if (e.key === '3') { e.preventDefault(); switchTab('settings'); }
        else if (e.key === 't' || e.key === 'T') { toggleTheme(); renderThemeIcon(); }
        else if (e.key === 's' || e.key === 'S') {
            e.preventDefault();
            Duplicates.startScan(state.scan.target || 'all');
        }
        else if (e.key === '/') {
            e.preventDefault();
            const focus = $('.dedup-filter-bar input, .dedup-filter-bar [tabindex]');
            if (focus && typeof focus.focus === 'function') focus.focus();
        }
    });
}

function registerCommands() {
    registerCmd({ id: 'tab.duplicates', section: '导航', label: '跳转: 重复清理', icon: 'layers', keywords: ['dedup', '重复'], run: () => switchTab('duplicates') });
    registerCmd({ id: 'tab.monitor',    section: '导航', label: '跳转: 入库监控', icon: 'activity', keywords: ['monitor'], run: () => switchTab('monitor') });
    registerCmd({ id: 'tab.settings',   section: '导航', label: '跳转: 设置',     icon: 'gear',     keywords: ['settings'], run: () => switchTab('settings') });

    registerCmd({ id: 'scan.115',  section: '操作', label: '开始扫描 · 115',  icon: 'cloud',  keywords: ['115', 'scan'], hint: 'S', run: () => Duplicates.startScan('115') });
    registerCmd({ id: 'scan.emby', section: '操作', label: '开始扫描 · Emby', icon: 'server', keywords: ['emby', 'scan'],          run: () => Duplicates.startScan('emby') });
    registerCmd({ id: 'scan.all',  section: '操作', label: '开始扫描 · 全部', icon: 'scan',   keywords: ['scan', 'all'],           run: () => Duplicates.startScan('all') });
    registerCmd({ id: 'refresh',   section: '操作', label: '刷新当前列表',   icon: 'refresh', keywords: ['reload'], run: () => refreshActiveTab() });
    registerCmd({ id: 'settings.refresh', section: '操作', label: '刷新设置面板', icon: 'refresh', keywords: ['settings', 'reload'], run: () => Settings.refresh() });
    registerCmd({ id: 'goto.pending',     section: '导航', label: '查看待确认队列', icon: 'alertTri', keywords: ['pending', '待确认'], run: () => switchTab('settings') });
    registerCmd({ id: 'goto.operations',  section: '导航', label: '查看操作日志 (撤销)', icon: 'undo', keywords: ['operations', 'undo', '撤销'], run: () => switchTab('settings') });
    registerCmd({ id: 'theme.toggle', section: '外观', label: '切换主题',     icon: 'moon',    keywords: ['theme', 'dark', 'light'], hint: 'T', run: () => { toggleTheme(); renderThemeIcon(); } });
}

function listenScrollShadow() {
    const apply = () => {
        document.body.classList.toggle('scrolled', window.scrollY > 8);
    };
    apply();
    on(window, 'scroll', apply, { passive: true });
}

function initialTabFromUrl() {
    try {
        const sp = new URLSearchParams(location.search);
        const t = sp.get('tab');
        if (t && TABS[t]) return t;
    } catch {}
    return 'duplicates';
}

function boot() {
    initTheme();
    renderThemeIcon();
    bindGlobalCloseHandlers();
    initDrawer();
    initCmdPalette();
    initSyncStatus({ onClick: refreshActiveTab });
    initHeroStatus({ onStartScan: (target) => Duplicates.startScan(target) });
    setupTopbarBindings();
    setupGlobalShortcuts();
    registerCommands();
    listenScrollShadow();

    // 主题图标随事件同步
    document.addEventListener('themechange', renderThemeIcon);
    // KPI 变化重绘 hero
    document.addEventListener('dedup:kpi-changed', () => updateHero());

    switchTab(initialTabFromUrl(), { silent: true });
    state.ready = true;
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
} else {
    boot();
}
