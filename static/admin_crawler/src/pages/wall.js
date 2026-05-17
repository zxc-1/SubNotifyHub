// 海报墙页面：列表 + 过滤 + 分页 + 投递 + 详情 modal
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { fmtTime } from '../utils/format.js';
import { state } from '../store/state.js';
import * as Posters from '../api/posters.js';
import { toast } from '../components/toast.js';
import { openModal, closeModal } from '../components/modal.js';

// 行数：每页固定 5 行，pageSize = 列数 × 行数（自适应）
const ROWS_PER_PAGE = 5;

function getGridColCount() {
    const grid = $('#posterGrid');
    if (!grid) return 5;
    const tmpl = getComputedStyle(grid).gridTemplateColumns || '';
    const cols = tmpl.split(' ').filter(Boolean).length;
    return cols || 5;
}

function recomputePageSize() {
    const cols = getGridColCount();
    const next = Math.max(1, cols) * ROWS_PER_PAGE;
    if (next !== state.pageSize) {
        state.pageSize = next;
        return true; // 已变更
    }
    return false;
}

export async function init() {
    state.posters = await Posters.list();
    bindEvents();
    // 首次渲染前先按当前列数初始化 pageSize
    requestAnimationFrame(() => {
        recomputePageSize();
        render();
        observeGridResize();
    });
}

// 监听 grid 宽度变化（断点切换列数时自动重排）
function observeGridResize() {
    const grid = $('#posterGrid');
    if (!grid || !window.ResizeObserver) return;
    let lastCols = getGridColCount();
    const ro = new ResizeObserver(() => {
        const cols = getGridColCount();
        if (cols !== lastCols) {
            lastCols = cols;
            if (recomputePageSize()) {
                state.page = 1; // 列数变了，回到第一页避免越界
                render();
            }
        }
    });
    ro.observe(grid);
}

// ---------------- 渲染 ----------------
function applyFilters() {
    const q = ($('#searchInput').value || '').trim().toLowerCase();
    const { source, time, sort } = state.filters;

    let list = state.posters.slice();
    if (q) list = list.filter(p => p.title.toLowerCase().includes(q) || String(p.tid).includes(q));
    if (source) list = list.filter(p => p.source === source);
    const now = Date.now();
    if (time === '24h') list = list.filter(p => now - p.ts < 24 * 3600 * 1000);
    else if (time === '7d') list = list.filter(p => now - p.ts < 7 * 24 * 3600 * 1000);

    if (sort === 'oldest') list.sort((a, b) => a.ts - b.ts);
    else list.sort((a, b) => b.ts - a.ts);

    state.filteredCache = list;
    return list;
}

function renderMeta() {
    const all = state.posters || [];
    const now = Date.now();
    const new24h = all.filter(p => now - p.ts < 24 * 3600 * 1000).length;
    const delivered = all.filter(p => p.status === 'delivered').length;
    const setText = (id, v) => { const el = $(id); if (el) el.textContent = v; };
    setText('#wallNew24h',   new24h);
    setText('#wallDelivered', delivered);
    // 趋势：和 24-48h 前对比
    const new24to48 = all.filter(p => {
        const age = now - p.ts;
        return age >= 24 * 3600 * 1000 && age < 48 * 3600 * 1000;
    }).length;
    const deliveredBefore24h = all.filter(p => p.status === 'delivered' && now - p.ts >= 24 * 3600 * 1000).length;
    setTrend('#wallNew24hTrend', new24h - new24to48);
    setTrend('#wallDeliveredTrend', delivered - deliveredBefore24h);
    setTrend('#wallCountTrend', new24h);
}

// 通用：把数字注入 .meta-trend，根据正负切换 up/down/flat
function setTrend(sel, delta) {
    const el = $(sel);
    if (!el) return;
    if (!delta) { el.className = 'meta-trend flat'; el.textContent = ''; return; }
    el.className = `meta-trend ${delta > 0 ? 'up' : 'down'}`;
    el.textContent = `${Math.abs(delta)}`;
}

function canDeliverPoster(p) {
    return p && (p.status === 'new' || p.status === 'failed');
}

function deliverButtonTitle(p) {
    if (!p) return '一键投递';
    if (p.status === 'delivered') return '已投递';
    if (p.status === 'queued') return '投递中';
    if (p.status === 'failed') return '重新投递';
    return '一键投递（D）';
}

