// Mock 数据库统计 — 上线后可整文件删除
import { rngSeed } from '../src/utils/seed.js';

// 各来源拥有的板块（按真实后端 plugins/*.section_map 的子集）
const SECTIONS_BY_SOURCE = {
    sht: [
        '国产原创', '亚洲无码', '亚洲有码', '欧美无码',
        '高清中文字幕', '动漫原创', '三国演义', '强档主打',
    ],
    t66y: [
        '亚洲无码原创', '亚洲有码原创', '高清中文字幕',
        '欧美原创', '动漫原创', '其他贴图区',
    ],
    x1080x: [
        'HD 1080P', 'HD 720P', '蓝光原盘', '4K UHD',
        'VR / 3D', '中文字幕', '动漫合集',
    ],
};

// 颜色循环（最多 8 个）
const COLORS = [
    '#ff6b35', '#ffba08', '#f59e0b', '#a855f7',
    '#3b82f6', '#22c55e', '#ec4899', '#06b6d4',
];

// 每个来源的"基础规模"，用于让数字更真实
const BASE_BY_SOURCE = { sht: 24531, t66y: 14820, x1080x: 9120 };

function makeForSource(source) {
    const sections = SECTIONS_BY_SOURCE[source] || [];
    const total = BASE_BY_SOURCE[source] || 1000;
    const r = rngSeed(source.charCodeAt(0) * 31 + sections.length);
    // 生成权重并归一化
    const raw = sections.map(() => 0.3 + r());
    const sum = raw.reduce((a, b) => a + b, 0);
    return sections.map((name, i) => ({
        name,
        value: Math.round(total * raw[i] / sum),
        color: COLORS[i % COLORS.length],
    })).sort((a, b) => b.value - a.value);
}

// 三个来源的存量缓存（保证多次访问数值稳定）
const CACHE = {
    sht:    makeForSource('sht'),
    t66y:   makeForSource('t66y'),
    x1080x: makeForSource('x1080x'),
};

// 全部 = 跨源汇总（同名板块合并；不同名各自保留）
function aggregateAll() {
    const map = new Map();
    Object.values(CACHE).flat().forEach(s => {
        if (map.has(s.name)) {
            map.get(s.name).value += s.value;
        } else {
            map.set(s.name, { name: s.name, value: s.value, color: s.color });
        }
    });
    // 重新按降序排，并循环上色保证视觉差异
    return Array.from(map.values())
        .sort((a, b) => b.value - a.value)
        .map((s, i) => ({ ...s, color: COLORS[i % COLORS.length] }));
}

export function getSectionStock(source = 'sht') {
    if (source === 'all') return aggregateAll();
    return CACHE[source] || [];
}
