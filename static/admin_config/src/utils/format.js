// 时间 / 字节 / 列表通用格式化
export function relTime(ts) {
    if (!ts) return '从未';
    const ms = Date.now() - ts;
    const s = Math.floor(ms / 1000);
    if (s < 5) return '刚刚';
    if (s < 60) return `${s} 秒前`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m} 分钟前`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h} 小时前`;
    const d = Math.floor(h / 24);
    return `${d} 天前`;
}

export function maskSecret(value) {
    if (value == null) return '';
    const s = String(value);
    if (!s) return '';
    if (s.length <= 4) return '••••';
    return s.slice(0, 2) + '•'.repeat(Math.min(8, s.length - 4)) + s.slice(-2);
}

export function isMaskedString(value) {
    return typeof value === 'string' && value.includes('*');
}
