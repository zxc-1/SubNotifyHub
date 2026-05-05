// 字段原子：标准 input
import { escapeHtml, escapeAttr } from '../utils/escape.js';

// 根据 type / step 推导合理的 inputmode（移动端键盘提示）
function inputmodeFor(type, step) {
    if (type === 'tel')   return 'tel';
    if (type === 'email') return 'email';
    if (type === 'url')   return 'url';
    if (type === 'number') {
        // step 含小数（'0.1' / '0.01'）时切到 decimal，其它走 numeric（仅整数键盘）
        const s = step == null ? '' : String(step);
        return s.includes('.') ? 'decimal' : 'numeric';
    }
    return 'text';
}

export function fieldInput({ id, label, hint, placeholder = '', type = 'text', min, max, step, required = false, inputmode, autocomplete = 'off' }) {
    const im = inputmode || inputmodeFor(type, step);
    const attrs = [
        `id="${escapeAttr(id)}"`,
        `class="form-input"`,
        `type="${escapeAttr(type)}"`,
        `inputmode="${escapeAttr(im)}"`,
        `autocomplete="${escapeAttr(autocomplete)}"`,
        `spellcheck="false"`,
        placeholder ? `placeholder="${escapeAttr(placeholder)}"` : '',
        Number.isFinite(min) ? `min="${min}"` : '',
        Number.isFinite(max) ? `max="${max}"` : '',
        step ? `step="${escapeAttr(step)}"` : '',
    ].filter(Boolean).join(' ');
    return `
        <div class="form-group">
            <label class="form-label" for="${escapeAttr(id)}">${escapeHtml(label)}${required ? '<span class="required">*</span>' : ''}</label>
            <input ${attrs}>
            ${hint ? `<span class="form-hint">${escapeHtml(hint)}</span>` : ''}
        </div>
    `;
}
