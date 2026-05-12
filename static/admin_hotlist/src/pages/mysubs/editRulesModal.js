// pages/mysubs/editRulesModal.js —— 编辑订阅规则
import { $, $$ } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { openModal, closeModal } from '../../components/modal.js';
import { state } from '../../store/state.js';
import { toast } from '../../components/toast.js';
import { getListTitle } from '../../utils/listMeta.js';
import * as SubsAPI from '../../api/subscriptions.js';

let _bound = false;
let _onSaved = null;

const RATING_OPTIONS = [6, 6.5, 7, 7.5, 8, 8.5, 9];
const TOPN_OPTIONS = [5, 10, 20, 50];
const YEAR_MIN_OPTIONS = [2025, 2024, 2023, 2022, 2020, 2015, 2010];
const YEAR_MAX_OPTIONS = [2026, 2025, 2024, 2023, 2022, 2020];
const REGION_OPTIONS = [['cn','中国'],['us','美国'],['kr','韩国'],['jp','日本'],['uk','英国']];
const GENRE_TAGS = ['科幻','悬疑','动作','爱情','喜剧','剧情','动画','犯罪'];
const EXCLUDE_TAGS = ['恐怖','血腥','惊悚','战争','纪录片'];

export function initEditRulesModal({ onSaved } = {}) {
    _onSaved = onSaved || null;
    if (_bound) return;
    _bound = true;
    const saveBtn = $('#btnSubmitRules');
    if (saveBtn) saveBtn.addEventListener('click', () => submit());
}

export function open(listKey, chatId) {
    const sub = state.subs.find(s => s.list_key === listKey && s.chat_id === chatId);
    const filters = (sub && sub.filters) || {};
    const rules = filters.auto_rules || {};
    const title = getListTitle(listKey, state.snapshots[listKey], state.builtins);
    state.editing.listKey = listKey;
    state.editing.chatId = chatId;
    const titleEl = $('#editRulesTitle');
    if (titleEl) titleEl.textContent = `编辑规则 · ${title}`;
    const body = $('#editRulesBody');
    if (body) body.innerHTML = buildForm(rules, filters);
    bindTagSelects();
    openModal('editRulesModal');
}

function buildForm(rules, filters) {
    return `
    <div class="form-row">
        <div class="form-group">
            <label class="form-label" for="rfMinRating">最低评分</label>
            <select id="rfMinRating" class="form-select">
                <option value="">不限</option>
                ${RATING_OPTIONS.map(v => `<option value="${v}"${rules.min_rating == v ? ' selected' : ''}>${v} 以上</option>`).join('')}
            </select>
        </div>
        <div class="form-group">
            <label class="form-label" for="rfTopN">只取前 N 条</label>
            <select id="rfTopN" class="form-select">
                <option value="">全部</option>
                ${TOPN_OPTIONS.map(v => `<option value="${v}"${(rules.auto_top_n || filters.top_n) == v ? ' selected' : ''}>前 ${v} 条</option>`).join('')}
            </select>
        </div>
    </div>
    <div class="form-row">
        <div class="form-group">
            <label class="form-label" for="rfYearMin">年份（起）</label>
            <select id="rfYearMin" class="form-select">
                <option value="">不限</option>
                ${YEAR_MIN_OPTIONS.map(v => `<option value="${v}"${rules.year_min == v ? ' selected' : ''}>${v}</option>`).join('')}
            </select>
        </div>
        <div class="form-group">
            <label class="form-label" for="rfYearMax">年份（止）</label>
            <select id="rfYearMax" class="form-select">
                <option value="">不限</option>
                ${YEAR_MAX_OPTIONS.map(v => `<option value="${v}"${rules.year_max == v ? ' selected' : ''}>${v}</option>`).join('')}
            </select>
        </div>
    </div>
    <div class="form-row">
        <div class="form-group">
            <label class="form-label" for="rfMedia">媒体类型</label>
            <select id="rfMedia" class="form-select">
                <option value="">不限</option>
                <option value="movie"${rules.media === 'movie' ? ' selected' : ''}>电影</option>
                <option value="tv"${rules.media === 'tv' ? ' selected' : ''}>剧集</option>
            </select>
        </div>
        <div class="form-group">
            <label class="form-label" for="rfRegion">地区</label>
            <select id="rfRegion" class="form-select">
                <option value="">不限</option>
                ${REGION_OPTIONS.map(([v, l]) => `<option value="${v}"${rules.region === v ? ' selected' : ''}>${escapeHtml(l)}</option>`).join('')}
            </select>
        </div>
    </div>
    <div class="form-group" style="margin-top:14px">
        <label class="form-label">类型标签（白名单）</label>
        <div class="tag-select" id="rfGenreTags">
            ${GENRE_TAGS.map(t => `<span class="tag-option${(rules.kw_white || []).includes(t) ? ' selected' : ''}" data-value="${escapeHtml(t)}">${escapeHtml(t)}</span>`).join('')}
        </div>
    </div>
    <div class="form-group" style="margin-top:10px">
        <label class="form-label">排除关键词</label>
        <div class="tag-select" id="rfExcludeTags">
            ${EXCLUDE_TAGS.map(t => `<span class="tag-option${(rules.kw_black || []).includes(t) ? ' selected' : ''}" data-value="${escapeHtml(t)}">${escapeHtml(t)}</span>`).join('')}
        </div>
    </div>
    <div class="form-group" style="margin-top:14px; display:flex; flex-wrap:wrap; gap:10px">
        <label class="radio-option"><input type="checkbox" id="rfBlockUnrated"${rules.block_unrated ? ' checked' : ''}><span>过滤无评分</span></label>
        <label class="radio-option"><input type="checkbox" id="rfNotifyNew"${filters.notify_new_items !== false ? ' checked' : ''}><span>推送新条目</span></label>
    </div>`;
}

