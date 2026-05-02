// 迷你柱状图（任务卡 / 排行榜共用）
export function sparklineSvg(data) {
    if (!data || !data.length) return '';
    const max = Math.max(1, ...data);
    const allZero = data.every(v => v === 0);
    const cls = allZero ? 'sparkline dim' : 'sparkline';
    const bars = data.map((v, i) => {
        const h = Math.max(8, (v / max) * 100);
        const isLast = i === data.length - 1;
        const c = v === 0 ? 'bar zero' : (isLast ? 'bar last' : 'bar');
        return `<span class="${c}" style="height:${h}%"></span>`;
    }).join('');
    return `<div class="${cls}" title="近 7 天：${data.join(', ')}">${bars}</div>`;
}

// KPI 卡内的小柱体（无 svg 包裹，外部用 .kpi-spark 容器）
export function kpiSparkBars(data) {
    if (!data || !data.length) return '';
    const max = Math.max(1, ...data);
    return data.map((v, i) => {
        const h = Math.max(6, (v / max) * 100);
        const last = i === data.length - 1 ? ' last' : '';
        return `<span class="bar${last}" style="height:${h}%"></span>`;
    }).join('');
}
