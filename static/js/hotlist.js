// 热榜订阅管理页面 JS
// 重构版：使用公共模块 (common-cache.js, common.js)

// ========== HotlistCache 缓存模块（使用公共缓存工厂）==========
const HotlistCache = createCache('hotlist', {
    keys: { CONFIG: 'cache' },  // 使用 'cache' 作为主键
    ttls: { CONFIG: 2 * 60 * 1000 }  // 2 分钟
});

// 为保持向后兼容，添加别名
HotlistCache.KEY = HotlistCache.CONFIG_KEY;
HotlistCache.TTL = HotlistCache.CONFIG_TTL;


// PR2: 统一走 common.js 的 adminApi/http wrappers。
// 后端由 ResponseEnvelopeMiddleware 统一封装：success=false 直接抛错（含 trace_id）。

// ========== HotlistAPI 模块 ==========
const HotlistAPI = {
    /**
     * 获取订阅列表和内置榜单
     * @returns {Promise<{ok: boolean, builtins?: Array, subs?: Array, snapshots?: Object, ignore_counts?: Object, pref_chat_id?: number, detail?: string}>}
     */
    async fetchList() {
        try {
            const payload = await window.adminApi.hotlist.list();
            return {
                ok: true,
                builtins: payload?.builtins || [],
                subs: payload?.subs || payload?.subscriptions || [],
                snapshots: payload?.snapshots || {},
                ignore_counts: payload?.ignore_counts || payload?.ignores || {},
                pref_chat_id: payload?.pref_chat_id || 0,
                detail: payload?.detail || ''
            };
        } catch (e) {
            console.error('[HotlistAPI.fetchList] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    },

    /**
     * 添加订阅
     * @param {Object} data - {chat_id, url/list_key, mode, sub_policy, backfill_first}
     * @returns {Promise<{ok: boolean, list_key?: string, list_url?: string, detail?: string}>}
     */
    async addSubscription(data) {
        try {
            const payload = await window.adminApi.hotlist.add(data);
            return { ok: true, ...(payload || {}) };
        } catch (e) {
            console.error('[HotlistAPI.addSubscription] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    },

    /**
     * 删除订阅
     * @param {number} chatId
     * @param {string} listKey
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async deleteSubscription(chatId, listKey) {
        try {
            const payload = await window.adminApi.hotlist.remove(chatId, listKey);
            return { ok: true, ...(payload || {}) };
        } catch (e) {
            console.error('[HotlistAPI.deleteSubscription] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    },

    /**
     * 修改订阅规则
     * @param {number} chatId
     * @param {string} listKey
     * @param {Object} patch - 要修改的字段
     * @param {string} [mode] - 可选的模式
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async patchSubscription(chatId, listKey, patch, mode = null) {
        const body = { chat_id: chatId, list_key: listKey, patch: patch };
        if (mode) body.mode = mode;
        
        try {
            const payload = await window.adminApi.hotlist.patch(body);
            return { ok: true, ...(payload || {}) };
        } catch (e) {
            console.error('[HotlistAPI.patchSubscription] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    },

    /**
     * 触发回溯/刷新
     * @param {number} chatId
     * @param {string} listKey
     * @param {number} [start=0] - 起始位置
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async backfillNext(chatId, listKey, start = 0) {
        try {
            const payload = await window.adminApi.hotlist.backfillNext(chatId, listKey, start);
            return { ok: true, ...(payload || {}) };
        } catch (e) {
            console.error('[HotlistAPI.backfillNext] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    },

    async fetchDefaultRules() {
        try {
            const payload = await window.adminApi.hotlist.fetchDefaultRules();
            return { ok: true, rules: payload?.rules || {} };
        } catch (e) {
            console.error('[HotlistAPI.fetchDefaultRules] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    },

    async saveDefaultRules(rules) {
        try {
            const payload = await window.adminApi.hotlist.saveDefaultRules(rules);
            return { ok: true, rules: payload?.rules || {} };
        } catch (e) {
            console.error('[HotlistAPI.saveDefaultRules] failed', e);
            return { ok: false, detail: (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : (e && e.message ? e.message : String(e))) };
        }
    }
};

// ========== 榜单名称映射 ==========
const LIST_NAMES = {
    'movie_real_time_hotest': '实时热门电影',
    'tv_real_time_hotest': '实时热门电视',
    'movie_weekly_best': '一周口碑电影榜',
    'tv_chinese_best_weekly': '华语口碑剧集榜',
    'tv_global_best_weekly': '全球口碑剧集榜',
    'movie_top250': '豆瓣电影 Top250',
    'movie_showing': '正在热映',
    'movie_latest': '最新电影',
    'tv_domestic': '国产剧',
    'tv_american': '美剧',
    'tv_korean': '韩剧',
    'tv_japanese': '日剧',
    'tv_variety_show': '综艺',
    'tv_animation': '动漫'
};

function getListName(key) {
    return LIST_NAMES[key] || state.snapshots[key]?.list_title || key;
}

// 状态
let state = {
    builtins: [],
    subs: [],
    snapshots: {},
    ignoreCounts: {},
    prefChatId: Number(window.__HOTLIST_BOOTSTRAP__?.pref_chat_id || 0),
    lastDegradedDetail: '',
    editingSubKey: null,
    editingChatId: null,
    isGlobalEdit: false,
    defaultRules: {}
};

// 页面加载
document.addEventListener('DOMContentLoaded', () => {
    initHotlistActions();
    registerHotlistActionHandlers();
    initTabSwitch();
    initTagSelect();
    window.addEventListener('resize', () => {
        if (window.innerWidth > 767) closeRulesDrawer();
    });
    loadData();  // 自动加载数据
});


function initHotlistActions() {
    document.addEventListener('click', (e) => {
        const actionEl = e.target.closest('[data-action]');
        if (!actionEl) return;
        const action = actionEl.dataset.action;
        switch (action) {
            case 'open-add-modal':
                e.preventDefault();
                openAddModal();
                break;
            case 'edit-global-rules':
                e.preventDefault();
                editGlobalRules();
                break;
            case 'close-add-modal':
                e.preventDefault();
                closeAddModal();
                break;
            case 'submit-add-sub':
                e.preventDefault();
                submitAddSub();
                break;
            case 'close-edit-rules-modal':
                e.preventDefault();
                closeEditRulesModal();
                break;
            case 'submit-edit-rules':
                e.preventDefault();
                submitEditRules();
                break;
            case 'open-rules-drawer':
                e.preventDefault();
                openRulesDrawer();
                break;
            case 'close-rules-drawer':
                e.preventDefault();
                closeRulesDrawer();
                break;
        }
    });
}



function registerHotlistActionHandlers() {
    if (typeof window.registerActionHandlers !== 'function') return;
    window.registerActionHandlers({
        loadData: () => loadData(),
        editSubRules: ({ dataset }) => editSubRules(dataset.listKey || '', Number(dataset.chatId || 0)),
        refreshSub: ({ dataset }) => refreshSub(dataset.listKey || '', Number(dataset.chatId || 0)),
        deleteSub: ({ dataset }) => deleteSub(dataset.listKey || '', Number(dataset.chatId || 0)),
        quickUnsubscribe: ({ dataset }) => quickUnsubscribe(dataset.listKey || ''),
        quickSubscribe: ({ dataset }) => quickSubscribe(dataset.listKey || '', dataset.listUrl || ''),
        viewOnDouban: ({ dataset }) => viewOnDouban(dataset.listKey || ''),
    });
}

// 标签选择
function initTagSelect() {
    document.querySelectorAll('.tag-option').forEach(tag => {
        tag.addEventListener('click', () => {
            tag.classList.toggle('selected');
        });
    });
}

// Tab 切换
function initTabSwitch() {
    const tabs = Array.from(document.querySelectorAll('.hotlist-tab[data-tab]'));
    if (tabs.length === 0) return;

    const apply = (target) => {
        const current = target === 'builtins' ? 'builtins' : 'mysubs';
        tabs.forEach(t => t.classList.toggle('active', t.dataset.tab === current));
        const builtinsPanel = document.getElementById('panel-builtins');
        const mysubsPanel = document.getElementById('panel-mysubs');
        if (builtinsPanel) builtinsPanel.style.display = current === 'builtins' ? 'block' : 'none';
        if (mysubsPanel) mysubsPanel.style.display = current === 'mysubs' ? 'block' : 'none';
        closeRulesDrawer();
        syncHotlistTabQuery(current);
    };

    let initial = 'mysubs';
    try {
        const params = new URLSearchParams(window.location.search || '');
        const fromQuery = String(params.get('tab') || params.get('page') || '').trim().toLowerCase();
        if (fromQuery === 'builtins' || fromQuery === 'mysubs') {
            initial = fromQuery;
        }
    } catch (e) {}

    tabs.forEach(tab => tab.addEventListener('click', () => apply(tab.dataset.tab)));
    apply(initial);
}

function syncHotlistTabQuery(tab) {
    try {
        const url = new URL(window.location.href);
        url.searchParams.set('page', 'hotlist');
        url.searchParams.set('tab', tab);
        history.replaceState(null, '', `${url.pathname}?${url.searchParams.toString()}`);
    } catch (e) {}
}

function openRulesDrawer() {
    document.body.classList.add('hotlist-rules-open');
}

function closeRulesDrawer() {
    document.body.classList.remove('hotlist-rules-open');
}

// 加载数据 - stale-while-revalidate 模式
async function loadData() {
    const subsGrid = document.getElementById('subsGrid');
    
    // 1. 先尝试显示缓存数据（使用新的缓存接口）
    const cachedData = HotlistCache.getStale(HotlistCache.KEY);
    const cachedItem = HotlistCache.get(HotlistCache.KEY);
    const isStale = cachedItem ? !HotlistCache.isValid(HotlistCache.KEY) : true;
    const timestamp = cachedItem?.timestamp || null;
    
    if (cachedData) {
        applyData(cachedData);
        if (isStale) {
            showCacheIndicator(timestamp, true);
        } else {
            showCacheIndicator(timestamp, false);
            return; // 缓存有效，无需刷新
        }
    } else {
        // 无缓存，显示骨架屏
        showSkeleton();
    }
    
    // 2. 后台刷新数据
    try {
        const data = await HotlistAPI.fetchList();
        
        if (data.ok) {
            HotlistCache.set(HotlistCache.KEY, data, HotlistCache.TTL);
            applyData(data);
            showCacheIndicator(Date.now(), false);
            hideError();
            const degradeDetail = String(data.detail || '').trim();
            if (degradeDetail && degradeDetail !== state.lastDegradedDetail) {
                state.lastDegradedDetail = degradeDetail;
                if (typeof showToast === 'function') showToast(degradeDetail, 'warning');
            } else if (!degradeDetail) {
                state.lastDegradedDetail = '';
            }
        } else {
            showError(data.detail || '加载失败', loadData);
        }
    } catch (err) {
        console.error('loadData error:', err);
        if (!cachedData) {
            // 无缓存且请求失败，显示错误
            showError('网络错误，请重试', loadData);
            // 生产环境不再自动回落到模拟数据，避免掩盖真实故障
        } else {
            // 有缓存但请求失败，显示离线提示
            showOfflineIndicator();
        }
    } finally {
        hideSkeleton();
    }
}

// 应用数据到状态
function applyData(data) {
    state.builtins = data.builtins || [];
    state.subs = data.subs || [];
    state.snapshots = data.snapshots || {};
    state.ignoreCounts = data.ignore_counts || {};
    state.prefChatId = data.pref_chat_id || 0;
    state.defaultRules = data.default_rules || state.defaultRules || {};

    renderSubs();
    renderBuiltins();
    renderGlobalRules();
    updateStats();
}

// 显示骨架屏
function showSkeleton() {
    const subsGrid = document.getElementById('subsGrid');
    if (subsGrid) {
        subsGrid.innerHTML = `
            <div class="skeleton-card"></div>
            <div class="skeleton-card"></div>
            <div class="skeleton-card"></div>
        `;
    }
}

// 隐藏骨架屏
function hideSkeleton() {
    // 骨架屏会被 renderSubs 替换，无需额外操作
}

// 显示缓存时间指示器
function showCacheIndicator(timestamp, isStale) {
    let indicator = document.getElementById('cacheIndicator');
    if (!indicator) {
        indicator = document.createElement('div');
        indicator.id = 'cacheIndicator';
        indicator.className = 'cache-indicator';
        const header = document.querySelector('.hotlist-header');
        if (header) header.appendChild(indicator);
    }
    
    const age = Date.now() - timestamp;
    const ageText = formatAge(age);
    indicator.innerHTML = isStale 
        ? `<span class="stale">数据已过期 (${ageText}前)</span>`
        : `<span class="fresh">更新于 ${ageText}前</span>`;
    indicator.style.display = 'block';
}

// 显示离线指示器
function showOfflineIndicator() {
    let indicator = document.getElementById('cacheIndicator');
    if (indicator) {
        indicator.innerHTML = '<span class="offline">离线模式</span>';
    }
}

// 格式化时间差
function formatAge(ms) {
    const seconds = Math.floor(ms / 1000);
    if (seconds < 60) return `${seconds}秒`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}分钟`;
    const hours = Math.floor(minutes / 60);
    return `${hours}小时`;
}

function escapeAttr(value) {
    if (value === null || value === undefined) return '';
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/"/g, '&quot;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/'/g, '&#39;');
}

// 显示错误状态
function showError(message, retryFn) {
    const subsGrid = document.getElementById('subsGrid');
    if (subsGrid) {
        subsGrid.innerHTML = `
            <div class="hotlist-error">
                <svg fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24" width="48" height="48">
                    <path d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"/>
                </svg>
                <h3>${escapeHtml(message)}</h3>
                <button class="hotlist-btn hotlist-btn-primary" data-action="loadData">重试</button>
            </div>
        `;
    }
}

// 隐藏错误
function hideError() {
    // 错误会被 renderSubs 替换
}

// 渲染我的订阅
function renderSubs() {
    const grid = document.getElementById('subsGrid');
    if (!grid) return;
    
    if (!state.subs || state.subs.length === 0) {
        grid.innerHTML = `
            <div class="hotlist-empty">
                <svg fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24">
                    <path d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10"/>
                </svg>
                <h3>暂无订阅</h3>
                <p style="font-size:13px;">点击"添加订阅"或从内置榜单中选择</p>
            </div>
        `;
        return;
    }
    
    const html = state.subs.map(sub => {
        const filters = sub.filters || {};
        const autoRules = filters.auto_rules || {};
        const title = getListName(sub.list_key);
        const isActive = filters.notify_new_items !== false;
        
        // 规则标签
        const ruleTags = [];
        if (autoRules.min_rating) ruleTags.push(`评分≥${autoRules.min_rating}`);
        if (autoRules.year_min || autoRules.year_max) {
            ruleTags.push(`${autoRules.year_min || '?'}-${autoRules.year_max || '?'}年`);
        }
        if (autoRules.media) ruleTags.push(autoRules.media === 'movie' ? '电影' : '剧集');
        if (autoRules.kw_black?.length) ruleTags.push(`排除${autoRules.kw_black.length}词`);
        
        return `
            <div class="sub-card" data-key="${sub.list_key}" data-chat="${sub.chat_id}">
                <div class="sub-card-header">
                    <div class="sub-status-dot ${isActive ? 'active' : 'paused'}"></div>
                    <div class="sub-card-info">
                        <div class="sub-card-title">${escapeHtml(title)}</div>
                        <div class="sub-card-meta">
                            <span>Chat: ${sub.chat_id}</span>
                            <span>${sub.mode === 'digest' ? '每日摘要' : '增量推送'}</span>
                        </div>
                    </div>
                    <div class="sub-card-actions">
                        <button class="btn-icon" data-action="editSubRules" data-list-key="${escapeAttr(sub.list_key)}" data-chat-id="${escapeAttr(String(sub.chat_id))}" title="编辑规则">
                            <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z"/></svg>
                        </button>
                        <button class="btn-icon" data-action="refreshSub" data-list-key="${escapeAttr(sub.list_key)}" data-chat-id="${escapeAttr(String(sub.chat_id))}" title="刷新">
                            <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
                        </button>
                        <button class="btn-icon danger" data-action="deleteSub" data-list-key="${escapeAttr(sub.list_key)}" data-chat-id="${escapeAttr(String(sub.chat_id))}" title="删除">
                            <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                        </button>
                    </div>
                </div>
                ${ruleTags.length > 0 ? `
                    <div class="sub-card-rules">
                        ${ruleTags.map(t => `<span class="rule-tag active">${t}</span>`).join('')}
                    </div>
                ` : ''}
            </div>
        `;
    }).join('');
    
    grid.innerHTML = html;
}

// 渲染内置榜单
function renderBuiltins() {
    const grid = document.getElementById('builtinsGrid');
    if (!grid) return;
    
    const subscribedKeys = new Set(state.subs.map(s => s.list_key));
    
    const html = state.builtins.map(item => {
        const isSubscribed = subscribedKeys.has(item.key);
        return `
            <div class="hotlist-card ${isSubscribed ? 'subscribed' : ''}">
                <div class="hotlist-card-header">
                    <div class="hotlist-icon">
                        <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
                            <path d="M17.657 18.657A8 8 0 016.343 7.343S7 9 9 10c0-2 .5-5 2.986-7C14 5 16.09 5.777 17.656 7.343A7.975 7.975 0 0120 13a7.975 7.975 0 01-2.343 5.657z"/>
                        </svg>
                    </div>
                    <div class="hotlist-info">
                        <div class="hotlist-title">${escapeHtml(item.title)}</div>
                        <div class="hotlist-key">${item.key}</div>
                    </div>
                    ${isSubscribed ? '<span class="hotlist-badge subscribed">已订阅</span>' : '<span class="hotlist-badge builtin">内置</span>'}
                </div>
                <div class="hotlist-actions">
                    ${isSubscribed ? `
                        <button class="hotlist-btn hotlist-btn-secondary" data-action="quickUnsubscribe" data-list-key="${escapeAttr(item.key)}">取消订阅</button>
                    ` : `
                        <button class="hotlist-btn hotlist-btn-primary" data-action="quickSubscribe" data-list-key="${escapeAttr(item.key)}" data-list-url="${escapeAttr(item.url)}">
                            <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M12 4v16m8-8H4"/></svg>
                            订阅
                        </button>
                    `}
                    <button class="hotlist-btn hotlist-btn-secondary" data-action="viewOnDouban" data-list-key="${escapeAttr(item.key)}">
                        <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14"/></svg>
                        查看
                    </button>
                </div>
            </div>
        `;
    }).join('');
    
    grid.innerHTML = html || '<div class="hotlist-empty"><h3>暂无内置榜单</h3></div>';
}

// 更新统计
function updateStats() {
    const total = state.subs.length;
    const active = state.subs.filter(s => (s.filters || {}).notify_new_items !== false).length;
    let ignoreTotal = 0;
    Object.values(state.ignoreCounts).forEach(v => ignoreTotal += v);
    
    const el1 = document.getElementById('statSubCount');
    const el2 = document.getElementById('statActiveCount');
    const el3 = document.getElementById('statIgnoreCount');
    if (el1) el1.textContent = total;
    if (el2) el2.textContent = active;
    if (el3) el3.textContent = ignoreTotal;
}



function formatRuleText(value, empty = '未设置') {
    if (value === null || value === undefined || value === '') return empty;
    if (Array.isArray(value)) return value.length ? value.join('、') : empty;
    return String(value);
}

function getCurrentFormRules() {
    const minRating = parseFloat(document.getElementById('editMinRating').value) || null;
    const topN = parseInt(document.getElementById('editTopN').value) || null;
    const yearMin = parseInt(document.getElementById('editYearMin').value) || null;
    const yearMax = parseInt(document.getElementById('editYearMax').value) || null;
    const media = document.getElementById('editMediaType').value || null;
    const region = document.getElementById('editRegion')?.value || null;
    const kwWhite = [];
    document.querySelectorAll('#editGenreTags .tag-option.selected').forEach(t => kwWhite.push(t.dataset.value));
    const kwBlack = [];
    document.querySelectorAll('#editExcludeTags .tag-option.selected').forEach(t => kwBlack.push(t.dataset.value));
    const blockUnrated = document.getElementById('editBlockUnrated').checked;
    const notifyNew = document.getElementById('editNotifyNew').checked;

    const autoRules = {};
    if (minRating) autoRules.min_rating = minRating;
    if (topN) autoRules.auto_top_n = topN;
    if (yearMin) autoRules.year_min = yearMin;
    if (yearMax) autoRules.year_max = yearMax;
    if (media) autoRules.media = media;
    if (region) autoRules.region = region;
    if (kwWhite.length) autoRules.kw_white = kwWhite;
    if (kwBlack.length) autoRules.kw_black = kwBlack;
    if (blockUnrated) autoRules.block_unrated = true;

    return {
        autoRules,
        topN,
        notifyNew,
    };
}

function fillRuleForm(filters = {}, rules = {}) {
    document.getElementById('editMinRating').value = rules.min_rating || '';
    document.getElementById('editTopN').value = rules.auto_top_n || filters.top_n || '';
    document.getElementById('editYearMin').value = rules.year_min || '';
    document.getElementById('editYearMax').value = rules.year_max || '';
    document.getElementById('editMediaType').value = rules.media || '';
    document.getElementById('editRegion').value = rules.region || '';
    document.getElementById('editBlockUnrated').checked = !!rules.block_unrated;
    document.getElementById('editNotifyNew').checked = filters.notify_new_items !== false;
    document.querySelectorAll('#editGenreTags .tag-option').forEach(t => {
        t.classList.toggle('selected', (rules.kw_white || []).includes(t.dataset.value));
    });
    document.querySelectorAll('#editExcludeTags .tag-option').forEach(t => {
        t.classList.toggle('selected', (rules.kw_black || []).includes(t.dataset.value));
    });
}

function renderGlobalRules() {
    const rules = state.defaultRules || {};
    const minRatingEl = document.getElementById('globalMinRating');
    const yearRangeEl = document.getElementById('globalYearRange');
    const mediaTypeEl = document.getElementById('globalMediaType');
    const kwBlackEl = document.getElementById('globalKwBlack');
    const topNEl = document.getElementById('globalTopN');
    if (minRatingEl) minRatingEl.textContent = rules.min_rating ? `≥ ${rules.min_rating}` : '未设置';
    if (yearRangeEl) yearRangeEl.textContent = (rules.year_min || rules.year_max) ? `${rules.year_min || '不限'} - ${rules.year_max || '不限'}` : '不限';
    if (mediaTypeEl) mediaTypeEl.textContent = rules.media === 'movie' ? '电影' : (rules.media === 'tv' ? '剧集' : '不限');
    if (kwBlackEl) kwBlackEl.textContent = formatRuleText(rules.kw_black, '无');
    if (topNEl) topNEl.textContent = rules.auto_top_n ? `前 ${rules.auto_top_n} 条` : '全部';
}
// ========== 模态框操作 ==========

// 添加订阅模态框
function openAddModal() {
    document.getElementById('addSubModal')?.classList.add('show');
    document.getElementById('addSubUrl')?.focus();
    const chatInput = document.getElementById('addSubChatId');
    if (chatInput && state.prefChatId) {
        chatInput.value = state.prefChatId;
    }
}

function closeAddModal() {
    document.getElementById('addSubModal')?.classList.remove('show');
    const urlInput = document.getElementById('addSubUrl');
    if (urlInput) urlInput.value = '';
    const useDefaults = document.getElementById('addSubUseDefaultRules');
    if (useDefaults) useDefaults.checked = true;
}


async function submitAddSub() {
    const url = document.getElementById('addSubUrl')?.value?.trim();
    const policy = document.getElementById('addSubPolicy')?.value || 'new_only';
    const chatId = parseInt(document.getElementById('addSubChatId')?.value || state.prefChatId || 0, 10);
    const useDefaultRules = !!document.getElementById('addSubUseDefaultRules')?.checked;
    const submitBtn = document.querySelector('#addSubModal .hotlist-btn-primary');

    if (!url) {
        showToast('请输入榜单链接或 Key', 'error');
        return;
    }
    if (!chatId) {
        showToast('缺少 Chat ID，请先配置 TG_CHAT_ID', 'error');
        return;
    }

    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-small"></span> 添加中...';
    }

    try {
        const filters = useDefaultRules && state.defaultRules && Object.keys(state.defaultRules).length ? { auto_rules: state.defaultRules, notify_new_items: true } : undefined;
        const data = await HotlistAPI.addSubscription({
            chat_id: chatId,
            url: url,
            mode: 'incremental',
            sub_policy: policy,
            backfill_first: policy === 'paged',
            filters: filters
        });

        if (data.ok) {
            showToast('添加成功！', 'success');
            HotlistCache.invalidate(HotlistCache.KEY);
            closeAddModal();
            await loadData();
        } else {
            showToast('添加失败: ' + (data.detail || '未知错误'), 'error');
        }
    } catch (err) {
        console.error('submitAddSub error:', err);
        showToast('网络错误，请重试', 'error');
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.innerHTML = '添加';
        }
    }
}

// 编辑规则模态框

function editGlobalRules() {
    state.isGlobalEdit = true;
    state.editingSubKey = null;
    state.editingChatId = null;
    document.getElementById('editRulesTitle').textContent = '编辑全局默认规则';
    fillRuleForm({ notify_new_items: true }, state.defaultRules || {});
    document.getElementById('editRulesModal')?.classList.add('show');
}

function editSubRules(listKey, chatId) {
    state.isGlobalEdit = false;
    state.editingSubKey = listKey;
    state.editingChatId = chatId;
    
    const sub = state.subs.find(s => s.list_key === listKey && s.chat_id === chatId);
    const title = getListName(listKey);
    
    document.getElementById('editRulesTitle').textContent = `编辑规则 - ${title}`;
    
    const filters = sub?.filters || {};
    const rules = filters.auto_rules || {};
    fillRuleForm(filters, rules);
    document.getElementById('editRulesModal')?.classList.add('show');
}

function closeEditRulesModal() {
    document.getElementById('editRulesModal')?.classList.remove('show');
    clearEditForm();
}

function clearEditForm() {
    ['editMinRating', 'editTopN', 'editYearMin', 'editYearMax', 'editMediaType', 'editRegion'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = '';
    });
    document.getElementById('editBlockUnrated').checked = false;
    document.getElementById('editNotifyNew').checked = true;
    // 清除标签选择
    document.querySelectorAll('.tag-option').forEach(t => t.classList.remove('selected'));
}


async function submitEditRules() {
    const submitBtn = document.querySelector('#editRulesModal .hotlist-btn-primary');
    const { autoRules, topN, notifyNew } = getCurrentFormRules();

    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-small"></span> 保存中...';
    }

    try {
        if (state.isGlobalEdit) {
            const data = await HotlistAPI.saveDefaultRules(autoRules);
            if (data.ok) {
                state.defaultRules = data.rules || {};
                renderGlobalRules();
                showToast('全局默认规则已保存', 'success');
                closeEditRulesModal();
            } else {
                showToast('保存失败: ' + (data.detail || '未知错误'), 'error');
            }
            return;
        }

        const patch = {
            notify_new_items: notifyNew,
            auto_rules: Object.keys(autoRules).length ? autoRules : {}
        };
        if (topN) patch.top_n = topN;

        const data = await HotlistAPI.patchSubscription(
            state.editingChatId,
            state.editingSubKey,
            patch
        );

        if (data.ok) {
            showToast('规则保存成功', 'success');
            HotlistCache.invalidate(HotlistCache.KEY);
            closeEditRulesModal();
            await loadData();
        } else {
            showToast('保存失败: ' + (data.detail || '未知错误'), 'error');
        }
    } catch (err) {
        console.error('submitEditRules error:', err);
        showToast('网络错误，请重试', 'error');
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.innerHTML = '保存';
        }
    }
}

// ========== 操作函数 ==========


async function quickSubscribe(listKey, listUrl) {
    const chatId = state.prefChatId || prompt('请输入 Chat ID:');
    if (!chatId) return;
    
    try {
        const filters = state.defaultRules && Object.keys(state.defaultRules).length ? { auto_rules: state.defaultRules, notify_new_items: true } : undefined;
        const data = await HotlistAPI.addSubscription({
            chat_id: parseInt(chatId),
            list_key: listKey,
            url: listUrl,
            mode: 'incremental',
            filters: filters
        });
        
        if (data.ok) {
            showToast('订阅成功！', 'success');
            HotlistCache.invalidate(HotlistCache.KEY);
            await loadData();
        } else {
            showToast('订阅失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    }
}

async function quickUnsubscribe(listKey) {
    const sub = state.subs.find(s => s.list_key === listKey);
    if (!sub) return;
    if (!confirm('确定取消订阅？')) return;
    
    try {
        const data = await HotlistAPI.deleteSubscription(sub.chat_id, listKey);
        if (data.ok) {
            showToast('已取消订阅', 'success');
            HotlistCache.invalidate(HotlistCache.KEY);
            await loadData();
        } else {
            showToast('取消失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    }
}

async function deleteSub(listKey, chatId) {
    if (!confirm('确定删除此订阅？')) return;
    
    // 找到卡片元素，添加删除动画
    const card = document.querySelector(`.sub-card[data-key="${listKey}"][data-chat="${chatId}"]`);
    if (card) {
        card.classList.add('deleting');
    }
    
    try {
        const data = await HotlistAPI.deleteSubscription(chatId, listKey);
        if (data.ok) {
            showToast('删除成功', 'success');
            HotlistCache.invalidate(HotlistCache.KEY);
            // 动画完成后刷新
            setTimeout(async () => {
                await loadData();
            }, 300);
        } else {
            if (card) card.classList.remove('deleting');
            showToast('删除失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        if (card) card.classList.remove('deleting');
        showToast('网络错误', 'error');
    }
}

async function refreshSub(listKey, chatId) {
    // 找到刷新按钮，添加旋转动画
    const card = document.querySelector(`.sub-card[data-key="${listKey}"][data-chat="${chatId}"]`);
    const refreshBtn = card?.querySelector('.btn-icon[title="刷新"]');
    if (refreshBtn) {
        refreshBtn.classList.add('spinning');
        refreshBtn.disabled = true;
    }
    
    try {
        const data = await HotlistAPI.backfillNext(chatId, listKey, 0);
        if (data.ok) {
            showToast('刷新成功', 'success');
        } else {
            showToast('刷新失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('刷新失败', 'error');
    } finally {
        if (refreshBtn) {
            refreshBtn.classList.remove('spinning');
            refreshBtn.disabled = false;
        }
    }
}

function viewOnDouban(listKey) {
    window.open(`https://m.douban.com/subject_collection/${listKey}/`, '_blank');
}

// ========== 工具函数（使用公共模块）==========
// escapeHtml 和 showToast 已在 common.js 中定义
// 无需在此重复定义

// 模态框外部点击关闭
document.addEventListener('click', (e) => {
    if (e.target.id === 'addSubModal') closeAddModal();
    if (e.target.id === 'editRulesModal') closeEditRulesModal();
});

// ESC 关闭
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        closeAddModal();
        closeEditRulesModal();
    }
});
