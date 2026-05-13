const pad = (n) => (n < 10 ? '0' + n : '' + n);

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

export function animateValue(el, start, end, duration = 1200, formatter = (value) => value.toLocaleString()) {
    if (!el) return;
    const from = Number(start) || 0;
    const to = Number(end) || 0;
    const range = to - from;
    const startTime = performance.now();

    function update(currentTime) {
        const elapsed = currentTime - startTime;
        const progress = Math.min(elapsed / duration, 1);
        const easeOut = 1 - Math.pow(1 - progress, 3);
        const current = Math.round(from + range * easeOut);
        el.textContent = formatter(current);
        if (progress < 1) requestAnimationFrame(update);
    }

    requestAnimationFrame(update);
}

export function formatCacheAge(timestamp) {
    if (!timestamp) return '从未';
    const seconds = Math.floor((Date.now() - timestamp) / 1000);
    if (seconds < 30) return '刚刚';
    if (seconds < 60) return `${seconds} 秒前`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes} 分钟前`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours} 小时前`;
    return `${Math.floor(hours / 24)} 天前`;
}
