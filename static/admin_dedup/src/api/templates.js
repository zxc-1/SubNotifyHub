// api/templates.js —— 规则模板 CRUD
import { get, post, put, del } from './client.js';

export function listTemplates() {
    return get('/templates');
}

export function getTemplate(name) {
    return get(`/templates/${encodeURIComponent(name)}`);
}

export function createTemplate(body) {
    return post('/templates', null, body);
}

export function deleteTemplate(name) {
    return del(`/templates/${encodeURIComponent(name)}`);
}

/** 切换激活模板 */
export function setActive(name) {
    return put('/templates/active', null, { name });
}
