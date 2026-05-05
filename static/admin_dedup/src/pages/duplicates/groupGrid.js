// pages/duplicates/groupGrid.js —— 重复组卡片网格 + 分页 + 海报懒加载
import { $, $$, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { bytes, num } from '../../utils/format.js';
import { state } from '../../store/state.js';
import { Icons } from '../../components/icons.js';
import { getThumbnailUrl } from '../../api/files.js';

const ROOT_ID = 'groupGridRoot';
let _onOpenGroup = null;
let _onPageChange = null;
let _ioObserver = null;
let _thumbCache = new Map();

function ensureObserver() {
    if (_ioObserver || typeof IntersectionObserver === 'undefined') return;
    _ioObserver = new IntersectionObserver((entries) => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            const img = entry.target;
            const fileId = img.getAttribute('data-file-id');
            const taskId = img.getAttribute('data-task-id') || null;
            _ioObserver.unobserve(img);
            if (!fileId) continue;
            // 加载失败兜底: 隐藏 img, 让 .placeholder 露出, 避免卡片中央留黑块
            img.onerror = () => { img.style.display = 'none'; };
            const cacheKey = `${fileId}:${taskId || ''}`;
            const cached = _thumbCache.get(cacheKey);
            if (cached) { img.src = cached; img.classList.add('loaded'); continue; }
            getThumbnailUrl(fileId, taskId).then((data) => {
                const url = data && (data.url || data.thumbnail_url);
                if (url) {
                    _thumbCache.set(cacheKey, url);
                    img.src = url;
                    img.classList.add('loaded');
                }
            }).catch(() => {/* ignore */});
        }
    }, { rootMargin: '200px' });
}

function placeholderInitial(title) {
    const t = String(title || '').trim();
    if (!t) return '?';
    return t.slice(0, 2);
}

function renderCard(g) {
    const title = g.media_title || '(未命名)';
    const recommended = g.recommended_file_id ? 'recommended' : '';
    const fileCount = g.file_count || 0;
    const recl = bytes(g.reclaimable_size);
    const total = bytes(g.total_size);
    const matchTag = g.match_type === 'exact' ? `<span class="chip success">完全相同</span>` :
                     g.match_type === 'media_id' ? `<span class="chip info">同一作品</span>` :
                     `<span class="chip">相似</span>`;
    return `
        <article class="dedup-group-card ${recommended}" data-group-id="${escapeHtml(g.group_id)}" tabindex="0" role="button" aria-label="${escapeHtml(title)} · ${fileCount} 个文件">
            <div class="dedup-group-poster">
                <span class="placeholder">${escapeHtml(placeholderInitial(title))}</span>
                <img alt="" data-file-id="${escapeHtml(g.recommended_file_id || '')}" data-task-id="${escapeHtml(state.scan.jobId || '')}" loading="lazy" />
                <div class="dedup-group-badge">${fileCount} 文件</div>
                <div class="dedup-group-tag-strip">${matchTag}</div>
            </div>
            <div class="dedup-group-info">
                <div class="dedup-group-title" title="${escapeHtml(title)}">${escapeHtml(title)}</div>
                <div class="dedup-group-meta">
                    <span>${total}</span>
                    <span class="release">+${recl}</span>
                </div>
            </div>
        </article>
    `;
}

function bindCardEvents(rootEl) {
    on(rootEl, 'click', (e) => {
        const card = e.target.closest('.dedup-group-card');
        if (!card) return;
        const gid = card.getAttribute('data-group-id');
        if (gid && typeof _onOpenGroup === 'function') _onOpenGroup(gid);
    });
    on(rootEl, 'keydown', (e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        const card = e.target.closest('.dedup-group-card');
        if (!card) return;
        e.preventDefault();
        const gid = card.getAttribute('data-group-id');
        if (gid && typeof _onOpenGroup === 'function') _onOpenGroup(gid);
    });
}

function bindThumbs(rootEl) {
    ensureObserver();
    if (!_ioObserver) return;
    $$('.dedup-group-poster img', rootEl).forEach(img => {
        if (img.getAttribute('data-file-id')) _ioObserver.observe(img);
    });
}

export function initGroupGrid(rootSelector, { onOpenGroup, onPageChange } = {}) {
    const root = $(rootSelector);
    if (!root) return;
    root.id = root.id || ROOT_ID;
    root.classList.add('dedup-group-grid');
    _onOpenGroup = onOpenGroup;
    _onPageChange = onPageChange;
    bindCardEvents(root);
}

export function renderGroupGrid({ items, total, page, pageSize, density } = {}) {
    const root = $('.dedup-group-grid');
    if (!root) return;
    root.classList.toggle('density-compact', density === 'compact');
    root.classList.toggle('density-card', density !== 'compact');

    if (!items || items.length === 0) {
        root.innerHTML = `
            <div class="empty-state" style="grid-column:1/-1">
                <div>${Icons.search}</div>
                <h3>没有发现重复</h3>
                <p>试试扩大扫描范围, 或检查筛选条件</p>
            </div>`;
        renderPager({ total: 0, page: 1, pageSize: pageSize || 20 });
        return;
    }
    root.innerHTML = items.map(renderCard).join('');
    bindThumbs(root);
    renderPager({ total, page, pageSize });
}

function renderPager({ total = 0, page = 1, pageSize = 20 }) {
    let pager = $('#groupGridPager');
    if (!pager) {
        pager = document.createElement('div');
        pager.id = 'groupGridPager';
        pager.className = 'dedup-pager';
        const grid = $('.dedup-group-grid');
        if (grid && grid.parentNode) grid.parentNode.insertBefore(pager, grid.nextSibling);
    }
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    if (total === 0) { pager.innerHTML = ''; return; }
    pager.innerHTML = `
        <button class="btn btn-secondary btn-sm" data-act="prev" ${page <= 1 ? 'disabled' : ''}>上一页</button>
        <span class="pager-info">${page} / ${totalPages} · 共 ${num(total)}</span>
        <button class="btn btn-secondary btn-sm" data-act="next" ${page >= totalPages ? 'disabled' : ''}>下一页</button>
    `;
    pager.onclick = (e) => {
        const act = e.target.closest('[data-act]')?.getAttribute('data-act');
        if (!act || typeof _onPageChange !== 'function') return;
        if (act === 'prev' && page > 1) _onPageChange(page - 1);
        else if (act === 'next' && page < totalPages) _onPageChange(page + 1);
    };
}

export function setLoading(loading) {
    const root = $('.dedup-group-grid');
    if (!root) return;
    root.classList.toggle('is-loading', !!loading);
}
