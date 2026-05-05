// 字段原子：密码 + 显隐切换 + 复制
import { Icons } from './icons.js';
import { escapeHtml, escapeAttr } from '../utils/escape.js';

export function fieldSecret({ id, label, hint, placeholder = '', allowCopy = true }) {
    return `
        <div class="form-group">
            <label class="form-label" for="${escapeAttr(id)}">${escapeHtml(label)}</label>
            <div class="field-secret">
                <input id="${escapeAttr(id)}" type="password" class="form-input" placeholder="${escapeAttr(placeholder)}" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false">
                <div class="field-secret-actions">
                    <button type="button" data-action="toggle-secret" data-target="${escapeAttr(id)}" title="显示/隐藏" aria-label="显示或隐藏">${Icons.eye}</button>
                    ${allowCopy ? `<button type="button" data-action="copy-secret" data-target="${escapeAttr(id)}" title="复制" aria-label="复制">${Icons.copy}</button>` : ''}
                </div>
            </div>
            ${hint ? `<span class="form-hint">${escapeHtml(hint)}</span>` : ''}
        </div>
    `;
}

// 一次性挂载所有 secret action（事件委托到 workspace）
export function bindSecretActions(root) {
    if (!root || root.__secretBound) return;
    root.__secretBound = true;
    root.addEventListener('click', async (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const action = btn.dataset.action;
        const target = btn.dataset.target;
        if (!target) return;
        if (action === 'toggle-secret') {
            const el = document.getElementById(target);
            if (!el) return;
            el.type = el.type === 'password' ? 'text' : 'password';
            btn.innerHTML = el.type === 'password' ? Icons.eye : Icons.eyeOff;
        } else if (action === 'copy-secret') {
            const el = document.getElementById(target);
            if (!el) return;
            try {
                await navigator.clipboard.writeText(el.value || '');
                document.dispatchEvent(new CustomEvent('toast:show', { detail: { msg: '已复制到剪贴板', type: 'info' } }));
            } catch {
                document.dispatchEvent(new CustomEvent('toast:show', { detail: { msg: '复制失败：浏览器拒绝访问剪贴板', type: 'error' } }));
            }
        }
    });
}