export function render() {
    const list = applyFilters();
    const total = list.length;
    const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
    if (state.page > totalPages) state.page = totalPages;

    $('#wallCount').textContent = total;
    renderMeta();

    const grid  = $('#posterGrid');
    const empty = $('#wallEmpty');
    if (!total) {
        grid.innerHTML = '';
        empty.style.display = '';
        $('#pager').innerHTML = '';
        return;
    }
    empty.style.display = 'none';

    const start = (state.page - 1) * state.pageSize;
    const pageItems = list.slice(start, start + state.pageSize);

    grid.innerHTML = pageItems.map(p => `
        <div class="poster-card" data-id="${p.id}" tabindex="0" role="button" aria-label="${escapeHtml(p.title)}（${p.source}）">
            <div class="skeleton-cover"></div>
            <img src="${p.cover}" alt="${escapeHtml(p.title)}" loading="lazy" decoding="async" onload="this.classList.add('loaded'); this.previousElementSibling.style.display='none';">
            ${p.status === 'new' ? '<span class="poster-badge new">新</span>' : ''}
            ${p.status === 'delivered' ? '<span class="poster-badge delivered">已投递</span>' : ''}
            ${p.status === 'queued' ? '<span class="poster-badge queued">投递中</span>' : ''}
            ${p.status === 'failed' ? '<span class="poster-badge failed" data-act="retry" title="点击重投">重投</span>' : ''}
            <button class="poster-quick" data-act="deliver" title="${deliverButtonTitle(p)}" aria-label="${deliverButtonTitle(p)}" ${canDeliverPoster(p) ? '' : 'disabled'}>
                <svg fill="none" stroke="currentColor" stroke-width="2.4" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/></svg>
            </button>
            <div class="poster-info-overlay">
                <div class="poster-title">${escapeHtml(p.title)}</div>
                <div class="poster-meta">
                    <span>${p.source}</span>
                    <span class="dot"></span>
                    <span>${p.section}</span>
                    <span class="dot"></span>
                    <span>${fmtTime(p.ts)}</span>
                </div>
            </div>
        </div>
    `).join('');

    renderPager(total, totalPages);
}

function renderPager(total, totalPages) {
    const cur = state.page;
    if (totalPages <= 1) {
        $('#pager').innerHTML = `<span class="pager-info">共 ${total} 条</span>`;
        return;
    }
    const pages = [];
    const push = (n) => pages.push(n);
    if (totalPages <= 7) {
        for (let i = 1; i <= totalPages; i++) push(i);
    } else {
        push(1);
        if (cur > 4) push('…');
        const lo = Math.max(2, cur - 1);
        const hi = Math.min(totalPages - 1, cur + 1);
        for (let i = lo; i <= hi; i++) push(i);
        if (cur < totalPages - 3) push('…');
        push(totalPages);
    }
    const html = [
        `<button class="pager-btn" data-page="prev" ${cur === 1 ? 'disabled' : ''}>‹</button>`,
        ...pages.map(n => n === '…'
            ? `<span class="pager-ellipsis">…</span>`
            : `<button class="pager-btn ${n === cur ? 'active' : ''}" data-page="${n}">${n}</button>`),
        `<button class="pager-btn" data-page="next" ${cur === totalPages ? 'disabled' : ''}>›</button>`,
        `<span class="pager-jump">跳到 <input type="number" min="1" max="${totalPages}" id="pagerJumpInput" placeholder="${cur}"> 页</span>`,
        `<span class="pager-info">共 ${total} 条 / ${totalPages} 页</span>`,
    ].join('');
    $('#pager').innerHTML = html;
}

