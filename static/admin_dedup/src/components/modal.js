// components/modal.js —— modal-overlay 通用控制 (栈式 Esc, 点遮罩关闭)
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';

const _stack = [];
const _closeHandlers = new WeakMap();

export function setModalCloseHandler(id, handler) {
    const el = typeof id === 'string' ? $('#' + id) : id;
    if (!el) return;
    if (typeof handler === 'function') _closeHandlers.set(el, handler);
    else _closeHandlers.delete(el);
}

export function openModal(id) {
    const el = typeof id === 'string' ? $('#' + id) : id;
    if (!el) return;
    el.classList.add('open');
    document.body.classList.add('modal-open');
    if (!_stack.includes(el)) _stack.push(el);
    // focus trap: 把焦点移到 modal 内首个可聚焦元素
    requestAnimationFrame(() => {
        const focusable = el.querySelector('input, select, textarea, button, [href], [tabindex]:not([tabindex="-1"])');
        if (focusable) focusable.focus();
    });
}

export function closeModal(id) {
    const el = typeof id === 'string' ? $('#' + id) : id;
    if (!el) return;
    el.classList.remove('open');
    el.style.removeProperty('transform');
    const idx = _stack.indexOf(el);
    if (idx >= 0) _stack.splice(idx, 1);
    const drawerOpen = document.querySelector('.dedup-drawer.open');
    if (!$$('.modal-overlay.open').length && !drawerOpen) {
        document.body.classList.remove('modal-open');
    }
    const handler = _closeHandlers.get(el);
    if (handler) handler();
}

export function topModal() {
    return _stack[_stack.length - 1] || null;
}

export function bindGlobalCloseHandlers() {
    // [data-close="id"] 触发关闭
    on(document, 'click', (e) => {
        const closer = e.target.closest('[data-close]');
        if (closer) {
            const target = closer.getAttribute('data-close');
            if (target) closeModal(target);
        }
    });
    // 点击 overlay 自身 (而非内层 .modal/.cmd-panel) 关闭
    $$('.modal-overlay').forEach(o => {
        on(o, 'click', (e) => {
            if (e.target === o) closeModal(o.id);
        });
    });
    // Esc: 栈顶优先, 命令面板优先于 modal 优先于 drawer (drawer 自己也监听)
    on(document, 'keydown', (e) => {
        if (e.key !== 'Escape') return;
        const top = topModal();
        if (top) {
            closeModal(top);
            e.stopPropagation();
            e.stopImmediatePropagation();
        }
    });
}

/** 创建一个最小确认 modal (P2 之后会被业务模块包装), 仅用于演示与兜底 */
export function confirmModal({ title, bodyText, bodyHtml, confirmText = '确定', cancelText = '取消', danger = false }) {
    return new Promise((resolve) => {
        const id = 'modal-confirm-' + Date.now();
        const overlay = document.createElement('div');
        const bodyContent = bodyHtml != null ? bodyHtml : escapeHtml(bodyText || '');
        overlay.id = id;
        overlay.className = 'modal-overlay';
        overlay.innerHTML = `
            <div class="modal modal-md" role="dialog" aria-modal="true">
                <div class="modal-header">
                    <h3>${escapeHtml(title || '确认')}</h3>
                    <button class="modal-close" data-close="${id}" aria-label="关闭">×</button>
                </div>
                <div class="modal-body">${bodyContent}</div>
                <div class="modal-footer">
                    <button class="btn btn-secondary" data-act="cancel">${escapeHtml(cancelText)}</button>
                    <button class="btn ${danger ? 'btn-danger' : 'btn-primary'}" data-act="confirm">${escapeHtml(confirmText)}</button>
                </div>
            </div>`;
        document.body.appendChild(overlay);
        on(overlay, 'click', (e) => {
            const act = e.target.closest('[data-act]')?.getAttribute('data-act');
            if (act === 'confirm') { closeModal(id); overlay.remove(); resolve(true); }
            else if (act === 'cancel') { closeModal(id); overlay.remove(); resolve(false); }
            else if (e.target === overlay) { closeModal(id); overlay.remove(); resolve(false); }
        });
        openModal(id);
    });
}
