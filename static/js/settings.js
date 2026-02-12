// 通知配置页面 JS
// 增强版：添加缓存、API 封装、错误处理、活动日志
// 使用公共模块：common-cache.js, common-activity.js, common-form.js

// ==================== SettingsCache 缓存模块（使用公共模块）====================
// _Requirements: 1.3, 2.4, 9.1, 9.2, 9.3_
const SettingsCache = createCache('settings', {
    keys: { CONFIG: 'config', STATUS: 'status', ACTIVITY: 'activity_log' },
    ttls: { CONFIG: 2 * 60 * 1000, STATUS: 30 * 1000 }
});

// ==================== SettingsAPI 模块 ====================
// _Requirements: 1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 6.2, 6.3_
const SettingsAPI = {
    /**
     * 获取配置
     * @returns {Promise<{ok: boolean, config?: Object, detail?: string}>}
     */
    async getConfig() {
        const res = await fetch('/admin/settings/config.json');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    },

    /**
     * 保存配置
     * @param {Object} config 配置对象
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async saveConfig(config) {
        const res = await fetch('/admin/settings/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(config)
        });
        return await res.json();
    },

    /**
     * 获取状态
     * @returns {Promise<{ok: boolean, status?: Object, detail?: string}>}
     */
    async getStatus() {
        const res = await fetch('/admin/settings/status.json');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    },

    /**
     * 测试 Emby 连接
     * @param {string} url Emby 地址
     * @param {string} key API Key
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async testEmby(url, key) {
        const res = await fetch('/admin/settings/test_emby', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url, key })
        });
        return await res.json();
    },

    /**
     * 测试 115 连接
     * @param {string} cookie 115 Cookie
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async test115(cookie) {
        const res = await fetch('/admin/settings/test_115', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ cookie })
        });
        return await res.json();
    },

    /**
     * 清空死信队列
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async clearDeadletter() {
        const res = await fetch('/admin/settings/clear_deadletter', { method: 'POST' });
        return await res.json();
    },

    /**
     * 清空去重缓存
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async clearDedup() {
        const res = await fetch('/admin/settings/clear_dedup', { method: 'POST' });
        return await res.json();
    },

    /**
     * 重置配置
     * @returns {Promise<{ok: boolean, detail?: string}>}
     */
    async resetConfig() {
        const res = await fetch('/admin/settings/reset', { method: 'POST' });
        return await res.json();
    }
};

// ==================== ActivityLog 活动日志模块（使用公共模块）====================
// _Requirements: 7.1, 7.2, 7.3, 7.4_
const ActivityLog = createActivityLog(SettingsCache.ACTIVITY_KEY, 'activityLog', { maxEntries: 10 });

// ==================== 状态管理 ====================
let state = {
    config: {},
    status: {},
    isOnline: navigator.onLine,
    loading: {
        config: false,
        status: false,
        save: false,
        testEmby: false,
        test115: false,
        clearDeadletter: false,
        clearDedup: false,
        reset: false
    }
};

// 状态自动刷新定时器
let statusInterval = null;

// ==================== 页面初始化 ====================
document.addEventListener('DOMContentLoaded', () => {
    // 初始化 Tab 切换
    initTabSwitch();
    
    // 初始化活动日志
    ActivityLog.init();
    
    // 加载配置和状态（使用缓存）
    loadConfigWithCache();
    loadStatusWithCache();
    
    // 启动状态自动刷新
    startStatusAutoRefresh();
    
    // 监听网络状态
    window.addEventListener('online', () => {
        state.isOnline = true;
        updateOfflineIndicator();
        showToast('网络已恢复', 'success');
        loadConfigWithCache();
        loadStatusWithCache();
    });
    
    window.addEventListener('offline', () => {
        state.isOnline = false;
        updateOfflineIndicator();
        showToast('网络已断开，显示缓存数据', 'warning');
    });
    
    updateOfflineIndicator();
});

