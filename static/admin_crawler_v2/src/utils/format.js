export const pad = (n) => (n < 10 ? '0' + n : '' + n);

export function fmtTime(ts) {
    if (!ts) return '从未';
    const diff = Date.now() - ts;
    const m = Math.floor(diff / 60000);
    if (m < 1) return '刚刚';
    if (m < 60) return `${m} 分钟前`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h} 小时前`;
    const d = Math.floor(h / 24);
    if (d < 7) return `${d} 天前`;
    const dt = new Date(ts);
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`;
}

export function fmtFreq(f) {
    return ({ hourly: '每小时', daily: '每天 03:00', weekly: '每周一 03:00', manual: '仅手动' })[f] || f;
}

// 估算下次运行时间（仅展示用）
export function nextRunStr(freq) {
    const now = new Date();
    if (freq === 'hourly') {
        const next = new Date(now);
        next.setHours(now.getHours() + 1, 0, 0, 0);
        return `${pad(next.getHours())}:00`;
    }
    if (freq === 'daily') {
        const next = new Date(now);
        next.setHours(3, 0, 0, 0);
        if (next <= now) next.setDate(next.getDate() + 1);
        const diffH = Math.round((next - now) / 3600000);
        return diffH < 24 ? `${diffH}h 后 03:00` : '明日 03:00';
    }
    if (freq === 'weekly') return '周一 03:00';
    return '仅手动';
}
