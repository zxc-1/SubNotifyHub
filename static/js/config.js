/**
 * Unified Config Page JavaScript
 * 
 * Handles:
 * - Config loading and form population
 * - Config group collapse/expand
 * - Config saving with change detection
 * - Status display and refresh
 * - Test connections
 */

// ========================================
// Global State
// ========================================

const ConfigPage = {
    groups: ['settings', 'notifier', 'telegram', 'cloud115', 'forward', 'hdhive'],
    originalData: {},
    currentData: {},
    isLoading: false,
    
    // Field mappings: element ID -> config path
    fieldMappings: {
        // Settings group
        'settings_emby_base_url': { group: 'settings', field: 'emby_base_url' },
        'settings_emby_api_key': { group: 'settings', field: 'emby_api_key' },
        'settings_emby_wait_image': { group: 'settings', field: 'emby_wait_image', type: 'checkbox' },
        'settings_emby_wait_image_max': { group: 'settings', field: 'emby_wait_image_max', type: 'number' },
        'settings_tmdb_api_key': { group: 'settings', field: 'tmdb_api_key' },
        'settings_webhook_secret': { group: 'settings', field: 'webhook_secret' },
        'settings_webhook_allowed_ips': { group: 'settings', field: 'webhook_allowed_ips', type: 'list' },
        'settings_webhook_trust_proxy': { group: 'settings', field: 'webhook_trust_proxy', type: 'checkbox' },
        
        // Notifier group
        'notifier_notifier_types': { group: 'notifier', field: 'notifier_types' },
        'notifier_notifier_queue_size': { group: 'notifier', field: 'notifier_queue_size', type: 'number' },
        'notifier_notifier_concurrency': { group: 'notifier', field: 'notifier_concurrency', type: 'number' },
        'notifier_notifier_timeout': { group: 'notifier', field: 'notifier_timeout', type: 'number' },
        'notifier_notifier_enqueue_timeout': { group: 'notifier', field: 'notifier_enqueue_timeout', type: 'number' },
        'notifier_notifier_parallel': { group: 'notifier', field: 'notifier_parallel', type: 'checkbox' },
        'notifier_notifier_require_all': { group: 'notifier', field: 'notifier_require_all', type: 'checkbox' },
        'notifier_notifier_dry_run': { group: 'notifier', field: 'notifier_dry_run', type: 'checkbox' },
        'notifier_notifier_max_retry': { group: 'notifier', field: 'notifier_max_retry', type: 'number' },
        'notifier_notifier_backoff_base': { group: 'notifier', field: 'notifier_backoff_base', type: 'number' },
        'notifier_notifier_backoff_max': { group: 'notifier', field: 'notifier_backoff_max', type: 'number' },
        'notifier_notifier_jitter': { group: 'notifier', field: 'notifier_jitter', type: 'number' },
        'notifier_notifier_agg_window': { group: 'notifier', field: 'notifier_agg_window', type: 'number' },
        'notifier_notifier_agg_max': { group: 'notifier', field: 'notifier_agg_max', type: 'number' },
        'notifier_episode_dedup_strategy': { group: 'notifier', field: 'episode_dedup_strategy' },
        'notifier_dedup_ttl': { group: 'notifier', field: 'dedup_ttl', type: 'number' },
        'notifier_dedup_max_size': { group: 'notifier', field: 'dedup_max_size', type: 'number' },
        'notifier_dedup_persistent': { group: 'notifier', field: 'dedup_persistent', type: 'checkbox' },
        
        // Telegram group
        'telegram_bot_token': { group: 'telegram', field: 'bot_token' },
        'telegram_chat_id': { group: 'telegram', field: 'chat_id' },
        'telegram_bot_mode': { group: 'telegram', field: 'bot_mode' },
        'telegram_poll_timeout': { group: 'telegram', field: 'poll_timeout', type: 'number' },
        'telegram_inbound_enabled': { group: 'telegram', field: 'inbound_enabled', type: 'checkbox' },
        'telegram_outbox_enabled': { group: 'telegram', field: 'outbox_enabled', type: 'checkbox' },
        'telegram_allowed_user_ids': { group: 'telegram', field: 'allowed_user_ids', type: 'list' },
        'telegram_webhook_secret': { group: 'telegram', field: 'webhook_secret' },
        
        // Cloud115 group
        'cloud115_cookie': { group: 'cloud115', field: 'cookie' },
        'cloud115_qr_app': { group: 'cloud115', field: 'qr_app' },
        'cloud115_dup_mode': { group: 'cloud115', field: 'dup_mode' },
        'cloud115_dup_window': { group: 'cloud115', field: 'dup_window', type: 'number' },
        'cloud115_health_enabled': { group: 'cloud115', field: 'health_enabled', type: 'checkbox' },
        'cloud115_poll_on_submit': { group: 'cloud115', field: 'poll_on_submit', type: 'checkbox' },
        
        // Forward group
        'forward_enabled': { group: 'forward', field: 'enabled', type: 'checkbox' },
        'forward_debug': { group: 'forward', field: 'debug', type: 'checkbox' },
        'forward_season_filter': { group: 'forward', field: 'season_filter', type: 'checkbox' },
        'forward_sub_cache_ttl': { group: 'forward', field: 'sub_cache_ttl', type: 'number' },
        'forward_mediahelp_base': { group: 'forward', field: 'mediahelp_base' },
        'forward_mediahelp_username': { group: 'forward', field: 'mediahelp_username' },
        'forward_mediahelp_password': { group: 'forward', field: 'mediahelp_password' },
        'forward_token': { group: 'forward', field: 'token' },
        'forward_allow_no_token': { group: 'forward', field: 'allow_no_token', type: 'checkbox' },
        'forward_allow_public_notify': { group: 'forward', field: 'allow_public_notify', type: 'checkbox' },
        'hdhive_checkin_enabled': { group: 'hdhive', field: 'checkin_enabled', type: 'checkbox' },
        'hdhive_login_discovery_enabled': { group: 'hdhive', field: 'login_discovery_enabled', type: 'checkbox' },
        'hdhive_login_action_id_override': { group: 'hdhive', field: 'login_action_id_override' },
        'hdhive_login_discovery_ttl_sec': { group: 'hdhive', field: 'login_discovery_ttl_sec', type: 'number' },
        'hdhive_checkin_schedule_mode': { group: 'hdhive', field: 'checkin_schedule_mode' },
        'hdhive_checkin_random_window_start': { group: 'hdhive', field: 'checkin_random_window_start' },
        'hdhive_checkin_random_window_end': { group: 'hdhive', field: 'checkin_random_window_end' },
        'hdhive_checkin_cron': { group: 'hdhive', field: 'checkin_cron' },
        'hdhive_checkin_discovery_enabled': { group: 'hdhive', field: 'checkin_discovery_enabled', type: 'checkbox' },
        'hdhive_checkin_action_id_override': { group: 'hdhive', field: 'checkin_action_id_override' },
        'hdhive_checkin_discovery_ttl_sec': { group: 'hdhive', field: 'checkin_discovery_ttl_sec', type: 'number' },
    }
};

