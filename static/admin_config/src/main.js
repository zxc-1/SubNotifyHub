// admin_config 应用入口：路由 / 渲染 / 服务测试派发 / boot 编排。
//
// 数据层（load/save/discard/import/export/dirty UI/diff modal/兼容 globals）已搬到 boot/dataLayer.js
// 命令面板命令清单 已搬到 boot/commands.js
// 各服务面板的特有 action（show-qr-login 等）通过 page.mount(workspace) 自挂载。
//
// 本文件保留：
//   - PANELS 路由表（render / onTest / mount 钩子的源头）
//   - 工作区显隐切换（renderAllPanels / showPanel）
//   - 服务测试派发（runServiceTest / probeAllServices）
//   - 顶栏图标 / 滚动反馈 / URL 持久化
//   - boot()：把以上一切串成一个启动流程

import { $, $$, on } from './utils/dom.js';
import { initTheme, getTheme, toggleTheme } from './components/theme.js';
import { Icons } from './components/icons.js';
import { bindGlobalCloseHandlers, closeModal, confirmModal } from './components/modal.js';
import { toast } from './components/toast.js';
import { initSyncStatus } from './components/syncStatus.js';
import { initCmdPalette, toggle as toggleCmd } from './components/cmdPalette.js';
import { renderRail, bindRail, refreshRailStatus } from './components/serviceRail.js';
import { initDirtyDock } from './components/dirtyDock.js';
import { bindSecretActions } from './components/fieldSecret.js';
import { state } from './store/state.js';
import { SERVICES, getService } from './api/meta.js';
import { FIELD_REGISTRY } from './utils/fieldRegistry.js';
import { dirtyServices } from './utils/diff.js';

import {
    populateAllForms, bindAllFieldEvents,
    refreshDirtyUI, refreshHeroMetrics, refreshAllStatusPills,
    installCompatGlobals,
    loadConfig, saveConfig, discardChanges,
    importConfig, exportConfig, openDiffModal,
} from './boot/dataLayer.js';
import { buildCommands } from './boot/commands.js';

// 8 个 service panel 模块
import * as embyPage     from './pages/emby.js';
import * as tmdbPage     from './pages/tmdb.js';
import * as webhookPage  from './pages/webhook.js';
import * as notifierPage from './pages/notifier.js';
import * as telegramPage from './pages/telegram.js';
import * as cloud115Page from './pages/cloud115.js';
import * as forwardPage  from './pages/forward.js';
import * as hdhivePage   from './pages/hdhive.js';

const PANELS = {
    emby: embyPage,
    tmdb: tmdbPage,
    webhook: webhookPage,
    notifier: notifierPage,
    telegram: telegramPage,
    cloud115: cloud115Page,
    forward: forwardPage,
    hdhive: hdhivePage,
};

// ============================================================
// Workspace 渲染
// ============================================================

function renderAllPanels() {
    const ws = $('#workspace');
    if (!ws) return;
    let html = '';
    for (const svc of SERVICES) {
        const mod = PANELS[svc.id];
        if (!mod || typeof mod.render !== 'function') continue;
        html += mod.render();
    }
    ws.innerHTML = html;
    // 默认隐藏除 active 外的所有面板（用 hidden 属性，比 display 更清爽）
    $$('.svc-panel', ws).forEach(p => {
        p.hidden = (p.dataset.panel !== state.activeService);
    });
    // hdhive 账号 modal 需要在文档树里（hdhive_ui.js 通过 getElementById 引用）
    if (typeof hdhivePage.renderAccountModal === 'function' && !document.getElementById('hdhiveAccountModal')) {
        const wrap = document.createElement('div');
        wrap.innerHTML = hdhivePage.renderAccountModal();
        const modal = wrap.firstElementChild;
        if (modal) document.body.appendChild(modal);
    }
}

function showPanel(serviceId) {
    if (!serviceId || !PANELS[serviceId]) return;
    state.activeService = serviceId;
    const ws = $('#workspace');
    if (!ws) return;
    $$('.svc-panel', ws).forEach(p => {
        const isTarget = p.dataset.panel === serviceId;
        if (isTarget) {
            p.hidden = false;
            p.classList.remove('is-leaving');
            void p.offsetWidth;
            p.classList.add('is-entering');
            setTimeout(() => p.classList.remove('is-entering'), 240);
        } else if (!p.hidden) {
            p.classList.add('is-leaving');
            setTimeout(() => {
                if (p.classList.contains('is-leaving')) {
                    p.hidden = true;
                    p.classList.remove('is-leaving');
                }
            }, 220);
        }
    });
    refreshRailStatus();
    refreshHeroBrand();
    persistActiveService();
}

