// charts/eventStripe.js —— 时间窗热力条 (canvas, 暗底 + 橙黄渐变 + 悬浮 tooltip)
// 输入: 事件时间戳数组 + range ('24h' | '7d' | '30d')
// 渲染: 一条横向 bin 条, 命中=橙黄, 0=底色; 鼠标悬浮显示该窗口事件数与时间区间

import { on, $ } from '../utils/dom.js';

const RANGE_BUCKETS = {
    '24h': { spanMs: 24 * 3600 * 1000, bins: 144, binMs: 600 * 1000 },         // 每 10 min 一格
    '7d':  { spanMs: 7 * 24 * 3600 * 1000, bins: 168, binMs: 3600 * 1000 },    // 每 1 h
    '30d': { spanMs: 30 * 24 * 3600 * 1000, bins: 120, binMs: 6 * 3600 * 1000 }, // 每 6 h
};

function fmtTime(ts) {
    const d = new Date(ts);
    const pad = n => String(n).padStart(2, '0');
    return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function fmtRange(rangeKey, startTs, binMs) {
    const sd = new Date(startTs);
    const ed = new Date(startTs + binMs);
    const pad = n => String(n).padStart(2, '0');
    if (rangeKey === '24h') {
        return `${pad(sd.getHours())}:${pad(sd.getMinutes())}–${pad(ed.getHours())}:${pad(ed.getMinutes())}`;
    }
    return `${fmtTime(startTs)} → ${fmtTime(startTs + binMs)}`;
}

/**
 * @param {HTMLElement} container
 * @param {Array<number>} timestamps  毫秒 / 秒均可 (自动检测)
 * @param {Object} opts { range: '24h'|'7d'|'30d', height = 56 }
 */
export function renderEventStripe(container, timestamps = [], opts = {}) {
    const range = opts.range || '24h';
    const cfg = RANGE_BUCKETS[range] || RANGE_BUCKETS['24h'];
    const height = opts.height || 56;

    // 准备 canvas
    let canvas = container.querySelector('canvas.event-stripe-canvas');
    let tooltip = container.querySelector('.event-stripe-tooltip');
    if (!canvas) {
        container.innerHTML = '';
        container.classList.add('event-stripe');
        canvas = document.createElement('canvas');
        canvas.className = 'event-stripe-canvas';
        canvas.setAttribute('role', 'img');
        canvas.setAttribute('aria-label', '加载中');
        container.appendChild(canvas);
        tooltip = document.createElement('div');
        tooltip.className = 'event-stripe-tooltip';
        tooltip.style.display = 'none';
        container.appendChild(tooltip);
    }

    const dpr = window.devicePixelRatio || 1;
    const cssW = container.clientWidth || 600;
    const cssH = height;
    canvas.style.width = cssW + 'px';
    canvas.style.height = cssH + 'px';
    canvas.width = Math.floor(cssW * dpr);
    canvas.height = Math.floor(cssH * dpr);

    // 归一化时间戳到 ms
    const normTs = timestamps.map(t => {
        const n = Number(t);
        if (!Number.isFinite(n)) return 0;
        return n < 1e12 ? n * 1000 : n;
    }).filter(t => t > 0);

    const now = Date.now();
    const start = now - cfg.spanMs;
    const bins = new Array(cfg.bins).fill(0);
    for (const t of normTs) {
        if (t < start || t > now) continue;
        const idx = Math.floor((t - start) / cfg.binMs);
        if (idx >= 0 && idx < cfg.bins) bins[idx]++;
    }
    const maxV = bins.reduce((a, b) => Math.max(a, b), 0);
    const total = bins.reduce((a, b) => a + b, 0);
    const rangeLabel = range === '7d' ? '近 7 天' : range === '30d' ? '近 30 天' : '近 24 小时';

    // 渲染
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, cssW, cssH);

    // 从 CSS token 读取渐变色, 主题切换自动跟随; 兜底保持原视觉
    const cs = getComputedStyle(document.documentElement);
    const accentColor = cs.getPropertyValue('--accent').trim() || '#ff6b35';
    const accent2Color = cs.getPropertyValue('--accent2').trim() || '#ffba08';

    const gap = 1;
    const binW = (cssW - (cfg.bins - 1) * gap) / cfg.bins;
    const radius = Math.min(2, binW / 2);

    // 空态: 全 0 时画一条占位线 + 中央文字, 避免与"加载失败"混淆
    if (maxV === 0 || total === 0) {
        ctx.fillStyle = 'rgba(255,255,255,0.04)';
        ctx.fillRect(0, cssH / 2 - 2, cssW, 4);
        ctx.fillStyle = 'rgba(255,255,255,0.5)';
        ctx.font = '12px Outfit, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(`${rangeLabel}内无入库事件`, cssW / 2, cssH / 2);
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        canvas.setAttribute('aria-label', `${rangeLabel}内无入库事件`);
        canvas.onmousemove = null;
        canvas.onmouseleave = null;
        if (tooltip) tooltip.style.display = 'none';
        return { bins, maxV };
    }

    for (let i = 0; i < cfg.bins; i++) {
        const v = bins[i];
        const x = i * (binW + gap);
        if (v === 0) {
            ctx.fillStyle = 'rgba(255,255,255,0.06)';
            const h = 4;
            const y = (cssH - h) / 2;
            roundRect(ctx, x, y, binW, h, radius);
            ctx.fill();
        } else {
            const ratio = maxV > 0 ? Math.max(0.18, v / maxV) : 0.18;
            const h = Math.max(6, Math.round(cssH * ratio));
            const y = cssH - h;
            const grad = ctx.createLinearGradient(0, y, 0, y + h);
            grad.addColorStop(0, accentColor);
            grad.addColorStop(1, accent2Color);
            ctx.fillStyle = grad;
            roundRect(ctx, x, y, binW, h, radius);
            ctx.fill();
        }
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0); // reset for next call

    // 数据型 aria-label: 总次数 + 高峰区间 + 单段最多
    const peakIdx = bins.indexOf(maxV);
    const peakAt = fmtRange(range, start + peakIdx * cfg.binMs, cfg.binMs);
    canvas.setAttribute('aria-label',
        `${rangeLabel}共 ${total} 次入库, 高峰 ${peakAt}, 单段最多 ${maxV} 次`
    );

    // tooltip / hover
    canvas.onmousemove = (e) => {
        const rect = canvas.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const idx = Math.min(cfg.bins - 1, Math.max(0, Math.floor(x / (binW + gap))));
        const startTs = start + idx * cfg.binMs;
        const v = bins[idx];
        if (!tooltip) return;
        tooltip.style.display = '';
        tooltip.style.left = Math.min(cssW - 140, Math.max(0, x - 60)) + 'px';
        tooltip.innerHTML = `
            <div class="t-time">${fmtRange(range, startTs, cfg.binMs)}</div>
            <div class="t-count">${v} 次入库${v > 0 ? '' : ''}</div>
        `;
    };
    canvas.onmouseleave = () => { if (tooltip) tooltip.style.display = 'none'; };

    return { bins, maxV };
}

function roundRect(ctx, x, y, w, h, r) {
    if (w < 2) w = 2;
    r = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
}
