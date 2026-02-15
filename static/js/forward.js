// Forward Bridge 配置页面 JS
// 增强版：添加缓存、API 封装、错误处理
// 重构版：使用公共模块 (common-cache.js, common-activity.js, common-form.js)

// ==================== ForwardCache 模块（使用公共缓存工厂）====================
const ForwardCache = createCache('forward', {
    keys: { CONFIG: 'config', STATUS: 'status', ACTIVITY: 'activity_log' },
    ttls: { CONFIG: 2 * 60 * 1000, STATUS: 30 * 1000 }
});

// ==================== ForwardAPI 模块 ====================
const ForwardAPI = {
    // 获取配置
    async getConfig() {
        const res = await fetch('/admin/forward/config.json');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    },

    // 保存配置
    async saveConfig(config) {
        const res = await fetch('/admin/forward/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(config)
        });
        return await res.json();
    },

    // 获取状态
    async getStatus() {
        const res = await fetch('/admin/forward/status.json');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    },

    // 测试 MediaHelp 连接
    async testConnection(params) {
        const res = await fetch('/admin/forward/test_mediahelp', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(params)
        });
        return await res.json();
    },

    // 清除服务端缓存
    async clearCache() {
        const res = await fetch('/admin/forward/clear_cache', { method: 'POST' });
        return await res.json();
    },

    // 刷新 Token
    async refreshToken() {
        const res = await fetch('/admin/forward/refresh_token', { method: 'POST' });
        return await res.json();
    },

    // 同步订阅
    async syncSubscriptions() {
        const res = await fetch('/admin/forward/sync_subs', { method: 'POST' });
        return await res.json();
    }
};


// ==================== 状态管理 ====================
let state = {
    config: {},
    status: {},
    isOnline: navigator.onLine,
    loading: {
        config: false,
        status: false,
        save: false,
        test: false,
        clearCache: false,
        refreshToken: false,
        syncSubs: false
    }
};

// ==================== 活动日志（使用公共活动日志工厂）====================
const ActivityLog = createActivityLog(ForwardCache.ACTIVITY_KEY, 'activityLog', { maxEntries: 10 });

// 便捷函数：添加活动记录
function addActivity(msg) {
    ActivityLog.add(msg);
}

// ==================== 页面初始化 ====================
document.addEventListener('DOMContentLoaded', () => {
    // 恢复活动日志（使用公共模块）
    ActivityLog.init();
    
    // 加载配置和状态
    loadConfigWithCache();
    refreshStatusWithCache();
    
    // 每 30 秒刷新状态
    setInterval(refreshStatusWithCache, 30000);
    
    // 监听网络状态
    window.addEventListener('online', () => {
        state.isOnline = true;
        updateOfflineIndicator();
        showToast('网络已恢复', 'success');
        loadConfigWithCache();
        refreshStatusWithCache();
    });
    
    window.addEventListener('offline', () => {
        state.isOnline = false;
        updateOfflineIndicator();
        showToast('网络已断开，显示缓存数据', 'warning');
    });
    
    updateOfflineIndicator();
});

