// api/subscriptions.js —— 列表 / 添加 / 删除 / patch / 立即补抓
import { ok, fail } from './client.js';

const api = () => (window.adminApi && window.adminApi.hotlist) || null;

export async function fetchList() {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.list();
        return {
            ok: true,
            builtins: payload?.builtins || [],
            subs: payload?.subs || payload?.subscriptions || [],
            snapshots: payload?.snapshots || {},
            ignore_counts: payload?.ignore_counts || payload?.ignores || {},
            pref_chat_id: payload?.pref_chat_id || 0,
            default_rules: payload?.default_rules || {},
            detail: payload?.detail || '',
        };
    } catch (e) {
        return fail(e);
    }
}

export async function addSubscription({ chat_id, url, list_key, mode, sub_policy, backfill_first, filters }) {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.add({
            chat_id,
            url: url || undefined,
            list_key: list_key || undefined,
            mode: mode || 'incremental',
            sub_policy: sub_policy || 'new_only',
            backfill_first: !!backfill_first,
            filters,
        });
        return ok(payload);
    } catch (e) {
        return fail(e);
    }
}

export async function deleteSubscription(chatId, listKey) {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.remove(chatId, listKey);
        return ok(payload);
    } catch (e) {
        return fail(e);
    }
}

export async function patchSubscription(chatId, listKey, patch) {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.patch({ chat_id: chatId, list_key: listKey, patch });
        return ok(payload);
    } catch (e) {
        return fail(e);
    }
}

export async function backfillNext(chatId, listKey) {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.backfillNext(chatId, listKey, 0);
        return ok(payload);
    } catch (e) {
        return fail(e);
    }
}
