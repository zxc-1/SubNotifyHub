// utils/format.js —— bytes / duration / relativeTime / score
const pad = (n) => (n < 10 ? '0' + n : '' + n);

const UNITS = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
export function bytes(n, fixed = 2) {
    if (n == null || isNaN(n)) return '--';
    let v = Number(n);
    let i = 0;
    while (v >= 1024 && i < UNITS.length - 1) { v /= 1024; i++; }
    const text = i === 0 ? v.toFixed(0) : v.toFixed(fixed).replace(/\.?0+$/, '');
    return `${text} ${UNITS[i]}`;
}

export function duration(seconds) {
    if (seconds == null || isNaN(seconds)) return '--';
    const s = Math.max(0, Math.floor(seconds));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    if (h > 0) return `${h}:${pad(m)}:${pad(sec)}`;
    return `${pad(m)}:${pad(sec)}`;
}

export function relativeTime(ts) {
    if (!ts) return '从未';
    const t = typeof ts === 'string' ? Date.parse(ts) : Number(ts);
    if (!t || isNaN(t)) return '--';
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

export function dateTime(ts) {
    if (!ts) return '--';
    const t = typeof ts === 'string' ? Date.parse(ts) : Number(ts);
    if (!t || isNaN(t)) return '--';
    const d = new Date(t);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function score(v) {
    if (v == null || isNaN(v)) return '--';
    return Number(v).toFixed(1);
}

export function pct(v, total) {
    if (!total) return '0%';
    return `${Math.round((v / total) * 100)}%`;
}

export function num(v) {
    if (v == null || isNaN(v)) return '--';
    return Number(v).toLocaleString('en-US');
}