// ========================================
// Initialization
// ========================================

document.addEventListener('DOMContentLoaded', async () => {
    initTabs();
    initConfigMobileControls();
    window.addEventListener('resize', () => initConfigMobileControls());
    await loadConfig();
    bindFormEvents();
    initHdhiveScheduleMode();
});



function initTabs() {
    const tabs = Array.from(document.querySelectorAll('.hotlist-tab[data-tab]'));
    const panels = Array.from(document.querySelectorAll('.tab-panel[data-tab-panel]'));
    if (tabs.length === 0 || panels.length === 0) return;

    // Prefer: URL query (?tab=settings) > hash (#settings) > localStorage > default
    let queryTab = '';
    try {
        const params = new URLSearchParams(window.location.search || '');
        queryTab = String(params.get('tab') || params.get('page') || '').trim();
    } catch (e) {
        queryTab = '';
    }
    const hash = (location.hash || '').replace('#','').trim();
    const saved = localStorage.getItem('snh_config_tab') || '';
    const defaultTab = tabs[0].getAttribute('data-tab');
    const wanted = (queryTab && tabs.some(t => t.getAttribute('data-tab') === queryTab)) ? queryTab :
                   (hash && tabs.some(t => t.getAttribute('data-tab') === hash)) ? hash :
                   (saved && tabs.some(t => t.getAttribute('data-tab') === saved)) ? saved :
                   defaultTab;

    function apply(tab) {
        tabs.forEach(btn => {
            const isActive = btn.getAttribute('data-tab') === tab;
            btn.classList.toggle('active', isActive);
            btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
        });
        panels.forEach(p => {
            const show = p.getAttribute('data-tab-panel') === tab;
            p.hidden = !show;
        });
        try { localStorage.setItem('snh_config_tab', tab); } catch(e) {}
        try {
            const url = new URL(window.location.href);
            url.searchParams.set('page', 'config');
            url.searchParams.set('tab', tab);
            history.replaceState(null, '', `${url.pathname}?${url.searchParams.toString()}#${tab}`);
        } catch (e) {}
        initConfigMobileControls();
    }

    tabs.forEach(btn => btn.addEventListener('click', () => apply(btn.getAttribute('data-tab'))));
    apply(wanted);
}

