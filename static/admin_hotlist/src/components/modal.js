// components/modal.js —— modal-overlay 通用控制 (栈式 Esc, 点遮罩关闭, focus trap, 焦点恢复)
import { $, $$, on } from '../utils/dom.js';

const _stack = [];
const _closeHandlers = new WeakMap();
const _triggerFocus = new WeakMap();

const FOCUSABLE = [
    'a[href]',
    'button:not([disabled])',
    'input:not([disabled]):not([type="hidden"])',
    'select:not([disabled])',
    'textarea:not([disabled])',
    '[tabindex]:not([tabindex="-1"])',
].join(',');

function focusableIn(root) {
    return Array.from(root.querySelectorAll(FOCUSABLE)).filter(el => {
        if (el.hasAttribute('hidden')) return false;
        if (el.getAttribute('aria-hidden') === 'true') return false;
        const cs = el.offsetParent !== null || el.getClientRects().length > 0;
        return cs;
    });
}

export function setModalCloseHandler(id, handler) {
    const el = typeof id === 'string' ? $('#' + id) : id;
    if (!el) return;
    if (typeof handler === 'function') _closeHandlers.set(el, handler);
    else _closeHandlers.delete(el);
}

export function openModal(id) {
    const el = typeof id === 'string' ? $('#' + id) : id;
    if (!el) return;
    // 记录触发元素（按下 Esc / 点击关闭后焦点回来）
    const active = document.activeElement;
    if (active && active !== document.body && el !== active && !el.contains(active)) {
        _triggerFocus.set(el, active);
    }
    el.classList.add('open');
    document.body.classList.add('modal-open');
    if (!_stack.includes(el)) _stack.push(el);
    requestAnimationFrame(() => {
        const items = focusableIn(el);
        const target = items.find(n => !n.hasAttribute('data-close')) || items[0];
        if (target) target.focus();
    });
}

export function closeModal(id) {
    const el = typeof id === 'string' ? $('#' + id) : id;
    if (!el) return;
    el.classList.remove('open');
    const idx = _stack.indexOf(el);
    if (idx >= 0) _stack.splice(idx, 1);
    const drawerOpen = document.querySelector('.hl-drawer.open');
    if (!$$('.modal-overlay.open').length && !drawerOpen) {
        document.body.classList.remove('modal-open');
    }
    const handler = _closeHandlers.get(el);
    if (handler) try { handler(); } catch (e) { console.error(e); }
    // 恢复触发元素焦点
    const trigger = _triggerFocus.get(el);
    _triggerFocus.delete(el);
    if (trigger && typeof trigger.focus === 'function' && document.contains(trigger)) {
        try { trigger.focus(); } catch {}
    }
}

export function topModal() {
    return _stack[_stack.length - 1] || null;
}

export function bindGlobalCloseHandlers() {
    on(document, 'click', (e) => {
        const closer = e.target.closest('[data-close]');
        if (closer) {
            const target = closer.getAttribute('data-close');
            if (target) closeModal(target);
        }
    });
    $$('.modal-overlay').forEach(o => {
        on(o, 'click', (e) => {
            if (e.target === o) closeModal(o.id);
        });
    });
    on(document, 'keydown', (e) => {
        if (e.key === 'Escape') {
            const top = topModal();
            if (top) {
                closeModal(top);
                e.stopPropagation();
                e.stopImmediatePropagation();
            }
            return;
        }
        // Focus trap：Tab / Shift+Tab 在 top modal 内循环
        if (e.key !== 'Tab') return;
        const top = topModal();
        if (!top) return;
        const items = focusableIn(top);
        if (!items.length) {
            e.preventDefault();
            return;
        }
        const first = items[0];
        const last = items[items.length - 1];
        const active = document.activeElement;
        const inside = top.contains(active);
        if (!inside) {
            e.preventDefault();
            (e.shiftKey ? last : first).focus();
            return;
        }
        if (!e.shiftKey && active === last) {
            e.preventDefault();
            first.focus();
        } else if (e.shiftKey && active === first) {
            e.preventDefault();
            last.focus();
        }
    });
}
