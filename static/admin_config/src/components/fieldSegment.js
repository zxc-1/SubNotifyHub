// 字段原子：select（下拉单选）
// 历史上还导出过 fieldSegment 别名（=fieldSelect 1:1）；P2-J 起只保留 fieldSelect。
import { escapeHtml, escapeAttr } from '../utils/escape.js';

export function fieldSelect({ id, label, hint, options = [] }) {
    const opts = options.map(o =>
        `<option value="${escapeAttr(o.value)}">${escapeHtml(o.label)}</option>`
    ).join('');
    return `
        <div class="form-group">
            <label class="form-label" for="${escapeAttr(id)}">${escapeHtml(label)}</label>
            <select id="${escapeAttr(id)}" class="form-select">${opts}</select>
            ${hint ? `<span class="form-hint">${escapeHtml(hint)}</span>` : ''}
        </div>
    `;
}
