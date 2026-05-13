const BASE = '/admin/api/dashboard';
const CACHE_PREFIX = 'snh_dash_';
const CACHE_TTL = 5 * 60 * 1000;

function _normalizeSuccess(payload) {
    return {
        data: payload.data,
        partial: !!payload.partial,
        degraded: payload.degraded_components || [],
        timestamp: payload.timestamp || null,
    };
}

function _unwrap(payload) {
    if (
        payload && typeof payload === 'object'
        && typeof payload.success === 'boolean'
        && ('data' in payload || 'error' in payload)
    ) {
        if (payload.success) return _normalizeSuccess(payload);
        const err = payload.error || {};
        const e = new Error(err.message || '操作失败');
        e.code = err.code || payload.code || 'ERROR';
        throw e;
    }
    return { data: payload, partial: false, degraded: [], timestamp: null };
}

async function _readErrorBody(response) {
    try {
        const text = await response.text();
        if (!text) return {};
        try { return JSON.parse(text); } catch { return { message: text }; }
    } catch {
        return {};
    }
}

async function _throwHttpError(response) {
    const data = await _readErrorBody(response);
    const err = data.error || {};
    const message = err.message || data.message || `HTTP ${response.status}`;
    const e = new Error(message);
    e.code = err.code || data.code || `HTTP_${response.status}`;
    e.status = response.status;
    throw e;
}

function _cacheStorageKey(cacheKey) {
    return `${CACHE_PREFIX}${cacheKey}`;
}

function _readCache(cacheKey) {
    try {
        const raw = localStorage.getItem(_cacheStorageKey(cacheKey));
        if (!raw) return null;
        return JSON.parse(raw);
    } catch {
        return null;
    }
}

function _writeCache(cacheKey, value) {
    try {
        localStorage.setItem(_cacheStorageKey(cacheKey), JSON.stringify({ value, ts: Date.now(), ttl: CACHE_TTL }));
    } catch (error) {
        console.warn('dashboard cache write failed:', error);
    }
}

function _isFresh(entry) {
    if (!entry || !entry.ts) return false;
    return Date.now() - entry.ts <= (entry.ttl || CACHE_TTL);
}

export async function get(path, params = {}) {
    const url = new URL(BASE + path, window.location.origin);
    Object.entries(params || {}).forEach(([key, value]) => {
        if (value != null) url.searchParams.set(key, value);
    });
    const response = await fetch(url, { credentials: 'same-origin' });
    if (!response.ok) await _throwHttpError(response);
    return _unwrap(await response.json());
}

export async function getWithCache(path, cacheKey, opts = {}) {
    const { forceRefresh = false, params = {} } = opts;
    const cached = _readCache(cacheKey);
    if (cached && _isFresh(cached) && !forceRefresh) {
        return { ...cached.value, fromCache: true, isStale: false, cacheKey };
    }

    if (cached && !forceRefresh) {
        get(path, params).then((fresh) => {
            _writeCache(cacheKey, fresh);
            window.dispatchEvent(new CustomEvent('dashboard:cache-refreshed', { detail: { cacheKey, value: fresh } }));
        }).catch((error) => {
            console.warn(`background refresh failed for ${cacheKey}:`, error);
        });
        return { ...cached.value, fromCache: true, isStale: true, cacheKey };
    }

    const fresh = await get(path, params);
    _writeCache(cacheKey, fresh);
    return { ...fresh, fromCache: false, isStale: false, cacheKey };
}

export function getCacheTimestamp(cacheKey) {
    return _readCache(cacheKey)?.ts || null;
}

export function clearCache() {
    Object.keys(localStorage)
        .filter((key) => key.startsWith(CACHE_PREFIX))
        .forEach((key) => localStorage.removeItem(key));
}
