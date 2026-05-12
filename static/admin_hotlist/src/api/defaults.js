// api/defaults.js —— 全局默认规则 GET / PUT
import { ok, fail } from './client.js';

const api = () => (window.adminApi && window.adminApi.hotlist) || null;

export async function fetchDefaultRules() {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.fetchDefaultRules();
        return { ok: true, rules: payload?.rules || {} };
    } catch (e) {
        return fail(e);
    }
}

export async function saveDefaultRules(rules) {
    const a = api();
    if (!a) return { ok: false, detail: 'adminApi 未初始化' };
    try {
        const payload = await a.saveDefaultRules(rules);
        return { ok: true, rules: payload?.rules || rules };
    } catch (e) {
        return fail(e);
    }
}
