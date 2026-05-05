// pages/monitor.js —— Tab2 容器: 状态条 + 配置卡 + 事件时间轴
import { $ } from '../utils/dom.js';
import { state } from '../store/state.js';
import { markLoading, markSynced, markError } from '../components/syncStatus.js';
import { toastError } from '../components/toast.js';
import { Icons } from '../components/icons.js';
import * as Monitor from '../api/monitor.js';
import { renderStatusHero, updateStatusHero } from './monitor/statusHero.js';
import { renderConfigForm, reload as reloadConfig } from './monitor/configForm.js';
import { renderEventTimeline, updateEventTimeline } from './monitor/eventTimeline.js';

let _initialized = false;

function ensureLayout() {
    const root = $('#page-monitor');
    if (!root) return;
    if (root.dataset.ready === '1') return;
    root.dataset.ready = '1';
    root.innerHTML = `
        <div class="monitor-status-hero" id="monitorStatusHero"></div>
        <div class="monitor-grid">
            <aside class="monitor-config" id="monitorConfig"></aside>
            <section class="dedup-card monitor-events">
                <div class="dedup-card-header">
                    <div class="dedup-card-title">${Icons.activity} <span>事件时间轴</span></div>
                    <div class="dedup-card-actions">
                        <button class="btn btn-ghost btn-sm" id="monitorRefresh">${Icons.refresh} 刷新</button>
                    </div>
                </div>
                <div class="dedup-card-body" style="padding:0">
                    <div class="monitor-timeline" id="monitorTimeline"></div>
                </div>
            </section>
        </div>
    `;

    renderStatusHero('#monitorStatusHero', { onRangeChange: () => updateUi() });
    renderConfigForm('#monitorConfig');
    renderEventTimeline('#monitorTimeline', { onAfterAction: () => loadLogs() });

    const refreshBtn = $('#monitorRefresh');
    if (refreshBtn) refreshBtn.addEventListener('click', () => loadLogs());
}

async function loadLogs() {
    markLoading();
    try {
        const data = await Monitor.listLogs({ limit: 200 });
        markSynced();
        const logs = (data && data.logs) || [];
        state.monitor.logs = logs;
        if (logs.length) {
            const lastTs = Math.max(...logs.map(l => normTs(l.timestamp)).filter(Boolean));
            state.monitor.lastEventAt = lastTs;
        }
        updateUi();
    } catch (err) {
        markError(err.code);
        toastError(`加载监控日志失败: ${err.message}`);
    }
}

function updateUi() {
    const logs = state.monitor.logs || [];
    const range = state.monitor.range || '24h';
    const rangeFiltered = filterByRange(logs, range);
    updateStatusHero({ logs: rangeFiltered, config: state.monitor.config });
    updateEventTimeline(logs);
}

function filterByRange(logs, range) {
    const now = Date.now();
    const span = range === '7d' ? 7 * 86400_000
              : range === '30d' ? 30 * 86400_000
              : 86400_000;
    const start = now - span;
    return logs.filter(l => {
        const t = normTs(l.timestamp);
        return t >= start && t <= now;
    });
}

function normTs(ts) {
    if (!ts) return 0;
    if (typeof ts === 'string') {
        const t = Date.parse(ts);
        return Number.isFinite(t) ? t : 0;
    }
    const n = Number(ts);
    if (!Number.isFinite(n)) return 0;
    return n < 1e12 ? n * 1000 : n;
}

export async function init() {
    ensureLayout();
    if (_initialized) {
        // 已初始化, 仅刷新
        loadLogs();
        return;
    }
    _initialized = true;
    document.addEventListener('dedup:monitor-config-changed', () => updateUi());
    await reloadConfig();
    await loadLogs();
}

export function refresh() {
    loadLogs();
}
