// pages/defaults.js —— Tab3 默认规则编辑器 (rail + workspace + dirtyDock)
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { state } from '../store/state.js';
import { toast } from '../components/toast.js';
import { Icons } from '../components/icons.js';
import { initDirtyDock, refreshDirtyDock, hideDirtyDock } from '../components/dirtyDock.js';
import { countInheriting, normalizeRules, RULE_FIELD_KEYS } from '../utils/rules.js';
import * as DefaultsAPI from '../api/defaults.js';

const SECTIONS = [
    { id: 'rating',    label: '评分',     icon: 'star' },
    { id: 'time',      label: '年份',     icon: 'fire' },
    { id: 'media',     label: '媒体',     icon: 'film' },
    { id: 'genre',     label: '类型标签', icon: 'list' },
    { id: 'exclude',   label: '排除词',   icon: 'filter' },
    { id: 'threshold', label: '阈值',     icon: 'activity' },
    { id: 'delivery',  label: '推送策略', icon: 'bookmark' },
];

const RATING_OPTIONS = [6, 6.5, 7, 7.5, 8, 8.5, 9];
const TOPN_OPTIONS = [5, 10, 20, 50];
const YEAR_MIN_OPTIONS = [2025, 2024, 2023, 2022, 2020, 2015, 2010];
const YEAR_MAX_OPTIONS = [2026, 2025, 2024, 2023, 2022, 2020];
const REGION_OPTIONS = [['cn','中国'],['us','美国'],['kr','韩国'],['jp','日本'],['uk','英国']];
const GENRE_TAGS = ['科幻','悬疑','动作','爱情','喜剧','剧情','动画','犯罪'];
const EXCLUDE_TAGS = ['恐怖','血腥','惊悚','战争','纪录片'];

let _activeSection = 'rating';
let _onReload = null;

export function init({ reload } = {}) {
    _onReload = reload;
    initDirtyDock({ onSave: save, onDiscard: discard });
}

export function render() {
    const ws = $('#defaultsWorkspace');
    if (!ws) return;
    if (!state.dirty.initialized) {
        state.dirty.original = JSON.parse(JSON.stringify(state.defaultRules || {}));
        state.dirty.current = JSON.parse(JSON.stringify(state.defaultRules || {}));
        state.dirty.initialized = true;
    }
    ws.innerHTML = `
        <aside class="defaults-rail" role="navigation" aria-label="默认规则分组">
            ${SECTIONS.map(s => `
                <button class="defaults-rail-item${s.id === _activeSection ? ' active' : ''}" type="button" data-section="${s.id}">
                    ${Icons[s.icon] || Icons.dots}
                    <span>${escapeHtml(s.label)}</span>
                </button>
            `).join('')}
        </aside>
        <div class="defaults-main">
            <div class="defaults-header">
                <h2>全局默认规则</h2>
                <p>新订阅默认继承这些规则，单订阅可覆盖。当前 <b id="dfImpact">${countInheriting(state.subs)}</b> 个订阅继承默认。</p>
            </div>
            <div id="defaultsBody"></div>
            <div class="defaults-impact" id="dfPreview"></div>
        </div>
    `;
    bindRail();
    renderActive();
    refreshDirty();
}

function bindRail() {
    const rail = $('.defaults-rail');
    if (!rail) return;
    on(rail, 'click', (e) => {
        const btn = e.target.closest('[data-section]');
        if (!btn) return;
        _activeSection = btn.dataset.section;
        $$('.defaults-rail-item').forEach(el => el.classList.toggle('active', el === btn));
        renderActive();
    });
}

function renderActive() {
    const body = $('#defaultsBody');
    if (!body) return;
    const r = state.dirty.current || {};
    body.innerHTML = SECTION_RENDERERS[_activeSection](r);
    bindFormEvents();
    refreshDirty();
}

