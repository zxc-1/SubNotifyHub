// api/client.js —— admin_dedup 统一 fetch 客户端
// BASE 指向 canonical /admin/api/dedup (legacy /api/dedup 不再使用)
// envelope 解析与 NSFW (admin_crawler/src/api/client.js) 一致

const BASE = '/admin/api/dedup';

// SubNotifyHub 全局响应中间件返回
//   { success, data, error: { code, message, details? }, timestamp, trace_id }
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
        e.details = err.details;
        e.traceId = payload.trace_id;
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
        message = data.message || err.message || '';
        code = (err.details && err.details.payload && err.details.payload.code) || err.code || data.code || code;
    }
    const e = new Error(message || `HTTP ${r.status}`);
    e.code = code;
    e.status = r.status;
    if (r.status === 401) {
        const next = encodeURIComponent(location.pathname + location.search);
        location.href = `/admin/login?next=${next}`;
    }
    throw e;
}

function _buildUrl(path, params) {
    const url = new URL(BASE + path, location.origin);
    if (params) {
        Object.entries(params).forEach(([k, v]) => {
            if (v == null || v === '') return;
            if (Array.isArray(v)) v.forEach(x => url.searchParams.append(k, x));
            else url.searchParams.set(k, v);
        });
    }
    return url;
}

export async function get(path, params, { signal } = {}) {
    const url = _buildUrl(path, params);
    const r = await fetch(url, { signal, credentials: 'same-origin' });
    if (!r.ok) await _throwHttpError(r);
    return _unwrap(await r.json());
}

export async function post(path, params, body, { signal } = {}) {
    const url = _buildUrl(path, params);
    const r = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: body != null ? JSON.stringify(body) : null,
        signal,
    });
    if (!r.ok) await _throwHttpError(r);
    return _unwrap(await r.json());
}

export async function put(path, params, body, { signal } = {}) {
    const url = _buildUrl(path, params);
    const r = await fetch(url, {
        method: 'PUT',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: body != null ? JSON.stringify(body) : null,
        signal,
    });
    if (!r.ok) await _throwHttpError(r);
    return _unwrap(await r.json());
}

export async function del(path, params, { signal } = {}) {
    const url = _buildUrl(path, params);
    const r = await fetch(url, {
        method: 'DELETE',
        credentials: 'same-origin',
        signal,
    });
    if (!r.ok) await _throwHttpError(r);
    return _unwrap(await r.json());
}

export { BASE };
