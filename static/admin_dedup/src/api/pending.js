// api/pending.js —— 待确认队列
import { get, post } from './client.js';

export function listPending({ page = 1, page_size = 20, status } = {}) {
    return get('/pending', { page, page_size, status });
}

export function approve(itemId) {
    return post(`/pending/${encodeURIComponent(itemId)}/approve`, null, { action: 'keep_new' });
}

export function reject(itemId) {
    return post(`/pending/${encodeURIComponent(itemId)}/reject`, null, { add_to_whitelist: false });
}

export function batchApprove(itemIds) {
    return post('/pending/batch/approve', null, { item_ids: itemIds });
}

export function batchReject(itemIds) {
    return post('/pending/batch/reject', null, { item_ids: itemIds });
}
