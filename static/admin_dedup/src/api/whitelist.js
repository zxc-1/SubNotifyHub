// api/whitelist.js —— 白名单
import { get, post, del } from './client.js';

export function listWhitelist({ page = 1, page_size = 20 } = {}) {
    return get('/whitelist', { page, page_size });
}

/**
 * 添加文件到白名单
 * @param {Object} body { path, file_id?, reason? }
 */
export function addFile(body) {
    return post('/whitelist/file', null, body);
}

/**
 * 添加目录到白名单
 * @param {Object} body { path, reason? }
 */
export function addDirectory(body) {
    return post('/whitelist/directory', null, body);
}

export function removeItem(itemId) {
    return del(`/whitelist/${encodeURIComponent(itemId)}`);
}