// ==================== Tab 切换 ====================
function switchSettingsTab(target) {
    console.log('[Settings] switchSettingsTab:', target);
    
    // 更新 Tab 状态
    document.querySelectorAll('.settings-tab').forEach(t => t.classList.remove('active'));
    const activeTab = document.querySelector(`.settings-tab[data-tab="${target}"]`);
    if (activeTab) activeTab.classList.add('active');
    
    // 切换面板
    document.querySelectorAll('.settings-panel').forEach(p => p.style.display = 'none');
    const panel = document.getElementById(`panel-${target}`);
    if (panel) panel.style.display = 'block';
}

function initTabSwitch() {
    // 保留兼容性，但主要通过 onclick 调用 switchSettingsTab
    console.log('[Settings] initTabSwitch called');
}

// ==================== 配置数据加载（stale-while-revalidate）====================
// _Requirements: 1.1, 1.4, 1.5_
async function loadConfigWithCache() {
    // 1. 先显示缓存数据
    const cached = SettingsCache.getStale(SettingsCache.CONFIG_KEY);
    if (cached && cached.config) {
        state.config = cached.config;
        fillForm(cached.config);
        updateCacheIndicator('config');
    }
    
    // 2. 后台获取最新数据
    state.loading.config = true;
    try {
        const data = await SettingsAPI.getConfig();
        if (data.ok) {
            SettingsCache.set(SettingsCache.CONFIG_KEY, data, SettingsCache.CONFIG_TTL);
            state.config = data.config || {};
            fillForm(state.config);
            updateCacheIndicator('config');
            updateStatusDisplayFromForm();
        }
    } catch (error) {
        console.warn('loadConfigWithCache error:', error);
        if (!cached) {
            showConfigError();
        }
    } finally {
        state.loading.config = false;
    }
}

// 显示配置加载错误
function showConfigError() {
    showToast('加载配置失败，请刷新重试', 'error');
    showRetryOption('config');
}

// 旧版 loadConfig 兼容
async function loadConfig() {
    return loadConfigWithCache();
}

// ==================== 表单填充 ====================
// _Requirements: 1.2_
function fillForm(config) {
    // Emby 配置
    setInputValue('embyBaseUrl', config.emby_base_url);
    setInputValue('embyApiKey', config.emby_api_key);
    setCheckbox('embyWaitImage', config.emby_wait_image !== false);
    setInputValue('embyWaitImageMax', config.emby_wait_image_max || 15);
    
    // Webhook 配置
    setInputValue('webhookSecret', config.webhook_secret);
    setInputValue('webhookAllowedIps', config.webhook_allowed_ips);
    setCheckbox('webhookTrustProxy', config.webhook_trust_proxy);
    
    // 通知器配置
    setInputValue('notifierTypes', config.notifier_types);
    setInputValue('notifierQueueSize', config.notifier_queue_size || 100);
    setInputValue('notifierConcurrency', config.notifier_concurrency || 3);
    setInputValue('notifierTimeout', config.notifier_timeout || 15);
    setInputValue('notifierEnqueueTimeout', config.notifier_enqueue_timeout || 2);
    setCheckbox('notifierParallel', config.notifier_parallel);
    setCheckbox('notifierRequireAll', config.notifier_require_all !== false);
    setCheckbox('notifierDryRun', config.notifier_dry_run);
    
    // 重试策略
    setInputValue('notifierMaxRetry', config.notifier_max_retry || 3);
    setInputValue('notifierBackoffBase', config.notifier_backoff_base || 2);
    setInputValue('notifierBackoffMax', config.notifier_backoff_max || 60);
    setInputValue('notifierJitter', config.notifier_jitter || 0.1);
    
    // 消息聚合
    setInputValue('notifierAggWindow', config.notifier_agg_window || 30);
    setInputValue('notifierAggMax', config.notifier_agg_max || 20);
    
    // Pipeline 配置
    setInputValue('pipelineSteps', config.pipeline_steps || 'extract,enrich,render,covers,content');
    setCheckbox('pipelineStrict', config.pipeline_strict);
    
    // 去重配置
    setSelectValue('episodeDedupStrategy', config.episode_dedup_strategy || 'series');
    setInputValue('dedupTTL', config.dedup_ttl || 600);
    setInputValue('dedupMaxSize', config.dedup_max_size || 5000);
    setCheckbox('dedupPersistent', config.dedup_persistent);
    
    // 高级配置
    setInputValue('tmdbApiKey', config.tmdb_api_key);
    setInputValue('cloud115Cookie', config.cloud115_cookie);
    setSelectValue('logLevel', config.log_level || 'INFO');
    setInputValue('debugHistorySize', config.debug_history_size || 100);
    setCheckbox('debugEnableApi', config.debug_enable_api);
}