function bindTagSelects() {
    $$('#editRulesBody .tag-option').forEach(tag => {
        tag.addEventListener('click', () => tag.classList.toggle('selected'));
    });
}

function collect() {
    const auto = {};
    const minRating = parseFloat($('#rfMinRating')?.value) || null;
    const topN = parseInt($('#rfTopN')?.value) || null;
    const yearMin = parseInt($('#rfYearMin')?.value) || null;
    const yearMax = parseInt($('#rfYearMax')?.value) || null;
    const media = $('#rfMedia')?.value || null;
    const region = $('#rfRegion')?.value || null;
    const kwWhite = $$('#rfGenreTags .tag-option.selected').map(t => t.dataset.value);
    const kwBlack = $$('#rfExcludeTags .tag-option.selected').map(t => t.dataset.value);
    const blockUnrated = !!$('#rfBlockUnrated')?.checked;
    const notifyNew = !!$('#rfNotifyNew')?.checked;

    if (minRating)            auto.min_rating = minRating;
    if (topN)                 auto.auto_top_n = topN;
    if (yearMin)              auto.year_min = yearMin;
    if (yearMax)              auto.year_max = yearMax;
    if (media)                auto.media = media;
    if (region)               auto.region = region;
    if (kwWhite.length)       auto.kw_white = kwWhite;
    if (kwBlack.length)       auto.kw_black = kwBlack;
    if (blockUnrated)         auto.block_unrated = true;

    const patch = {
        notify_new_items: notifyNew,
        auto_rules: Object.keys(auto).length ? auto : {},
    };
    if (topN) patch.top_n = topN;
    return patch;
}

async function submit() {
    const { listKey, chatId } = state.editing;
    if (!listKey || !chatId) return;
    const patch = collect();
    const btn = $('#btnSubmitRules');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner-small"></span> 保存中...'; }
    const res = await SubsAPI.patchSubscription(chatId, listKey, patch);
    if (btn) { btn.disabled = false; btn.textContent = '保存'; }
    if (res.ok) {
        toast('规则已保存', 'success');
        closeModal('editRulesModal');
        if (typeof _onSaved === 'function') _onSaved();
    } else {
        toast('保存失败: ' + (res.detail || ''), 'error');
    }
}
