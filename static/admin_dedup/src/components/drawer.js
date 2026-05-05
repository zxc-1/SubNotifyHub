// components/drawer.js —— 右侧抽屉 (520px), focus trap + Esc 关闭 + 点 backdrop 关
import { $, on } from '../utils/dom.js';

let _opened = null;
let _backdrop = null;
let _lastFocus = null;
let _onClose = null;

function ensureBackdrop() {
    if (_backdrop) return _backdrop;
    _backdrop = document.createElement('div');
    _backdrop.className = 'dedup-drawer-backdrop';
    _backdrop.addEventListener('click', () => closeDrawer());
    document.body.appendChild(_backdrop);
    return _backdrop;
}

export function openDrawer(elOrId, { onClose } = {}) {
    const el = typeof elOrId === 'string' ? $('#' + elOrId) : elOrId;
    if (!el) return;
    if (_opened === el) return;
    if (_opened) closeDrawer();
    _opened = el;
    _onClose = onClose || null;
    _lastFocus = document.activeElement;
    el.classList.add('open');
    el.setAttribute('aria-hidden', 'false');
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    ensureBackdrop().classList.add('open');
    document.body.classList.add('modal-open');
    requestAnimationFrame(() => {
        const focusable = el.querySelector('input, select, textarea, button, [href], [tabindex]:not([tabindex="-1"])');
        if (focusable) focusable.focus();
    });
}

export function closeDrawer() {
    if (!_opened) return;
    const el = _opened;
    el.classList.remove('open');
    el.setAttribute('aria-hidden', 'true');
    if (_backdrop) _backdrop.classList.remove('open');
    document.body.classList.remove('modal-open');
    _opened = null;
    if (typeof _onClose === 'function') {
        try { _onClose(); } catch (e) { console.error(e); }
    }
    _onClose = null;
    if (_lastFocus && typeof _lastFocus.focus === 'function') {
        try { _lastFocus.focus(); } catch {}
    }
    _lastFocus = null;
}

export function isDrawerOpen() {
    return !!_opened;
}

export function initDrawer() {
    on(document, 'keydown', (e) => {
        if (e.key === 'Escape' && _opened) {
            // 不与命令面板/modal 抢: 仅当前没有 .modal-overlay.open 时才关闭抽屉
            const anyModal = document.querySelector('.modal-overlay.open');
            if (!anyModal) {
                closeDrawer();
                e.stopPropagation();
            }
        }
    });
}
