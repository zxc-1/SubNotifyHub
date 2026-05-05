// 与 admin_crawler/src/api/client.js 同形态：envelope unwrap + 错误透传
const BASE = '/admin/api/config';

function _unwrap(payload) {
    if (
        payload && typeof payload === 'object'
        && typeof payload.success === 'boolean'
        && ('data' in payload || 'error' in payload)
    ) {
        if (payload.success) return payload.data;
        const err = payload.error || {};
        const detailPayload = (err.details || {}).payload || {};
        const e = new Error(err.message || '操作失败');
        e.code = detailPayload.code || err.code || 'ERROR';
        throw e;
    }
    // 兼容历史 ok-shape：{ ok: true, ... }
    if (payload && typeof payload === 'object' && typeof payload.ok === 'boolean') {
        if (payload.ok) {
            const { ok, ...rest } = payload;
            return rest;
        }
        const e = new Error((payload.error && payload.error.message) || payload.detail || '操作失败');
        e.code = (payload.error && payload.error.code) || 'ERROR';
        throw e;
    }
    return payload;
}

async function _readErrorBody(r) {
    try {
        const text = await r.text();
        if (!text) return {};
        try { return JSON.parse(text); } catch { return { message: text }; }
    } catch {
        return {};
    }
}

async function _throwHttpError(r) {
    const data = await _readErrorBody(r);
    let message = '';
    let code = `HTTP_${r.status}`;
    if (data && typeof data === 'object') {
        const err = data.error || {};
        message = data.message || err.message || data.detail || '';
        code = (err.details && err.details.payload && err.details.payload.code) || err.code || data.code || code;
    }
    const e = new Error(message || `HTTP ${r.status}`);
    e.code = code;
    e.status = r.status;
    throw e;
}

function _abs(path) {
    return path.startsWith('http') ? path : BASE + path;
}

export async function get(path, params = {}, { timeoutMs = 12000 } = {}) {
    const url = new URL(_abs(path), location.origin);
    Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
        const r = await fetch(url, { credentials: 'same-origin', signal: ctl.signal });
        if (!r.ok) await _throwHttpError(r);
        return _unwrap(await r.json());
    } finally {
        clearTimeout(timer);
    }
}

export async function getEnvelope(path, params = {}, { timeoutMs = 12000 } = {}) {
    const url = new URL(_abs(path), location.origin);
    Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
        const r = await fetch(url, { credentials: 'same-origin', signal: ctl.signal });
        const text = await r.text();
        let payload = null;
        try { payload = JSON.parse(text); } catch { payload = { message: text }; }
        // 不解包，直接返回 envelope（poll 接口需要 status/error 信息）
        if (payload && typeof payload === 'object' && 'success' in payload) return payload;
        if (payload && typeof payload === 'object' && 'ok' in payload) {
            return payload.ok
                ? { success: true, data: { ...payload } }
                : { success: false, error: { message: payload.detail || 'Request failed' } };
        }
        return { success: r.ok, data: payload };
    } finally {
        clearTimeout(timer);
    }
}

export async function post(path, body = null, params = {}, { timeoutMs = 12000 } = {}) {
    const url = new URL(_abs(path), location.origin);
    Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
        const r = await fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: body ? JSON.stringify(body) : '{}',
            signal: ctl.signal,
        });
        if (!r.ok) await _throwHttpError(r);
        return _unwrap(await r.json());
    } finally {
        clearTimeout(timer);
    }
}
