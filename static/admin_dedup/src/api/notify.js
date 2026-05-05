// api/notify.js —— Telegram 通知配置
import { get, put } from './client.js';

export function getConfig() {
    return get('/notify/config');
}

/**
 * @param {Object} body { enabled, on_scan_complete, on_clean_complete, on_duplicate_found, on_error? }
 */
export function updateConfig(body) {
    return put('/notify/config', null, body);
}
