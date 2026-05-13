import { $$ } from '../utils/dom.js';
import { animateValue } from '../utils/format.js';

function updateText(el, value, suffix = '') {
    if (!el) return;
    animateValue(el, 0, value, 1200, (num) => `${num.toLocaleString()}${suffix}`);
    if (suffix) {
        window.setTimeout(() => {
            el.innerHTML = `${Number(value || 0).toLocaleString()}<span>${suffix}</span>`;
        }, 1250);
    }
}

export function initHeroStatus() {
    // SSR 首屏已可用；这里保留给后续扩展。
}

export function renderHeroStats(stats) {
    const statEls = $$('.hero-stat');
    if (statEls.length < 3 || !stats) return;
    updateText(statEls[0].querySelector('.hero-stat-value'), stats.media_total || 0);
    updateText(statEls[1].querySelector('.hero-stat-value'), stats.weekly_additions || 0, '+');
    updateText(statEls[2].querySelector('.hero-stat-value'), stats.hotlist_count || 0);
}