function initConfigMobileControls() {
    const mobileSave = document.getElementById('saveConfigBtnMobile');
    if (mobileSave && !mobileSave._bound) {
        mobileSave._bound = true;
        mobileSave.addEventListener('click', () => saveConfig());
    }

    const cards = Array.from(document.querySelectorAll('.tab-panel:not([hidden]) .config-card'));
    if (cards.length === 0) return;

    cards.forEach((card, idx) => {
        const header = card.querySelector('.config-card-header');
        if (!header) return;
        if (window.innerWidth <= 767 && idx > 0 && !card.classList.contains('is-collapsed')) {
            card.classList.add('is-collapsed');
        }
        header.setAttribute('aria-expanded', card.classList.contains('is-collapsed') ? 'false' : 'true');
        if (header._collapseBound) return;
        header._collapseBound = true;
        header.addEventListener('click', (e) => {
            if (window.innerWidth > 767) return;
            const interactive = e.target.closest('button,a,input,select,textarea,label');
            if (interactive) return;
            card.classList.toggle('is-collapsed');
            header.setAttribute('aria-expanded', card.classList.contains('is-collapsed') ? 'false' : 'true');
        });
    });
}



function bindFormEvents() {
    // Track changes on all form inputs
    Object.keys(ConfigPage.fieldMappings).forEach(elementId => {
        const element = document.getElementById(elementId);
        if (element) {
            element.addEventListener('change', () => updateCurrentData(elementId));
            element.addEventListener('input', () => updateCurrentData(elementId));
        }
    });
}

function initHdhiveScheduleMode() {
    const modeEl = document.getElementById('hdhive_checkin_schedule_mode');
    if (!modeEl || modeEl._bound) {
        updateHdhiveScheduleModeUI();
        return;
    }
    modeEl._bound = true;
    modeEl.addEventListener('change', updateHdhiveScheduleModeUI);
    updateHdhiveScheduleModeUI();
}

function updateHdhiveScheduleModeUI() {
    const mode = document.getElementById('hdhive_checkin_schedule_mode')?.value || 'random';
    const randomGroup = document.getElementById('hdhiveRandomWindowGroup');
    const cronGroup = document.getElementById('hdhiveCronGroup');
    if (randomGroup) randomGroup.hidden = mode !== 'random';
    if (cronGroup) cronGroup.hidden = mode !== 'cron';
}

function validateHdhiveScheduleMode() {
    const mode = document.getElementById('hdhive_checkin_schedule_mode')?.value || 'random';
    const cron = (document.getElementById('hdhive_checkin_cron')?.value || '').trim();
    if (mode === 'cron' && cron && cron.split(/\s+/).filter(Boolean).length !== 5) {
        throw new Error('HDHive Cron 表达式需要 5 段');
    }
}

function updateCurrentData(elementId) {
    const mapping = ConfigPage.fieldMappings[elementId];
    if (!mapping) return;
    
    const element = document.getElementById(elementId);
    if (!element) return;
    
    if (!ConfigPage.currentData[mapping.group]) {
        ConfigPage.currentData[mapping.group] = {};
    }
    
    let value;
    if (mapping.type === 'checkbox') {
        value = element.checked;
    } else if (mapping.type === 'number') {
        value = parseFloat(element.value) || 0;
    } else if (mapping.type === 'list') {
        // Convert comma-separated string to array
        value = element.value.split(',').map(s => s.trim()).filter(s => s);
    } else {
        value = element.value;
    }
    
    ConfigPage.currentData[mapping.group][mapping.field] = value;
}


// ========================================
// Config Loading
// ========================================

async function loadConfig() {
    ConfigPage.isLoading = true;
    
    try {
        const payload = await window.adminApi.config.get(12000);
        const config = payload?.config || {};
        const status = payload?.status || {};

        ConfigPage.originalData = JSON.parse(JSON.stringify(config));
        ConfigPage.currentData = JSON.parse(JSON.stringify(config));
        populateForms(config);
        updateHdhiveScheduleModeUI();
        updateStatus(status);
            // Hook for feature-specific UI (e.g., HDHive accounts table)
            try {
                if (window.onConfigLoaded) window.onConfigLoaded(config, status);
            } catch (e) {
                console.warn('onConfigLoaded hook error:', e);
            }
    } catch (e) {
        console.error('Load config error:', e);
        showToast('加载配置失败: ' + (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : '网络错误'), 'error');
    }
    
    ConfigPage.isLoading = false;
}

