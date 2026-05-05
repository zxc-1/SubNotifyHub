// pages/settings/operationsTable.js —— 操作日志 + 撤销
import { $, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { Icons } from '../../components/icons.js';
import { state } from '../../store/state.js';
import { dateTime, num, bytes, relativeTime } from '../../utils/format.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError, toastInfo } from '../../components/toast.js';
import { confirmModal } from '../../components/modal.js';
import * as Operations from '../../api/operations.js';

let _root = null;

const OP_TYPE_LABEL = {
    move:   { text: '移动', cls: '' },
    trash:  { text: '回收站', cls: 'warning' },
    delete: { text: '删除', cls: 'error' },
    clean:  { text: '清理', cls: '' },
    whitelist: { text: '加白', cls: 'success' },
};

const STATUS_LABEL = {
    success:   { text: '已完成', cls: 'success' },
    completed: { text: '已完成', cls: 'success' },
    partial:   { text: '部分成功', cls: 'warning' },
    failed:    { text: '失败', cls: 'error' },
    undone:    { text: '已撤销', cls: '' },
};

function badge(map, key) {
    const m = map[String(key || '').toLowerCase()];
    if (!m) return `<span class="chip">${escapeHtml(String(key || '--'))}</span>`;
    return `<span class="chip ${m.cls}">${m.text}</span>`;
}

export function renderOperationsTable(containerSelector) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('operations-card');
    _root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.list} <span>操作日志</span></div>
                <div class="dedup-card-actions">
                    <button class="btn btn-ghost btn-sm" data-act="refresh">${Icons.refresh}</button>
                </div>
            </div>
            <div class="dedup-card-body" style="padding:0">
                <div class="ops-wrap" id="ops-wrap"><div class="empty-state"><p>加载中…</p></div></div>
                <div class="dedup-pager" id="ops-pager"></div>
            </div>
        </div>
    `;
    on(_root, 'click', handleClick);
}

function renderRows(items) {
    if (!items.length) return `<div class="empty-state"><h3>暂无操作日志</h3></div>`;
    return `
        <table class="dt-table">
            <thead><tr>
                <th style="width:90px">类型</th>
                <th style="width:140px">时间</th>
                <th style="width:80px">文件</th>
                <th style="width:120px">大小</th>
                <th style="width:100px">状态</th>
                <th style="width:130px">撤销前可用</th>
                <th style="width:90px"></th>
            </tr></thead>
            <tbody>
                ${items.map(log => {
                    const undoLeft = log.can_undo ? '可撤销' : (log.undone_at ? '已撤销' : '不可撤销');
                    return `
                    <tr data-op-id="${escapeHtml(log.op_id)}">
                        <td>${badge(OP_TYPE_LABEL, log.op_type)}</td>
                        <td><span class="muted">${escapeHtml(dateTime(log.created_at))}</span><br><span class="faint" style="font-size:11px;color:var(--faint)">${escapeHtml(relativeTime(log.created_at))}</span></td>
                        <td>${num(log.file_count)}</td>
                        <td>${bytes(log.total_size)}</td>
                        <td>${badge(STATUS_LABEL, log.status)}</td>
                        <td>${escapeHtml(undoLeft)}</td>
                        <td class="dt-row-actions">
                            ${log.can_undo ? `<button class="btn btn-secondary btn-xs" data-act="undo">${Icons.undo} 撤销</button>` : ''}
                        </td>
                    </tr>`;
                }).join('')}
            </tbody>
        </table>
    `;
}

function renderPager(total, page, pageSize) {
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const pager = $('#ops-pager');
    if (!pager) return;
    if (total === 0) { pager.innerHTML = ''; return; }
    pager.innerHTML = `
        <button class="btn btn-secondary btn-sm" data-act="prev" ${page <= 1 ? 'disabled' : ''}>上一页</button>
        <span class="pager-info">${page} / ${totalPages} · 共 ${num(total)}</span>
        <button class="btn btn-secondary btn-sm" data-act="next" ${page >= totalPages ? 'disabled' : ''}>下一页</button>
    `;
}

export async function reload() {
    const wrap = $('#ops-wrap');
    if (!wrap) return;
    markLoading();
    const { page, pageSize } = state.settings.operations;
    try {
        const data = await Operations.listOperations({ page, page_size: pageSize });
        markSynced();
        const items = data.logs || [];
        state.settings.operations.items = items;
        state.settings.operations.total = data.total_count || 0;
        wrap.innerHTML = renderRows(items);
        renderPager(state.settings.operations.total, page, pageSize);
    } catch (err) {
        markError(err.code);
        wrap.innerHTML = `<div class="empty-state"><h3>加载失败</h3><p>${escapeHtml(err.message)}</p></div>`;
        toastError(`加载操作日志失败: ${err.message}`);
    }
}

async function handleClick(e) {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');
    if (act === 'refresh') return reload();
    if (act === 'prev') {
        if (state.settings.operations.page > 1) {
            state.settings.operations.page -= 1;
            return reload();
        }
        return;
    }
    if (act === 'next') {
        const totalPages = Math.max(1, Math.ceil(state.settings.operations.total / state.settings.operations.pageSize));
        if (state.settings.operations.page < totalPages) {
            state.settings.operations.page += 1;
            return reload();
        }
        return;
    }
    if (act === 'undo') {
        const tr = btn.closest('[data-op-id]');
        if (!tr) return;
        const opId = tr.getAttribute('data-op-id');
        const ok = await confirmModal({
            title: '撤销该操作?',
            bodyText: '将把已清理文件恢复到原位置。仅 5 分钟内可撤销, 超出时间窗后失败。',
            confirmText: '撤销',
        });
        if (!ok) return;
        btn.disabled = true;
        try {
            markLoading();
            await Operations.undoOperation(opId);
            markSynced();
            toastSuccess('操作已撤销');
            await reload();
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            btn.disabled = false;
        }
    }
}
