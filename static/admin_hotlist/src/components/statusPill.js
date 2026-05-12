// components/statusPill.js —— 订阅状态 pill (active / paused / error)
import { escapeHtml } from '../utils/escape.js';

const TEXT = {
    active: '活跃',
    paused: '已暂停',
    error:  '异常',
    idle:   '从未推送',
};

export function deriveStatus(sub, snapshot) {
    const filters = (sub && sub.filters) || {};
    if (filters.notify_new_items === false) return 'paused';
    const lastErrTs = snapshot && Number(snapshot.last_error_ts || 0);
    const lastOkTs  = snapshot && Number(snapshot.last_success_ts || 0);
    if (lastErrTs && lastErrTs > lastOkTs) return 'error';
    if (!lastOkTs) return 'idle';
    return 'active';
}

export function renderStatusPill({ status = 'idle', message } = {}) {
    const cls = ['active', 'paused', 'error', 'idle'].includes(status) ? status : 'idle';
    const text = TEXT[cls] + (message ? ` · ${message}` : '');
    return `<span class="chip ${pillClass(cls)}">${escapeHtml(text)}</span>`;
}

function pillClass(s) {
    return ({ active: 'success', paused: '', error: 'error', idle: '' })[s] || '';
}
