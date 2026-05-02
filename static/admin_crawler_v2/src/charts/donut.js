import { $ } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';

// 当 BFF 返回 [{name,value}] 不带 color 时，用这套循环上色（与 mock/stats.js 一致）
const COLORS = [
    '#ff6b35', '#ffba08', '#f59e0b', '#a855f7',
    '#3b82f6', '#22c55e', '#ec4899', '#06b6d4',
];
const colorAt = (s, i) => s.color || COLORS[i % COLORS.length];

// SVG 圆弧路径辅助
function polar(cx, cy, r, deg) {
    const a = (deg - 90) * Math.PI / 180;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}
function arcPath(cx, cy, r, startDeg, endDeg) {
    const [sx, sy] = polar(cx, cy, r, startDeg);
    const [ex, ey] = polar(cx, cy, r, endDeg);
    const large = endDeg - startDeg > 180 ? 1 : 0;
    return `M${sx.toFixed(2)} ${sy.toFixed(2)} A${r} ${r} 0 ${large} 1 ${ex.toFixed(2)} ${ey.toFixed(2)}`;
}

/**
 * 渲染甜甜圈图
 * @param {string} targetSel  外层容器选择器（必须为空 div）
 * @param {Array}  data       [{ name, value, color? }, ...]  color 可缺省，按 COLORS 循环上色
 * @param {Object} opts       { centerLabel?: '总条数' }
 */
export function renderDonut(targetSel, data, opts = {}) {
    const target = $(targetSel);
    if (!target) return;
    const { centerLabel = '总条数' } = opts;
    const total = data.reduce((a, b) => a + b.value, 0);
    const cx = 90, cy = 90, R = 70, W = 18;

    let cum = 0;
    const segs = data.map((s, i) => {
        const c = colorAt(s, i);
        const deg = (s.value / Math.max(1, total)) * 360;
        const path = deg > 0.4 ? arcPath(cx, cy, R, cum, cum + deg - 0.4) : '';
        cum += deg;
        return path
            ? `<path d="${path}" stroke="${c}" stroke-width="${W}" fill="none" stroke-linecap="butt" data-idx="${i}"><title>${escapeHtml(s.name)}: ${s.value.toLocaleString()}</title></path>`
            : '';
    }).join('');

    const legend = data.map((s, i) => {
        const c = colorAt(s, i);
        const pct = total > 0 ? Math.round(s.value / total * 100) : 0;
        return `
        <div class="dl-item" data-idx="${i}" title="${escapeHtml(s.name)}: ${s.value.toLocaleString()} (${pct}%)">
            <span class="dl-dot" style="background:${c};color:${c}"></span>
            <span class="dl-name">${escapeHtml(s.name)}</span>
            <span class="dl-track"><span class="dl-fill" style="width:${pct}%;background:${c}"></span></span>
            <span class="dl-val">${s.value.toLocaleString()}</span>
            <span class="dl-pct">${pct}%</span>
        </div>
    `;
    }).join('');

    target.classList.remove('donut-as-bars');
    target.innerHTML = `
        <div class="donut-center">
            <svg class="donut-svg" viewBox="0 0 180 180" role="img" aria-label="${escapeHtml(centerLabel)}图表">
                <circle cx="${cx}" cy="${cy}" r="${R}" stroke="rgba(255,255,255,0.04)" stroke-width="${W}" fill="none"/>
                ${segs}
            </svg>
            <div class="center-num">
                <div class="num">${total.toLocaleString()}</div>
                <div class="lbl">${escapeHtml(centerLabel)}</div>
            </div>
        </div>
        <div class="donut-legend">${legend}</div>
    `;

    // 联动：hover 路径高亮对应 legend；hover legend 高亮路径
    const setActive = (idx) => {
        target.querySelectorAll('.dl-item').forEach(el => {
            el.classList.toggle('is-active', String(el.dataset.idx) === String(idx));
        });
        target.querySelectorAll('.donut-svg path[data-idx]').forEach(el => {
            el.style.strokeWidth = String(el.dataset.idx) === String(idx) ? '22' : W;
        });
    };
    target.querySelectorAll('.dl-item').forEach(el => {
        el.addEventListener('mouseenter', () => setActive(el.dataset.idx));
    });
    target.querySelectorAll('.donut-svg path[data-idx]').forEach(el => {
        el.addEventListener('mouseenter', () => setActive(el.dataset.idx));
    });
    target.addEventListener('mouseleave', () => setActive(-1));
}