// ==================== 配置数据加载（stale-while-revalidate）====================
async function loadConfigWithCache() {
    // 1. 先显示缓存数据
    const cached = ForwardCache.getStale(ForwardCache.CONFIG_KEY);
    if (cached && cached.config) {
        state.config = cached.config;
        fillForm(cached.config);
        updateCacheIndicator('config');
    }
    
    // 2. 后台获取最新数据
    state.loading.config = true;
    try {
        const data = await ForwardAPI.getConfig();
        if (data.ok) {
            ForwardCache.set(ForwardCache.CONFIG_KEY, data, ForwardCache.CONFIG_TTL);
            state.config = data.config || {};
            fillForm(state.config);
            updateCacheIndicator('config');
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
}

// ==================== 表单填充 ====================
function fillForm(config) {
    const setChecked = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.checked = !!val;
    };
    const setValue = (id, val, def = '') => {
        const el = document.getElementById(id);
        if (el) el.value = val !== undefined && val !== null ? val : def;
    };

    setChecked('forwardEnabled', config.enabled !== false);
    setValue('subCacheTTL', config.sub_cache_ttl, 600);
    setChecked('debugMode', config.debug);
    setChecked('seasonFilter', config.season_filter);
    setChecked('publicNotify', config.allow_public_notify);
    setValue('forwardToken', config.token, '');
    setChecked('allowNoToken', config.allow_no_token !== false);
    setValue('mediahelpBase', config.mediahelp_base, '');
    setValue('mediahelpUsername', config.mediahelp_username, '');
    setValue('mediahelpPassword', config.mediahelp_password, '');
}

// ==================== 表单数据收集 ====================
function collectFormData() {
    const getChecked = (id) => {
        const el = document.getElementById(id);
        return el ? el.checked : false;
    };
    const getValue = (id, def = '') => {
        const el = document.getElementById(id);
        return el ? el.value.trim() : def;
    };
    const getInt = (id, def = 0) => {
        const el = document.getElementById(id);
        const val = parseInt(el?.value);
        return isNaN(val) ? def : val;
    };

    return {
        enabled: getChecked('forwardEnabled'),
        sub_cache_ttl: getInt('subCacheTTL', 600),
        debug: getChecked('debugMode'),
        season_filter: getChecked('seasonFilter'),
        allow_public_notify: getChecked('publicNotify'),
        token: getValue('forwardToken'),
        allow_no_token: getChecked('allowNoToken'),
        mediahelp_base: getValue('mediahelpBase'),
        mediahelp_username: getValue('mediahelpUsername'),
        mediahelp_password: document.getElementById('mediahelpPassword')?.value || ''
    };
}

// ==================== 保存配置 ====================
async function saveConfig() {
    if (state.loading.save) return;
    
    const btn = document.querySelector('.btn-save');
    const originalHtml = btn?.innerHTML;
    
    state.loading.save = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 保存中...';
    }
    
    try {
        const config = collectFormData();
        const data = await ForwardAPI.saveConfig(config);
        
        if (data.ok) {
            showToast('配置保存成功', 'success');
            // 清除缓存并重新加载
            ForwardCache.invalidate(ForwardCache.CONFIG_KEY);
            state.config = config;
            ForwardCache.set(ForwardCache.CONFIG_KEY, { ok: true, config }, ForwardCache.CONFIG_TTL);
            addActivity('配置已更新');
            updateCacheIndicator('config');
        } else {
            showToast('保存失败: ' + (data.detail || '未知错误'), 'error');
        }
    } catch (err) {
        showToast('网络错误，请检查连接', 'error');
    } finally {
        state.loading.save = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}


// ==================== 状态数据加载（stale-while-revalidate）====================
async function refreshStatusWithCache() {
    // 1. 先显示缓存数据
    const cached = ForwardCache.getStale(ForwardCache.STATUS_KEY);
    if (cached && cached.status) {
        state.status = cached.status;
        updateStatusDisplay(cached.status);
    }
    
    // 2. 显示加载指示
    updateConnectionStatus('pending', '检测中...');
    state.loading.status = true;
    
    // 3. 获取最新数据
    try {
        const data = await ForwardAPI.getStatus();
        if (data.ok) {
            ForwardCache.set(ForwardCache.STATUS_KEY, data, ForwardCache.STATUS_TTL);
            state.status = data.status || {};
            updateStatusDisplay(state.status);
            updateConnectionStatus(
                state.status.bridge_ok ? 'online' : 'offline',
                state.status.bridge_ok ? '已连接' : '未连接'
            );
            updateCacheIndicator('status');
        } else {
            updateConnectionStatus('offline', '获取状态失败');
        }
    } catch (err) {
        console.warn('refreshStatusWithCache error:', err);
        updateConnectionStatus('offline', '连接失败');
        // 使用缓存数据
        if (cached && cached.status) {
            updateStatusDisplay(cached.status);
        } else {
            updateStatusDisplay({
                bridge_ok: false,
                mh_connected: false,
                token_expires: null,
                cached_subs: 0
            });
        }
    } finally {
        state.loading.status = false;
    }
}

// 兼容旧函数名
async function refreshStatus() {
    return refreshStatusWithCache();
}

// ==================== 状态显示 ====================
function updateStatusDisplay(status) {
    const bridgeEl = document.getElementById('bridgeStatus');
    const mhEl = document.getElementById('mhStatus');
    const tokenEl = document.getElementById('tokenExpiry');
    const subsEl = document.getElementById('cachedSubs');
    
    if (bridgeEl) {
        bridgeEl.textContent = status.bridge_ok ? '运行中' : '已停止';
        bridgeEl.className = 'status-badge' + (status.bridge_ok ? '' : ' offline');
    }
    
    if (mhEl) {
        mhEl.textContent = status.mh_connected ? '已连接' : '未连接';
        mhEl.className = 'status-badge' + (status.mh_connected ? '' : ' offline');
    }
    
    if (tokenEl) {
        if (status.token_expires) {
            const expDate = new Date(status.token_expires * 1000);
            const now = new Date();
            const diffDays = Math.ceil((expDate - now) / (1000 * 60 * 60 * 24));
            tokenEl.textContent = diffDays > 0 ? `${diffDays} 天后` : '已过期';
        } else {
            tokenEl.textContent = '--';
        }
    }
    
    if (subsEl) {
        subsEl.textContent = status.cached_subs || 0;
    }
}

// 更新连接状态指示器
function updateConnectionStatus(status, text) {
    const indicator = document.getElementById('connectionStatus');
    if (!indicator) return;
    
    const dot = indicator.querySelector('.status-dot');
    const textEl = indicator.querySelector('.status-text');
    
    if (dot) {
        dot.className = 'status-dot';
        if (status === 'offline') dot.classList.add('offline');
        if (status === 'pending') dot.classList.add('pending');
    }
    
    if (textEl) {
        textEl.textContent = text;
    }
}

// ==================== 缓存时间指示器 ====================
function updateCacheIndicator(type) {
    const key = type === 'config' ? ForwardCache.CONFIG_KEY : ForwardCache.STATUS_KEY;
    const age = ForwardCache.formatAge(key);
    
    // 更新页面上的缓存时间显示（如果有）
    const indicator = document.getElementById('cacheAge');
    if (indicator) {
        indicator.textContent = `上次更新: ${age}`;
        indicator.title = `数据缓存时间: ${age}`;
    }
}

// ==================== 离线指示器 ====================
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

// ==================== MediaHelp 连接测试 ====================
async function testMediaHelpConnection() {
    const base = document.getElementById('mediahelpBase')?.value.trim();
    if (!base) {
        showToast('请先填写 MediaHelp 地址', 'warning');
        return;
    }
    
    if (state.loading.test) return;
    
    const btn = document.querySelector('.btn-test');
    const originalHtml = btn?.innerHTML;
    
    state.loading.test = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 测试中...';
    }
    
    showToast('正在测试连接...', 'warning');
    
    try {
        const data = await ForwardAPI.testConnection({
            base: base,
            username: document.getElementById('mediahelpUsername')?.value.trim() || '',
            password: document.getElementById('mediahelpPassword')?.value || ''
        });
        
        if (data.ok) {
            showToast('连接成功！', 'success');
            addActivity('MediaHelp 连接测试成功');
        } else {
            showToast('连接失败: ' + (data.detail || '未知错误'), 'error');
            addActivity('MediaHelp 连接测试失败');
        }
    } catch (err) {
        showToast('网络错误', 'error');
        addActivity('MediaHelp 连接测试失败（网络错误）');
    } finally {
        state.loading.test = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}


// ==================== 快捷操作 ====================

// 清除服务端缓存
async function clearCache() {
    if (!confirm('确定清除所有订阅缓存？')) return;
    if (state.loading.clearCache) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="clearCache"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.clearCache = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 清除中...';
    }
    
    try {
        const data = await ForwardAPI.clearCache();
        
        if (data.ok) {
            showToast('缓存已清除', 'success');
            addActivity('订阅缓存已清除');
            await refreshStatusWithCache();
        } else {
            showToast('清除失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    } finally {
        state.loading.clearCache = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// 刷新 Token
async function refreshToken() {
    if (state.loading.refreshToken) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="refreshToken"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.refreshToken = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 刷新中...';
    }
    
    try {
        const data = await ForwardAPI.refreshToken();
        
        if (data.ok) {
            showToast('Token 已刷新', 'success');
            addActivity('MediaHelp Token 已刷新');
            await refreshStatusWithCache();
        } else {
            showToast('刷新失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    } finally {
        state.loading.refreshToken = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// 同步订阅
async function syncSubscriptions() {
    if (state.loading.syncSubs) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="syncSubscriptions"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.syncSubs = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 同步中...';
    }
    
    showToast('正在同步订阅...', 'warning');
    
    try {
        const data = await ForwardAPI.syncSubscriptions();
        
        if (data.ok) {
            const count = data.count || 0;
            showToast(`同步完成，共 ${count} 个订阅`, 'success');
            addActivity(`订阅同步完成 (${count})`);
            await refreshStatusWithCache();
        } else {
            showToast('同步失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    } finally {
        state.loading.syncSubs = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// ==================== 表单辅助功能（使用公共模块）====================

// 显示/隐藏密码（使用 common.js 的 togglePassword）
// togglePassword 已在 common.js 中定义

// 生成随机 Token（使用 common.js 的 generateToken）
// generateToken 已在 common.js 中定义

// ==================== 配置导入导出 ====================

// 导出配置
function exportConfig() {
    const config = collectFormData();
    const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'forward-config.json';
    a.click();
    URL.revokeObjectURL(url);
    showToast('配置已导出', 'success');
    addActivity('配置已导出');
}

// 导入配置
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
            addActivity('配置已导入');
        } catch (err) {
            showToast('导入失败：文件格式错误', 'error');
        }
    };
    input.click();
}

// ==================== 工具函数（使用公共模块）====================
// escapeHtml 和 showToast 已在 common.js 中定义
// 无需在此重复定义
