import { fetchStats } from '../api/stats.js';
import { getCacheTimestamp } from '../api/client.js';
import { renderHeroStats, initHeroStatus } from '../components/heroStatus.js';
import { setLastSyncTimestamp } from '../components/syncStatus.js';
import * as ServiceCards from './overview/serviceCards.js';
import * as HotlistMini from './overview/hotlistMini.js';
import * as TrendBar from '../charts/trendBar.js';
import * as LibraryDonut from '../charts/libraryDonut.js';
import { state } from '../store/state.js';

async function refreshStats(opts = {}) {
    const result = await fetchStats(opts);
    state.stats = result?.data || null;
    renderHeroStats(state.stats);
    setLastSyncTimestamp(getCacheTimestamp('stats') || Date.now());
    return result;
}

export async function init() {
    initHeroStatus();
    await LibraryDonut.init();
    await Promise.allSettled([
        refreshStats(),
        ServiceCards.init(),
        HotlistMini.init(),
        TrendBar.init(),
    ]);
}

export async function refresh(opts = {}) {
    const results = await Promise.allSettled([
        refreshStats(opts),
        ServiceCards.refresh(opts),
        HotlistMini.refresh(opts),
        TrendBar.update(state.chart.range || 'week', opts),
    ]);
    return results;
}
