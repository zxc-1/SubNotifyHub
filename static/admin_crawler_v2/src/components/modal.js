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
    el.classList.remove('open', 'has-bg');
    el.style.removeProperty('--modal-bg');
    el.style.removeProperty('transform');
    if (!$$('.modal-overlay.open').length) {
        document.body.classList.remove('modal-open');
    }
}

// 一次性绑定全局关闭逻辑（[data-close] 和点击遮罩 + 移动端 swipe-down）
export function bindGlobalCloseHandlers() {
    $$('[data-close]').forEach(b => on(b, 'click', () => closeModal(b.dataset.close)));
    $$('.modal-overlay').forEach(o => {
        on(o, 'click', (e) => {
            if (e.target === o) closeModal(o.id);
        });

        // —— 移动端 swipe-down 关闭：对内层 modal 容器做手势检测
        const inner = o.querySelector('.modal');
        if (!inner) return;
        let startY = 0;
        let dy = 0;
        let dragging = false;
        const onStart = (e) => {
            const t = e.touches ? e.touches[0] : e;
            startY = t.clientY;
            dy = 0;
            dragging = true;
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
            if (dy > 80) {
                closeModal(o.id);
            } else {
                inner.style.transform = '';
            }
        };
        on(inner, 'touchstart', onStart, { passive: true });
        on(inner, 'touchmove', onMove, { passive: true });
        on(inner, 'touchend', onEnd);
        on(inner, 'touchcancel', onEnd);
    });
    on(document, 'keydown', (e) => {
        if (e.key === 'Escape') {
            $$('.modal-overlay.open').forEach(o => closeModal(o.id));
            $$('.filter-chip.open').forEach(c => {
                c.classList.remove('open');
                c.setAttribute('aria-expanded', 'false');
            });
        }
    });
}