function populateForms(config) {
    Object.entries(ConfigPage.fieldMappings).forEach(([elementId, mapping]) => {
        const element = document.getElementById(elementId);
        if (!element) return;
        
        const groupData = config[mapping.group] || {};
        let value = groupData[mapping.field];
        
        if (value === undefined || value === null) {
            value = mapping.type === 'checkbox' ? false : '';
        }
        
        if (mapping.type === 'checkbox') {
            element.checked = Boolean(value);
        } else if (mapping.type === 'list' && Array.isArray(value)) {
            element.value = value.join(', ');
        } else {
            element.value = value;
        }
    });
}

function updateStatus(status) {
    if (!status) return;
    
    // Emby status
    const embyItem = document.getElementById('status_emby');
    if (embyItem) {
        embyItem.className = 'status-item ' + (status.emby_connected ? 'connected' : '');
        embyItem.querySelector('.status-value').textContent = status.emby_connected ? '已连接' : '未配置';
    }
    
    // Telegram status
    const tgItem = document.getElementById('status_tg');
    if (tgItem) {
        tgItem.className = 'status-item ' + (status.tg_connected ? 'connected' : '');
        tgItem.querySelector('.status-value').textContent = status.tg_connected ? '已连接' : '未配置';
    }
    
    // TMDB status
    const tmdbItem = document.getElementById('status_tmdb');
    if (tmdbItem) {
        tmdbItem.className = 'status-item ' + (status.tmdb_configured ? 'configured' : '');
        tmdbItem.querySelector('.status-value').textContent = status.tmdb_configured ? '已配置' : '未配置';
    }
    
    // Cloud115 status
    const cloud115Item = document.getElementById('status_cloud115');
    if (cloud115Item) {
        cloud115Item.className = 'status-item ' + (status.cloud115_configured ? 'configured' : '');
        cloud115Item.querySelector('.status-value').textContent = status.cloud115_configured ? '已配置' : '未配置';
    }
    
    // Forward status
    const forwardItem = document.getElementById('status_forward');
    if (forwardItem) {
        forwardItem.className = 'status-item ' + (status.forward_ok ? 'connected' : '');
        forwardItem.querySelector('.status-value').textContent = status.forward_ok ? '运行中' : '未配置';
    }
}

// ========================================
// Config Saving
// ========================================

async function saveConfig() {
    if (ConfigPage.isLoading) return;
    
    const changes = getChangedFields();
    
    if (Object.keys(changes).length === 0) {
        showToast('没有需要保存的更改', 'info');
        return;
    }
    
    const saveButtons = ['saveConfigBtn', 'saveConfigBtnMobile']
        .map(id => document.getElementById(id))
        .filter(Boolean);
    saveButtons.forEach(btn => {
        if (!btn.dataset.originalHtml) btn.dataset.originalHtml = btn.innerHTML;
        btn.disabled = true;
        btn.setAttribute('aria-busy', 'true');
        btn.innerHTML = '<svg class="spin" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg> 保存中...';
    });
    
    try {
        const result = await window.adminApi.config.save(changes, 12000);
        showToast(result?.flash?.body || '配置已保存', 'success');
        ConfigPage.originalData = JSON.parse(JSON.stringify(ConfigPage.currentData));
        // Reload to get fresh data
        await loadConfig();
    } catch (e) {
        console.error('Save config error:', e);
        showToast('保存失败: ' + (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : '网络错误'), 'error');
    } finally {
        saveButtons.forEach(btn => {
            btn.disabled = false;
            btn.removeAttribute('aria-busy');
            btn.innerHTML = btn.dataset.originalHtml || '<svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg> 保存更改';
        });
    }
}

function getChangedFields() {
    const changes = {};
    
    for (const group of ConfigPage.groups) {
        const groupChanges = {};
        const original = ConfigPage.originalData[group] || {};
        const current = ConfigPage.currentData[group] || {};
        
        for (const [key, value] of Object.entries(current)) {
            const origValue = original[key];
            
            // Skip if values are equal
            if (JSON.stringify(origValue) === JSON.stringify(value)) {
                continue;
            }
            
            // Skip masked sensitive fields (contain *)
            if (typeof value === 'string' && value.includes('*')) {
                continue;
            }
            
            groupChanges[key] = value;
        }
        
        if (Object.keys(groupChanges).length > 0) {
            changes[group] = groupChanges;
        }
    }
    
    return changes;
}

