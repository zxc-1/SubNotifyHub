import { $ } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';

const ICON = {
    success: '<svg class="toast-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 11-5.93-9.14"/><path d="M22 4L12 14.01l-3-3"/></svg>',
    error:   '<svg class="toast-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
    info:    '<svg class="toast-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
    warning: '<svg class="toast-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
};

export function toast(msg, type = 'info', actionFn) {
    const stack = $('#toastStack');
    if (!stack) {
        // 兜底 console，避免页面初始 toast 无容器丢失
        // eslint-disable-next-line no-console
        console.warn('[toast]', type, msg);
        return;
    }
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    if (type === 'error') el.setAttribute('role', 'alert');
    el.innerHTML = `${ICON[type] || ICON.info}<span class="toast-msg">${escapeHtml(msg)}</span>${actionFn ? '<span class="toast-action" role="button" tabindex="0">重试</span>' : ''}`;
    stack.appendChild(el);
    if (actionFn) {
        const btn = el.querySelector('.toast-action');
        btn.addEventListener('click', () => { actionFn(); el.remove(); });
        btn.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); actionFn(); el.remove(); }
        });
    }
    setTimeout(() => {
        el.style.transition = 'opacity .25s, transform .25s';
        el.style.opacity = '0';
        el.style.transform = 'translateX(20px)';
        setTimeout(() => el.remove(), 280);
    }, actionFn ? 6000 : 3200);
}
