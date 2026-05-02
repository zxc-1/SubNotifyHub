// HTTP 客户端：唯一的"上线开关"
//   开发：USE_MOCK = true，走 mock/router.js
//   上线：USE_MOCK = false，走 fetch(BASE + path)
const USE_MOCK = false;
const BASE = '/admin/crawler/v2/api';

let _mockResolve = null;
async function getMock() {
    if (!_mockResolve) {
        const m = await import('../../mock/router.js');
        _mockResolve = m.mockResolve;
    }
    return _mockResolve;
}

// SubNotifyHub 的全局响应中间件会把 BFF 返回值包成
//   { success: bool, data, error: { code, message, details? }, timestamp, trace_id }
// UI 这一层只关心：成功 → 直接拿 data；失败 → 抛 Error，并把 code/message 透给 toast。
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
    return payload;
}

// 网络层错误（HTTP 非 2xx 或 fetch 抛错）也走 envelope 解析；
// envelope 中间件正常情况下会把所有响应都包成 200 + envelope，
// 这里仍兜底处理 5xx 等极端情形。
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
    throw e;
}

export async function get(path, params = {}) {
    if (USE_MOCK) return (await getMock())('GET', path, params);
    const url = new URL(BASE + path, location.origin);
    Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
    const r = await fetch(url);
    if (!r.ok) await _throwHttpError(r);
    return _unwrap(await r.json());
}

export async function post(path, params = {}, body = null) {
    if (USE_MOCK) return (await getMock())('POST', path, params, body);
    const url = new URL(BASE + path, location.origin);
    Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
    const r = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : null,
    });
    if (!r.ok) await _throwHttpError(r);
    return _unwrap(await r.json());
}
