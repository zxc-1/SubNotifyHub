// pages/monitor/eventTimeline.js —— 事件时间轴 (按时间倒序; 行内 inline 操作: 合并/留新/留旧/忽略; 详情)
import { $, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { score as fmtScore, relativeTime, dateTime } from '../../utils/format.js';
import { Icons } from '../../components/icons.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError, toastInfo } from '../../components/toast.js';
import { confirmModal } from '../../components/modal.js';
import * as Monitor from '../../api/monitor.js';

let _root = null;
let _onAfterAction = null;

const ACTION_LABEL = {
    merged:     { text: '已合并', cls: 'success' },
    merge_versions: { text: '已合并', cls: 'success' },
    keep_new:   { text: '留新', cls: 'success' },
    kept_new:   { text: '留新', cls: 'success' },
    keep_old:   { text: '留旧', cls: 'success' },
    kept_existing: { text: '留旧', cls: 'success' },
    ignored:    { text: '已忽略', cls: '' },
    pending:    { text: '待确认', cls: 'warning' },
    notified:   { text: '仅通知', cls: 'info' },
    auto:       { text: '自动处理', cls: 'success' },
};

const STATUS_LABEL = {
    pending: { text: '待处理', cls: 'warning' },
    handled: { text: '已处理', cls: 'success' },
    ignored: { text: '已忽略', cls: '' },
};

function badge(action, status) {
    const a = ACTION_LABEL[String(action || '').toLowerCase()];
    if (a) return `<span class="chip ${a.cls}">${a.text}</span>`;
    const s = STATUS_LABEL[String(status || '').toLowerCase()];
    if (s) return `<span class="chip ${s.cls}">${s.text}</span>`;
    return '';
}

function scoreCmp(newScore, oldScore) {
    const ns = fmtScore(newScore);
    const os = fmtScore(oldScore);
    let diff = '';
    if (newScore != null && oldScore != null && Number.isFinite(newScore) && Number.isFinite(oldScore)) {
        const d = newScore - oldScore;
        if (d > 0) diff = `<span class="score-up">+${d.toFixed(1)}</span>`;
        else if (d < 0) diff = `<span class="score-down">${d.toFixed(1)}</span>`;
        else diff = `<span class="score-flat">±0</span>`;
    }
    return `<span class="score-pair"><b>${ns}</b> vs <span class="muted">${os}</span> ${diff}</span>`;
}

function isPending(log) {
    return String(log.result || '').toLowerCase() === 'pending'
        || String(log.action_taken || '').toLowerCase() === 'pending';
}

function renderEventRow(log) {
    const time = dateTime(log.timestamp);
    const rel = relativeTime(log.timestamp);
    const pending = isPending(log);
    return `
        <article class="evt-row${pending ? ' is-pending' : ''}" data-log-id="${escapeHtml(log.log_id || '')}">
            <div class="evt-left">
                <div class="evt-time" title="${escapeHtml(time)}">${escapeHtml(rel)}</div>
                ${badge(log.action_taken, log.result)}
            </div>
            <div class="evt-mid">
                <div class="evt-title">${escapeHtml(log.file_name || '(unnamed)')}</div>
                <div class="evt-path">${escapeHtml(log.file_path || '')}</div>
                <div class="evt-meta">
                    ${log.media_id ? `<span>${escapeHtml(log.media_id)}</span>` : ''}
                    ${log.duplicate_of ? `<span class="pip">·</span><span>对比 <code>${escapeHtml(String(log.duplicate_of).slice(-12))}</code></span>` : ''}
                    ${(log.new_score != null || log.existing_score != null) ? `<span class="pip">·</span>${scoreCmp(log.new_score, log.existing_score)}` : ''}
                </div>
            </div>
            <div class="evt-actions">
                ${pending ? `
                    <button class="btn btn-secondary btn-xs" data-act="merge"    title="保留两份, 都进入媒体库">合并</button>
                    <button class="btn btn-secondary btn-xs" data-act="keep_new" title="保留新版, 旧版进待清理">留新</button>
                    <button class="btn btn-secondary btn-xs" data-act="keep_old" title="保留旧版, 新版进待清理">留旧</button>
                    <button class="btn btn-ghost btn-xs"     data-act="ignore"   title="不处理, 仅记录">忽略</button>
                ` : `
                    <button class="btn btn-ghost btn-xs" data-act="detail">详情</button>
                `}
            </div>
        </article>
    `;
}

function renderEmpty() {
    return `<div class="empty-state"><h3>暂无监控事件</h3><p>启用监控后, 新入库被检出重复时会出现在这里</p></div>`;
}

export function renderEventTimeline(containerSelector, { onAfterAction } = {}) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('monitor-timeline');
    _onAfterAction = onAfterAction || null;
    on(_root, 'click', handleClick);
}