// ========================================
// Status & Actions
// ========================================

async function refreshStatus() {
    await loadConfig();
    showToast('状态已刷新', 'success');
}

async function testEmbyConnection() {
    const url = (document.getElementById('settings_emby_base_url')?.value || '').trim();
    const key = (document.getElementById('settings_emby_api_key')?.value || '').trim();
    if (!url || !key) {
        showToast('请先填写 Emby 地址和 API Key', 'warning');
        return;
    }

    showToast('正在测试 Emby 连接...', 'info');
    try {
        await window.adminApi.config.testEmby({ url, key }, 12000);
        showToast('Emby 连接成功！', 'success');
    } catch (e) {
        console.error('testEmbyConnection error:', e);
        showToast('Emby 连接失败: ' + (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : '网络错误'), 'error');
    }
}

async function testTelegramConnection() {
    // Config 页目前没有独立的 Telegram 测试 API（统一在 TG Bot 页面提供）。
    // 避免“假成功”误导，这里给出明确指引。
    showToast('Telegram 测试请到「TG Bot」页面执行（本页不提供独立测试接口）', 'info');
}

async function testCloud115Connection() {
    showToast('正在检查 115 云盘状态...', 'info');
    try {
        const data = await window.adminApi.config.testCloud115(12000);
        const uid = data && data.uid ? `UID=${data.uid}` : 'OK';
        showToast(`115 云盘可用（${uid}）`, 'success');
    } catch (e) {
        console.error('testCloud115Connection error:', e);
        showToast('115 云盘不可用: ' + (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : '网络错误'), 'error');
    }
}

async function testMediaHelpConnection() {
    showToast('正在测试 MediaHelp 连接...', 'info');
    try {
        await window.adminApi.config.testMediahelp(12000);
        showToast('MediaHelp 连接成功！', 'success');
    } catch (e) {
        console.error('testMediaHelpConnection error:', e);
        showToast('MediaHelp 连接失败: ' + (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : '网络错误'), 'error');
    }
}

async function testAllConnections() {
    showToast('正在测试所有连接...', 'info');
    // 顺序执行，避免同时弹多条 toast
    await testEmbyConnection();
    await testCloud115Connection();
    await testMediaHelpConnection();
    showToast('连接测试已完成', 'success');
}

function showQrLogin() {
    const app = (document.getElementById('cloud115_qr_app')?.value || 'alipaymini').trim();
    startCloud115QrLogin(app);
}

function clearAllCache() {
    if (confirm('确定要清除所有缓存吗？')) {
        try {
            const keys = [];
            for (let i = 0; i < localStorage.length; i++) {
                const k = localStorage.key(i);
                if (k && k.startsWith('snh_')) keys.push(k);
            }
            keys.forEach(k => localStorage.removeItem(k));
        } catch (e) {
            console.warn('clearAllCache failed:', e);
        }
        showToast('本地缓存已清除', 'success');
    }
}

// ========================================
// Cloud115 QR Login (modal + polling)
// ========================================

function _ensureQrModal() {
    let modal = document.getElementById('cloud115QrModal');
    if (modal) return modal;

    modal = document.createElement('div');
    modal.id = 'cloud115QrModal';
    modal.className = 'modal-overlay';
    modal.innerHTML = `
        <div class="modal">
            <div class="modal-header">
                <h3>115 扫码登录</h3>
                <button class="modal-close" aria-label="Close">×</button>
            </div>
            <div class="modal-body">
                <div id="cloud115QrStatus" class="form-hint" style="margin-bottom: 12px;">正在生成二维码...</div>
                <div style="display:flex; justify-content:center;">
                    <img id="cloud115QrImg" alt="115 QR" style="max-width: 260px; width: 100%; border-radius: 8px; background: #fff;" />
                </div>
                <div class="form-hint" style="margin-top: 12px;">
                    扫码成功后会自动把 Cookie 填入上方输入框（请记得保存配置）。
                </div>
            </div>
            <div class="modal-footer">
                <button class="btn-secondary" id="cloud115QrCancel">关闭</button>
            </div>
        </div>
    `;
    document.body.appendChild(modal);

    const close = () => modal.classList.remove('show');
    modal.querySelector('.modal-close')?.addEventListener('click', close);
    modal.querySelector('#cloud115QrCancel')?.addEventListener('click', close);
    modal.addEventListener('click', (e) => {
        if (e.target === modal) close();
    });
    return modal;
}