// ==================== 表单数据收集 ====================
// _Requirements: 3.1_
function collectFormData() {
    return {
        // Emby
        emby_base_url: getInputValue('embyBaseUrl'),
        emby_api_key: getInputValue('embyApiKey'),
        emby_wait_image: getCheckbox('embyWaitImage'),
        emby_wait_image_max: getNumberValue('embyWaitImageMax', 15),
        
        // Webhook
        webhook_secret: getInputValue('webhookSecret'),
        webhook_allowed_ips: getInputValue('webhookAllowedIps'),
        webhook_trust_proxy: getCheckbox('webhookTrustProxy'),
        
        // Notifier
        notifier_types: getInputValue('notifierTypes'),
        notifier_queue_size: getNumberValue('notifierQueueSize', 100),
        notifier_concurrency: getNumberValue('notifierConcurrency', 3),
        notifier_timeout: getNumberValue('notifierTimeout', 15),
        notifier_enqueue_timeout: getNumberValue('notifierEnqueueTimeout', 2),
        notifier_parallel: getCheckbox('notifierParallel'),
        notifier_require_all: getCheckbox('notifierRequireAll'),
        notifier_dry_run: getCheckbox('notifierDryRun'),
        
        // Retry
        notifier_max_retry: getNumberValue('notifierMaxRetry', 3),
        notifier_backoff_base: getNumberValue('notifierBackoffBase', 2),
        notifier_backoff_max: getNumberValue('notifierBackoffMax', 60),
        notifier_jitter: getNumberValue('notifierJitter', 0.1),
        
        // Aggregate
        notifier_agg_window: getNumberValue('notifierAggWindow', 30),
        notifier_agg_max: getNumberValue('notifierAggMax', 20),
        
        // Pipeline
        pipeline_steps: getInputValue('pipelineSteps'),
        pipeline_strict: getCheckbox('pipelineStrict'),
        
        // Dedup
        episode_dedup_strategy: document.getElementById('episodeDedupStrategy')?.value || 'series',
        dedup_ttl: getNumberValue('dedupTTL', 600),
        dedup_max_size: getNumberValue('dedupMaxSize', 5000),
        dedup_persistent: getCheckbox('dedupPersistent'),
        
        // Advanced
        tmdb_api_key: getInputValue('tmdbApiKey'),
        cloud115_cookie: getInputValue('cloud115Cookie'),
        log_level: document.getElementById('logLevel')?.value || 'INFO',
        debug_history_size: getNumberValue('debugHistorySize', 100),
        debug_enable_api: getCheckbox('debugEnableApi')
    };
}

// ==================== 辅助函数（使用公共模块 common-form.js）====================
// setInputValue, setCheckbox, setSelectValue, getInputValue, getCheckbox, getNumberValue
// 已由 common-form.js 提供，此处不再重复定义

// ==================== 操作反馈辅助函数（使用公共模块 common-form.js）====================
// withMutationFeedback 已由 common-form.js 提供
// 此处提供页面级包装，自动传入 state 对象
async function withSettingsMutationFeedback(btn, loadingKey, asyncFn, successMsg, errorPrefix) {
    return withMutationFeedback(btn, loadingKey, asyncFn, successMsg, errorPrefix, state);
}

