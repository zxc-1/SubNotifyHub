// components/posterStrip.js —— 订阅卡顶部的 3 张海报缩略 (snapshot.last_items)
import { escapeAttr } from '../utils/escape.js';

/**
 * @param {Array} items - snapshot.last_items[]; 只取前 3 个有 cover 的
 * @returns {string} HTML
 */
export function renderPosterStrip(items, { count = 3 } = {}) {
    const list = (items || []).filter(x => x && x.cover).slice(0, count);
    if (!list.length) return '';
    // onerror 用 closest('.sub-card-poster')，避免 it.url 存在时 parentNode 是 <a> 而不是
    // .sub-card-poster，导致 is-empty 永远加在 <a> 上、CSS 命中不到。
    const onerr = "var p=this.closest('.sub-card-poster');if(p)p.classList.add('is-empty');this.style.display='none';";
    const cells = list.map(it => {
        const href = it.url ? `<a href="${escapeAttr(it.url)}" target="_blank" rel="noopener noreferrer" tabindex="-1">` : '';
        const closeA = it.url ? '</a>' : '';
        return `<div class="sub-card-poster">${href}<img src="${escapeAttr(it.cover)}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="${onerr}">${closeA}</div>`;
    });
    while (cells.length < count) {
        cells.push('<div class="sub-card-poster-empty">—</div>');
    }
    return `<div class="sub-card-posters">${cells.join('')}</div>`;
}