function refreshHeroBrand() {
    const ctx = $('#brandContext');
    if (!ctx) return;
    const svc = getService(state.activeService);
    if (svc) ctx.textContent = svc.name.toUpperCase();
}

// ============================================================
// 服务连接测试：单服务 + 全局并发
// ============================================================

// emby/telegram 的 onTest 都直接读 form 当前值，可豁免 dirty 提示；
// 其他 service 的 onTest 走后端读 settings，必须先保存才能验证新值。
const _DIRTY_AWARE_TESTS = new Set(['cloud115', 'forward', 'webhook', 'notifier']);

async function runServiceTest(serviceId) {
    const mod = PANELS[serviceId];
    if (!mod || typeof mod.onTest !== 'function') return;
    if (_DIRTY_AWARE_TESTS.has(serviceId)) {
        const dirty = dirtyServices(state.originalData, state.currentData);
        if (dirty.has(serviceId)) {
            toast('当前服务有未保存改动，将以已保存值测试', 'warning');
        }
    }
    state.services[serviceId] = { status: 'loading' };
    refreshAllStatusPills();
    refreshRailStatus();
    refreshHeroMetrics();
    try {
        const result = await mod.onTest();
        state.services[serviceId] = { ...result, ts: Date.now() };
    } catch (err) {
        state.services[serviceId] = { status: 'err', message: err.message };
    }
    refreshAllStatusPills();
    refreshRailStatus();
    refreshHeroMetrics();
}

async function probeAllServices() {
    const probes = SERVICES.filter(s => s.canTest && PANELS[s.id]?.onTest)
        .map(s => runServiceTest(s.id));
    await Promise.allSettled(probes);
}

// ============================================================
// 路由 / 持久化 active service（URL & localStorage）
// ============================================================

function readWantedService() {
    try {
        const params = new URLSearchParams(location.search || '');
        const tab = (params.get('tab') || params.get('page') || '').trim().toLowerCase();
        // 兼容老 hash：#telegram、#cloud115、#hdhive 等
        const hash = (location.hash || '').replace('#', '').trim().toLowerCase();
        // 兼容老 tab 名：'settings' 默认指向 emby（settings 组下第一个）
        const aliasMap = { settings: 'emby' };
        const candidate = aliasMap[hash] || hash || aliasMap[tab] || tab;
        if (candidate && PANELS[candidate]) return candidate;
        const saved = localStorage.getItem('snh_admin_config_service') || '';
        if (saved && PANELS[saved]) return saved;
    } catch {}
    return 'emby';
}

function persistActiveService() {
    try {
        localStorage.setItem('snh_admin_config_service', state.activeService);
        const url = new URL(location.href);
        url.searchParams.set('page', 'config');
        url.searchParams.set('tab', state.activeService);
        history.replaceState(null, '', `${url.pathname}?${url.searchParams.toString()}#${state.activeService}`);
    } catch {}
}

// ============================================================
// 顶栏图标（主题）+ 滚动反馈
// ============================================================

function syncThemeIcon() {
    const el = $('#themeIcon');
    if (!el) return;
    el.innerHTML = getTheme() === 'dark' ? Icons.sun : Icons.moon;
}

