// utils/format.js —— 评分上色 / 时间相对化 / 数字千分位 / 字节
const pad = (n) => (n < 10 ? '0' + n : '' + n);

export function num(v) {
    if (v == null || isNaN(v)) return '—';
    return Number(v).toLocaleString('en-US');
}

export function relativeTime(ts) {
    if (!ts) return '从未';
    const tnum = typeof ts === 'string' ? Date.parse(ts) : Number(ts);
    if (!tnum || isNaN(tnum)) return '—';
    // 后端常常给秒级时间戳, 自动判断
    const t = tnum < 1e12 ? tnum * 1000 : tnum;
    const diff = Date.now() - t;
    if (diff < 0) return '稍后';
    const sec = Math.floor(diff / 1000);
    if (sec < 30) return '刚刚';
    if (sec < 60) return `${sec} 秒前`;
    const min = Math.floor(sec / 60);
    if (min < 60) return `${min} 分钟前`;
    const h = Math.floor(min / 60);
    if (h < 24) return `${h} 小时前`;
    const d = Math.floor(h / 24);
    if (d < 7) return `${d} 天前`;
    const dt = new Date(t);
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`;
}

export function ratingClass(score) {
    const v = Number(score);
    if (!Number.isFinite(v)) return '';
    if (v >= 8) return 'high';
    if (v >= 6) return 'mid';
    return 'low';
}

export function ratingText(score) {
    const v = Number(score);
    if (!Number.isFinite(v)) return '—';
    return v.toFixed(1);
}
