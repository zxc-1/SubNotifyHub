// boot/dataLayer.js —— admin_config 数据层
//
// 职责：所有触碰 state.originalData / state.currentData / state.lastSavedAt 的同步操作，
// 以及它们驱动的 UI 刷新（dirty dock、rail dirty dot、hero metrics、status pill、
// beforeunload guard、hdhive_ui.js 兼容 window.ConfigPage）。
//
// 不在本模块的：
//   - 服务面板渲染（main.js renderAllPanels / showPanel）
//   - 单服务连接测试（main.js runServiceTest，它依赖 PANELS 表）
//   - 顶栏主题图标 / 滚动反馈 / 路由 / 命令面板 init（main.js）
//
// 依赖图：
//   utils + components + store + api  →  dataLayer  →  main.js
//   commands.js 也直接 import dataLayer 的部分导出。
//
// 互斥规则：saveConfig 用模块级 _savingPromise，避免并发提交。

import { $ } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { state } from '../store/state.js';
import { SERVICES } from '../api/meta.js';
import { loadAll, saveAll } from '../api/config.js';
import {
    FIELD_REGISTRY, SERVICE_GROUPS, KNOWN_GROUP_FIELDS,
    readElementValue, writeElementValue, normalizeConfigForList,
} from '../utils/fieldRegistry.js';
import { buildSavePayload, countDirtyFields, dirtyServices, renderableDiff } from '../utils/diff.js';
import { relTime, maskSecret } from '../utils/format.js';

import { toast } from '../components/toast.js';
import { markSynced, markLoading, markError } from '../components/syncStatus.js';
import { refreshDirtyDock } from '../components/dirtyDock.js';
import { setRailDirty } from '../components/serviceRail.js';
import { renderStatusPill } from '../components/statusPill.js';
import { openModal, confirmModal } from '../components/modal.js';

// ============================================================
// 字段同步
// ============================================================

export function populateAllForms(config) {
    for (const elementId of Object.keys(FIELD_REGISTRY)) {
        const meta = FIELD_REGISTRY[elementId];
        const groupData = config[meta.group] || {};
        writeElementValue(elementId, groupData[meta.field]);
    }
}

export function syncCurrentDataFromForm(elementId) {
    const meta = FIELD_REGISTRY[elementId];
    if (!meta) return;
    if (!state.currentData[meta.group]) state.currentData[meta.group] = {};
    state.currentData[meta.group][meta.field] = readElementValue(elementId);
    refreshDirtyUI();
    syncWindowConfigPage();
}

export function bindAllFieldEvents() {
    for (const elementId of Object.keys(FIELD_REGISTRY)) {
        const el = document.getElementById(elementId);
        if (!el || el.__cfgBound) continue;
        el.__cfgBound = true;
        el.addEventListener('input',  () => syncCurrentDataFromForm(elementId));
        el.addEventListener('change', () => syncCurrentDataFromForm(elementId));
    }
}

// ============================================================
// Dirty UI 刷新 + 离开页面拦截
// ============================================================

export function refreshDirtyUI() {
    const count = countDirtyFields(state.originalData, state.currentData);
    refreshDirtyDock(count);
    setRailDirty(dirtyServices(state.originalData, state.currentData));
    refreshHeroMetrics();
    syncBeforeUnloadGuard(count);
}

let _beforeUnloadInstalled = false;
function _onBeforeUnload(e) {
    e.preventDefault();
    e.returnValue = '有未保存的改动，确定离开吗？';
    return e.returnValue;
}
function syncBeforeUnloadGuard(count) {
    const shouldGuard = count > 0;
    if (shouldGuard && !_beforeUnloadInstalled) {
        window.addEventListener('beforeunload', _onBeforeUnload);
        _beforeUnloadInstalled = true;
    } else if (!shouldGuard && _beforeUnloadInstalled) {
        window.removeEventListener('beforeunload', _onBeforeUnload);
        _beforeUnloadInstalled = false;
    }
}

// ============================================================
// Hero / Status Pill 刷新（依赖 state.services 与 originalData/currentData）
// ============================================================

export function refreshHeroMetrics() {
    const total = SERVICES.length;
    let ok = 0, warn = 0, err = 0, idle = 0;
    for (const svc of SERVICES) {
        const s = state.services[svc.id];
        if (!s) { idle++; continue; }
        if (s.status === 'ok') ok++;
        else if (s.status === 'warn') warn++;
        else if (s.status === 'err') err++;
        else idle++;
    }
    const dirty = countDirtyFields(state.originalData, state.currentData);
    const setText = (sel, value) => { const el = $(sel); if (el) el.textContent = String(value); };
    setText('#metricTotal', total);
    setText('#metricOk', ok);
    setText('#metricWarn', warn + idle);
    setText('#metricErr', err);
    setText('#metricDirty', dirty);

    const savedTxt = $('#hubSavedAt');
    if (savedTxt) savedTxt.textContent = relTime(state.lastSavedAt);
}

