// pages/mysubs.js —— Tab1 我的订阅
import { $, $$, on } from '../utils/dom.js';
import { state } from '../store/state.js';
import { toast } from '../components/toast.js';
import { showConfirm } from '../components/confirmModal.js';
import { createFilterChip } from '../components/filterChip.js';
import { debounce } from '../utils/debounce.js';
import { getListTitle } from '../utils/listMeta.js';
import { renderSubCard } from './mysubs/subCard.js';
import * as EditRules from './mysubs/editRulesModal.js';
import * as ItemsDrawer from './mysubs/itemsDrawer.js';
import * as SubsAPI from '../api/subscriptions.js';

let _filterBarBuilt = false;
let _onSwitchTab = null;
let _onReload = null;

export function init({ switchTab, reload } = {}) {
    _onSwitchTab = switchTab;
    _onReload = reload;
    EditRules.initEditRulesModal({ onSaved: () => _onReload && _onReload() });
    ensureFilterBar();
    bindGridEvents();
}

export function render() {
    const grid = $('#subsGrid');
    const empty = $('#mysubsEmpty');
    if (!grid) return;
    if (!state.subs.length) {
        grid.innerHTML = '';
        if (empty) empty.hidden = false;
        return;
    }
    if (empty) empty.hidden = true;
    const list = applyFilters(state.subs);
    if (!list.length) {
        grid.innerHTML = `<div class="empty-state"><h3>没有匹配的订阅</h3><p>调整顶部筛选条件后再试</p></div>`;
        return;
    }
    grid.innerHTML = list.map(sub => renderSubCard(sub, {
        snapshot: state.snapshots[sub.list_key],
        ignoreCount: state.ignoreCounts[`${sub.chat_id}:${sub.list_key}`] || 0,
        builtins: state.builtins,
    })).join('');
}

function applyFilters(subs) {
    const { search, status, media, mode } = state.filters;
    const q = (search || '').toLowerCase();
    return subs.filter(sub => {
        const filters = sub.filters || {};
        const rules = filters.auto_rules || {};
        const snap = state.snapshots[sub.list_key];
        if (q) {
            const title = getListTitle(sub.list_key, snap, state.builtins).toLowerCase();
            if (!title.includes(q) && !String(sub.list_key).toLowerCase().includes(q)) return false;
        }
        if (status === 'active' && filters.notify_new_items === false) return false;
        if (status === 'paused' && filters.notify_new_items !== false) return false;
        if (status === 'error' && !(snap && snap.last_error_ts && snap.last_error_ts > (snap.last_success_ts || 0))) return false;
        if (media && rules.media !== media) return false;
        if (mode && (sub.mode || 'incremental') !== mode) return false;
        return true;
    });
}

function ensureFilterBar() {
    if (_filterBarBuilt) return;
    const bar = $('#mysubsFilterBar');
    if (!bar) return;
    bar.innerHTML = `<input type="search" class="filter-bar-search" id="mysubsSearch" placeholder="搜索订阅..." aria-label="搜索订阅">`;
    const search = $('#mysubsSearch');
    if (search) {
        on(search, 'input', debounce((e) => {
            state.filters.search = e.target.value || '';
            render();
        }, 200));
    }
    createFilterChip(bar, {
        label: '状态',
        options: [
            { value: 'active', label: '活跃' },
            { value: 'paused', label: '已暂停' },
            { value: 'error',  label: '异常' },
        ],
        defaultValue: state.filters.status,
        onChange: (v) => { state.filters.status = v; render(); },
    });
    createFilterChip(bar, {
        label: '媒体',
        options: [
            { value: 'movie', label: '电影' },
            { value: 'tv',    label: '剧集' },
        ],
        defaultValue: state.filters.media,
        onChange: (v) => { state.filters.media = v; render(); },
    });
    createFilterChip(bar, {
        label: '模式',
        options: [
            { value: 'incremental', label: '增量' },
            { value: 'digest',      label: '每日摘要' },
        ],
        defaultValue: state.filters.mode,
        onChange: (v) => { state.filters.mode = v; render(); },
    });
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'filter-bar-clear';
    clear.textContent = '清空';
    clear.addEventListener('click', () => {
        state.filters = { search: '', status: '', media: '', mode: '' };
        if (search) search.value = '';
        $$('.filter-chip', bar).forEach(c => c.classList.remove('has-value', 'open'));
        render();
        $$('.filter-chip .fc-label', bar).forEach((el, i) => {
            const labels = ['状态', '媒体', '模式'];
            if (labels[i]) el.textContent = `${labels[i]}: 不限`;
        });
    });
    bar.appendChild(clear);
    _filterBarBuilt = true;
}

function bindGridEvents() {
    const grid = $('#subsGrid');
    if (!grid) return;
    on(grid, 'click', async (e) => {
        const btn = e.target.closest('[data-action]');
        if (!btn) return;
        const card = btn.closest('.sub-card');
        if (!card && btn.dataset.action !== 'goto-defaults') return;
        const action = btn.dataset.action;

        if (action === 'goto-defaults') {
            if (typeof _onSwitchTab === 'function') _onSwitchTab('defaults');
            return;
        }
        const listKey = card.dataset.key;
        const chatId = Number(card.dataset.chat || 0);
        if (!listKey || !chatId) return;

        if (action === 'backfill') {
            btn.classList.add('is-spinning');
            btn.disabled = true;
            const res = await SubsAPI.backfillNext(chatId, listKey);
            btn.classList.remove('is-spinning');
            btn.disabled = false;
            if (res.ok) {
                toast('补抓已触发', 'success');
                if (_onReload) await _onReload();
            } else {
                toast('补抓失败: ' + (res.detail || ''), 'error');
            }
        } else if (action === 'edit-rules') {
            EditRules.open(listKey, chatId);
        } else if (action === 'view-items') {
            ItemsDrawer.open(listKey, chatId);
        } else if (action === 'delete') {
            const title = card.querySelector('.sub-card-title')?.textContent || listKey;
            const yes = await showConfirm({
                title: '删除订阅',
                message: `确定删除「${title}」的订阅？此操作不可撤销。`,
                confirmText: '删除',
                danger: true,
            });
            if (!yes) return;
            card.classList.add('is-leaving');
            const res = await SubsAPI.deleteSubscription(chatId, listKey);
            if (res.ok) {
                toast('已删除', 'success');
                if (_onReload) await _onReload();
            } else {
                card.classList.remove('is-leaving');
                toast('删除失败: ' + (res.detail || ''), 'error');
            }
        }
    });
}