export function updateEventTimeline(logs = []) {
    if (!_root) return;
    if (!logs || !logs.length) { _root.innerHTML = renderEmpty(); return; }
    _root.innerHTML = logs.map(renderEventRow).join('');
}

async function handleClick(e) {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const row = btn.closest('[data-log-id]');
    if (!row) return;
    const logId = row.getAttribute('data-log-id');
    const act = btn.getAttribute('data-act');
    if (!logId) return;
    btn.disabled = true;
    try {
        if (act === 'detail') {
            await showDetail(logId);
        } else if (act === 'ignore') {
            const ok = await confirmModal({
                title: '忽略该记录?',
                bodyText: '忽略后, 该记录不会再触发自动处理。',
                confirmText: '忽略',
            });
            if (!ok) return;
            markLoading();
            await Monitor.ignoreLog(logId);
            markSynced();
            toastInfo('已忽略');
            if (typeof _onAfterAction === 'function') _onAfterAction();
        } else if (act === 'merge') {
            markLoading();
            await Monitor.mergeLog(logId);
            markSynced();
            toastSuccess('已合并版本');
            if (typeof _onAfterAction === 'function') _onAfterAction();
        } else if (act === 'keep_new') {
            markLoading();
            await Monitor.keepNew(logId);
            markSynced();
            toastSuccess('已保留新版');
            if (typeof _onAfterAction === 'function') _onAfterAction();
        } else if (act === 'keep_old') {
            markLoading();
            await Monitor.keepOld(logId);
            markSynced();
            toastSuccess('已保留旧版');
            if (typeof _onAfterAction === 'function') _onAfterAction();
        }
    } catch (err) {
        markError(err.code);
        toastError(err.message);
    } finally {
        btn.disabled = false;
    }
}

async function showDetail(logId) {
    markLoading();
    try {
        const log = await Monitor.getLog(logId);
        markSynced();
        const safeHtml = `
            <div class="modal-body">
                <div style="font-size:13px;color:var(--muted);margin-bottom:8px">${escapeHtml(dateTime(log.timestamp))}</div>
                <h4 style="margin-bottom:4px">${escapeHtml(log.file_name || '(unnamed)')}</h4>
                <div style="font-family:ui-monospace,Menlo,monospace;color:var(--faint);font-size:12px;margin-bottom:14px;word-break:break-all">${escapeHtml(log.file_path || '')}</div>
                <div class="dedup-drawer-summary" style="margin:0">
                    ${log.media_id ? `<div>媒体 ID: <b>${escapeHtml(log.media_id)}</b></div>` : ''}
                    ${log.duplicate_of ? `<div>重复对照: <code>${escapeHtml(log.duplicate_of)}</code></div>` : ''}
                    <div>评分对比: ${scoreCmp(log.new_score, log.existing_score)}</div>
                    <div>动作: ${badge(log.action_taken, log.result)}</div>
                </div>
            </div>`;
        showHtmlModal('监控记录详情', safeHtml);
    } catch (err) {
        markError(err.code);
        toastError(err.message);
    }
}

function showHtmlModal(title, safeHtml) {
    const id = 'monitor-detail-modal-' + Date.now();
    const overlay = document.createElement('div');
    overlay.id = id;
    overlay.className = 'modal-overlay';
    overlay.innerHTML = `
        <div class="modal modal-md" role="dialog" aria-modal="true">
            <div class="modal-header">
                <h3>${escapeHtml(title)}</h3>
                <button class="modal-close" data-close="${id}" aria-label="关闭">×</button>
            </div>
            ${safeHtml}
            <div class="modal-footer">
                <button class="btn btn-secondary" data-close="${id}">关闭</button>
            </div>
        </div>`;
    document.body.appendChild(overlay);
    overlay.classList.add('open');
    document.body.classList.add('modal-open');
    on(overlay, 'click', (e) => {
        if (e.target === overlay || e.target.closest('[data-close]')) {
            overlay.remove();
            if (!document.querySelector('.modal-overlay.open')) document.body.classList.remove('modal-open');
        }
    });
}
