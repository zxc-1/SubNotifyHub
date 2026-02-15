// TG Bot 配置页面 JS
// 增强版：添加缓存、API 封装、错误处理、活动日志
// 使用公共模块：common-cache.js, common-activity.js, common-form.js

// ==================== TgBotCache 缓存模块（使用公共模块）====================
const TgBotCache = createCache('tgbot', {
    keys: { CONFIG: 'config', STATUS: 'info', ACTIVITY: 'activity_log' },
    ttls: { CONFIG: 2 * 60 * 1000, STATUS: 30 * 1000 }
});
// 添加 INFO_KEY 别名以保持向后兼容
TgBotCache.INFO_KEY = TgBotCache.STATUS_KEY;
TgBotCache.INFO_TTL = TgBotCache.STATUS_TTL;

// ==================== TgBotAPI 模块 ====================
const TgBotAPI = {
    // 获取配置
    async getConfig() {
        const res = await fetch('/admin/tgbot/config.json');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    },

    // 保存配置
    async saveConfig(config) {
        const res = await fetch('/admin/tgbot/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(config)
        });
        return await res.json();
    },

    // 获取 Bot 信息
    async getBotInfo() {
        const res = await fetch('/admin/tgbot/info.json');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    },

    // 测试 Bot 连接
    async testConnection(token) {
        const res = await fetch('/admin/tgbot/test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token })
        });
        return await res.json();
    },

    // 发送测试消息
    async sendTestMessage(chatId) {
        const res = await fetch('/admin/tgbot/send_test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ chat_id: chatId })
        });
        return await res.json();
    },

    // 设置 Webhook
    async setWebhook(url, secret) {
        const res = await fetch('/admin/tgbot/set_webhook', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url, secret })
        });
        return await res.json();
    },

    // 删除 Webhook
    async deleteWebhook() {
        const res = await fetch('/admin/tgbot/delete_webhook', { method: 'POST' });
        return await res.json();
    },

    // 获取 Webhook 信息
    async getWebhookInfo() {
        const res = await fetch('/admin/tgbot/webhook_info.json');
        return await res.json();
    },

    // 115 健康检查
    async check115Health() {
        const res = await fetch('/admin/cloud115/health', { method: 'POST' });
        return await res.json();
    },

    // 115 扫码登录 - 获取二维码
    async get115QrCode(app) {
        const res = await fetch('/admin/cloud115/qr/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ app })
        });
        return await res.json();
    },

    // 115 扫码登录 - 轮询状态
    async poll115QrStatus(uid) {
        const res = await fetch('/admin/cloud115/qr/poll', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ uid })
        });
        return await res.json();
    }
};

// ==================== ActivityLog 活动日志模块（使用公共模块）====================
const ActivityLog = createActivityLog(TgBotCache.ACTIVITY_KEY, 'activityLog', { maxEntries: 10 });

// ==================== 状态管理 ====================
let state = {
    config: {},
    botInfo: null,
    isOnline: navigator.onLine,
    loading: {
        config: false,
        botInfo: false,
        save: false,
        testBot: false,
        sendTest: false,
        setWebhook: false,
        deleteWebhook: false,
        getWebhook: false,
        health115: false,
        qrLogin: false
    },
    qrLogin: {
        uid: null,
        pollInterval: null
    }
};

// Bot 信息自动刷新定时器
let botInfoInterval = null;

// ==================== 页面初始化 ====================
document.addEventListener('DOMContentLoaded', () => {
    // 初始化模式切换
    initModeSwitch();
    
    // 初始化活动日志
    ActivityLog.init();
    
    // 加载配置和 Bot 信息
    loadConfigWithCache();
    loadBotInfoWithCache();
    
    // 启动 Bot 信息自动刷新
    startBotInfoAutoRefresh();
    
    // 监听网络状态
    window.addEventListener('online', () => {
        state.isOnline = true;
        updateOfflineIndicator();
        showToast('网络已恢复', 'success');
        loadConfigWithCache();
        loadBotInfoWithCache();
    });
    
    window.addEventListener('offline', () => {
        state.isOnline = false;
        updateOfflineIndicator();
        showToast('网络已断开，显示缓存数据', 'warning');
    });
    
    updateOfflineIndicator();
});

