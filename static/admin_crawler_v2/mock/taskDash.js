// Mock 任务页仪表盘数据 — 上线后可整文件删除
import { rngSeed } from '../src/utils/seed.js';
import * as Tasks from './tasks.js';

const SECTIONS_SHT = [
    '国产原创', '亚洲无码', '亚洲有码', '欧美无码',
    '高清中文字幕', '动漫原创', '三国演义', '强档主打',
];
const SECTION_WEIGHTS = [0.22, 0.18, 0.14, 0.12, 0.13, 0.07, 0.08, 0.06];

function bucketsForRange(range) {
    if (range === 'week')  return 8;
    if (range === 'month') return 6;
    return 14;
}
function bucketScale(range) {
    if (range === 'week')  return 7;
    if (range === 'month') return 30;
    return 1;
}

// —— 24 小时 / 7 天 / 30 天的活动节奏（heroStatus 用）
function rhythmForRange(range) {
    const r = rngSeed(7 + (range === 'week' ? 1 : range === 'month' ? 2 : 0));
    const len = range === 'week' ? 7 : range === 'month' ? 30 : 24;
    if (range === 'day') {
        // 24 小时：03/14/21 三个高峰
        return Array.from({ length: 24 }, (_, h) => {
            const peak1 = Math.exp(-((h - 3) ** 2) / 8) * 25;
            const peak2 = Math.exp(-((h - 14) ** 2) / 6) * 18;
            const peak3 = Math.exp(-((h - 21) ** 2) / 5) * 22;
            const noise = r() * 4;
            return Math.floor(peak1 + peak2 + peak3 + noise);
        });
    }
    // 周/月：相对均匀但仍有波动
    return Array.from({ length: len }, () => Math.floor(r() * 30 + 8));
}

// —— 当前运行的任务（活动指示）
const NOW_TARGETS = [
    { source: 'sehuatang', section: '亚洲无码', total: 40 },
    { source: 'sehuatang', section: '国产原创', total: 32 },
    { source: 't66y',      section: '高清中文字幕', total: 24 },
    { source: 'sehuatang', section: '欧美无码', total: 18 },
    { source: 'x1080x',    section: '亚洲有码', total: 28 },
];

export function getNowTargets() { return NOW_TARGETS; }

export function getDashData(range = 'day') {
    const buckets = bucketsForRange(range);
    const scale = bucketScale(range);
    const r = rngSeed(42 + buckets * 13);
    const daily = Array.from({ length: buckets }, () => ({
        sht:    Math.floor((r() * 25 + (r() < 0.1 ? 0 : 8)) * scale),
        t66y:   Math.floor((r() * 18 + (r() < 0.15 ? 0 : 5)) * scale),
        x1080x: Math.floor((r() * 12 + (r() < 0.2 ? 0 : 3)) * scale),
    }));
    const totalCrawl = daily.reduce((a, d) => a + d.sht + d.t66y + d.x1080x, 0);
    const totalSht   = daily.reduce((a, d) => a + d.sht, 0);

    const last = daily[daily.length - 1];
    const prev = daily.length > 1 ? daily[daily.length - 2] : last;
    const lastTotal = last.sht + last.t66y + last.x1080x;
    const prevTotal = prev.sht + prev.t66y + prev.x1080x;
    const trendCrawl = prevTotal > 0 ? Math.round((lastTotal - prevTotal) / prevTotal * 100) : 0;

    const tasks      = Tasks.listAll();
    const totalDeliver = Math.round(totalCrawl * 0.78);
    const totalFail    = tasks.filter(t => !t.lastOk).length;
    const enabledCnt   = tasks.filter(t => t.enabled).length;
    const totalCnt     = tasks.length;

    // 板块分布（基于 sht 总量按权重瓜分 + 抖动）
    const jr = rngSeed(99 + buckets);
    const sections = SECTIONS_SHT.map((name, i) => ({
        name,
        value: Math.max(0, Math.round(totalSht * SECTION_WEIGHTS[i] * (0.85 + jr() * 0.3))),
    })).sort((a, b) => b.value - a.value);

    return {
        buckets, daily, sections,
        rhythm: rhythmForRange(range),
        kpi: {
            crawl:   { value: totalCrawl, trend: trendCrawl, spark: daily.map(d => d.sht + d.t66y + d.x1080x) },
            deliver: { value: totalDeliver, rate: 95, spark: daily.map(d => Math.round((d.sht + d.t66y + d.x1080x) * 0.78)) },
            fail:    { value: totalFail, spark: daily.map(d => Math.max(0, Math.floor((d.sht + d.t66y + d.x1080x) * 0.06))) },
            enabled: { value: `${enabledCnt}/${totalCnt}`, rate: totalCnt > 0 ? Math.round(enabledCnt / totalCnt * 100) : 0 },
        },
    };
}
