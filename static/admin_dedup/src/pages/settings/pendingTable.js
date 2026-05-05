// pages/settings/pendingTable.js —— 待确认队列 (单条 + 批量)
import { $, $$, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { Icons } from '../../components/icons.js';
import { state } from '../../store/state.js';
import { dateTime, num, bytes, score as fmtScore } from '../../utils/format.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError, toastInfo } from '../../components/toast.js';
import { confirmModal } from '../../components/modal.js';
import * as Pending from '../../api/pending.js';

let _root = null;

export function renderPendingTable(containerSelector) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('pending-card');
    _root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.alertTri} <span>待确认队列</span> <span class="chip warning" id="pd-count">0</span></div>
                <div class="dedup-card-actions">
                    <button class="btn btn-ghost btn-sm" data-act="refresh">${Icons.refresh}</button>
                    <button class="btn btn-secondary btn-sm" data-act="batch-approve" disabled>${Icons.check} 批量确认</button>
                    <button class="btn btn-ghost btn-sm" data-act="batch-reject" disabled>${Icons.x} 批量拒绝</button>
                </div>
            </div>
            <div class="dedup-card-body" style="padding:0">
                <div class="pd-wrap" id="pd-wrap"><div class="empty-state"><p>加载中…</p></div></div>
                <div class="dedup-pager" id="pd-pager"></div>
            </div>
        </div>
    `;
    on(_root, 'click', handleClick);
    on(_root, 'change', handleSelectChange);
}

function renderRows(items) {
    if (!items.length) return `<div class="empty-state"><h3>队列为空</h3><p>当监控策略为「加入待确认」时, 重复事件会出现在这里</p></div>`;
    return `
        <table class="dt-table pd-table">
            <thead><tr>
                <th style="width:36px"><input type="checkbox" id="pd-check-all" /></th>
                <th>新文件</th>
                <th>对照</th>
                <th style="width:90px">匹配</th>
                <th style="width:140px">时间</th>
                <th style="width:170px"></th>
            </tr></thead>
            <tbody>
                ${items.map(it => {
                    const newFile = it.new_file || {};
                    const exFiles = it.existing_files || [];
                    const ex0 = exFiles[0] || {};
                    return `
                    <tr data-item-id="${escapeHtml(it.item_id)}">
                        <td><input type="checkbox" class="pd-check" /></td>
                        <td>
                            <div class="evt-title">${escapeHtml(newFile.name || '(unnamed)')}</div>
                            <div class="evt-path">${escapeHtml(newFile.path || '')}</div>
                            <div class="evt-meta">
                                ${newFile.size ? `<span>${bytes(newFile.size)}</span><span class="pip">·</span>` : ''}
                                ${newFile.quality_score != null ? `<span>评分 <b>${fmtScore(newFile.quality_score)}</b></span>` : ''}
                            </div>
                        </td>
                        <td>
                            ${exFiles.length ? `
                                <div class="evt-title" style="font-weight:500">${escapeHtml(ex0.name || '')}</div>
                                <div class="evt-path">${escapeHtml(ex0.path || '')}</div>
                                <div class="evt-meta">
                                    ${ex0.size ? `<span>${bytes(ex0.size)}</span><span class="pip">·</span>` : ''}
                                    ${ex0.quality_score != null ? `<span>评分 <b>${fmtScore(ex0.quality_score)}</b></span>` : ''}
                                    ${exFiles.length > 1 ? `<span class="pip">·</span><span>+${exFiles.length - 1}</span>` : ''}
                                </div>
                            ` : '<span class="muted">--</span>'}
                        </td>
                        <td>
                            <span class="chip ${it.match_type === 'exact' ? 'success' : ''}">${escapeHtml(it.match_type || '?')}</span>
                            ${it.similarity_score != null ? `<div class="muted" style="font-size:11px;margin-top:4px">${(it.similarity_score * 100).toFixed(0)}%</div>` : ''}
                        </td>
                        <td><span class="muted">${escapeHtml(dateTime(it.created_at))}</span></td>
                        <td class="dt-row-actions">
                            <button class="btn btn-secondary btn-xs" data-act="approve">${Icons.check} 确认</button>
                            <button class="btn btn-ghost btn-xs"     data-act="reject">${Icons.x} 拒绝</button>
                        </td>
                    </tr>`;
                }).join('')}
            </tbody>
        </table>
    `;
}

function renderPager(total, page, pageSize) {
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const pager = $('#pd-pager');
    if (!pager) return;
    if (total === 0) { pager.innerHTML = ''; return; }
    pager.innerHTML = `
        <button class="btn btn-secondary btn-sm" data-act="prev" ${page <= 1 ? 'disabled' : ''}>上一页</button>
        <span class="pager-info">${page} / ${totalPages} · 共 ${num(total)}</span>
        <button class="btn btn-secondary btn-sm" data-act="next" ${page >= totalPages ? 'disabled' : ''}>下一页</button>
    `;
}

function getSelected() {
    return $$('.pd-check', _root)
        .filter(cb => cb.checked)
        .map(cb => cb.closest('[data-item-id]')?.getAttribute('data-item-id'))
        .filter(Boolean);
}

function syncBatchButtons() {
    const ids = getSelected();
    const ba = _root.querySelector('[data-act="batch-approve"]');
    const br = _root.querySelector('[data-act="batch-reject"]');
    if (ba) ba.disabled = ids.length === 0;
    if (br) br.disabled = ids.length === 0;
}

export async function reload() {
    const wrap = $('#pd-wrap');
    if (!wrap) return;
    markLoading();
    const { page, pageSize } = state.settings.pending;
    try {
        const data = await Pending.listPending({ page, page_size: pageSize });
        markSynced();
        const items = data.items || [];
        state.settings.pending.items = items;
        state.settings.pending.total = data.total_count || 0;
        wrap.innerHTML = renderRows(items);
        renderPager(state.settings.pending.total, page, pageSize);
        const cnt = $('#pd-count');
        if (cnt) cnt.textContent = String(state.settings.pending.total);
        syncBatchButtons();
    } catch (err) {
        markError(err.code);
        wrap.innerHTML = `<div class="empty-state"><h3>加载失败</h3><p>${escapeHtml(err.message)}</p></div>`;
        toastError(`加载待确认队列失败: ${err.message}`);
    }
}

function handleSelectChange(e) {
    if (e.target.id === 'pd-check-all') {
        const all = e.target.checked;
        $$('.pd-check', _root).forEach(cb => { cb.checked = all; });
    }
    syncBatchButtons();
}

async function handleClick(e) {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');
    if (act === 'refresh') return reload();
    if (act === 'prev') {
        if (state.settings.pending.page > 1) {
            state.settings.pending.page -= 1;
            return reload();
        }
        return;
    }
    if (act === 'next') {
        const totalPages = Math.max(1, Math.ceil(state.settings.pending.total / state.settings.pending.pageSize));
        if (state.settings.pending.page < totalPages) {
            state.settings.pending.page += 1;
            return reload();
        }
        return;
    }

    const tr = btn.closest('[data-item-id]');
    if (act === 'approve' && tr) {
        const id = tr.getAttribute('data-item-id');
        btn.disabled = true;
        try {
            markLoading();
            await Pending.approve(id);
            markSynced();
            toastSuccess('已确认');
            await reload();
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            btn.disabled = false;
        }
        return;
    }
    if (act === 'reject' && tr) {
        const id = tr.getAttribute('data-item-id');
        btn.disabled = true;
        try {
            markLoading();
            await Pending.reject(id);
            markSynced();
            toastInfo('已拒绝');
            await reload();
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            btn.disabled = false;
        }
        return;
    }
    if (act === 'batch-approve') {
        const ids = getSelected();
        if (!ids.length) return;
        const ok = await confirmModal({
            title: `批量确认 ${ids.length} 条?`,
            bodyText: '将按当前监控策略对所选项执行处理。',
            confirmText: '确认',
        });
        if (!ok) return;
        btn.disabled = true;
        try {
            markLoading();
            const res = await Pending.batchApprove(ids);
            markSynced();
            toastSuccess(`成功 ${res.success_count || 0} · 失败 ${res.failed_count || 0}`);
            await reload();
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            syncBatchButtons();
        }
        return;
    }
    if (act === 'batch-reject') {
        const ids = getSelected();
        if (!ids.length) return;
        const ok = await confirmModal({
            title: `批量拒绝 ${ids.length} 条?`,
            confirmText: '拒绝',
        });
        if (!ok) return;
        btn.disabled = true;
        try {
            markLoading();
            const res = await Pending.batchReject(ids);
            markSynced();
            toastInfo(`成功 ${res.success_count || 0} · 失败 ${res.failed_count || 0}`);
            await reload();
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            syncBatchButtons();
        }
        return;
    }
}

/** 暴露给 cmdPalette / 顶部 hero 用 */
export function getPendingCount() {
    return state.settings.pending.total || 0;
}
