// api/operations.js —— 操作日志 + 撤销
import { get, post } from './client.js';

export function listOperations({ page = 1, page_size = 20, op_type } = {}) {
    return get('/operations', { page, page_size, op_type });
}

export function getOperation(opId) {
    return get(`/operations/${encodeURIComponent(opId)}`);
}

export function undoOperation(opId) {
    return post(`/operations/${encodeURIComponent(opId)}/undo`);
}
