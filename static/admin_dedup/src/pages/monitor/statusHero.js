// pages/monitor/statusHero.js —— 监控状态条 (LIVE + 24h 计数 + range 切换 + 热力条)
import { $, on } from '../../utils/dom.js';
import { num, relativeTime } from '../../utils/format.js';
import { state } from '../../store/state.js';
import { Icons } from '../../components/icons.js';
import { createRangeSwitch } from '../../components/rangeSwitch.js';
import { renderEventStripe } from '../../charts/eventStripe.js';

let _onRangeChange = null;
let _ro = null;

export function renderStatusHero(containerSelector, { onRangeChange } = {}) {
    _onRangeChange = onRangeChange || null;
    const root = $(containerSelector);
    if (!root) return;
    root.classList.add('monitor-status-hero');
    root.innerHTML = `
        <div class="msh-row-top">
            <div class="msh-left">
                <div class="msh-live" id="msh-live" data-running="false">
                    <span class="live-dot"></span>
                    <span class="msh-live-text">未启用</span>
                </div>
                <div class="msh-stats">
                    <div class="msh-stat"><div class="label">范围内事件</div><div class="value" id="msh-count">--</div></div>
                    <div class="msh-stat"><div class="label">已自动处理</div><div class="value" id="msh-auto">--</div></div>
                    <div class="msh-stat"><div class="label">最近事件</div><div class="value" id="msh-recent">--</div></div>
                </div>
            </div>
            <div class="msh-right">
                <div class="msh-range" id="msh-range"></div>
            </div>
        </div>
        <div class="msh-stripe" id="msh-stripe"></div>
    `;

    createRangeSwitch($('#msh-range', root), {
        defaultValue: state.monitor.range || '24h',
        onChange: (v) => {
            state.monitor.range = v;
            if (typeof _onRangeChange === 'function') _onRangeChange(v);
        },
    });

    bindResize(root);
}

function bindResize(root) {
    if (_ro) _ro.disconnect();
    if (typeof ResizeObserver === 'undefined') return;
    _ro = new ResizeObserver(() => updateStripe());
    const stripe = $('#msh-stripe', root);
    if (stripe) _ro.observe(stripe);
}

export function updateStatusHero({ logs = [], config } = {}) {
    const live = $('#msh-live');
    const liveText = $('.msh-live-text', live);
    const count = $('#msh-count');
    const auto  = $('#msh-auto');
    const recent = $('#msh-recent');

    const enabled = !!(config && config.enabled);
    if (live) {
        live.dataset.running = String(enabled);
        if (liveText) liveText.textContent = enabled ? '监控运行中' : '未启用';
    }

    const total = logs.length;
    const autoCnt = logs.filter(l => l.action_taken && !['pending', 'manual'].includes(String(l.action_taken).toLowerCase())).length;
    const lastTs = logs.length ? Math.max(...logs.map(l => normTs(l.timestamp))) : 0;

    if (count)  count.textContent  = num(total);
    if (auto)   auto.textContent   = num(autoCnt);
    if (recent) recent.textContent = lastTs ? relativeTime(lastTs) : '--';

    updateStripe(logs);
}

function updateStripe(logs) {
    const el = $('#msh-stripe');
    if (!el) return;
    const data = logs && logs.length ? logs : (state.monitor.logs || []);
    const tss = data.map(l => normTs(l.timestamp)).filter(Boolean);
    renderEventStripe(el, tss, { range: state.monitor.range || '24h' });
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
