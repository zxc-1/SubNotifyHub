import { $ } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';

// data: [{ name, value }, ...]，已按需排序好
export function renderHorizontalBars(targetSel, data) {
    const total = data.reduce((a, b) => a + b.value, 0);
    const max   = Math.max(1, ...data.map(s => s.value));
    $(targetSel).innerHTML = data.map((s, i) => {
        const w = (s.value / max * 100).toFixed(1);
        const pct = total > 0 ? Math.round(s.value / total * 100) : 0;
        const cls = i === 0 ? 'top1' : (s.value === 0 ? 'dim' : '');
        return `
            <div class="sb-row ${cls}">
                <span class="sb-name" title="${escapeHtml(s.name)}">${escapeHtml(s.name)}</span>
                <span class="sb-bar"><span class="sb-fill" style="width:${w}%"></span></span>
                <span class="sb-val">${s.value.toLocaleString()}</span>
                <span class="sb-pct">${pct}%</span>
            </div>
        `;
    }).join('');
}
