// 配置 diff：根据 originalData / currentData 计算需要保存的字段
import { SERVICE_GROUPS, FIELD_REGISTRY, KNOWN_GROUP_FIELDS, elementIdFor } from './fieldRegistry.js';
import { isMaskedString } from './format.js';

function deepEq(a, b) {
    return JSON.stringify(a) === JSON.stringify(b);
}

function _editableKeysForGroup(group, originalGroup = {}, currentGroup = {}) {
    const known = KNOWN_GROUP_FIELDS[group];
    if (known && known.size > 0) return Array.from(known);
    return Array.from(new Set([...Object.keys(originalGroup || {}), ...Object.keys(currentGroup || {})]));
}

function _normalizeHdhiveAccounts(value) {
    if (!Array.isArray(value)) return [];
    return value.map((item) => {
        if (!item || typeof item !== 'object') return item;
        const normalized = {
            username: String(item.username || '').trim(),
            remark: String(item.remark || '').trim(),
        };
        const password = String(item.password || '').trim();
        if (password) normalized.password = password;
        return normalized;
    });
}

function _normalizeComparableValue(group, key, value) {
    if (group === 'hdhive' && key === 'hdhive_accounts') {
        return _normalizeHdhiveAccounts(value);
    }
    return value;
}

function _fieldMeta(group, key) {
    if (group === 'hdhive' && key === 'hdhive_accounts') {
        return { service: 'hdhive', sensitive: true };
    }
    const elementId = elementIdFor(group, key);
    return elementId ? FIELD_REGISTRY[elementId] : null;
}

function _isMaskedSensitiveValue(meta, value) {
    return !!meta?.sensitive && typeof value === 'string' && isMaskedString(value);
}

// 返回结构：{ group: { field: newValue }, ... }，省略 sensitive 字段中含 `*` 的脱敏值
export function buildSavePayload(originalData, currentData) {
    const out = {};
    for (const group of SERVICE_GROUPS) {
        const o = originalData[group] || {};
        const c = currentData[group] || {};
        const groupChanges = {};
        for (const key of _editableKeysForGroup(group, o, c)) {
            const val = c[key];
            const meta = _fieldMeta(group, key);
            const comparableOld = _normalizeComparableValue(group, key, o[key]);
            const comparableNew = _normalizeComparableValue(group, key, val);
            if (deepEq(comparableOld, comparableNew)) continue;
            // 服务端会返回脱敏字符串（带 *），不要把脱敏值再写回去
            if (_isMaskedSensitiveValue(meta, val)) continue;
            groupChanges[key] = comparableNew;
        }
        if (Object.keys(groupChanges).length > 0) {
            out[group] = groupChanges;
        }
    }
    return out;
}

// dirty count：单字段维度，给 dock 的"3 项未保存"用
export function countDirtyFields(originalData, currentData) {
    let n = 0;
    for (const group of SERVICE_GROUPS) {
        const o = originalData[group] || {};
        const c = currentData[group] || {};
        for (const key of _editableKeysForGroup(group, o, c)) {
            const val = c[key];
            const meta = _fieldMeta(group, key);
            const comparableOld = _normalizeComparableValue(group, key, o[key]);
            const comparableNew = _normalizeComparableValue(group, key, val);
            if (deepEq(comparableOld, comparableNew)) continue;
            if (_isMaskedSensitiveValue(meta, val)) continue;
            n++;
        }
    }
    return n;
}

// dirty 服务集合：用于在 rail 上点亮 dot
export function dirtyServices(originalData, currentData) {
    const set = new Set();
    for (const group of SERVICE_GROUPS) {
        const o = originalData[group] || {};
        const c = currentData[group] || {};
        for (const key of _editableKeysForGroup(group, o, c)) {
            const meta = _fieldMeta(group, key);
            if (!meta) continue;
            const comparableOld = _normalizeComparableValue(group, key, o[key]);
            const comparableNew = _normalizeComparableValue(group, key, c[key]);
            if (deepEq(comparableOld, comparableNew)) continue;
            if (_isMaskedSensitiveValue(meta, c[key])) continue;
            set.add(meta.service);
        }
    }
    return set;
}

// diff 渲染数据：[{ group, rows: [{ key, oldValue, newValue, sensitive }] }]
export function renderableDiff(originalData, currentData) {
    const groups = [];
    for (const group of SERVICE_GROUPS) {
        const o = originalData[group] || {};
        const c = currentData[group] || {};
        const rows = [];
        for (const key of _editableKeysForGroup(group, o, c)) {
            const val = c[key];
            const meta = _fieldMeta(group, key);
            const comparableOld = _normalizeComparableValue(group, key, o[key]);
            const comparableNew = _normalizeComparableValue(group, key, val);
            if (deepEq(comparableOld, comparableNew)) continue;
            if (_isMaskedSensitiveValue(meta, val)) continue;
            rows.push({
                key,
                oldValue: comparableOld,
                newValue: comparableNew,
                sensitive: !!meta?.sensitive,
            });
        }
        if (rows.length > 0) groups.push({ group, rows });
    }
    return groups;
}
