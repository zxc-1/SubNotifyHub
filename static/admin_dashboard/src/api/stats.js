import { getWithCache } from './client.js';

export function fetchStats(opts = {}) {
    return getWithCache('/stats', 'stats', opts);
}

export function fetchChart(range = 'week', opts = {}) {
    return getWithCache('/chart', `chart_${range}`, { params: { range }, ...opts });
}
