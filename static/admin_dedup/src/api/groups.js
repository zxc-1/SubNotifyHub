// api/groups.js —— 重复组
import { get } from './client.js';

/**
 * @param {Object} opts {
 *   task_id, page, page_size,
 *   sort_by, sort_order,
 *   media_type, match_type, path_filter
 * }
 */
export function listGroups(opts = {}) {
    return get('/groups', {
        task_id: opts.task_id,
        page: opts.page || 1,
        page_size: opts.page_size || 20,
        sort_by: opts.sort_by || 'reclaimable_size',
        sort_order: opts.sort_order || 'desc',
        media_type: opts.media_type || null,
        match_type: opts.match_type || null,
        path_filter: opts.path_filter || null,
    });
}

export function getGroupDetail(groupId, taskId) {
    return get(`/groups/${encodeURIComponent(groupId)}`, { task_id: taskId });
}