export function refreshAllStatusPills() {
    for (const svc of SERVICES) {
        const meta = state.services[svc.id] || { status: 'idle' };
        const slot = document.querySelector(`.svc-panel[data-panel="${svc.id}"] [data-status-pill]`);
        if (slot) slot.innerHTML = renderStatusPill(meta);
    }
}

// ============================================================
// hdhive_ui.js 兼容层（暴露 window.ConfigPage / window.confirmModal 等）
// ============================================================

export function syncWindowConfigPage() {
    if (!window.ConfigPage) {
        window.ConfigPage = { groups: SERVICE_GROUPS, fieldMappings: FIELD_REGISTRY };
    }
    window.ConfigPage.originalData = state.originalData;
    window.ConfigPage.currentData  = state.currentData;
}

function notifyConfigApplied(config = state.currentData) {
    syncWindowConfigPage();
    if (typeof window.onConfigLoaded === 'function') {
        try { window.onConfigLoaded(config); } catch (e) { console.warn('onConfigLoaded:', e); }
    }
}

export function installCompatGlobals() {
    window.ConfigPage = window.ConfigPage || {
        groups: SERVICE_GROUPS,
        fieldMappings: FIELD_REGISTRY,
        originalData: {},
        currentData: {},
    };
    window.updateCurrentData = (elementId) => syncCurrentDataFromForm(elementId);
    window.showToast = (msg, type = 'info') => toast(msg, type === 'warning' ? 'warning' : type);
    window.snhErrorMessage = window.snhErrorMessage || ((e) => (e && e.message) ? e.message : '网络错误');
    window.confirmModal = confirmModal;
    window.refreshDirtyUI = refreshDirtyUI;
    window.syncWindowConfigPage = syncWindowConfigPage;
}

// ============================================================
// 加载 / 保存 / 放弃
// ============================================================

export async function loadConfig() {
    markLoading();
    try {
        const payload = await loadAll();
        const config = (payload && payload.config) ? payload.config : {};
        // hdhive_accounts 等数组字段也挂在 config.hdhive 上，全部克隆为 originalData
        // list 类字段后端可能返回逗号串：归一成数组，避免 diff 误判
        state.originalData = normalizeConfigForList(structuredClone(config));
        state.currentData  = normalizeConfigForList(structuredClone(config));
        populateAllForms(state.currentData);
        // 派生 UI（如 HDHive 账号卡片）依赖 currentData 二次渲染
        notifyConfigApplied(state.currentData);
        refreshDirtyUI();
        markSynced();
    } catch (err) {
        console.error('load config:', err);
        markError('加载失败');
        toast(`加载配置失败：${err.message}`, 'error');
    }
}

// saveConfig 并发互斥：连续 ⌘S 或同时点 dock + 顶栏按钮，只触发一次请求
let _savingPromise = null;
export async function saveConfig() {
    if (_savingPromise) return _savingPromise;
    const payload = buildSavePayload(state.originalData, state.currentData);
    if (Object.keys(payload).length === 0) {
        toast('没有需要保存的更改', 'info');
        return;
    }
    const btn = $('[data-action="save-config"]');
    if (btn) {
        btn.disabled = true;
        btn.dataset.origHtml = btn.innerHTML;
        btn.innerHTML = `<svg class="spin" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg> 保存中...`;
    }
    markLoading();
    _savingPromise = (async () => {
        try {
            const result = await saveAll(payload);
            toast((result && result.flash && result.flash.body) || '配置已保存', 'success');
            state.lastSavedAt = Date.now();
            await loadConfig();              // 重读以拿到 server 真值（包括 mask 后的 secret）
        } catch (err) {
            console.error('save config:', err);
            markError('保存失败');
            toast(`保存失败：${err.message}`, 'error', () => saveConfig());
        } finally {
            if (btn) {
                btn.disabled = false;
                if (btn.dataset.origHtml) {
                    btn.innerHTML = btn.dataset.origHtml;
                    delete btn.dataset.origHtml;
                }
            }
        }
    })();
    try {
        return await _savingPromise;
    } finally {
        _savingPromise = null;
    }
}

