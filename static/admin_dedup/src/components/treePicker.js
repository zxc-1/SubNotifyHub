// components/treePicker.js —— 115 目录 / Emby 媒体库 选择器 (复用同一 modal)
import { $, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { Icons } from './icons.js';
import { openModal, closeModal } from './modal.js';
import * as Sources from '../api/sources.js';

const MODAL_ID = 'modalTreePicker';

let _mode = '115';   // '115' | 'emby'
let _stack = [];     // 115 目录栈 [{ cid, name }]
let _onPick = null;
let _modalEl = null;

function finishPick(result) {
    const onPick = _onPick;
    _onPick = null;
    closeModal(MODAL_ID);
    if (typeof onPick === 'function') onPick(result);
}

function cancelPicker() {
    finishPick({ cancelled: true });
}

function updateFooter() {
    const clearBtn = $('#treePickerClear', _modalEl);
    const currentBtn = $('#treePickerSelectCurrent', _modalEl);
    if (!clearBtn || !currentBtn) return;
    const isEmby = _mode === 'emby';
    clearBtn.textContent = isEmby ? '不限定媒体库' : '清除选择';
    currentBtn.hidden = isEmby;
    currentBtn.disabled = isEmby;
}

function ensureModal() {
    if (_modalEl) return _modalEl;
    const overlay = document.createElement('div');
    overlay.id = MODAL_ID;
    overlay.className = 'modal-overlay';
    overlay.innerHTML = `
        <div class="modal modal-md" role="dialog" aria-modal="true" aria-labelledby="treePickerTitle">
            <div class="modal-header">
                <h3 id="treePickerTitle">选择目录</h3>
                <button class="modal-close" data-close="${MODAL_ID}" aria-label="关闭">×</button>
            </div>
            <div class="tree-picker-toolbar">
                <button class="btn btn-secondary btn-sm" id="treePickerBack" disabled>${Icons.arrowLeft} 返回</button>
                <span class="tree-picker-breadcrumb" id="treePickerCrumb">/</span>
            </div>
            <div class="tree-picker-list" id="treePickerList" role="listbox"></div>
            <div class="modal-footer modal-footer-spread">
                <button class="btn btn-ghost" id="treePickerClear">清除选择</button>
                <div style="display:flex;gap:8px;">
                    <button class="btn btn-secondary" data-close="${MODAL_ID}">取消</button>
                    <button class="btn btn-primary" id="treePickerSelectCurrent">选择当前目录</button>
                </div>
            </div>
        </div>`;
    document.body.appendChild(overlay);
    _modalEl = overlay;

    on($('#treePickerBack', overlay), 'click', back);
    on($('#treePickerSelectCurrent', overlay), 'click', selectCurrent);
    on($('#treePickerClear', overlay), 'click', () => {
        finishPick(null);
    });
    on(overlay, 'click', (e) => {
        const closer = e.target.closest(`[data-close="${MODAL_ID}"]`);
        if (!closer && e.target !== overlay) return;
        e.preventDefault();
        e.stopPropagation();
        cancelPicker();
    });
    on(overlay, 'keydown', (e) => {
        if (e.key !== 'Escape') return;
        e.preventDefault();
        e.stopPropagation();
        cancelPicker();
    });
    return overlay;
}

function setLoading() {
    const list = $('#treePickerList');
    if (!list) return;
    list.innerHTML = '<div class="tree-picker-empty">加载中...</div>';
}

function setError(msg) {
    const list = $('#treePickerList');
    if (!list) return;
    list.innerHTML = `<div class="tree-picker-error">${escapeHtml(msg || '加载失败')}</div>`;
}

function setItems(items) {
    const list = $('#treePickerList');
    if (!list) return;
    if (!items || !items.length) {
        list.innerHTML = '<div class="tree-picker-empty">该目录暂无子项</div>';
        return;
    }
    list.innerHTML = items.map(it => {
        const meta = it.subtitle ? `<span class="muted" style="margin-left:auto;font-size:12px;color:var(--faint)">${escapeHtml(it.subtitle)}</span>` : '';
        return `
            <button class="tree-picker-item" data-cid="${escapeHtml(it.value)}" data-name="${escapeHtml(it.label)}" role="option">
                ${Icons.folder}
                <span class="tree-picker-item-name">${escapeHtml(it.label)}</span>
                ${meta}
                ${it.canEnter ? Icons.chevronRight : ''}
            </button>`;
    }).join('');
}

function renderCrumb() {
    const crumb = $('#treePickerCrumb');
    const back = $('#treePickerBack');
    if (!crumb) return;
    if (_mode === '115') {
        const parts = ['115'].concat(_stack.map(x => x.name));
        crumb.textContent = parts.join(' / ');
        if (back) back.disabled = _stack.length === 0;
    } else {
        crumb.textContent = 'Emby 媒体库';
        if (back) back.disabled = true;
    }
}

async function load115(cid) {
    setLoading();
    try {
        const data = await Sources.list115Folders({ cid, limit: 200 });
        const folders = (data && data.folders) || [];
        setItems(folders.map(f => ({
            value: f.cid,
            label: f.name,
            canEnter: true,
        })));
    } catch (err) {
        setError(err.message);
    }
}

async function load115Roots() {
    setLoading();
    try {
        const data = await Sources.list115DownPaths();
        const folders = (data && data.folders) || [];
        if (folders.length === 0) {
            // 回退: 若没有下载路径, 直接列根目录
            return load115(0);
        }
        setItems(folders.map(f => ({
            value: f.cid,
            label: f.name,
            subtitle: f.selected ? '已选' : '',
            canEnter: true,
        })));
    } catch (err) {
        setError(err.message);
    }
}

async function loadEmby() {
    setLoading();
    try {
        const data = await Sources.listEmbyLibraries();
        const libs = (data && (data.libraries || data.virtual_folders)) || [];
        setItems(libs.map(lib => ({
            value: lib.name || lib.id,
            label: lib.name || lib.id,
            subtitle: lib.collection_type || lib.type || '',
            canEnter: false,
        })));
    } catch (err) {
        setError(err.message);
    }
}

function back() {
    if (_mode !== '115') return;
    if (_stack.length === 0) return;
    _stack.pop();
    renderCrumb();
    if (_stack.length === 0) load115Roots();
    else load115(_stack[_stack.length - 1].cid);
}

function selectCurrent() {
    if (_mode === '115') {
        if (_stack.length === 0) {
            // 根目录视为不限定
            finishPick(null);
        } else {
            const top = _stack[_stack.length - 1];
            finishPick({ kind: '115', cid: top.cid, name: _stack.map(x => x.name).join(' / ') });
        }
    } else {
        // Emby 必须从列表里点选, 当前不允许 "当前"
        return;
    }
}

function bindListClick() {
    const list = $('#treePickerList');
    if (!list) return;
    list.onclick = async (e) => {
        const item = e.target.closest('.tree-picker-item');
        if (!item) return;
        const cidStr = item.getAttribute('data-cid');
        const name = item.getAttribute('data-name');
        if (_mode === '115') {
            const cid = Number(cidStr);
            _stack.push({ cid, name });
            renderCrumb();
            await load115(cid);
        } else {
            // Emby 直选
            finishPick({ kind: 'emby', name: cidStr });
        }
    };
}

export function open115Picker(onPick) {
    _mode = '115';
    _stack = [];
    _onPick = onPick;
    const overlay = ensureModal();
    $('#treePickerTitle', overlay).textContent = '选择 115 目录';
    bindListClick();
    renderCrumb();
    updateFooter();
    load115Roots();
    openModal(MODAL_ID);
}

export function openEmbyPicker(onPick) {
    _mode = 'emby';
    _stack = [];
    _onPick = onPick;
    const overlay = ensureModal();
    $('#treePickerTitle', overlay).textContent = '选择 Emby 媒体库';
    bindListClick();
    renderCrumb();
    updateFooter();
    loadEmby();
    openModal(MODAL_ID);
}

export function closePicker() {
    cancelPicker();
}

export function isPickerCancelled(result) {
    return !!(result && result.cancelled);
}