// ==================== 保存配置 ====================
// _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
async function saveAllConfig() {
    const btn = document.querySelector('.btn-save, [onclick*="saveAllConfig"]');
    
    const result = await withSettingsMutationFeedback(
        btn,
        'save',
        async () => {
            const config = collectFormData();
            return await SettingsAPI.saveConfig(config);
        },
        '配置保存成功',
        '保存失败'
    );
    
    if (result.ok) {
        // 清除缓存并重新加载
        SettingsCache.invalidate(SettingsCache.CONFIG_KEY);
        ActivityLog.add('保存了全部配置');
        updateCacheIndicator('config');
        updateStatusDisplayFromForm();
    }
}

// ==================== 状态数据加载（stale-while-revalidate）====================
// _Requirements: 2.1, 2.2, 2.5, 2.6_
async function loadStatusWithCache() {
    // 1. 先显示缓存数据
    const cached = SettingsCache.getStale(SettingsCache.STATUS_KEY);
    if (cached && cached.status) {
        state.status = cached.status;
        updateStatusDisplayFromAPI(cached.status);
    } else {
        // 无缓存，显示检测中状态
        updateStatusDisplayPending();
    }
    
    // 2. 获取最新数据
    state.loading.status = true;
    try {
        const data = await SettingsAPI.getStatus();
        if (data.ok && data.status) {
            SettingsCache.set(SettingsCache.STATUS_KEY, data, SettingsCache.STATUS_TTL);
            state.status = data.status;
            updateStatusDisplayFromAPI(data.status);
            updateCacheIndicator('status');
        }
    } catch (err) {
        console.warn('loadStatusWithCache error:', err);
        // 使用缓存数据或显示连接失败
        if (!cached) {
            updateStatusDisplayError();
        }
    } finally {
        state.loading.status = false;
    }
}

// 启动状态自动刷新
// _Requirements: 2.3_
function startStatusAutoRefresh() {
    if (statusInterval) clearInterval(statusInterval);
    statusInterval = setInterval(loadStatusWithCache, 30000);
    
    // 页面卸载时清除定时器
    window.addEventListener('beforeunload', () => {
        if (statusInterval) {
            clearInterval(statusInterval);
            statusInterval = null;
        }
    });
}

// 从 API 数据更新状态显示
// _Requirements: 2.2_
function updateStatusDisplayFromAPI(status) {
    if (!status) {
        updateStatusDisplayPending();
        return;
    }
    
    updateStatus('embyStatus', status.emby_connected, status.emby_connected ? '已连接' : '未配置');
    updateStatus('webhookStatus', status.webhook_configured, status.webhook_configured ? '已配置' : '未配置');
    updateStatus('notifierStatus', status.notifier_ready, status.notifier_ready ? '就绪' : '未配置');
    updateStatus('tmdbStatus', status.tmdb_configured, status.tmdb_configured ? '已配置' : '未配置');
    updateStatus('cloud115Status', status.cloud115_configured, status.cloud115_configured ? '已配置' : '未配置');
}

// 显示检测中状态
// _Requirements: 2.5_
function updateStatusDisplayPending() {
    ['embyStatus', 'webhookStatus', 'notifierStatus', 'tmdbStatus', 'cloud115Status'].forEach(id => {
        const el = document.getElementById(id);
        if (el) {
            el.textContent = '检测中...';
            el.className = 'status-badge pending';
        }
    });
}

// 显示连接失败状态
// _Requirements: 2.6_
function updateStatusDisplayError() {
    ['embyStatus', 'webhookStatus', 'notifierStatus', 'tmdbStatus', 'cloud115Status'].forEach(id => {
        const el = document.getElementById(id);
        if (el) {
            el.textContent = '连接失败';
            el.className = 'status-badge offline';
        }
    });
}

