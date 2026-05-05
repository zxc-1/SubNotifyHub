// api/schedule.js —— 定时任务
import { get, put, post } from './client.js';

export function getConfig() {
    return get('/schedule/config');
}

/**
 * @param {Object} body { enabled, scan_cron, clean_enabled, clean_cron, use_incremental }
 */
export function updateConfig(body) {
    return put('/schedule/config', null, body);
}

export function getStatus() {
    return get('/schedule/status');
}

/** 立即触发 (task_type 仅前端记录, 后端实际是 trigger_now) */
export function triggerNow(task_type = 'scan') {
    return post('/schedule/trigger', null, { task_type });
}
