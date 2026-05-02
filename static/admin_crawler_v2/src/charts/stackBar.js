import { $ } from '../utils/dom.js';

export function renderStackBar(targetSel, daily, range = 'day') {
    const allMax = Math.max(...daily.map(d => d.sht + d.t66y + d.x1080x), 1);
    const N = daily.length;
    let labels;
    if (range === 'day') {
        labels = daily.map((_, i) => {
            if (i === N - 1) return '今';
            const ago = N - 1 - i;
            return ago % 2 === 0 ? `-${ago}d` : '';
        });
    } else if (range === 'week') {
        labels = daily.map((_, i) => (i === N - 1 ? '本周' : `W-${N - 1 - i}`));
    } else {
        const now = new Date();
        labels = daily.map((_, i) => {
            const m = new Date(now.getFullYear(), now.getMonth() - (N - 1 - i), 1);
            return `${m.getMonth() + 1}月`;
        });
    }
    const target = $(targetSel);
    target.innerHTML = daily.map((d, i) => {
        const pct = (v) => `${(v / allMax * 100).toFixed(1)}%`;
        const total = d.sht + d.t66y + d.x1080x;
        return `
            <div class="stack-col" data-day="${labels[i] || ''}" title="共 ${total} 条">
                <div class="stack-seg sht"    style="height:${pct(d.sht)}"></div>
                <div class="stack-seg t66y"   style="height:${pct(d.t66y)}"></div>
                <div class="stack-seg x1080x" style="height:${pct(d.x1080x)}"></div>
            </div>
        `;
    }).join('');
    target.style.gap = (range === 'day') ? '4px' : '8px';
}
