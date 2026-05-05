import { get, post } from './client.js';

// 后端：admin/routes_config.py
//   GET  /admin/api/config/get   -> { ok: true, config: {...}, ...meta }
//   POST /admin/api/config/save  -> { ok: true, flash: {...}, ... }
export function loadAll(timeoutMs = 12000) {
    return get('/get', {}, { timeoutMs });
}

export function saveAll(payload, timeoutMs = 12000) {
    return post('/save', payload, {}, { timeoutMs });
}
