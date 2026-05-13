import { fetchRecent } from '../api/recent.js';
import { escapeHtml } from '../utils/escape.js';
import { state } from '../store/state.js';

function posterIdentity(item, fallback = '') {
    return String(item?.id ?? item?.tmdb_id ?? item?.detail_url ?? item?.adult_detail_url ?? item?.display_title ?? item?.text ?? fallback);
}

function bindOpenWindow(root) {
    if (!root) return;
    root.querySelectorAll('.poster-card[data-url]').forEach((card) => {
        if (card.dataset.bound === 'true') return;
        card.dataset.bound = 'true';
        card.addEventListener('click', () => {
            const url = card.dataset.url;
            if (url) window.open(url, card.dataset.target || '_blank', 'noopener');
        });
    });
}

function render(items) {
    const grid = document.querySelector('.poster-grid');
    if (!grid) return;
    state.recent = Array.isArray(items) ? items.slice(0, 12) : [];
    if (!state.recent.length) {
        grid.innerHTML = `
            <div class="empty-state" style="grid-column: 1/-1; text-align: center; padding: 40px;">
                <div style="color: var(--text-muted); font-size: 14px;">暂无入库记录</div>
            </div>
        `;
        return;
    }
    grid.innerHTML = state.recent.map((item) => {
        const posterUrl = item.web_cover_url || item.poster_url || item.cover_url || 'https://image.tmdb.org/t/p/w342/placeholder.jpg';
        const title = escapeHtml(item.display_title || item.text || '未知');
        const meta = escapeHtml(item.display_meta_line || '');
        const detailUrl = item.detail_url || item.adult_detail_url || '';
        const escapedDetailUrl = escapeHtml(detailUrl);
        const mediaType = String(item.media_type || '').toLowerCase();
        const tag = mediaType === 'movie' ? '电影' : (mediaType === 'series' || mediaType === 'episode' ? '剧集' : '');
        const posterId = escapeHtml(posterIdentity(item));
        return `
            <div class="poster-card" data-poster-id="${posterId}" ${detailUrl ? `data-url="${escapedDetailUrl}" data-target="_blank"` : ''}>
                <div class="poster-thumb" style="background-image: url('${posterUrl}')"></div>
                <div class="poster-info">
                    <div class="poster-name">${item.is_adult ? '<span class="adult-badge" aria-label="成人内容">18+</span>' : ''}${title}</div>
                    <div class="poster-meta">${meta}</div>
                    <div class="poster-tags">${tag ? `<span class="poster-tag">${tag}</span>` : ''}</div>
                </div>
            </div>
        `;
    }).join('');
    bindOpenWindow(grid);
}

export async function init() {
    bindOpenWindow(document.querySelector('.poster-grid'));
    return refresh();
}

export async function refresh(opts = {}) {
    const result = await fetchRecent(12, opts);
    render(result?.data?.items || []);
    return result;
}

export function openPosterById(posterId) {
    const targetId = String(posterId || '').trim();
    if (!targetId) return false;

    const item = state.recent.find((entry, index) => posterIdentity(entry, String(index)) === targetId);
    const url = item?.detail_url || item?.adult_detail_url || '';
    if (url) {
        window.open(url, '_blank', 'noopener');
        return true;
    }

    const card = Array.from(document.querySelectorAll('.poster-card[data-poster-id]'))
        .find((node) => node.dataset.posterId === targetId);
    if (card instanceof HTMLElement) {
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        card.click();
        return true;
    }
    return false;
}