// 从表单值更新状态显示（兼容旧逻辑）
function updateStatusDisplayFromForm() {
    // Emby
    const embyUrl = getInputValue('embyBaseUrl');
    const embyKey = getInputValue('embyApiKey');
    updateStatus('embyStatus', embyUrl && embyKey);
    
    // Webhook
    const webhookSecret = getInputValue('webhookSecret');
    updateStatus('webhookStatus', !!webhookSecret);
    
    // Notifier
    const notifierTypes = getInputValue('notifierTypes');
    updateStatus('notifierStatus', !!notifierTypes, notifierTypes ? '就绪' : '未配置');
    
    // TMDB
    const tmdbKey = getInputValue('tmdbApiKey');
    updateStatus('tmdbStatus', !!tmdbKey);
    
    // 115
    const cloud115 = getInputValue('cloud115Cookie');
    updateStatus('cloud115Status', !!cloud115);
}

// 旧版 updateStatusDisplay 兼容
function updateStatusDisplay() {
    updateStatusDisplayFromForm();
}

function updateStatus(id, isOk, text) {
    const el = document.getElementById(id);
    if (!el) return;
    
    if (isOk) {
        el.textContent = text || '已配置';
        el.className = 'status-badge';
    } else {
        el.textContent = text || '未配置';
        el.className = 'status-badge offline';
    }
}

// ==================== 连接测试功能 ====================
// _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_
async function testEmbyConnection() {
    const url = getInputValue('embyBaseUrl');
    const key = getInputValue('embyApiKey');
    
    if (!url || !key) {
        showToast('请先填写 Emby 地址和 API Key', 'warning');
        return;
    }
    
    const btn = document.querySelector('[onclick*="testEmbyConnection"]');
    
    const result = await withSettingsMutationFeedback(
        btn,
        'testEmby',
        async () => await SettingsAPI.testEmby(url, key),
        'Emby 连接成功！',
        '连接失败'
    );
    
    if (result.ok) {
        ActivityLog.add('Emby 连接测试成功');
    } else {
        ActivityLog.add('Emby 连接测试失败');
    }
}

// _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_
async function test115Connection() {
    const cookie = getInputValue('cloud115Cookie');
    
    if (!cookie) {
        showToast('请先填写 115 Cookie', 'warning');
        return;
    }
    
    const btn = document.querySelector('[onclick*="test115Connection"]');
    
    const result = await withSettingsMutationFeedback(
        btn,
        'test115',
        async () => await SettingsAPI.test115(cookie),
        '115 云盘连接成功！',
        '连接失败'
    );
    
    if (result.ok) {
        ActivityLog.add('115 云盘连接测试成功');
    } else {
        ActivityLog.add('115 云盘连接测试失败');
    }
}

// ==================== 危险操作功能 ====================
// _Requirements: 6.1, 6.4, 6.5, 6.6_
async function clearDeadletter() {
    if (!confirm('确定清空死信队列？此操作不可撤销！')) return;
    
    const btn = document.querySelector('[onclick*="clearDeadletter"]');
    
    const result = await withSettingsMutationFeedback(
        btn,
        'clearDeadletter',
        async () => await SettingsAPI.clearDeadletter(),
        '死信队列已清空',
        '清空失败'
    );
    
    if (result.ok) {
        ActivityLog.add('清空了死信队列');
    }
}

// _Requirements: 6.2, 6.4, 6.5, 6.6_
async function clearDedupCache() {
    if (!confirm('确定清空去重缓存？可能导致重复通知！')) return;
    
    const btn = document.querySelector('[onclick*="clearDedupCache"]');
    
    const result = await withSettingsMutationFeedback(
        btn,
        'clearDedup',
        async () => await SettingsAPI.clearDedup(),
        '去重缓存已清空',
        '清空失败'
    );
    
    if (result.ok) {
        ActivityLog.add('清空了去重缓存');
    }
}

