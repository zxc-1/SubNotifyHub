import { getWithCache } from './client.js';

export function fetchHotlist(limit = 3, opts = {}) {
    return getWithCache('/hotlist', `hotlist_${limit}`, opts);
}