const SECTION_RENDERERS = {
    rating: (r) => `
        <div class="defaults-grid">
            <div class="form-group">
                <label class="form-label" for="dfMinRating">最低评分</label>
                <select id="dfMinRating" class="form-select" data-field="min_rating">
                    <option value="">不限</option>
                    ${RATING_OPTIONS.map(v => `<option value="${v}"${r.min_rating == v ? ' selected' : ''}>${v} 以上</option>`).join('')}
                </select>
            </div>
        </div>
        <p class="form-hint">命中评分阈值后才会推送 (无评分条目走"阈值"段的"过滤无评分"开关)。</p>`,
    time: (r) => `
        <div class="defaults-grid">
            <div class="form-group">
                <label class="form-label" for="dfYearMin">年份（起）</label>
                <select id="dfYearMin" class="form-select" data-field="year_min">
                    <option value="">不限</option>
                    ${YEAR_MIN_OPTIONS.map(v => `<option value="${v}"${r.year_min == v ? ' selected' : ''}>${v}</option>`).join('')}
                </select>
            </div>
            <div class="form-group">
                <label class="form-label" for="dfYearMax">年份（止）</label>
                <select id="dfYearMax" class="form-select" data-field="year_max">
                    <option value="">不限</option>
                    ${YEAR_MAX_OPTIONS.map(v => `<option value="${v}"${r.year_max == v ? ' selected' : ''}>${v}</option>`).join('')}
                </select>
            </div>
        </div>`,
    media: (r) => `
        <div class="defaults-grid">
            <div class="form-group">
                <label class="form-label" for="dfMedia">媒体类型</label>
                <select id="dfMedia" class="form-select" data-field="media">
                    <option value="">不限</option>
                    <option value="movie"${r.media === 'movie' ? ' selected' : ''}>电影</option>
                    <option value="tv"${r.media === 'tv' ? ' selected' : ''}>剧集</option>
                </select>
            </div>
            <div class="form-group">
                <label class="form-label" for="dfRegion">地区</label>
                <select id="dfRegion" class="form-select" data-field="region">
                    <option value="">不限</option>
                    ${REGION_OPTIONS.map(([v, l]) => `<option value="${v}"${r.region === v ? ' selected' : ''}>${escapeHtml(l)}</option>`).join('')}
                </select>
            </div>
        </div>`,
    genre: (r) => `
        <div class="form-group">
            <label class="form-label">类型标签（白名单）</label>
            <div class="tag-select" id="dfGenreTags" data-field="kw_white">
                ${GENRE_TAGS.map(t => `<span class="tag-option${(r.kw_white || []).includes(t) ? ' selected' : ''}" data-value="${escapeHtml(t)}">${escapeHtml(t)}</span>`).join('')}
            </div>
        </div>
        <p class="form-hint">命中任意一个标签即通过 (kw_white = 白名单)。</p>`,
    exclude: (r) => `
        <div class="form-group">
            <label class="form-label">排除关键词</label>
            <div class="tag-select" id="dfExcludeTags" data-field="kw_black">
                ${EXCLUDE_TAGS.map(t => `<span class="tag-option${(r.kw_black || []).includes(t) ? ' selected' : ''}" data-value="${escapeHtml(t)}">${escapeHtml(t)}</span>`).join('')}
            </div>
        </div>
        <p class="form-hint">命中任意一个关键词即丢弃 (kw_black = 黑名单)。</p>`,
    threshold: (r) => `
        <div class="defaults-grid">
            <div class="form-group">
                <label class="form-label" for="dfTopN">只取前 N 条</label>
                <select id="dfTopN" class="form-select" data-field="auto_top_n">
                    <option value="">全部</option>
                    ${TOPN_OPTIONS.map(v => `<option value="${v}"${r.auto_top_n == v ? ' selected' : ''}>前 ${v} 条</option>`).join('')}
                </select>
            </div>
            <div class="form-group" style="display:flex;align-items:flex-end">
                <label class="radio-option"><input type="checkbox" id="dfBlockUnrated" data-field="block_unrated"${r.block_unrated ? ' checked' : ''}><span>过滤无评分</span></label>
            </div>
        </div>
        <p class="form-hint">数量阈值与无评分过滤。"前 N 条"按榜单原始顺序裁切。</p>`,
    delivery: () => {
        const prefs = loadDeliveryPrefs();
        return `
        <div class="defaults-grid">
            <div class="form-group">
                <label class="form-label" for="dfDefaultMode">新增订阅默认推送模式</label>
                <select id="dfDefaultMode" class="form-select" data-delivery="mode">
                    <option value="incremental"${prefs.mode === 'incremental' ? ' selected' : ''}>增量推送</option>
                    <option value="digest"${prefs.mode === 'digest' ? ' selected' : ''}>每日摘要</option>
                </select>
            </div>
            <div class="form-group">
                <label class="form-label" for="dfDefaultPolicy">新增订阅默认策略</label>
                <select id="dfDefaultPolicy" class="form-select" data-delivery="sub_policy">
                    <option value="new_only"${prefs.sub_policy === 'new_only' ? ' selected' : ''}>仅新增</option>
                    <option value="paged"${prefs.sub_policy === 'paged' ? ' selected' : ''}>分页回溯</option>
                </select>
            </div>
        </div>
        <p class="form-hint">这两项仅作用于"添加订阅"对话框默认值, 保存在本浏览器 (localStorage)。后端 default-rules 仅保存 auto_rules。</p>`;
    },
};