export function discardChanges() {
    state.currentData = structuredClone(state.originalData);
    populateAllForms(state.originalData);
    notifyConfigApplied(state.currentData);
    refreshDirtyUI();
    toast('已放弃所有未保存改动', 'info');
}

// ============================================================
// Diff Modal / Import / Export
// ============================================================

export function openDiffModal() {
    const groups = renderableDiff(state.originalData, state.currentData);
    const body = $('#diffModalBody');
    if (!body) return;
    if (groups.length === 0) {
        body.innerHTML = `<div class="cmd-empty">没有未保存的更改</div>`;
    } else {
        body.innerHTML = `
            <div class="diff-list">
                ${groups.map(g => `
                    <div class="diff-group">
                        <div class="diff-group-head">${escapeHtml(g.group)}</div>
                        ${g.rows.map(r => {
                            const oldDisp = r.sensitive ? maskSecret(r.oldValue) : (r.oldValue == null ? '∅' : JSON.stringify(r.oldValue));
                            const newDisp = r.sensitive ? maskSecret(r.newValue) : JSON.stringify(r.newValue);
                            return `
                                <div class="diff-row">
                                    <span class="diff-key">${escapeHtml(r.key)}</span>
                                    <span class="diff-arrow">→</span>
                                    <div>
                                        <div class="diff-val old">${escapeHtml(oldDisp)}</div>
                                        <div class="diff-val new">${escapeHtml(newDisp)}</div>
                                    </div>
                                </div>
                            `;
                        }).join('')}
                    </div>
                `).join('')}
            </div>
        `;
    }
    openModal('diffModal');
}

/**
 * 把外部 JSON 过滤成只包含 KNOWN_GROUP_FIELDS 内的字段。
 * 返回 { filtered, ignoredCount, unknownGroups }，便于 UI 提示用户。
 */
export function sanitizeImportedConfig(raw) {
    const filtered = {};
    let ignoredCount = 0;
    const unknownGroups = new Set();
    if (!raw || typeof raw !== 'object') {
        return { filtered, ignoredCount, unknownGroups: [] };
    }
    for (const [group, payload] of Object.entries(raw)) {
        const allowed = KNOWN_GROUP_FIELDS[group];
        if (!allowed) {
            unknownGroups.add(group);
            // 整 group 不认识：估算被忽略字段数（不深入）
            if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
                ignoredCount += Object.keys(payload).length;
            } else {
                ignoredCount += 1;
            }
            continue;
        }
        if (!payload || typeof payload !== 'object' || Array.isArray(payload)) continue;
        const groupOut = {};
        for (const [field, value] of Object.entries(payload)) {
            if (allowed.has(field)) {
                groupOut[field] = value;
            } else {
                ignoredCount++;
            }
        }
        if (Object.keys(groupOut).length > 0) filtered[group] = groupOut;
    }
    return { filtered, ignoredCount, unknownGroups: Array.from(unknownGroups) };
}

export function importConfig() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json';
    input.onchange = async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        try {
            const text = await file.text();
            const raw = JSON.parse(text);
            if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
                throw new Error('无效的配置文件（应为 JSON 对象）');
            }
            const { filtered, ignoredCount, unknownGroups } = sanitizeImportedConfig(raw);
            if (Object.keys(filtered).length === 0) {
                toast('配置文件没有可识别的字段', 'warning');
                return;
            }
            // 把过滤后的字段合并到当前编辑副本（保留未在文件里出现的字段不变）
            const next = structuredClone(state.currentData);
            for (const [group, payload] of Object.entries(filtered)) {
                next[group] = { ...(next[group] || {}), ...payload };
            }
            state.currentData = normalizeConfigForList(next);
            populateAllForms(state.currentData);
            notifyConfigApplied(state.currentData);
            refreshDirtyUI();
            if (ignoredCount > 0) {
                const detail = unknownGroups.length
                    ? `（含 ${unknownGroups.length} 个未知 group：${unknownGroups.join(', ')}）`
                    : '';
                toast(`配置已导入，忽略 ${ignoredCount} 个未知字段${detail}，请检查后保存`, 'warning');
            } else {
                toast('配置已导入，请检查后保存', 'success');
            }
        } catch (err) {
            toast(`导入失败：${err.message}`, 'error');
        }
    };
    input.click();
}

export function exportConfig() {
    const blob = new Blob([JSON.stringify(state.currentData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'config-' + new Date().toISOString().slice(0, 10) + '.json';
    a.click();
    URL.revokeObjectURL(url);
    toast('配置已导出', 'success');
}
