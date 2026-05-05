// api/files.js —— 单文件操作
import { get, post } from './client.js';

export function getFileDetail(fileId, taskId) {
    return get(`/files/${encodeURIComponent(fileId)}`, { task_id: taskId });
}

/** 设为推荐保留 */
export function setRecommended(fileId, taskId) {
    return post(`/files/${encodeURIComponent(fileId)}/recommend`, { task_id: taskId });
}

/** 单文件清理 */
export function cleanFile(fileId, body = {}) {
    return post(`/files/${encodeURIComponent(fileId)}/clean`, null, body);
}

/** 加白单文件 */
export function whitelistFile(fileId, taskId) {
    return post(`/files/${encodeURIComponent(fileId)}/whitelist`, { task_id: taskId });
}

/**
 * 批量将多个文件加入白名单. body: { file_ids, task_id? }
 * @returns {Promise<{success_count, failed_count, failed_ids, message}>}
 */
export function whitelistFilesBatch(fileIds, taskId) {
    return post('/files/whitelist/batch', null, {
        file_ids: fileIds,
        task_id: taskId || null,
    });
}

/** 缩略图 URL (后端返回 url 字符串, 前端 <img> 直接使用) */
export function getThumbnailUrl(fileId, taskId) {
    return get(`/files/${encodeURIComponent(fileId)}/thumbnail`, { task_id: taskId });
}
