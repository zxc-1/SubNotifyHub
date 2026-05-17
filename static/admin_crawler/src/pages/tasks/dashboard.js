import { $ } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { state } from '../../store/state.js';
import * as TaskDash from '../../api/taskDash.js';
import * as Stats from '../../api/stats.js';
import { renderHorizontalBars } from '../../charts/horizontalBars.js';
import { renderAreaChart } from '../../charts/areaChart.js';
import { renderRhythm, startNowRunningSim } from '../../components/heroStatus.js';

function taskStatus(task) {
    if (!task) return '';
    return String(task.healthStatus || task.runStatus || '').toLowerCase();
}

export async function refreshDashboard() {
    const data = await TaskDash.getDash(state.dash.range);
    state.dash.data = data;
    renderRhythm(data.rhythm, state.dash.range);
    startNowRunningSim(data.live_run ? [data.live_run] : []);
    renderChartView();
    updateStackSub();
    renderHealthSummary();
}

export function renderChartView() {
    const data = state.dash.data || { sections: [], daily: [] };
    const isSections = state.dash.view === 'sections';
    const sectionBars = $('#sectionBars');
    const areaChart = $('#areaChart');
    const legend = $('#stackLegend');
    if (sectionBars) sectionBars.style.display = isSections ? '' : 'none';
    if (areaChart) areaChart.style.display = isSections ? 'none' : '';
    if (legend) legend.style.display = isSections ? 'none' : '';
    if (isSections) {
        renderHorizontalBars('#sectionBars', data.sections);
    } else {
        renderAreaChart('#areaChart', data.daily, state.dash.range);
    }
}

export function updateStackSub() {
    const sub = $('#stackSub');
    if (!sub) return;
    const rangeLabel = { day: '近 14 天', week: '近 8 周', month: '近 6 月' }[state.dash.range];
    sub.textContent = state.dash.view === 'sections'
        ? `${rangeLabel}各来源板块累计贡献`
        : `${rangeLabel}各来源堆叠贡献`;
}

export function renderHealthSummary() {
    const tasks = state.tasks || [];
    const ok = tasks.filter((task) => {
        const status = taskStatus(task);
        const hasSharedStatus = Boolean(task.healthStatus || task.runStatus);
        return task.enabled && (['success', 'ready'].includes(status) || (!hasSharedStatus && task.lastOk));
    }).length;
    const warn = tasks.filter((task) => {
        const status = taskStatus(task);
        return task.enabled && status === 'running';
    }).length;
    const err = tasks.filter((task) => {
        const status = taskStatus(task);
        return task.enabled && status === 'failed';
    }).length;
    const idle = tasks.filter((task) => {
        const status = taskStatus(task);
        return !task.enabled || status === 'idle';
    }).length;
    const total = tasks.length || 1;
    const mount = $('#healthSummary');
    if (!mount) return;

    const segments = [
        { value: ok, color: '#22c55e' },
        { value: warn, color: '#f59e0b' },
        { value: err, color: '#ef4444' },
        { value: idle, color: 'rgba(255,255,255,0.18)' },
    ].filter((segment) => segment.value > 0);

    const cx = 39;
    const cy = 39;
    const radius = 28;
    const width = 8;
    let cumulative = 0;
    const paths = segments.map((segment) => {
        const degrees = (segment.value / total) * 360;
        const path = arcPath(cx, cy, radius, cumulative, cumulative + Math.max(0.5, degrees - 0.6));
        cumulative += degrees;
        return `<path d="${path}" stroke="${segment.color}" stroke-width="${width}" fill="none"/>`;
    }).join('');

    mount.innerHTML = `
        <div class="health-mini-donut">
            <svg viewBox="0 0 78 78" role="img" aria-label="任务健康分布">
                <circle cx="${cx}" cy="${cy}" r="${radius}" stroke="rgba(255,255,255,0.05)" stroke-width="${width}" fill="none"/>
                ${paths}
            </svg>
            <div class="health-mini-center">
                <div class="num">${ok}/${tasks.length}</div>
                <div class="lbl">健康</div>
            </div>
        </div>
        <div class="health-counts">
            <div class="hc-item ok"><b>${ok}</b> 健康</div>
            <div class="hc-item err"><b>${err}</b> 失败</div>
            <div class="hc-item idle"><b>${idle}</b> 未启用</div>
            <div class="hc-item warn"><b>${warn}</b> 告警</div>
        </div>
    `;
}

export async function refreshDbStock() {
    const mount = $('#dbStockMini');
    if (!mount) return;

    const data = await Stats.getSectionStock(state.dash.dbSource);
    const max = Math.max(1, ...data.map((item) => item.value));
    const total = data.reduce((sum, item) => sum + item.value, 0);
    mount.innerHTML = data.map((item) => {
        const pct = total > 0 ? Math.round(item.value / total * 100) : 0;
        const width = Math.round((item.value / max) * 100);
        return `
            <div class="dsm-row" title="${escapeHtml(item.name)}: ${item.value.toLocaleString()} (${pct}%)">
                <span class="dsm-name">${escapeHtml(item.name)}</span>
                <span class="dsm-track"><span class="dsm-fill" style="width:${width}%;background:${item.color}"></span></span>
                <span class="dsm-val">${item.value.toLocaleString()}<small>${pct}%</small></span>
            </div>
        `;
    }).join('');
}

function polar(cx, cy, radius, degrees) {
    const angle = (degrees - 90) * Math.PI / 180;
    return [cx + radius * Math.cos(angle), cy + radius * Math.sin(angle)];
}

function arcPath(cx, cy, radius, startDeg, endDeg) {
    const [sx, sy] = polar(cx, cy, radius, startDeg);
    const [ex, ey] = polar(cx, cy, radius, endDeg);
    const large = endDeg - startDeg > 180 ? 1 : 0;
    return `M${sx.toFixed(2)} ${sy.toFixed(2)} A${radius} ${radius} 0 ${large} 1 ${ex.toFixed(2)} ${ey.toFixed(2)}`;
}
