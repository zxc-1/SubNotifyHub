// utils/rules.js —— 规则归一化、命中预览、序列化
// 字段: min_rating, auto_top_n, year_min, year_max, media, region, kw_white[], kw_black[], block_unrated

const FIELDS = ['min_rating', 'auto_top_n', 'year_min', 'year_max', 'media', 'region', 'kw_white', 'kw_black', 'block_unrated'];

export function normalizeRules(rules) {
    const r = (rules && typeof rules === 'object') ? rules : {};
    const out = {};
    for (const k of FIELDS) {
        const v = r[k];
        if (v == null || v === '' || (Array.isArray(v) && !v.length)) continue;
        out[k] = v;
    }
    return out;
}

export function summarizeRules(rules) {
    const r = normalizeRules(rules);
    const tags = [];
    if (r.min_rating)              tags.push(`评分≥${r.min_rating}`);
    if (r.year_min || r.year_max)  tags.push(`${r.year_min || '—'}-${r.year_max || '—'}年`);
    if (r.media === 'movie')       tags.push('电影');
    else if (r.media === 'tv')     tags.push('剧集');
    if (r.region)                  tags.push(regionLabel(r.region));
    if (r.kw_white && r.kw_white.length) tags.push(`含 ${r.kw_white.length} 词`);
    if (r.kw_black && r.kw_black.length) tags.push(`排除 ${r.kw_black.length} 词`);
    if (r.auto_top_n)              tags.push(`前 ${r.auto_top_n} 条`);
    if (r.block_unrated)           tags.push('过滤无评分');
    return tags;
}

function regionLabel(code) {
    return ({ cn: '中国', us: '美国', kr: '韩国', jp: '日本', uk: '英国' })[code] || code;
}

/**
 * 是否使用全局默认规则 (空规则 = 继承)
 */
export function isInheriting(sub) {
    const rules = (sub && sub.filters && sub.filters.auto_rules) || null;
    return !rules || !Object.keys(rules).length;
}

/**
 * 数订阅中"继承默认规则"的数量 (defaults dirtyDock 用 impact)
 */
export function countInheriting(subs) {
    return (subs || []).filter(isInheriting).length;
}

export const RULE_FIELD_KEYS = FIELDS.slice();
