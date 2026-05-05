// api/monitor.js —— 入库监控
import { get, post, put } from './client.js';

/** 获取监控配置 */
export function getConfig() {
    return get('/monitor/config');
}

/**
 * 更新监控配置
 * @param {Object} cfg { enabled: bool, strategy: 'notify'|'merge'|'keep_best'|'pending', score_threshold: number (0..1) }
 */
export function updateConfig(cfg) {
    return put('/monitor/config', null, cfg);
}

/** 获取监控日志列表 (limit ≤ 200) */
export function listLogs({ limit = 50 } = {}) {
    return get('/monitor/logs', { limit });
}

/** 获取待处理监控日志 */
export function listPending({ limit = 50 } = {}) {
    return get('/monitor/logs/pending', { limit });
}

/** 单条详情 */
export function getLog(logId) {
    return get(`/monitor/logs/${encodeURIComponent(logId)}`);
}

/** 行级动作: 合并版本 */
export function mergeLog(logId) {
    return post(`/monitor/logs/${encodeURIComponent(logId)}/merge`);
}

/** 行级动作: 留新 */
export function keepNew(logId) {
    return post(`/monitor/logs/${encodeURIComponent(logId)}/keep_new`);
}

/** 行级动作: 留旧 */
export function keepOld(logId) {
    return post(`/monitor/logs/${encodeURIComponent(logId)}/keep_old`);
}

/** 行级动作: 忽略 */
export function ignoreLog(logId) {
    return post(`/monitor/logs/${encodeURIComponent(logId)}/ignore`);
}

/**
 * 批量处理
 * @param {Object} body { log_ids: [], action: 'merge'|'keep_new'|'keep_old'|'ignore' }
 */
export function batchProcess(body) {
    return post('/monitor/logs/batch', null, body);
}
