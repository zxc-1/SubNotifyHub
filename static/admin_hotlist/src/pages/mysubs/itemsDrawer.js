// pages/mysubs/itemsDrawer.js —— 单订阅"最近条目"抽屉
import { $ } from '../../utils/dom.js';
import { escapeHtml, escapeAttr } from '../../utils/escape.js';
import { ratingClass, ratingText, relativeTime } from '../../utils/format.js';
import { getListTitle } from '../../utils/listMeta.js';
import { state } from '../../store/state.js';
import { openDrawer } from '../../components/drawer.js';

export function open(listKey, chatId) {
    const snap = state.snapshots[listKey];
    const title = getListTitle(listKey, snap, state.builtins);
    state.drawer = { open: true, listKey, chatId, items: (snap && snap.last_items) || [] };
    const titleEl = $('#drawerTitle');
    if (titleEl) titleEl.textContent = title;
    const body = $('#drawerBody');
    if (body) body.innerHTML = renderBody(snap, state.drawer.items);
    openDrawer('itemsDrawer', { onClose: () => { state.drawer.open = false; } });
}

function renderBody(snap, items) {
    const meta = renderMeta(snap);
    if (!items || !items.length) {
        return `${meta}<div class="hl-drawer-empty">暂无最近条目</div>`;
    }
    return meta + items.map(renderItem).join('');
}

function renderMeta(snap) {
    if (!snap) return '';
    const ts = snap.last_success_ts ? relativeTime(snap.last_success_ts) : '从未';
    const err = snap.last_error_ts ? relativeTime(snap.last_error_ts) : '';
    const parts = [`成功 ${ts}`];
    if (err) parts.push(`错误 ${err}`);
    return `<div class="hl-drawer-meta">${escapeHtml(parts.join(' · '))}</div>`;
}

function renderItem(item) {
    const cover = item.cover
        ? `<img class="hl-item-cover" src="${escapeAttr(item.cover)}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'hl-item-cover'}))">`
        : `<div class="hl-item-cover"></div>`;
    const rating = Number(item.rating);
    const starSvg = '<svg class="icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';
    const ratingHtml = Number.isFinite(rating) && rating > 0
        ? `<span class="hl-item-rating ${ratingClass(rating)}">${starSvg} ${ratingText(rating)}</span>`
        : '';
    const year = item.year ? `<span>${escapeHtml(String(item.year))}</span>` : '';
    const rank = item.rank ? `<span>#${escapeHtml(String(item.rank))}</span>` : '';
    const link = item.url
        ? `<a class="hl-item-link" href="${escapeAttr(item.url)}" target="_blank" rel="noopener noreferrer">详情</a>`
        : '';
    return `<div class="hl-item">
        ${cover}
        <div class="hl-item-info">
            <div class="hl-item-title" title="${escapeAttr(item.title || '')}">${escapeHtml(item.title || '—')}</div>
            <div class="hl-item-meta">${rank}${year}${ratingHtml}</div>
        </div>
        ${link}
    </div>`;
}
