// utils/cron.js —— 极简 5 字段 cron 解析与下次触发计算
// 不引第三方库; 支持: *, n, n-m, */k, n,m,p, m-n/k 五种 token 形态
// 字段顺序: minute hour dayOfMonth month dayOfWeek
// dayOfWeek: 0/7=周日, 1=周一 ... 6=周六

const FIELD_RANGES = [
    { name: 'minute', min: 0, max: 59 },
    { name: 'hour',   min: 0, max: 23 },
    { name: 'dom',    min: 1, max: 31 },
    { name: 'month',  min: 1, max: 12 },
    { name: 'dow',    min: 0, max: 7  },
];

function parseToken(tok, range) {
    const result = new Set();
    for (const part of String(tok).split(',')) {
        let step = 1;
        let body = part;
        if (part.includes('/')) {
            const [b, s] = part.split('/');
            body = b;
            step = parseInt(s, 10);
            if (!Number.isFinite(step) || step <= 0) throw new Error('invalid step: ' + part);
        }
        let lo, hi;
        if (body === '*' || body === '') {
            lo = range.min; hi = range.max;
        } else if (body.includes('-')) {
            const [a, b] = body.split('-').map(x => parseInt(x, 10));
            if (!Number.isFinite(a) || !Number.isFinite(b)) throw new Error('invalid range: ' + part);
            lo = a; hi = b;
        } else {
            const v = parseInt(body, 10);
            if (!Number.isFinite(v)) throw new Error('invalid token: ' + part);
            lo = v; hi = v;
        }
        if (lo < range.min || hi > range.max || lo > hi) {
            // 容忍 dow=7 表示周日; 标准化
            if (range.name === 'dow' && hi === 7) {
                for (let i = lo; i <= 6; i++) result.add(i);
                result.add(0);
                continue;
            }
            throw new Error(`out of range [${range.min}-${range.max}]: ${part}`);
        }
        for (let i = lo; i <= hi; i += step) {
            if (range.name === 'dow' && i === 7) result.add(0);
            else result.add(i);
        }
    }
    return result;
}

/**
 * 解析 cron 字符串
 * @returns {{ valid: boolean, error?: string, fields?: Set[] }}
 */
export function parseCron(expr) {
    if (!expr || typeof expr !== 'string') return { valid: false, error: '空表达式' };
    const tokens = expr.trim().split(/\s+/);
    if (tokens.length !== 5) return { valid: false, error: '应为 5 个字段 (分 时 日 月 周)' };
    const fields = [];
    try {
        for (let i = 0; i < 5; i++) {
            fields.push(parseToken(tokens[i], FIELD_RANGES[i]));
        }
    } catch (e) {
        return { valid: false, error: String(e.message || e) };
    }
    return { valid: true, fields };
}

/**
 * 给定 cron 表达式, 计算下次触发时间 (本地时区)
 * 上限: 向前查 365 天, 找不到则返回 null
 * @param {string} expr
 * @param {Date} fromDate
 * @returns {Date | null}
 */
export function nextTrigger(expr, fromDate = new Date()) {
    const parsed = parseCron(expr);
    if (!parsed.valid) return null;
    const [minutes, hours, doms, months, dows] = parsed.fields;
    // 起点: from + 1 分钟, 截掉秒/毫秒
    const cur = new Date(fromDate.getTime());
    cur.setSeconds(0, 0);
    cur.setMinutes(cur.getMinutes() + 1);

    const limit = new Date(cur.getTime() + 366 * 24 * 60 * 60 * 1000);
    while (cur < limit) {
        const m = cur.getMonth() + 1;
        if (!months.has(m)) {
            cur.setMonth(cur.getMonth() + 1, 1);
            cur.setHours(0, 0, 0, 0);
            continue;
        }
        const dom = cur.getDate();
        const dow = cur.getDay();
        const domStarred = doms.size === 31; // 完整覆盖视为 *
        const dowStarred = dows.size === 7;  // 0..6 完整
        let dayMatch;
        if (domStarred && dowStarred) dayMatch = true;
        else if (domStarred) dayMatch = dows.has(dow);
        else if (dowStarred) dayMatch = doms.has(dom);
        else dayMatch = doms.has(dom) || dows.has(dow); // cron 标准: dom 与 dow 是 OR
        if (!dayMatch) {
            cur.setDate(cur.getDate() + 1);
            cur.setHours(0, 0, 0, 0);
            continue;
        }
        const h = cur.getHours();
        if (!hours.has(h)) {
            cur.setHours(cur.getHours() + 1, 0, 0, 0);
            continue;
        }
        const min = cur.getMinutes();
        if (!minutes.has(min)) {
            cur.setMinutes(cur.getMinutes() + 1, 0, 0);
            continue;
        }
        return new Date(cur.getTime());
    }
    return null;
}

/** 友好格式化下次触发时间 (相对 + 绝对) */
export function describeNext(expr, fromDate = new Date()) {
    const parsed = parseCron(expr);
    if (!parsed.valid) return { ok: false, error: parsed.error };
    const next = nextTrigger(expr, fromDate);
    if (!next) return { ok: false, error: '未来 365 天内无匹配' };
    const pad = n => String(n).padStart(2, '0');
    const sameDay =
        next.getFullYear() === fromDate.getFullYear()
        && next.getMonth() === fromDate.getMonth()
        && next.getDate() === fromDate.getDate();
    const tomorrow = new Date(fromDate.getTime() + 86400_000);
    const isTomorrow =
        next.getFullYear() === tomorrow.getFullYear()
        && next.getMonth() === tomorrow.getMonth()
        && next.getDate() === tomorrow.getDate();
    let prefix;
    if (sameDay) prefix = '今天';
    else if (isTomorrow) prefix = '明天';
    else prefix = `${pad(next.getMonth() + 1)}-${pad(next.getDate())}`;
    const time = `${pad(next.getHours())}:${pad(next.getMinutes())}`;
    const diffMs = next.getTime() - fromDate.getTime();
    const diffMin = Math.round(diffMs / 60000);
    let rel;
    if (diffMin < 60)        rel = `${diffMin} 分钟后`;
    else if (diffMin < 1440) rel = `${Math.round(diffMin / 60)} 小时后`;
    else                     rel = `${Math.round(diffMin / 1440)} 天后`;
    return { ok: true, label: `${prefix} ${time} · ${rel}`, next };
}

/** 常见预设, 便于快速选择 */
export const CRON_PRESETS = [
    { label: '每天 03:00', value: '0 3 * * *' },
    { label: '每天 04:00', value: '0 4 * * *' },
    { label: '每周一 03:00', value: '0 3 * * 1' },
    { label: '每 6 小时', value: '0 */6 * * *' },
    { label: '每 30 分钟', value: '*/30 * * * *' },
];
