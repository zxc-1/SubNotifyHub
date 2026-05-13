import { $, on } from './utils/dom.js';
import { bindGlobalCloseHandlers } from './components/modal.js';
import { initTheme, getTheme, toggleTheme, initAccentCycle } from './components/theme.js';
import { Icons } from './components/icons.js';
import { initCmdPalette, open as openCmd, toggle as toggleCmd } from './components/cmdPalette.js';
import { initSyncStatus, markSynced, markLoading, setLastSyncTimestamp } from './components/syncStatus.js';
import { toast } from './components/toast.js';
import { state } from './store/state.js';
import { clearCache, getCacheTimestamp } from './api/client.js';
import * as Overview from './pages/overview.js';
import * as Recent from './pages/recent.js';
import * as PosterWall from './pages/posterWall.js';

function syncThemeIcon() {
    const el = $('#themeIcon');
    if (!el) return;
    el.innerHTML = getTheme() === 'dark' ? Icons.sun : Icons.moon;
}

function bindScrollFeedback() {
    let ticking = false;
    window.addEventListener('scroll', () => {
        if (ticking) return;
        ticking = true;
        requestAnimationFrame(() => {
            const y = window.scrollY;
            document.body.classList.toggle('scrolled', y > 8);
            document.body.classList.toggle('header-compact', y > 120);
            ticking = false;
        });
    }, { passive: true });
}

async function globalRefresh() {
    markLoading();
    clearCache();
    try {
        await Promise.all([Overview.refresh({ forceRefresh: true }), Recent.refresh({ forceRefresh: true }), PosterWall.refresh({ forceRefresh: true })]);
        const ts = getCacheTimestamp('stats') || Date.now();
        setLastSyncTimestamp(ts);
        markSynced(ts);
        toast('数据已刷新', 'success');
    } catch (err) {
        console.error(err);
        toast(`刷新失败：${err.message}`, 'error');
    }
}

async function boot() {
    initTheme();
    initAccentCycle();
    syncThemeIcon();
    document.addEventListener('themechange', syncThemeIcon);
    bindGlobalCloseHandlers();
    bindScrollFeedback();

    on($('#btnTheme'), 'click', () => toggleTheme());

    initCmdPalette({
        commands: [
            { label: '刷新数据', icon: Icons.checkCircle, shortcut: 'R', keywords: ['refresh', 'reload', '刷新'], action: globalRefresh },
            { label: '切换主题', icon: Icons.sun, shortcut: 'T', keywords: ['theme', 'dark', 'light', '主题'], action: toggleTheme },
            { label: '跳到最近入库', icon: Icons.clock, shortcut: '/', keywords: ['recent', 'poster', '最近'], action: () => document.getElementById('recentSection')?.scrollIntoView({ behavior: 'smooth', block: 'start' }) },
        ],
        posters: () => state.recent.map((item, index) => ({
            id: String(item.id ?? item.tmdb_id ?? item.detail_url ?? item.adult_detail_url ?? item.display_title ?? item.text ?? index),
            title: item.display_title || item.text || '未知',
            source: item.media_type || 'media',
            tid: item.tmdb_id || item.id || '',
        })),
    });

    initSyncStatus({ onClick: globalRefresh, initialTimestamp: getCacheTimestamp('stats') || Date.now() });

    document.addEventListener('cmd:open-poster', (event) => {
        const posterId = event?.detail?.id;
        if (Recent.openPosterById?.(posterId)) return;
        document.getElementById('recentSection')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        toast('未找到对应海报详情', 'info');
    });

    on(document, 'keydown', (e) => {
        const activeTag = document.activeElement?.tagName || '';
        const inForm = /INPUT|TEXTAREA|SELECT/.test(activeTag);
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
            e.preventDefault();
            toggleCmd();
            return;
        }
        if (!inForm && e.key === '/') {
            e.preventDefault();
            openCmd();
            return;
        }
        if (inForm) return;
        if (e.key.toLowerCase() === 't') toggleTheme();
        if (e.key.toLowerCase() === 'r') globalRefresh();
    });

    await Promise.all([Overview.init(), Recent.init(), PosterWall.init()]);
    document.documentElement.classList.add('is-ready');
    const ts = getCacheTimestamp('stats') || Date.now();
    setLastSyncTimestamp(ts);
    markSynced(ts);
}

boot().catch((error) => {
    console.error(error);
    toast(`Dashboard 初始化失败：${error.message}`, 'error');
});
