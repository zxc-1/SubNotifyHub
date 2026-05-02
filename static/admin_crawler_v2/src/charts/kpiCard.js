import { $, $$ } from '../utils/dom.js';
import { kpiSparkBars } from './sparkline.js';
import { Icons } from '../components/icons.js';
import { animateNumber } from '../components/animateNumber.js';

const RANGE_LABEL = { day: '14天', week: '8周', month: '6月' };
const TREND_VS    = { day: 'vs 昨日', week: 'vs 上周', month: 'vs 上月' };

// 进度环 SVG（带渐变 def）
function ringSvg(percent) {
    const r = 16;
    const c = 2 * Math.PI * r; // 周长
    const fill = Math.max(0, Math.min(100, percent));
    const dash = (fill / 100) * c;
    return `
        <svg class="kpi-ring" viewBox="0 0 36 36" aria-hidden="true">
            <defs>
                <linearGradient id="kpiRingGrad" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stop-color="#a855f7"/>
                    <stop offset="100%" stop-color="#c084fc"/>
                </linearGradient>
            </defs>
            <circle class="ring-track" cx="18" cy="18" r="${r}"/>
            <circle class="ring-fill"  cx="18" cy="18" r="${r}"
                    stroke-dasharray="${dash.toFixed(2)} ${c.toFixed(2)}"/>
        </svg>
    `;
}

export function renderKpiCards(targetSel, kpi, range = 'day') {
    const trendCls   = (n) => (n >= 0 ? 'up' : 'down');
    const trendIcon  = (n) => (n >= 0 ? Icons.trendingUp : Icons.trendingDown);

    const cards = [
        {
            label: `${RANGE_LABEL[range]} 抓取`,
            value: kpi.crawl.value,
            meta: `<span class="kpi-trend ${trendCls(kpi.crawl.trend)}"><span class="icon icon-trend">${trendIcon(kpi.crawl.trend)}</span>${Math.abs(kpi.crawl.trend)}%</span> <span>${TREND_VS[range]}</span>`,
            spark: kpi.crawl.spark,
            color: 'linear-gradient(90deg, #ff6b35, #ffba08)',
            ring: null,
        },
        {
            label: '已投递',
            value: kpi.deliver.value,
            meta: `<span class="kpi-trend up"><span class="icon icon-trend">${Icons.check}</span>${kpi.deliver.rate}%</span> <span>成功率</span>`,
            spark: kpi.deliver.spark,
            color: 'linear-gradient(90deg, #22c55e, #86efac)',
            ring: null,
        },
        {
            label: '失败任务',
            value: kpi.fail.value,
            meta: kpi.fail.value > 0
                ? `<span class="kpi-trend down"><span class="icon icon-trend">${Icons.alertTri}</span>待处理</span>`
                : `<span class="kpi-trend up" style="color:var(--state-success)"><span class="icon icon-trend">${Icons.check}</span>全部正常</span>`,
            spark: kpi.fail.spark,
            color: 'linear-gradient(90deg, #ef4444, #f87171)',
            ring: null,
        },
        {
            label: '启用任务',
            value: kpi.enabled.value,
            meta: `<span class="kpi-trend up">${kpi.enabled.rate}%</span> <span>启用率</span>`,
            spark: null,
            color: 'linear-gradient(90deg, #a855f7, #c084fc)',
            ring: kpi.enabled.rate, // 0-100
        },
    ];

    $(targetSel).innerHTML = cards.map(c => {
        const valueStr = typeof c.value === 'number' ? c.value.toLocaleString() : c.value;
        let sparkHtml;
        if (c.ring != null) {
            sparkHtml = `<div class="kpi-spark is-ring">
                <span class="kpi-ring-num">${c.ring}%</span>
                ${ringSvg(c.ring)}
            </div>`;
        } else if (c.spark) {
            sparkHtml = `<div class="kpi-spark">${kpiSparkBars(c.spark)}</div>`;
        } else {
            sparkHtml = '<div class="kpi-spark"></div>';
        }
        return `
            <div class="kpi-card fresh" style="--kpi-color: ${c.color};">
                <div class="kpi-label">${c.label}</div>
                <div class="kpi-value" data-target="${typeof c.value === 'number' ? c.value : ''}">${typeof c.value === 'number' ? '0' : valueStr}</div>
                <div class="kpi-meta">${c.meta}</div>
                ${sparkHtml}
            </div>
        `;
    }).join('');

    // 数字滚动入场（仅数字类型）
    $$(`${targetSel} .kpi-value[data-target]`).forEach(el => {
        const t = el.dataset.target;
        if (t !== '') animateNumber(el, Number(t));
    });
    // 移除 fresh class（动画一次性）
    setTimeout(() => $$(`${targetSel} .kpi-card.fresh`).forEach(c => c.classList.remove('fresh')), 600);
}