// 初始化模式切换
function initModeSwitch() {
    document.querySelectorAll('input[name="botMode"]').forEach(radio => {
        radio.addEventListener('change', (e) => {
            const isWebhook = e.target.value === 'webhook';
            const pollingConfig = document.getElementById('pollingConfig');
            const webhookConfig = document.getElementById('webhookConfig');
            if (pollingConfig) pollingConfig.style.display = isWebhook ? 'none' : 'block';
            if (webhookConfig) webhookConfig.style.display = isWebhook ? 'block' : 'none';
        });
    });
}

// ==================== 配置数据加载（stale-while-revalidate）====================
async function loadConfigWithCache() {
    // 1. 先显示缓存数据
    const cached = TgBotCache.getStale(TgBotCache.CONFIG_KEY);
    if (cached && cached.config) {
        state.config = cached.config;
        fillForm(cached.config);
        updateCacheIndicator('config');
    }
    
    // 2. 后台获取最新数据
    state.loading.config = true;
    try {
        const data = await TgBotAPI.getConfig();
        if (data.ok) {
            TgBotCache.set(TgBotCache.CONFIG_KEY, data, TgBotCache.CONFIG_TTL);
            state.config = data.config || {};
            fillForm(state.config);
            updateCacheIndicator('config');
        }
    } catch (error) {
        console.warn('loadConfigWithCache error:', error);
        if (!cached) {
            console.log('Config API not available, using defaults');
        }
    } finally {
        state.loading.config = false;
    }
}

// 兼容旧函数名
async function loadConfig() {
    return loadConfigWithCache();
}

// ==================== 表单填充 ====================
function fillForm(config) {
    const setValue = (id, val, def = '') => {
        const el = document.getElementById(id);
        if (el) el.value = val !== undefined && val !== null ? val : def;
    };
    const setChecked = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.checked = !!val;
    };

    // Bot 凭证
    setValue('botToken', config.bot_token, '');
    setValue('chatId', config.chat_id, '');
    
    // 运行模式
    const mode = config.bot_mode || 'polling';
    const modeRadio = document.querySelector(`input[name="botMode"][value="${mode}"]`);
    if (modeRadio) modeRadio.checked = true;
    
    const pollingConfig = document.getElementById('pollingConfig');
    const webhookConfig = document.getElementById('webhookConfig');
    if (pollingConfig) pollingConfig.style.display = mode === 'webhook' ? 'none' : 'block';
    if (webhookConfig) webhookConfig.style.display = mode === 'webhook' ? 'block' : 'none';
    
    // Polling 配置
    setValue('pollTimeout', config.poll_timeout, 25);
    setChecked('pollDropPending', config.poll_drop_pending);
    
    // Webhook 配置
    setValue('webhookUrl', config.webhook_url, '');
    setValue('webhookSecret', config.webhook_secret, '');
    setChecked('webhookDropPending', config.webhook_drop_pending);
    setChecked('webhookReturnOk', config.webhook_return_ok !== false);
    
    // 功能开关
    setChecked('jobEnabled', config.job_enabled);
    setChecked('inboundEnabled', config.inbound_enabled !== false);
    setChecked('outboxEnabled', config.outbox_enabled !== false);
    setValue('parseMode', config.parse_mode, 'Markdown');
    setValue('rateLimit', config.rate_limit, 80);
    
    // 访问控制
    const userIds = config.allowed_user_ids || [];
    setValue('allowedUserIds', userIds.join('\n'), '');
    
    // 115 云盘配置
    setValue('cloud115Cookie', config.cloud115_cookie, '');
    setValue('cloud115QrApp', config.cloud115_qr_app, 'alipaymini');
    setValue('cloud115DupMode', config.cloud115_dup_mode, '');
    setValue('cloud115DupWindow', config.cloud115_dup_window, 10);
    setChecked('cloud115HealthEnabled', config.cloud115_health_enabled !== false);
    setChecked('cloud115PollOnSubmit', config.cloud115_poll_on_submit !== false);
    
    // 触发去重窗口显示逻辑
    if (typeof toggleDupWindow === 'function') {
        toggleDupWindow();
    }
    
    // 更新功能模块显示
    updateFeaturesDisplay(config.features || [], config.features_disabled || []);
}