async function startCloud115QrLogin(app) {
    const modal = _ensureQrModal();
    modal.classList.add('show');

    const statusEl = document.getElementById('cloud115QrStatus');
    const imgEl = document.getElementById('cloud115QrImg');
    if (statusEl) statusEl.textContent = '正在生成二维码...';
    if (imgEl) imgEl.removeAttribute('src');

    let qid = '';
    let qtoken = '';
    try {
        const data = await window.adminApi.config.startCloud115Qr({ app }, 12000);
        qid = data.qid || '';
        qtoken = data.qtoken || '';
        if (imgEl && data.png_base64) {
            imgEl.src = 'data:image/png;base64,' + data.png_base64;
        }
        if (statusEl) statusEl.textContent = '请使用 115 App 扫码（有效期较短，请尽快完成）';
    } catch (e) {
        console.error('cloud115 qrcode start error:', e);
        const msg = (typeof snhErrorMessage === 'function' ? snhErrorMessage(e) : '网络错误');
        if (statusEl) statusEl.textContent = '生成二维码失败：' + msg;
        showToast('扫码登录失败: ' + msg, 'error');
        return;
    }

    // Poll status
    const startedAt = Date.now();
    const maxMs = 2 * 60 * 1000; // 2 minutes

    while (Date.now() - startedAt < maxMs) {
        // modal closed
        if (!modal.classList.contains('show')) return;
        await new Promise(r => setTimeout(r, 1500));
        try {
            const env = await window.adminApi.config.pollCloud115QrEnvelope({ qid, qtoken }, 12000);
            const data = env.success
                ? (env.data || {})
                : ((env.error && env.error.details && env.error.details.payload) ? env.error.details.payload : {});

            const st = Number(data.status || 0);
            if (!env.success && st === 2) {
                const reason = (env.error && env.error.message) ? String(env.error.message) : (data.detail || 'unknown');
                if (statusEl) statusEl.textContent = '扫码完成，但未拿到 Cookie：' + reason;
                showToast('扫码完成但未获取到 Cookie', 'error');
                return;
            }
            if (st === 2 && data.cookie) {
                const cookieEl = document.getElementById('cloud115_cookie');
                if (cookieEl) cookieEl.value = String(data.cookie);
                // keep currentData in sync
                updateCurrentData('cloud115_cookie');
                if (statusEl) statusEl.textContent = '扫码成功，Cookie 已自动填入（请点击保存配置）';
                showToast('扫码成功，Cookie 已填入', 'success');
                return;
            }
            if (st === -1 || st === -2) {
                if (statusEl) statusEl.textContent = '扫码失败：' + (data.detail || '已过期/已取消');
                showToast('扫码失败：' + (data.detail || '已过期/已取消'), 'error');
                return;
            }
            if (statusEl) statusEl.textContent = data.detail ? String(data.detail) : '等待扫码...';
        } catch (e) {
            console.warn('cloud115 qrcode poll error:', e);
        }
    }

    if (statusEl) statusEl.textContent = '扫码超时，请关闭后重试';
    showToast('扫码超时，请重试', 'warning');
}

function viewLogs() {
    window.open('/admin/crawler?tab=runs', '_blank');
}

// ========================================
// Import/Export
// ========================================

function importConfig() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json';
    input.onchange = async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        
        try {
            const text = await file.text();
            const config = JSON.parse(text);
            
            // Validate structure
            if (!config || typeof config !== 'object') {
                throw new Error('无效的配置文件格式');
            }
            
            // Populate forms with imported data
            populateForms(config);
            ConfigPage.currentData = JSON.parse(JSON.stringify(config));
            
            showToast('配置已导入，请检查后保存', 'success');
        } catch (e) {
            showToast('导入失败: ' + e.message, 'error');
        }
    };
    input.click();
}

function exportConfig() {
    const config = ConfigPage.currentData;
    const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    
    const a = document.createElement('a');
    a.href = url;
    a.download = 'config-' + new Date().toISOString().slice(0, 10) + '.json';
    a.click();
    
    URL.revokeObjectURL(url);
    showToast('配置已导出', 'success');
}

// ========================================
// Utilities
// ========================================

function togglePassword(elementId) {
    const input = document.getElementById(elementId);
    if (input) {
        input.type = input.type === 'password' ? 'text' : 'password';
    }
}
