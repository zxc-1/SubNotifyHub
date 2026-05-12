// api/client.js —— 统一调用 window.adminApi.hotlist (已由 admin-api.js 注入)
// 后端 envelope 由 ResponseEnvelopeMiddleware 解开, success=false 抛错。

export function errorMessage(e) {
    if (typeof window !== 'undefined' && typeof window.snhErrorMessage === 'function') {
        try { return window.snhErrorMessage(e); } catch {}
    }
    if (!e) return '操作失败';
    if (typeof e === 'string') return e;
    return e.message || (e.code ? `错误: ${e.code}` : '操作失败');
}

export function ok(payload) {
    return { ok: true, ...(payload && typeof payload === 'object' ? payload : {}) };
}

export function fail(e) {
    return { ok: false, detail: errorMessage(e) };
}
