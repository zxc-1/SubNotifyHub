// areaChart.js —— SVG 堆叠面积图（替代 stackBar）
// 输入: target selector, daily 数组 [{ sht, t66y, x1080x }, ...], range 'day'|'week'|'month'
import { $ } from '../utils/dom.js';

const SERIES = [
    { key: 'sht',    color: '#ff6b35', label: 'sehuatang' },
    { key: 't66y',   color: '#ffba08', label: 't66y' },
    { key: 'x1080x', color: '#a855f7', label: 'x1080x' },
];

export function renderAreaChart(targetSel, daily, range = 'day') {
    const target = $(targetSel);
    if (!target || !daily || !daily.length) return;

    const W = target.clientWidth || 720;
    const H = 200;
    const padL = 36, padR = 12, padT = 14, padB = 24;
    const innerW = W - padL - padR;
    const innerH = H - padT - padB;
    const n = daily.length;

    // 计算堆叠最大值
    const totals = daily.map(d => d.sht + d.t66y + d.x1080x);
    const maxTotal = Math.max(1, ...totals);

    const xAt = (i) => padL + (n === 1 ? innerW / 2 : (i / (n - 1)) * innerW);
    const yAt = (v) => padT + innerH - (v / maxTotal) * innerH;

    // 累计堆叠：每个 series 的上下边界
    const cum = daily.map(() => 0);
    const bands = SERIES.map((s) => {
        const top = daily.map((d, i) => cum[i] + d[s.key]);
        const bot = daily.map((_, i) => cum[i]);
        daily.forEach((d, i) => { cum[i] += d[s.key]; });
        return { ...s, top, bot };
    });

    // 路径生成（顶边正向 + 底边反向）
    const pathFromBand = (band) => {
        let d = '';
        band.top.forEach((v, i) => {
            d += (i === 0 ? 'M' : 'L') + xAt(i).toFixed(1) + ' ' + yAt(v).toFixed(1) + ' ';
        });
        for (let i = band.bot.length - 1; i >= 0; i--) {
            d += 'L' + xAt(i).toFixed(1) + ' ' + yAt(band.bot[i]).toFixed(1) + ' ';
        }
        d += 'Z';
        return d;
    };

    const linePathFromBand = (band) => {
        let d = '';
        band.top.forEach((v, i) => {
            d += (i === 0 ? 'M' : 'L') + xAt(i).toFixed(1) + ' ' + yAt(v).toFixed(1) + ' ';
        });
        return d;
    };

    // Y 轴刻度（4 段）
    const ticks = [0, 0.25, 0.5, 0.75, 1].map(t => Math.round(maxTotal * t));
    const yAxisLines = ticks.map(t => `
        <line x1="${padL}" y1="${yAt(t)}" x2="${W - padR}" y2="${yAt(t)}"/>
    `).join('');
    const yAxisLabels = ticks.map(t => `
        <text x="${padL - 6}" y="${yAt(t) + 3}" text-anchor="end">${t.toLocaleString()}</text>
    `).join('');

    // X 轴刻度（每段 1 个标签）
    const xAxisLabels = daily.map((_, i) => {
        if (n > 14 && i % Math.ceil(n / 7) !== 0 && i !== n - 1) return '';
        if (n > 7  && i % Math.ceil(n / 7) !== 0 && i !== n - 1) return '';
        const lbl = xAxisLabel(i, n, range);
        return `<text x="${xAt(i)}" y="${H - padB + 14}" text-anchor="middle">${lbl}</text>`;
    }).join('');

    // 渐变定义
    const gradients = SERIES.map(s => `
        <linearGradient id="areaGrad-${s.key}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${s.color}" stop-opacity="0.42"/>
            <stop offset="100%" stop-color="${s.color}" stop-opacity="0.04"/>
        </linearGradient>
    `).join('');

    const areas = bands.map(b => `
        <path class="area-fill" data-key="${b.key}" d="${pathFromBand(b)}" fill="url(#areaGrad-${b.key})"/>
    `).join('');
    const lines = bands.map(b => `
        <path class="area-line" data-key="${b.key}" d="${linePathFromBand(b)}" stroke="${b.color}"/>
    `).join('');

    target.innerHTML = `
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
            <defs>${gradients}</defs>
            <g class="area-axis">${yAxisLines}${yAxisLabels}${xAxisLabels}</g>
            <g class="area-bands">${areas}</g>
            <g class="area-lines">${lines}</g>
            <line class="hover-line" x1="0" y1="${padT}" x2="0" y2="${padT + innerH}"/>
            <g class="hover-dots"></g>
        </svg>
        <div class="area-tooltip" id="areaTooltip"></div>
    `;

    // 绑定 hover：投射到最近 X 索引
    const svg = target.querySelector('svg');
    const tip = target.querySelector('.area-tooltip');
    const hoverLine = target.querySelector('.hover-line');
    const hoverDotsG = target.querySelector('.hover-dots');

    const onMove = (e) => {
        const rect = svg.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const ratio = (x - padL * (rect.width / W)) / (innerW * (rect.width / W));
        const idx = Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
        const cx = xAt(idx);

        target.classList.add('has-hover');
        hoverLine.setAttribute('x1', cx);
        hoverLine.setAttribute('x2', cx);

        // 在每条 series 顶端画一个圆点
        let dotsHtml = '';
        bands.forEach(b => {
            const cy = yAt(b.top[idx]);
            dotsHtml += `<circle cx="${cx}" cy="${cy}" r="3" fill="${b.color}" stroke="var(--bg)" stroke-width="1.5"/>`;
        });
        hoverDotsG.innerHTML = dotsHtml;

        // 根据 SVG 的视口比例换算 tooltip 像素位置
        const scale = rect.width / W;
        const px = cx * scale;
        const py = yAt(daily[idx].sht + daily[idx].t66y + daily[idx].x1080x) * (rect.height / H);
        tip.style.left = px + 'px';
        tip.style.top  = py + 'px';
        tip.classList.add('is-visible');
        const date = xAxisLabel(idx, n, range, true);
        const total = daily[idx].sht + daily[idx].t66y + daily[idx].x1080x;
        tip.innerHTML = `
            <div class="area-tooltip-date">${date}</div>
            ${SERIES.map(s => `
                <div class="area-tooltip-row">
                    <span class="dot" style="background:${s.color}"></span>
                    <span class="name">${s.label}</span>
                    <span class="val">${daily[idx][s.key].toLocaleString()}</span>
                </div>
            `).join('')}
            <div class="area-tooltip-row" style="margin-top:4px;border-top:1px solid var(--border);padding-top:4px">
                <span class="name">合计</span>
                <span class="val">${total.toLocaleString()}</span>
            </div>
        `;
    };

    const onLeave = () => {
        target.classList.remove('has-hover');
        tip.classList.remove('is-visible');
        hoverDotsG.innerHTML = '';
    };

    svg.addEventListener('mousemove', onMove);
    svg.addEventListener('mouseleave', onLeave);
}

function xAxisLabel(i, n, range, full = false) {
    const now = new Date();
    if (range === 'day') {
        // 14 days
        const d = new Date(now);
        d.setDate(now.getDate() - (n - 1 - i));
        return full
            ? `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())}`
            : `${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
    }
    if (range === 'week') {
        // 8 weeks
        return full ? `第 ${i + 1} 周` : `W${i + 1}`;
    }
    return full ? `第 ${i + 1} 月` : `M${i + 1}`;
}

function pad(n) { return String(n).padStart(2, '0'); }
