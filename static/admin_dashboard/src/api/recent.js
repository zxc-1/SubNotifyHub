import { getWithCache } from './client.js';

export function fetchRecent(limit = 12, opts = {}) {
    return getWithCache('/recent', `recent_${limit}`, { params: { limit }, ...opts });
}

export function fetchPosters(limit = 24, opts = {}) {
    return getWithCache('/recent', `recent_${limit}`, { params: { limit }, ...opts });
}
