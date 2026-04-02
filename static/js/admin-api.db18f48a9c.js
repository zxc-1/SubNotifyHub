(function(global){
  'use strict';

  function buildError(message, extras = {}) {
    const err = new Error(message || 'Request failed');
    Object.assign(err, extras);
    return err;
  }

  async function parseResponseBody(response) {
    const contentType = (response.headers.get('content-type') || '').toLowerCase();
    if (contentType.includes('application/json')) {
      return await response.json();
    }
    const text = await response.text();
    try {
      return JSON.parse(text);
    } catch (_) {
      return { success: response.ok, data: text };
    }
  }

  function normalizeEnvelope(payload, fallbackOk) {
    if (payload && typeof payload === 'object') {
      if (typeof payload.success === 'boolean') return payload;
      if (typeof payload.ok === 'boolean') {
        return payload.ok
          ? { success: true, data: payload.data !== undefined ? payload.data : payload }
          : { success: false, error: payload.error || { message: payload.detail || 'Request failed' } };
      }
      if (payload.error) return { success: false, error: payload.error };
    }
    return { success: !!fallbackOk, data: payload };
  }

  async function requestEnvelope(url, options = {}, timeoutMs = 8000, throwOnError = false) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(url, {
        credentials: 'same-origin',
        signal: controller.signal,
        headers: {
          'Content-Type': 'application/json',
          ...(options.headers || {}),
        },
        ...options,
      });
      const payload = await parseResponseBody(response);
      const env = normalizeEnvelope(payload, response.ok);
      if (throwOnError && (!response.ok || env.success === false)) {
        const msg = env.error?.message || env.error?.detail || env.detail || response.statusText || 'Request failed';
        throw buildError(msg, { status: response.status, envelope: env, response });
      }
      return env;
    } finally {
      clearTimeout(timer);
    }
  }

  async function request(url, options = {}, timeoutMs = 8000) {
    const env = await requestEnvelope(url, options, timeoutMs, true);
    return env.data !== undefined ? env.data : null;
  }

  const http = {
    request,
    requestEnvelope,
    get(url, timeoutMs = 8000) { return request(url, { method: 'GET', headers: {} }, timeoutMs); },
    getEnvelope(url, timeoutMs = 8000) { return requestEnvelope(url, { method: 'GET', headers: {} }, timeoutMs, false); },
    post(url, body = {}, timeoutMs = 8000, extraOptions = {}) { return request(url, { method: 'POST', body: JSON.stringify(body), ...extraOptions }, timeoutMs); },
    put(url, body = {}, timeoutMs = 8000) { return request(url, { method: 'PUT', body: JSON.stringify(body) }, timeoutMs); },
    patch(url, body = {}, timeoutMs = 8000) { return request(url, { method: 'PATCH', body: JSON.stringify(body) }, timeoutMs); },
    delete(url, timeoutMs = 8000) { return request(url, { method: 'DELETE', headers: {} }, timeoutMs); },
  };

  function withQuery(url, params) {
    const qs = new URLSearchParams(params || {});
    const query = qs.toString();
    return query ? `${url}?${query}` : url;
  }

  global.adminApi = {
    http,
    auth: {
      login(payload, timeoutMs = 12000) { return http.post('/admin/login', payload, timeoutMs); },
      changePassword(payload, timeoutMs = 12000) { return http.post('/admin/change-password', payload, timeoutMs); },
      resetPassword(timeoutMs = 12000) { return http.post('/admin/reset-password', {}, timeoutMs); },
    },
    config: {
      get(timeoutMs = 12000) { return http.get('/admin/api/config/get', timeoutMs); },
      save(payload, timeoutMs = 12000) { return http.post('/admin/api/config/save', payload, timeoutMs); },
      testEmby(payload, timeoutMs = 12000) { return http.post('/admin/api/config/test/emby', payload, timeoutMs); },
      testCloud115(timeoutMs = 12000) { return http.get('/admin/api/config/test/cloud115', timeoutMs); },
      testMediahelp(timeoutMs = 12000) { return http.get('/admin/api/config/test/mediahelp', timeoutMs); },
      startCloud115Qr(payload, timeoutMs = 12000) { return http.post('/admin/api/config/cloud115/qrcode/start', payload, timeoutMs); },
      pollCloud115Qr(params, timeoutMs = 12000) { return http.get(withQuery('/admin/api/config/cloud115/qrcode/poll', params), timeoutMs); },
      pollCloud115QrEnvelope(params, timeoutMs = 12000) { return http.getEnvelope(withQuery('/admin/api/config/cloud115/qrcode/poll', params), timeoutMs); },
    },
    dashboard: {
      fetchStats(timeoutMs = 12000) { return http.get('/admin/api/dashboard/stats', timeoutMs); },
      fetchRecent(limit = 12, timeoutMs = 12000) { return http.get(`/admin/api/dashboard/recent?limit=${limit}`, timeoutMs); },
      fetchServices(timeoutMs = 12000) { return http.get('/admin/api/dashboard/services', timeoutMs); },
      refreshServices(timeoutMs = 12000) { return http.get('/admin/api/dashboard/services?refresh=1', timeoutMs); },
      fetchHotlist(limit = 3, timeoutMs = 12000) { return http.get(`/admin/api/dashboard/hotlist?limit=${limit}`, timeoutMs); },
      fetchChart(range = 'week', timeoutMs = 12000) { return http.get(`/admin/api/dashboard/chart?range=${encodeURIComponent(range)}`, timeoutMs); },
    },
    hotlist: {
      list(timeoutMs = 12000) { return http.get('/admin/api/hotlist/list', timeoutMs); },
      add(body, timeoutMs = 12000) { return http.post('/admin/api/hotlist/add', body, timeoutMs); },
      remove(chatId, listKey, timeoutMs = 12000) { return http.post('/admin/api/hotlist/delete', { chat_id: chatId, list_key: listKey }, timeoutMs); },
      patch(body, timeoutMs = 12000) { return http.post('/admin/api/hotlist/patch', body, timeoutMs); },
      backfillNext(chatId, listKey, start = 0, timeoutMs = 12000) { return http.post('/admin/api/hotlist/backfill-next', { chat_id: chatId, list_key: listKey, start }, timeoutMs); },
      fetchDefaultRules(timeoutMs = 12000) { return http.get('/admin/api/hotlist/default-rules', timeoutMs); },
      saveDefaultRules(rules, timeoutMs = 12000) { return http.put('/admin/api/hotlist/default-rules', { rules }, timeoutMs); },
    },
    dedup: {
      request(endpoint, options = {}, timeoutMs = 30000) {
        const normalized = String(endpoint || '');
        const url = normalized.startsWith('/admin/api/dedup') ? normalized : `/admin/api/dedup${normalized.startsWith('/') ? normalized : `/${normalized}`}`;
        const method = String(options.method || 'GET').toUpperCase();
        if (method === 'GET') return http.get(url, timeoutMs);
        if (method === 'POST') return http.post(url, options.body ? JSON.parse(options.body) : {}, timeoutMs, { headers: options.headers || {} });
        if (method === 'PUT') return http.put(url, options.body ? JSON.parse(options.body) : {}, timeoutMs);
        if (method === 'PATCH') return http.patch(url, options.body ? JSON.parse(options.body) : {}, timeoutMs);
        if (method === 'DELETE') return http.delete(url, timeoutMs);
        return http.request(url, { ...options, method }, timeoutMs);
      },
    },
    hdhive: {
      runCheckin(body, timeoutMs = 20000) { return http.post('/admin/api/hdhive/checkin/run', body || {}, timeoutMs); },
    },
  };
})(window);