// ==================== 表单数据收集 ====================
function collectFormData() {
    const getValue = (id, def = '') => {
        const el = document.getElementById(id);
        return el ? el.value.trim() : def;
    };
    const getChecked = (id) => {
        const el = document.getElementById(id);
        return el ? el.checked : false;
    };
    const getInt = (id, def = 0) => {
        const el = document.getElementById(id);
        const val = parseInt(el?.value);
        return isNaN(val) ? def : val;
    };

    // 解析用户 ID 列表
    const userIdsText = getValue('allowedUserIds', '');
    const userIds = userIdsText ? userIdsText.split(/[\n,\s]+/).filter(id => /^\d+$/.test(id)).map(Number) : [];

    return {
        bot_token: getValue('botToken'),
        chat_id: getValue('chatId'),
        bot_mode: document.querySelector('input[name="botMode"]:checked')?.value || 'polling',
        poll_timeout: getInt('pollTimeout', 25),
        poll_drop_pending: getChecked('pollDropPending'),
        webhook_url: getValue('webhookUrl'),
        webhook_secret: getValue('webhookSecret'),
        webhook_drop_pending: getChecked('webhookDropPending'),
        webhook_return_ok: getChecked('webhookReturnOk'),
        job_enabled: getChecked('jobEnabled'),
        inbound_enabled: getChecked('inboundEnabled'),
        outbox_enabled: getChecked('outboxEnabled'),
        parse_mode: getValue('parseMode', 'Markdown'),
        rate_limit: getInt('rateLimit', 80),
        allowed_user_ids: userIds,
        cloud115_cookie: document.getElementById('cloud115Cookie')?.value || '',
        cloud115_qr_app: getValue('cloud115QrApp', 'alipaymini'),
        cloud115_dup_mode: getValue('cloud115DupMode', ''),
        cloud115_dup_window: getInt('cloud115DupWindow', 10),
        cloud115_health_enabled: getChecked('cloud115HealthEnabled'),
        cloud115_poll_on_submit: getChecked('cloud115PollOnSubmit')
    };
}

// ==================== Bot 信息加载（stale-while-revalidate）====================
async function loadBotInfoWithCache() {
    updateBotStatus('pending', '检测中...');
    
    // 1. 先显示缓存数据
    const cached = TgBotCache.getStale(TgBotCache.INFO_KEY);
    if (cached && cached.bot) {
        state.botInfo = cached.bot;
        updateBotInfoDisplay(cached.bot);
    }
    
    // 2. 获取最新数据
    state.loading.botInfo = true;
    try {
        const data = await TgBotAPI.getBotInfo();
        if (data.ok && data.bot) {
            TgBotCache.set(TgBotCache.INFO_KEY, data, TgBotCache.INFO_TTL);
            state.botInfo = data.bot;
            updateBotInfoDisplay(data.bot);
            updateBotStatus('online', '运行中');
            updateCacheIndicator('info');
        } else {
            updateBotStatus('offline', '未连接');
            if (!cached) {
                updateBotInfoDisplay(null);
            }
        }
    } catch (error) {
        console.warn('loadBotInfoWithCache error:', error);
        updateBotStatus('offline', '连接失败');
        if (!cached) {
            updateBotInfoDisplay(null);
        }
    } finally {
        state.loading.botInfo = false;
    }
}

// 兼容旧函数名
async function refreshBotInfo() {
    return loadBotInfoWithCache();
}

// 启动 Bot 信息自动刷新
function startBotInfoAutoRefresh() {
    if (botInfoInterval) clearInterval(botInfoInterval);
    botInfoInterval = setInterval(loadBotInfoWithCache, 30000);
}

// 停止 Bot 信息自动刷新
function stopBotInfoAutoRefresh() {
    if (botInfoInterval) {
        clearInterval(botInfoInterval);
        botInfoInterval = null;
    }
}

// 页面卸载时清理
window.addEventListener('beforeunload', () => {
    stopBotInfoAutoRefresh();
    stopQrPolling();
});