// _Requirements: 6.3, 6.4, 6.5, 6.6_
async function resetAllConfig() {
    if (!confirm('确定重置所有配置为默认值？此操作不可撤销！')) return;
    if (!confirm('再次确认：这将清除所有自定义配置！')) return;
    
    const btn = document.querySelector('[onclick*="resetAllConfig"]');
    
    const result = await withSettingsMutationFeedback(
        btn,
        'reset',
        async () => await SettingsAPI.resetConfig(),
        '配置已重置',
        '重置失败'
    );
    
    if (result.ok) {
        ActivityLog.add('重置了所有配置');
        // 清除缓存并重新加载配置
        SettingsCache.invalidate(SettingsCache.CONFIG_KEY);
        await loadConfigWithCache();
    }
}

// ==================== 表单辅助功能（使用公共模块 common.js）====================
// togglePassword 和 generateToken 已由 common.js 提供

// 生成 Secret 的别名函数
function generateSecret(inputId) {
    return generateToken(inputId);
}

// ==================== 配置导入导出 ====================
// _Requirements: 12.1_
function exportConfig() {
    const config = collectFormData();
    const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'settings-config.json';
    a.click();
    URL.revokeObjectURL(url);
    showToast('配置已导出', 'success');
    ActivityLog.add('配置已导出');
}

// _Requirements: 12.2, 12.3, 12.4_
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
            fillForm(config);
            showToast('配置已导入，请检查后保存', 'success');
            ActivityLog.add('配置已导入');
        } catch (err) {
            showToast('导入失败：文件格式错误', 'error');
        }
    };
    input.click();
}

// ==================== 缓存时间指示器 ====================
// _Requirements: 9.1, 9.2, 9.3_
function updateCacheIndicator(type) {
    const key = type === 'config' ? SettingsCache.CONFIG_KEY : SettingsCache.STATUS_KEY;
    const age = SettingsCache.formatAge(key);
    
    // 更新页面上的缓存时间显示
    const indicator = document.getElementById('cacheAge');
    if (indicator) {
        indicator.textContent = `上次更新: ${age}`;
        indicator.title = `数据缓存时间: ${age}`;
    }
}

// ==================== 离线指示器 ====================
// _Requirements: 10.4_
function updateOfflineIndicator() {
    let indicator = document.getElementById('offlineIndicator');
    
    if (!state.isOnline) {
        if (!indicator) {
            indicator = document.createElement('div');
            indicator.id = 'offlineIndicator';
            indicator.className = 'offline-indicator';
            indicator.innerHTML = '<span>📡 离线模式 - 显示缓存数据</span>';
            document.body.appendChild(indicator);
        }
        indicator.style.display = 'flex';
    } else if (indicator) {
        indicator.style.display = 'none';
    }
}

// ==================== 重试选项 ====================
// _Requirements: 1.5, 10.5_
function showRetryOption(type) {
    const container = document.getElementById('retryContainer');
    if (!container) return;
    
    container.innerHTML = `
        <div class="retry-option">
            <span>加载失败</span>
            <button class="btn-retry" onclick="retryLoad('${type}')">重试</button>
        </div>
    `;
    container.style.display = 'block';
}

function retryLoad(type) {
    const container = document.getElementById('retryContainer');
    if (container) container.style.display = 'none';
    
    if (type === 'config') {
        loadConfigWithCache();
    } else if (type === 'status') {
        loadStatusWithCache();
    }
}

// ==================== 旧版变更记录兼容 ====================
// 使用 ActivityLog 替代
function addChange(msg) {
    ActivityLog.add(msg);
}

function renderChanges() {
    ActivityLog.render(ActivityLog.getAll());
}

// ==================== 工具函数（使用公共模块 common.js）====================
// escapeHtml 和 showToast 已由 common.js 提供

// 监听输入变化自动更新状态
document.addEventListener('input', (e) => {
    if (e.target.classList.contains('form-input') || e.target.classList.contains('form-textarea')) {
        updateStatusDisplayFromForm();
    }
});