// ---------------- 事件 ----------------
function bindEvents() {
    // Filter chips popover（仅作用于海报墙，避免影响任务页同名 chip）
    $$('#page-wall .filter-chip').forEach(chip => {
        // —— 初始化 a11y 属性
        chip.setAttribute('aria-haspopup', 'listbox');
        chip.setAttribute('aria-expanded', 'false');
        const items = chip.querySelectorAll('.popover-item');
        items.forEach((it, idx) => {
            it.setAttribute('role', 'option');
            it.setAttribute('tabindex', '-1');
            it.setAttribute('aria-selected', it.classList.contains('active') ? 'true' : 'false');
            it.dataset.idx = String(idx);
        });

        on(chip, 'click', (e) => {
            const item = e.target.closest('.popover-item');
            if (item) {
                const value = item.dataset.value;
                const filter = chip.dataset.filter;
                state.filters[filter] = value;
                state.page = 1;
                chip.querySelectorAll('.popover-item').forEach(i => {
                    const on = i === item;
                    i.classList.toggle('active', on);
                    i.setAttribute('aria-selected', on ? 'true' : 'false');
                });
                const labelMap = {
                    source: { '': '来源：全部' },
                    time:   { 'all': '时间：全部', '24h': '时间：24h', '7d': '时间：7天' },
                    sort:   { 'newest': '排序：最新', 'oldest': '排序：最旧' },
                };
                const labelText = (labelMap[filter] && labelMap[filter][value])
                    || `${({source:'来源',time:'时间',sort:'排序'})[filter]}：${value}`;
                chip.querySelector('[data-label]').textContent = labelText;
                chip.classList.toggle('has-value', filter === 'source' ? value !== '' : (filter === 'time' ? value !== 'all' : value !== 'newest'));
                chip.classList.remove('open');
                chip.setAttribute('aria-expanded', 'false');
                chip.focus();
                render();
                return;
            }
            const isOpen = chip.classList.contains('open');
            $$('#page-wall .filter-chip').forEach(c => {
                c.classList.remove('open');
                c.setAttribute('aria-expanded', 'false');
            });
            if (!isOpen) {
                chip.classList.add('open');
                chip.setAttribute('aria-expanded', 'true');
                const active = chip.querySelector('.popover-item.active') || chip.querySelector('.popover-item');
                active?.focus();
            }
            e.stopPropagation();
        });

        // —— 键盘导航：Enter/Space 打开，方向键移动，Esc 关闭
        on(chip, 'keydown', (e) => {
            const items = Array.from(chip.querySelectorAll('.popover-item'));
            const isOpen = chip.classList.contains('open');
            if (!isOpen && (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown')) {
                e.preventDefault();
                chip.click();
                return;
            }
            if (!isOpen) return;
            if (e.key === 'Escape') {
                e.preventDefault();
                chip.classList.remove('open');
                chip.setAttribute('aria-expanded', 'false');
                chip.focus();
            } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault();
                const cur = items.findIndex(i => i === document.activeElement);
                const next = e.key === 'ArrowDown'
                    ? (cur + 1) % items.length
                    : (cur - 1 + items.length) % items.length;
                items[next]?.focus();
            } else if (e.key === 'Home') {
                e.preventDefault(); items[0]?.focus();
            } else if (e.key === 'End') {
                e.preventDefault(); items[items.length - 1]?.focus();
            } else if (e.key === 'Enter' || e.key === ' ') {
                if (document.activeElement?.classList.contains('popover-item')) {
                    e.preventDefault();
                    document.activeElement.click();
                }
            }
        });
    });
    on(document, 'click', (e) => {
        if (!e.target.closest('.filter-chip')) {
            $$('#page-wall .filter-chip').forEach(c => {
                c.classList.remove('open');
                c.setAttribute('aria-expanded', 'false');
            });
        }
    });

    // Pager
    on($('#pager'), 'click', (e) => {
        const btn = e.target.closest('.pager-btn');
        if (!btn) return;
        const total = state.filteredCache.length;
        const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
        const v = btn.dataset.page;
        if (v === 'prev' && state.page > 1) state.page--;
        else if (v === 'next' && state.page < totalPages) state.page++;
        else if (/^\d+$/.test(v)) state.page = Number(v);
        else return;
        render();
        window.scrollTo({ top: $('.poster-grid').offsetTop - 80, behavior: 'smooth' });
    });
    on($('#pager'), 'keydown', (e) => {
        if (e.target.id === 'pagerJumpInput' && e.key === 'Enter') {
            const total = state.filteredCache.length;
            const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
            let n = Number(e.target.value);
            if (!isFinite(n) || n < 1) n = 1;
            if (n > totalPages) n = totalPages;
            state.page = n;
            render();
            window.scrollTo({ top: $('.poster-grid').offsetTop - 80, behavior: 'smooth' });
        }
    });

    // Poster card events
    on($('#posterGrid'), 'click', (e) => {
        const quickBtn = e.target.closest('[data-act="deliver"]');
        if (quickBtn) {
            e.stopPropagation();
            if (quickBtn.disabled) return;
            const id = Number(quickBtn.closest('.poster-card').dataset.id);
            doDeliver(id, quickBtn);
            return;
        }
        const retryBtn = e.target.closest('[data-act="retry"]');
        if (retryBtn) {
            e.stopPropagation();
            const id = Number(retryBtn.closest('.poster-card').dataset.id);
            doDeliver(id);
            return;
        }
        const card = e.target.closest('.poster-card');
        if (card) openPosterModal(Number(card.dataset.id));
    });

    on($('#searchInput'), 'input', () => { state.page = 1; render(); });
    on($('#btnRefresh'), 'click', async () => {
        state.posters = await Posters.refresh();
        state.page = 1;
        render();
        toast('已刷新', 'success');
    });

    // 海报卡键盘交互：Enter 打开详情，D 一键投递
    on($('#posterGrid'), 'keydown', (e) => {
        const card = e.target.closest('.poster-card');
        if (!card) return;
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            openPosterModal(Number(card.dataset.id));
        } else if (e.key.toLowerCase() === 'd') {
            e.preventDefault();
            const p = state.posters.find(x => x.id === Number(card.dataset.id));
            if (canDeliverPoster(p)) doDeliver(Number(card.dataset.id));
        }
    });
}