// ==================== Bot 信息显示 ====================
function updateBotInfoDisplay(bot) {
    const nameEl = document.getElementById('botName');
    const usernameEl = document.getElementById('botUsername');
    const avatarEl = document.getElementById('botAvatar');
    const runStatusEl = document.getElementById('runStatus');
    const modeEl = document.getElementById('currentMode');
    const queueEl = document.getElementById('queueSize');
    
    if (bot) {
        if (nameEl) nameEl.textContent = bot.first_name || 'Bot';
        if (usernameEl) usernameEl.textContent = bot.username ? `@${bot.username}` : '@...';
        if (runStatusEl) {
            runStatusEl.textContent = '运行中';
            runStatusEl.className = 'status-badge';
        }
        if (modeEl) modeEl.textContent = bot.mode || '--';
        if (queueEl) queueEl.textContent = bot.queue_size !== undefined ? bot.queue_size : 0;
        
        // 头像
        if (avatarEl && bot.photo_url) {
            avatarEl.innerHTML = `<img src="${escapeHtml(bot.photo_url)}" alt="Bot Avatar">`;
        }
    } else {
        if (nameEl) nameEl.textContent = '未连接';
        if (usernameEl) usernameEl.textContent = '@...';
        if (runStatusEl) {
            runStatusEl.textContent = '离线';
            runStatusEl.className = 'status-badge offline';
        }
        if (modeEl) modeEl.textContent = '--';
        if (queueEl) queueEl.textContent = '0';
    }
}

