// components/confirmModal.js —— 包装通用确认 modal (复用模板内的 #confirmModal)
import { $ } from '../utils/dom.js';
import { openModal, closeModal } from './modal.js';

let _bound = false;
let _resolve = null;

function bindOnce() {
    if (_bound) return;
    _bound = true;
    const okBtn = $('#confirmOk');
    const cancelBtn = $('#confirmCancel');
    if (okBtn) okBtn.addEventListener('click', () => { closeModal('confirmModal'); if (_resolve) { _resolve(true); _resolve = null; } });
    if (cancelBtn) cancelBtn.addEventListener('click', () => { closeModal('confirmModal'); if (_resolve) { _resolve(false); _resolve = null; } });
    const overlay = $('#confirmModal');
    if (overlay) {
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) {
                if (_resolve) { _resolve(false); _resolve = null; }
            }
        });
    }
}

export function showConfirm({ title = '请确认', message = '', confirmText = '确认', cancelText = '取消', danger = true } = {}) {
    bindOnce();
    const titleEl = $('#confirmTitle');
    const msgEl = $('#confirmMsg');
    const okBtn = $('#confirmOk');
    const cancelBtn = $('#confirmCancel');
    if (titleEl) titleEl.textContent = title;
    if (msgEl) msgEl.textContent = message;
    if (okBtn) {
        okBtn.textContent = confirmText;
        okBtn.classList.toggle('btn-danger-ghost', !!danger);
        okBtn.classList.toggle('btn-primary', !danger);
    }
    if (cancelBtn) cancelBtn.textContent = cancelText;
    return new Promise((resolve) => {
        if (_resolve) _resolve(false);
        _resolve = resolve;
        openModal('confirmModal');
    });
}
