// Service Rail：左侧服务列表（点击切换 + 状态点 + dirty dot）
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { SERVICES, SECTIONS } from '../api/meta.js';
import { state } from '../store/state.js';

let onChangeFn = null;

export function renderRail(container) {
    if (!container) return;
    let lastSection = null;
    let html = '';
    for (const svc of SERVICES) {
        if (svc.section !== lastSection) {
            const label = (SECTIONS[svc.section] || {}).label || svc.section;
            html += `<hr class="rail-divider" data-label="${escapeHtml(label)}">`;
            lastSection = svc.section;
        }
        const meta = state.services[svc.id] || { status: 'idle' };
        html += renderCard(svc, meta);
    }
    container.innerHTML = html;
}

function renderCard(svc, svcState) {
    const active = state.activeService === svc.id ? ' active' : '';
    const label = svcState.status === 'ok'      ? `${svc.name} · 在线`
                : svcState.status === 'err'     ? `${svc.name} · 失败`
                : svcState.status === 'warn'    ? `${svc.name} · 注意`
                : svcState.status === 'loading' ? `${svc.name} · 检测中`
                : `${svc.name} · 未测试`;
    return `
        <button class="service-card${active}"
                data-service="${escapeHtml(svc.id)}"
                data-status="${escapeHtml(svcState.status || 'idle')}"
                role="tab"
                aria-selected="${state.activeService === svc.id ? 'true' : 'false'}"
                title="${escapeHtml(label)}">
            <span class="svc-icon">${svc.icon || ''}</span>
            <span class="svc-text">
                <span class="svc-name">${escapeHtml(svc.name)}</span>
                <span class="svc-meta">${escapeHtml(svc.subtitle || '')}</span>
            </span>
            <span class="svc-trail">
                <span class="svc-dirty-dot" aria-hidden="true"></span>
            </span>
        </button>
    `;
}

export function bindRail(container, { onChange } = {}) {
    if (!container) return;
    onChangeFn = onChange;
    on(container, 'click', (e) => {
        const btn = e.target.closest('.service-card');
        if (!btn) return;
        const id = btn.dataset.service;
        if (!id || id === state.activeService) return;
        if (typeof onChangeFn === 'function') onChangeFn(id);
    });
    // 键盘上下方向键切换（rail tablist）
    on(container, 'keydown', (e) => {
        if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
        const cards = $$('.service-card', container);
        const cur = cards.findIndex(c => c.dataset.service === state.activeService);
        if (cur < 0) return;
        e.preventDefault();
        const next = (cur + (e.key === 'ArrowDown' ? 1 : -1) + cards.length) % cards.length;
        const id = cards[next].dataset.service;
        if (typeof onChangeFn === 'function') onChangeFn(id);
        cards[next].focus();
    });
}

export function refreshRailStatus() {
    const cards = $$('.service-card');
    cards.forEach(card => {
        const id = card.dataset.service;
        const meta = state.services[id] || { status: 'idle' };
        card.dataset.status = meta.status || 'idle';
        const isActive = state.activeService === id;
        card.classList.toggle('active', isActive);
        card.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });
}

export function setRailDirty(dirtyServiceSet) {
    const cards = $$('.service-card');
    cards.forEach(card => {
        const id = card.dataset.service;
        card.classList.toggle('is-dirty', dirtyServiceSet.has(id));
    });
}