// 暴露给命令面板：通过 id 打开海报详情
export function openPosterById(id) { openPosterModal(Number(id)); }

// ---------------- 详情 modal + 投递 ----------------
function setModalLink(link) {
    const el = $('#modalLink');
    if (!el) return;
    const href = String(link || '').trim();
    if (href) {
        el.href = href;
        el.removeAttribute('aria-disabled');
        el.classList.remove('is-disabled');
        return;
    }
    el.removeAttribute('href');
    el.setAttribute('aria-disabled', 'true');
    el.classList.add('is-disabled');
}

async function openPosterModal(id) {
    const p = state.posters.find(x => x.id === id);
    if (!p) return;
    $('#modalImg').src = p.cover;
    $('#modalTitle').textContent = p.title;
    $('#modalDesc').textContent  = p.desc;
    $('#modalSource').textContent  = p.source;
    $('#modalSection').textContent = p.section;
    $('#modalTid').textContent  = p.tid;
    $('#modalTime').textContent = new Date(p.ts).toLocaleString();
    setModalLink(p.link);
    $('#modalTags').innerHTML = p.tags.map(t => `<span class="chip">${t}</span>`).join('');
    $('#modalDeliver').disabled = !canDeliverPoster(p);
    $('#modalDeliver').title = deliverButtonTitle(p);
    $('#modalDeliver').onclick = () => { doDeliver(id); closeModal('posterModal'); };

    const overlay = $('#posterModal');
    overlay.style.setProperty('--modal-bg', `url(${p.cover})`);
    overlay.classList.add('has-bg');
    openModal('posterModal');

    try {
        const detail = await Posters.detail(id);
        p.desc = detail.desc || '';
        p.tags = detail.tags || p.tags || [];
        p.link = detail.link || p.link;
        $('#modalDesc').textContent = p.desc || '暂无详情摘要';
        setModalLink(p.link);
        $('#modalTags').innerHTML = (p.tags || []).map(t => `<span class="chip">${t}</span>`).join('');
    } catch (err) {
        console.warn('[wall] 加载海报详情失败：', err);
        if (!$('#modalDesc').textContent) {
            $('#modalDesc').textContent = '详情加载失败';
        }
    }
}

async function doDeliver(id, quickBtnEl) {
    const p = state.posters.find(x => x.id === id);
    if (!p) return;
    if (quickBtnEl) quickBtnEl.classList.add('is-loading');
    toast(`正在投递「${p.title.slice(0, 18)}...」`, 'info');

    try {
        const res = await Posters.deliver(id);
        if (quickBtnEl) quickBtnEl.classList.remove('is-loading');
        p.status = res.queued ? 'queued' : p.status;
        render();
        const card = document.querySelector(`.poster-card[data-id="${id}"]`);
        if (card) {
            card.classList.add(res.queued ? 'pulse-success' : 'pulse-fail');
            setTimeout(() => card.classList.remove('pulse-success', 'pulse-fail'), res.queued ? 1100 : 700);
        }
        if (res.queued) {
            toast(`已加入 ${res.deliver_to || '默认'} 投递队列`, 'success');
        } else {
            toast('投递失败：任务未入队', 'error', () => doDeliver(id));
        }
    } catch (err) {
        if (quickBtnEl) quickBtnEl.classList.remove('is-loading');
        toast(`投递失败：${err.message}`, 'error', () => doDeliver(id));
    }
}