function bindScrollFeedback() {
    let ticking = false;
    const onScroll = () => {
        if (ticking) return;
        ticking = true;
        requestAnimationFrame(() => {
            document.body.classList.toggle('scrolled', window.scrollY > 8);
            ticking = false;
        });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
}

// ============================================================
// Workspace 委托：通用 test-* + 各 page mount 钩子
// ============================================================

function bindWorkspaceActions() {
    const ws = $('#workspace');
    if (!ws) return;
    // secret toggle/copy 绑在 body 上，覆盖 workspace + modal 内的 secret 字段
    bindSecretActions(document.body);
    // 通用 test-* action（每个 service 共用一个 runServiceTest 入口）
    on(ws, 'click', (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const a = btn.dataset.action;
        if (a === 'test-emby')          runServiceTest('emby');
        else if (a === 'test-cloud115') runServiceTest('cloud115');
        else if (a === 'test-mediahelp') runServiceTest('forward');
        else if (a === 'test-telegram') runServiceTest('telegram');
        else if (a === 'test-notifier') runServiceTest('notifier');
        else if (a === 'test-webhook')  runServiceTest('webhook');
        // hdhive_ui.js 已经监听 hdhive-* 的 click（它从 document 委托）；这里不重复绑定
    });
    // 各 page 自挂载特有 action（show-qr-login 等）
    for (const mod of Object.values(PANELS)) {
        if (typeof mod.mount === 'function') {
            try { mod.mount(ws); } catch (err) { console.warn('panel mount failed:', err); }
        }
    }
}

// ============================================================
// 命令面板：可搜索字段集
// ============================================================

function buildSearchableFields() {
    const out = [];
    for (const id of Object.keys(FIELD_REGISTRY)) {
        const meta = FIELD_REGISTRY[id];
        const svc = getService(meta.service);
        // 字段中文 label：从 DOM 上读最准确（panel 已渲染）
        const labelEl = document.querySelector(`label[for="${id}"]`);
        const label = labelEl ? (labelEl.textContent || '').replace(/\s+/g, ' ').trim() : meta.field;
        out.push({
            id,
            label: label || meta.field,
            service: meta.service,
            serviceName: svc ? svc.name : meta.service,
        });
    }
    return out;
}

// ============================================================
// Boot
// ============================================================

async function boot() {
    initTheme();
    syncThemeIcon();
    document.addEventListener('themechange', syncThemeIcon);

    // 渲染左侧 rail + 工作区面板
    renderRail($('#serviceRail'));
    bindRail($('#serviceRail'), { onChange: (id) => showPanel(id) });
    renderAllPanels();

    bindWorkspaceActions();
    bindGlobalCloseHandlers();
    bindScrollFeedback();

    installCompatGlobals();

    // ⌘K 命令面板
    initCmdPalette({
        commands: buildCommands({ showPanel, runServiceTest }),
        fields: buildSearchableFields,
    });

    // sync pill
    initSyncStatus({ onClick: loadConfig });

    // dirty dock
    initDirtyDock({
        onSave: saveConfig,
        onDiscard: async () => {
            const ok = await confirmModal({
                title: '放弃未保存的更改？',
                message: '所有当前服务的未保存改动都会被丢弃，且无法恢复。',
                okText: '放弃改动',
                cancelText: '取消',
                danger: true,
            });
            if (ok) discardChanges();
        },
        onDiff: openDiffModal,
    });

    // top bar 按钮
    on($('#btnTheme'),       'click', () => toggleTheme());
    on($('#btnImport'),      'click', importConfig);
    on($('#btnExport'),      'click', exportConfig);
    on($('#btnApplyChanges'),'click', saveConfig);

    // diff modal 内的"应用变更"按钮
    on($('#btnDiffApply'), 'click', () => { closeModal('diffModal'); saveConfig(); });

    // 字段直跳事件（命令面板 → 跳到对应 service 并 focus 字段）
    document.addEventListener('cmd:focus-field', (e) => {
        const { fieldId, service } = e.detail || {};
        if (!fieldId) return;
        if (service && service !== state.activeService) showPanel(service);
        setTimeout(() => {
            const el = document.getElementById(fieldId);
            if (!el) return;
            el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            el.focus({ preventScroll: true });
            el.classList.remove('is-flash');
            void el.offsetWidth;
            el.classList.add('is-flash');
        }, 280);
    });

    // toast 总线（fieldSecret 等组件用）
    document.addEventListener('toast:show', (e) => {
        const { msg, type } = e.detail || {};
        toast(String(msg || ''), type || 'info');
    });

    // 全局快捷键
    on(document, 'keydown', (e) => {
        if (e.key === 'Escape') return;
        const inForm = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);

        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
            e.preventDefault();
            toggleCmd();
            return;
        }
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
            e.preventDefault();
            saveConfig();
            return;
        }
        if (inForm) return;
        if (e.key.toLowerCase() === 't' && !e.metaKey && !e.ctrlKey) { toggleTheme(); return; }
    });

    // 加载数据 + 绑事件
    await loadConfig();
    bindAllFieldEvents();

    // 默认展示哪个 service
    const wanted = readWantedService();
    showPanel(wanted);

    refreshAllStatusPills();
    refreshHeroMetrics();

    // 后台并发探测各服务连接（不阻塞首屏，结果回写 status pill）
    setTimeout(probeAllServices, 200);

    // hub-saved-at 周期刷新（配合 relTime）
    setInterval(refreshHeroMetrics, 30 * 1000);
}

boot();
