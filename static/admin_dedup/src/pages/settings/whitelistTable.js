// pages/settings/whitelistTable.js —— 白名单表格 (添加文件/目录, 分页, 删除)
import { $, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { Icons } from '../../components/icons.js';
import { state } from '../../store/state.js';
import { dateTime, num } from '../../utils/format.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError, toastInfo } from '../../components/toast.js';
import { confirmModal, openModal, closeModal } from '../../components/modal.js';
import * as Whitelist from '../../api/whitelist.js';

let _root = null;
const ADD_MODAL_ID = 'wl-add-modal';

export function renderWhitelistTable(containerSelector) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('whitelist-card');
    _root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.shield} <span>白名单</span></div>
                <div class="dedup-card-actions">
                    <button class="btn btn-secondary btn-sm" data-act="add-file">${Icons.plus} 文件</button>
                    <button class="btn btn-secondary btn-sm" data-act="add-dir">${Icons.plus} 目录</button>
                </div>
            </div>
            <div class="dedup-card-body" style="padding:0">
                <div class="wl-table-wrap" id="wl-table-wrap"><div class="empty-state"><p>加载中…</p></div></div>
                <div class="dedup-pager" id="wl-pager"></div>
            </div>
        </div>
    `;
    ensureAddModal();
    on(_root, 'click', handleClick);
}

function ensureAddModal() {
    if ($('#' + ADD_MODAL_ID)) return;
    const overlay = document.createElement('div');
    overlay.id = ADD_MODAL_ID;
    overlay.className = 'modal-overlay';
    overlay.innerHTML = `
        <div class="modal modal-md" role="dialog" aria-modal="true">
            <div class="modal-header">
                <h3 id="wl-add-title">添加到白名单</h3>
                <button class="modal-close" data-close="${ADD_MODAL_ID}" aria-label="关闭">×</button>
            </div>
            <div class="modal-body">
                <div class="form-field">
                    <label class="form-label">路径</label>
                    <input type="text" class="form-input code" id="wl-add-path" placeholder="/媒体/电影/My Title.mkv" autocomplete="off" spellcheck="false" autocapitalize="off" />
                    <span class="form-hint">支持完整路径; 目录类型按前缀匹配</span>
                </div>
                <div class="form-field" style="margin-top:12px">
                    <label class="form-label">原因 (可选)</label>
                    <input type="text" class="form-input" id="wl-add-reason" placeholder="例: 预告片不去重" autocomplete="off" />
                </div>
            </div>
            <div class="modal-footer">
                <button class="btn btn-secondary" data-close="${ADD_MODAL_ID}">取消</button>
                <button class="btn btn-primary" id="wl-add-confirm">添加</button>
            </div>
        </div>`;
    document.body.appendChild(overlay);
    on(overlay, 'click', (e) => { if (e.target === overlay) closeModal(ADD_MODAL_ID); });
    on($('#wl-add-confirm', overlay), 'click', () => submitAdd(overlay.dataset.kind));
}

async function submitAdd(kind) {
    const path = $('#wl-add-path').value.trim();
    const reason = $('#wl-add-reason').value.trim();
    if (!path) { toastError('请填写路径'); $('#wl-add-path')?.focus(); return; }
    markLoading();
    try {
        if (kind === 'dir') {
            await Whitelist.addDirectory({ path, reason });
        } else {
            await Whitelist.addFile({ path, reason });
        }
        markSynced();
        toastSuccess('已加入白名单');
        closeModal(ADD_MODAL_ID);
        $('#wl-add-path').value = '';
        $('#wl-add-reason').value = '';
        state.settings.whitelist.page = 1;
        await reload();
    } catch (err) {
        markError(err.code);
        toastError(err.message);
    }
}

function openAddModal(kind) {
    const overlay = $('#' + ADD_MODAL_ID);
    if (!overlay) return;
    overlay.dataset.kind = kind;
    $('#wl-add-title').textContent = kind === 'dir' ? '添加目录到白名单' : '添加文件到白名单';
    openModal(ADD_MODAL_ID);
}

function renderRows(items) {
    if (!items.length) return `<div class="empty-state"><h3>白名单为空</h3><p>从重复组抽屉的「加白」按钮可快速添加</p></div>`;
    return `
        <table class="dt-table">
            <thead><tr>
                <th style="width:60px">类型</th>
                <th>路径</th>
                <th style="width:140px">添加于</th>
                <th>原因</th>
                <th style="width:60px"></th>
            </tr></thead>
            <tbody>
                ${items.map(it => `
                    <tr>
                        <td><span class="chip ${it.item_type === 'directory' ? 'info' : ''}">${it.item_type === 'directory' ? '目录' : '文件'}</span></td>
                        <td><code style="font-family:ui-monospace,Menlo,monospace;font-size:12px">${escapeHtml(it.path || '')}</code></td>
                        <td>${escapeHtml(dateTime(it.added_at))}</td>
                        <td>${escapeHtml(it.reason || '')}</td>
                        <td class="dt-row-actions">
                            <button class="btn btn-ghost btn-xs" data-act="remove" data-item-id="${escapeHtml(it.item_id)}" aria-label="删除">${Icons.trash}</button>
                        </td>
                    </tr>
                `).join('')}
            </tbody>
        </table>
    `;
}

function renderPager(total, page, pageSize) {
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const pager = $('#wl-pager');
    if (!pager) return;
    if (total === 0) { pager.innerHTML = ''; return; }
    pager.innerHTML = `
        <button class="btn btn-secondary btn-sm" data-act="prev" ${page <= 1 ? 'disabled' : ''}>上一页</button>
        <span class="pager-info">${page} / ${totalPages} · 共 ${num(total)}</span>
        <button class="btn btn-secondary btn-sm" data-act="next" ${page >= totalPages ? 'disabled' : ''}>下一页</button>
    `;
}

export async function reload() {
    const wrap = $('#wl-table-wrap');
    if (!wrap) return;
    markLoading();
    const { page, pageSize } = state.settings.whitelist;
    try {
        const data = await Whitelist.listWhitelist({ page, page_size: pageSize });
        markSynced();
        const items = data.items || [];
        state.settings.whitelist.items = items;
        state.settings.whitelist.total = data.total_count || 0;
        wrap.innerHTML = renderRows(items);
        renderPager(state.settings.whitelist.total, page, pageSize);
    } catch (err) {
        markError(err.code);
        wrap.innerHTML = `<div class="empty-state"><h3>加载失败</h3><p>${escapeHtml(err.message)}</p></div>`;
        toastError(`加载白名单失败: ${err.message}`);
    }
}

async function handleClick(e) {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');
    if (act === 'add-file') return openAddModal('file');
    if (act === 'add-dir') return openAddModal('dir');
    if (act === 'prev') {
        if (state.settings.whitelist.page > 1) {
            state.settings.whitelist.page -= 1;
            return reload();
        }
        return;
    }
    if (act === 'next') {
        const totalPages = Math.max(1, Math.ceil(state.settings.whitelist.total / state.settings.whitelist.pageSize));
        if (state.settings.whitelist.page < totalPages) {
            state.settings.whitelist.page += 1;
            return reload();
        }
        return;
    }
    if (act === 'remove') {
        const id = btn.getAttribute('data-item-id');
        const ok = await confirmModal({
            title: '从白名单移除?',
            bodyText: '该项今后将不再受白名单保护, 可能在下次扫描中被识别为重复。',
            confirmText: '移除',
            danger: true,
        });
        if (!ok) return;
        btn.disabled = true;
        try {
            markLoading();
            await Whitelist.removeItem(id);
            markSynced();
            toastInfo('已移除');
            await reload();
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            btn.disabled = false;
        }
    }
}
