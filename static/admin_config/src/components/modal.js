// 直接复用 admin_crawler/src/components/modal.js 行为：data-close + 点击遮罩 + ESC + 移动端 swipe-down
import { $, $$, on } from '../utils/dom.js';

export function openModal(id) {
    const el = $('#' + id);
    if (!el) return;
    el.classList.add('open');
    document.body.classList.add('modal-open');
}

export function closeModal(id) {
    const el = $('#' + id);
    if (!el) return;
    const wasOpen = el.classList.contains('open');
    el.classList.remove('open');
    el.style.removeProperty('transform');
    if (!$$('.modal-overlay.open').length) {
        document.body.classList.remove('modal-open');
    }
    if (wasOpen) {
        document.dispatchEvent(new CustomEvent('modal:close', { detail: { id } }));
    }
}

/**
 * 受控 confirm，替代 window.confirm()，保持视觉一致性。
 * 用法：const ok = await confirmModal({ title, message, okText, danger: true });
 */
export function confirmModal({ title = '请确认', message = '', okText = '确认', cancelText = '取消', danger = false } = {}) {
    return new Promise((resolve) => {
        const overlay = $('#confirmModal');
        if (!overlay) {
            // 兜底：找不到 modal 元素时退回到原生 confirm（保持功能性）
            resolve(window.confirm(message || title));
            return;
        }
        const titleEl  = $('#confirmModalTitle');
        const msgEl    = $('#confirmModalMessage');
        const okBtn    = $('#confirmModalOk');
        const cancelBtn = $('#confirmModalCancel');
        if (titleEl)  titleEl.textContent  = title;
        if (msgEl)    msgEl.textContent    = message;
        if (okBtn)    okBtn.textContent    = okText;
        if (cancelBtn) cancelBtn.textContent = cancelText;
        if (okBtn) {
            okBtn.classList.toggle('btn-danger-ghost', !!danger);
            okBtn.classList.toggle('btn-primary', !danger);
        }

        const cleanup = (val) => {
            okBtn?.removeEventListener('click', onOk);
            cancelBtn?.removeEventListener('click', onCancel);
            overlay.removeEventListener('click', onOverlay);
            document.removeEventListener('keydown', onKey);
            closeModal('confirmModal');
            resolve(val);
        };
        const onOk     = () => cleanup(true);
        const onCancel = () => cleanup(false);
        const onOverlay = (e) => { if (e.target === overlay) cleanup(false); };
        const onKey    = (e) => {
            if (e.key === 'Escape') cleanup(false);
            if (e.key === 'Enter') { e.preventDefault(); cleanup(true); }
        };

        okBtn?.addEventListener('click', onOk);
        cancelBtn?.addEventListener('click', onCancel);
        overlay.addEventListener('click', onOverlay);
        document.addEventListener('keydown', onKey);

        openModal('confirmModal');
        // 把焦点移到取消按钮（更安全的默认）
        setTimeout(() => cancelBtn?.focus(), 50);
    });
}

export function bindGlobalCloseHandlers() {
    $$('[data-close]').forEach(b => on(b, 'click', () => closeModal(b.dataset.close)));
    $$('.modal-overlay').forEach(o => {
        on(o, 'click', (e) => {
            if (e.target === o) closeModal(o.id);
        });
        const inner = o.querySelector('.modal');
        if (!inner) return;
        let startY = 0, dy = 0, dragging = false;
        const onStart = (e) => {
            const t = e.touches ? e.touches[0] : e;
            startY = t.clientY; dy = 0; dragging = true;
        };
        const onMove = (e) => {
            if (!dragging) return;
            const t = e.touches ? e.touches[0] : e;
            dy = Math.max(0, t.clientY - startY);
            if (dy > 4) {
                inner.style.transform = `translateY(${dy}px)`;
                inner.style.transition = 'none';
            }
        };
        const onEnd = () => {
            if (!dragging) return;
            dragging = false;
            inner.style.transition = '';
            if (dy > 80) closeModal(o.id);
            else inner.style.transform = '';
        };
        on(inner, 'touchstart', onStart, { passive: true });
        on(inner, 'touchmove', onMove, { passive: true });
        on(inner, 'touchend', onEnd);
        on(inner, 'touchcancel', onEnd);
    });
    on(document, 'keydown', (e) => {
        if (e.key === 'Escape') {
            $$('.modal-overlay.open').forEach(o => closeModal(o.id));
        }
    });
}
