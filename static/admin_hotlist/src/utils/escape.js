// utils/escape.js —— HTML 转义
export function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
}
export function escapeAttr(s) {
    return escapeHtml(s).replace(/`/g, '&#96;');
}