const DELIVERY_KEY = 'snh_hotlist_delivery_prefs';
export function loadDeliveryPrefs() {
    try {
        const raw = localStorage.getItem(DELIVERY_KEY);
        if (!raw) return { mode: 'incremental', sub_policy: 'new_only' };
        const v = JSON.parse(raw);
        return {
            mode: v.mode === 'digest' ? 'digest' : 'incremental',
            sub_policy: v.sub_policy === 'paged' ? 'paged' : 'new_only',
        };
    } catch {
        return { mode: 'incremental', sub_policy: 'new_only' };
    }
}

function saveDeliveryPrefs(prefs) {
    try { localStorage.setItem(DELIVERY_KEY, JSON.stringify(prefs)); } catch {}
}

function bindFormEvents() {
    $$('#defaultsBody select[data-field], #defaultsBody input[type="checkbox"][data-field]').forEach(el => {
        on(el, 'change', () => {
            const field = el.dataset.field;
            if (!field) return;
            const cur = state.dirty.current || (state.dirty.current = {});
            if (el.type === 'checkbox') {
                if (el.checked) cur[field] = true; else delete cur[field];
            } else {
                const v = el.value;
                if (v === '') delete cur[field];
                else if (field === 'min_rating') cur[field] = parseFloat(v);
                else if (['auto_top_n', 'year_min', 'year_max'].includes(field)) cur[field] = parseInt(v, 10);
                else cur[field] = v;
            }
            refreshDirty();
        });
    });
    $$('#defaultsBody .tag-option').forEach(tag => {
        on(tag, 'click', () => {
            tag.classList.toggle('selected');
            const wrap = tag.closest('.tag-select');
            const field = wrap?.dataset.field;
            if (!field) return;
            const values = $$('.tag-option.selected', wrap).map(t => t.dataset.value);
            const cur = state.dirty.current || (state.dirty.current = {});
            if (values.length) cur[field] = values; else delete cur[field];
            refreshDirty();
        });
    });
    // delivery: localStorage 偏好 (即时落盘, 不进 dirty)
    $$('#defaultsBody select[data-delivery]').forEach(el => {
        on(el, 'change', () => {
            const prefs = loadDeliveryPrefs();
            prefs[el.dataset.delivery] = el.value;
            saveDeliveryPrefs(prefs);
            toast('已更新本浏览器默认偏好', 'info');
        });
    });
}

function refreshDirty() {
    const orig = normalizeRules(state.dirty.original);
    const cur  = normalizeRules(state.dirty.current);
    const diffCount = countDiff(orig, cur);
    state.dirty.active = diffCount > 0;
    refreshDirtyDock(diffCount, countInheriting(state.subs));
    const preview = $('#dfPreview');
    if (preview) {
        preview.style.display = diffCount > 0 ? '' : 'none';
        if (diffCount > 0) {
            preview.innerHTML = `保存后将作用于 <b>${countInheriting(state.subs)}</b> 个继承默认的订阅。`;
        }
    }
    const impactEl = $('#dfImpact');
    if (impactEl) impactEl.textContent = String(countInheriting(state.subs));
}

function countDiff(a, b) {
    const keys = new Set([...Object.keys(a), ...Object.keys(b), ...RULE_FIELD_KEYS]);
    let n = 0;
    for (const k of keys) {
        const av = JSON.stringify(a[k] ?? null);
        const bv = JSON.stringify(b[k] ?? null);
        if (av !== bv) n++;
    }
    return n;
}

function discard() {
    state.dirty.current = JSON.parse(JSON.stringify(state.dirty.original || {}));
    renderActive();
    hideDirtyDock();
    toast('已放弃未保存的变更', 'info');
}

async function save() {
    const cur = normalizeRules(state.dirty.current);
    const res = await DefaultsAPI.saveDefaultRules(cur);
    if (res.ok) {
        state.defaultRules = res.rules || cur;
        state.dirty.original = JSON.parse(JSON.stringify(state.defaultRules));
        state.dirty.current  = JSON.parse(JSON.stringify(state.defaultRules));
        state.dirty.initialized = true;
        refreshDirty();
        toast('默认规则已保存', 'success');
        if (_onReload) await _onReload();
    } else {
        toast('保存失败: ' + (res.detail || ''), 'error');
    }
}
