// api/batch.js —— 批量操作
import { post } from './client.js';

/**
 * 批量清理 (按推荐策略对多个 group 一次性执行)
 * @param {Object} body { group_ids: [], action: 'move'|'trash'|'delete', target_dir }
 */
export function batchClean(body) {
    return post('/clean/batch', null, body);
}

/**
 * 批量选择预览: 给定 group + 选择策略, 返回将被清理的 file_ids
 * @param {Object} body { group_ids: [], strategy: 'recommended'|'best_only'|... }
 */
export function previewSelection(body) {
    return post('/select/preview', null, body);
}
