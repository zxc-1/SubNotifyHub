// api/clean.js —— 清理操作
import { get, post } from './client.js';

/**
 * 预览清理结果 (dry_run)
 * @param {Object} body { file_ids: [], action: 'move'|'trash'|'delete', target_dir }
 */
export function previewClean(body) {
    return post('/clean/preview', null, body);
}

/** 执行清理 */
export function executeClean(body) {
    return post('/clean/execute', null, body);
}

/** 兼容入口 (body.dry_run 控制) */
export function cleanFiles(body) {
    return post('/clean', null, body);
}

/** 导出当前扫描结果为 JSON */
export function exportDuplicates(opts = {}) {
    return get('/export', {
        task_id: opts.task_id,
        format: opts.format || 'json',
        include_recommended: opts.include_recommended || false,
    });
}