// 更新 Bot 状态指示器
function updateBotStatus(status, text) {
    const indicator = document.getElementById('botStatus');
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

// 更新功能模块显示
function updateFeaturesDisplay(features, disabled) {
    const container = document.getElementById('featuresList');
    if (!container) return;
    
    const defaultFeatures = ['cloud115', 'mediahelp', 'account', 'hotlist', 'share', 'http_other'];
    const allFeatures = [...new Set([...defaultFeatures, ...features])];
    
    container.innerHTML = allFeatures.map(f => {
        const name = f.replace('tg_bot.features.', '');
        const isDisabled = disabled.includes(f) || disabled.includes(name);
        return `<div class="feature-tag ${isDisabled ? 'disabled' : 'enabled'}">${escapeHtml(name)}</div>`;
    }).join('');
}

// ==================== 缓存时间指示器 ====================
function updateCacheIndicator(type) {
    const key = type === 'config' ? TgBotCache.CONFIG_KEY : TgBotCache.INFO_KEY;
    const age = TgBotCache.formatAge(key);
    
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

// ==================== 操作反馈辅助函数 ====================
async function withMutationFeedback(operation, successMsg, btn, loadingKey) {
    const originalHtml = btn?.innerHTML;
    
    if (loadingKey) state.loading[loadingKey] = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 处理中...';
    }
    
    try {
        const result = await operation();
        if (result.ok) {
            showToast(successMsg, 'success');
            ActivityLog.add(successMsg);
        } else {
            showToast(result.detail || '操作失败', 'error');
        }
        return result;
    } catch (error) {
        showToast('网络错误，请重试', 'error');
        throw error;
    } finally {
        if (loadingKey) state.loading[loadingKey] = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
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
        const data = await TgBotAPI.saveConfig(config);
        
        if (data.ok) {
            showToast('配置保存成功', 'success');
            // 清除缓存并更新
            TgBotCache.invalidate(TgBotCache.CONFIG_KEY);
            state.config = config;
            TgBotCache.set(TgBotCache.CONFIG_KEY, { ok: true, config }, TgBotCache.CONFIG_TTL);
            ActivityLog.add('配置已保存');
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

// ==================== Bot 连接测试 ====================
async function testBotConnection() {
    const token = document.getElementById('botToken')?.value.trim();
    if (!token) {
        showToast('请先填写 Bot Token', 'warning');
        return;
    }
    
    if (state.loading.testBot) return;
    
    const btn = document.querySelector('.btn-test');
    const originalHtml = btn?.innerHTML;
    
    state.loading.testBot = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 测试中...';
    }
    
    showToast('正在测试连接...', 'warning');
    
    try {
        const data = await TgBotAPI.testConnection(token);
        
        if (data.ok) {
            showToast(`连接成功！Bot: @${data.username || 'unknown'}`, 'success');
            ActivityLog.add(`Bot 连接测试成功 (@${data.username || 'unknown'})`);
            if (data.bot) {
                updateBotInfoDisplay(data.bot);
            }
        } else {
            showToast('连接失败: ' + (data.detail || '无效的 Token'), 'error');
            ActivityLog.add('Bot 连接测试失败');
        }
    } catch (err) {
        showToast('网络错误', 'error');
        ActivityLog.add('Bot 连接测试失败（网络错误）');
    } finally {
        state.loading.testBot = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// ==================== 发送测试消息 ====================
async function sendTestMessage() {
    const chatId = document.getElementById('chatId')?.value.trim();
    if (!chatId) {
        showToast('请先填写 Chat ID', 'warning');
        return;
    }
    
    if (state.loading.sendTest) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="sendTestMessage"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.sendTest = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 发送中...';
    }
    
    try {
        const data = await TgBotAPI.sendTestMessage(chatId);
        
        if (data.ok) {
            showToast('测试消息发送成功！', 'success');
            ActivityLog.add('测试消息已发送');
        } else {
            showToast('发送失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    } finally {
        state.loading.sendTest = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// ==================== 获取 Chat ID ====================
async function getChatId() {
    showToast('请向 Bot 发送一条消息，然后点击确定', 'warning');
    
    const chatId = prompt('请输入 Chat ID，或向 Bot 发送消息后查看 /admin/tgbot/updates');
    if (chatId) {
        document.getElementById('chatId').value = chatId;
        ActivityLog.add('Chat ID 已设置');
    }
}

// ==================== Webhook 管理 ====================
async function setWebhook() {
    const url = document.getElementById('webhookUrl')?.value.trim();
    const secret = document.getElementById('webhookSecret')?.value.trim();
    
    if (!url) {
        showToast('请先填写 Webhook URL', 'warning');
        return;
    }
    
    if (!url.startsWith('https://')) {
        showToast('Webhook URL 必须使用 HTTPS', 'error');
        return;
    }
    
    if (state.loading.setWebhook) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="setWebhook"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.setWebhook = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 设置中...';
    }
    
    try {
        const data = await TgBotAPI.setWebhook(url, secret);
        
        if (data.ok) {
            showToast('Webhook 设置成功！', 'success');
            ActivityLog.add('Webhook 已设置');
        } else {
            showToast('设置失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    } finally {
        state.loading.setWebhook = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

async function deleteWebhook() {
    if (!confirm('确定删除 Webhook？Bot 将停止接收消息直到重新设置。')) return;
    
    if (state.loading.deleteWebhook) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="deleteWebhook"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.deleteWebhook = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 删除中...';
    }
    
    try {
        const data = await TgBotAPI.deleteWebhook();
        
        if (data.ok) {
            showToast('Webhook 已删除', 'success');
            ActivityLog.add('Webhook 已删除');
        } else {
            showToast('删除失败: ' + (data.detail || ''), 'error');
        }
    } catch (err) {
        showToast('网络错误', 'error');
    } finally {
        state.loading.deleteWebhook = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

async function getWebhookInfo() {
    if (state.loading.getWebhook) return;
    
    const btn = document.querySelector('.quick-btn[onclick*="getWebhookInfo"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.getWebhook = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 获取中...';
    }
    
    try {
        const data = await TgBotAPI.getWebhookInfo();
        
        const content = document.getElementById('webhookInfoContent');
        if (content) {
            content.textContent = JSON.stringify(data, null, 2);
        }
        
        document.getElementById('webhookInfoModal')?.classList.add('show');
    } catch (err) {
        showToast('获取信息失败', 'error');
    } finally {
        state.loading.getWebhook = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

function closeWebhookInfoModal() {
    document.getElementById('webhookInfoModal')?.classList.remove('show');
}

// ==================== 115 云盘功能 ====================
async function test115Connection() {
    if (state.loading.health115) return;
    
    const btn = document.querySelector('.btn-test[onclick*="test115Connection"]');
    const originalHtml = btn?.innerHTML;
    
    state.loading.health115 = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 检测中...';
    }
    
    showToast('正在检测 115 连接...', 'warning');
    
    try {
        const data = await TgBotAPI.check115Health();
        
        if (data.ok) {
            const info = data.user_name ? `账户: ${data.user_name}` : '连接正常';
            showToast(`115 健康检查通过！${info}`, 'success');
            ActivityLog.add(`115 健康检查通过 (${info})`);
        } else {
            showToast('115 连接失败: ' + (data.detail || 'Cookie 无效'), 'error');
            ActivityLog.add('115 健康检查失败');
        }
    } catch (err) {
        showToast('网络错误', 'error');
        ActivityLog.add('115 健康检查失败（网络错误）');
    } finally {
        state.loading.health115 = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// ==================== 115 扫码登录 ====================
async function startQrLogin() {
    if (state.loading.qrLogin) return;
    
    const app = document.getElementById('cloud115QrApp')?.value || 'alipaymini';
    
    state.loading.qrLogin = true;
    showToast('正在获取二维码...', 'warning');
    
    try {
        const data = await TgBotAPI.get115QrCode(app);
        
        if (!data.ok) {
            showToast(data.detail || '获取二维码失败', 'error');
            state.loading.qrLogin = false;
            return;
        }
        
        // 显示二维码模态框
        showQrModal(data.qr_url || data.qrcode_url);
        state.qrLogin.uid = data.uid;
        
        // 开始轮询
        startQrPolling();
        
    } catch (err) {
        showToast('网络错误', 'error');
        state.loading.qrLogin = false;
    }
}

function showQrModal(qrUrl) {
    let modal = document.getElementById('qrLoginModal');
    if (!modal) {
        // 动态创建模态框
        modal = document.createElement('div');
        modal.id = 'qrLoginModal';
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal">
                <div class="modal-header">
                    <h3>115 扫码登录</h3>
                    <button class="modal-close" onclick="closeQrModal()">&times;</button>
                </div>
                <div class="modal-body" style="text-align: center;">
                    <img id="qrCodeImage" src="" alt="QR Code" style="max-width: 200px; margin: 20px auto;">
                    <p id="qrStatus" style="color: var(--muted);">请使用 115 App 扫描二维码</p>
                </div>
                <div class="modal-footer">
                    <button class="btn-secondary" onclick="closeQrModal()">取消</button>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
    }
    
    const img = document.getElementById('qrCodeImage');
    if (img) img.src = qrUrl;
    
    const status = document.getElementById('qrStatus');
    if (status) status.textContent = '请使用 115 App 扫描二维码';
    
    modal.classList.add('show');
}

function closeQrModal() {
    const modal = document.getElementById('qrLoginModal');
    if (modal) modal.classList.remove('show');
    stopQrPolling();
    state.loading.qrLogin = false;
}

function startQrPolling() {
    let pollCount = 0;
    const maxPolls = 60;  // 最多轮询 60 次（约 2 分钟）
    
    state.qrLogin.pollInterval = setInterval(async () => {
        pollCount++;
        
        if (pollCount > maxPolls) {
            stopQrPolling();
            closeQrModal();
            showToast('二维码已过期，请重试', 'error');
            return;
        }
        
        try {
            const data = await TgBotAPI.poll115QrStatus(state.qrLogin.uid);
            
            const statusEl = document.getElementById('qrStatus');
            
            if (data.ok && data.status === 'confirmed') {
                stopQrPolling();
                closeQrModal();
                
                // 更新 Cookie 字段
                if (data.cookie) {
                    const cookieEl = document.getElementById('cloud115Cookie');
                    if (cookieEl) cookieEl.value = data.cookie;
                }
                
                showToast('扫码登录成功！', 'success');
                ActivityLog.add('115 扫码登录成功');
                
            } else if (data.status === 'scanned') {
                if (statusEl) statusEl.textContent = '已扫描，请在手机上确认';
                
            } else if (data.status === 'expired' || data.status === 'error') {
                stopQrPolling();
                closeQrModal();
                showToast(data.detail || '登录失败', 'error');
            }
        } catch (e) {
            console.warn('QR poll failed:', e);
        }
    }, 2000);
}

function stopQrPolling() {
    if (state.qrLogin.pollInterval) {
        clearInterval(state.qrLogin.pollInterval);
        state.qrLogin.pollInterval = null;
    }
    state.qrLogin.uid = null;
}

// ==================== 表单辅助功能（使用公共模块 common.js）====================
// togglePassword 和 generateToken 已由 common.js 提供

// ==================== 配置导入导出 ====================
function exportConfig() {
    const config = collectFormData();
    const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'tgbot-config.json';
    a.click();
    URL.revokeObjectURL(url);
    showToast('配置已导出', 'success');
    ActivityLog.add('配置已导出');
}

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

// ==================== 工具函数（使用公共模块 common.js）====================
// escapeHtml 和 showToast 已由 common.js 提供

// ==================== 模态框事件 ====================
document.addEventListener('click', (e) => {
    if (e.target.id === 'webhookInfoModal') closeWebhookInfoModal();
    if (e.target.id === 'qrLoginModal') closeQrModal();
});

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        closeWebhookInfoModal();
        closeQrModal();
    }
});
