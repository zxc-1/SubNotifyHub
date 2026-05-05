// Status Pill：服务连接状态胶囊
import { escapeHtml } from '../utils/escape.js';

const TEXT = {
    idle:    '未测试',
    loading: '检测中…',
    ok:      '已连接',
    warn:    '可疑',
    err:     '失败',
};

export function renderStatusPill({ status = 'idle', message, latencyMs } = {}) {
    const cls = ['idle', 'loading', 'ok', 'warn', 'err'].includes(status) ? status : 'idle';
    const baseText = TEXT[cls];
    let suffix = '';
    if (cls === 'ok' && Number.isFinite(latencyMs)) suffix = ` · ${Math.max(1, Math.round(latencyMs))}ms`;
    else if (message && (cls === 'err' || cls === 'warn')) suffix = ` · ${message}`;
    return `<span class="status-pill ${cls}">${escapeHtml(baseText + suffix)}</span>`;
}

// 就地刷新某个 status-pill 容器
export function setStatusPill(container, payload) {
    if (!container) return;
    container.outerHTML = renderStatusPill(payload);
}
