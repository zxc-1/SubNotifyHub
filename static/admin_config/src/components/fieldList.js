// 字段原子：列表/checkbox（直接复用 form-input + form-check 类）
import { escapeHtml, escapeAttr } from '../utils/escape.js';

export function fieldList({ id, label, hint, placeholder = '逗号分隔' }) {
    return `
        <div class="form-group">
            <label class="form-label" for="${escapeAttr(id)}">${escapeHtml(label)}</label>
            <input id="${escapeAttr(id)}" type="text" class="form-input" placeholder="${escapeAttr(placeholder)}">
            ${hint ? `<span class="form-hint">${escapeHtml(hint)}</span>` : ''}
        </div>
    `;
}

export function fieldCheckbox({ id, label, hint }) {
    return `
        <label class="form-check">
            <input id="${escapeAttr(id)}" type="checkbox">
            <span>${escapeHtml(label)}</span>
        </label>
        ${hint ? `<span class="form-hint" style="margin-left: 24px;">${escapeHtml(hint)}</span>` : ''}
    `;
}
