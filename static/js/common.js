/**
 * SubNotifyHub 公共工具函数
 */

// ========== Toast 通知 ==========
function showToast(message, type = 'info', duration = 3000) {
    let toast = document.getElementById('toast');
    
    // 如果页面没有toast元素，动态创建
    if (!toast) {
        toast = document.createElement('div');
        toast.id = 'toast';
        toast.className = 'toast';
        document.body.appendChild(toast);
    }
    
    toast.textContent = message;
    toast.className = 'toast ' + type;
    
    // 强制重排以触发动画
    toast.offsetHeight;
    toast.classList.add('show');
    
    // 清除之前的定时器
    if (toast._hideTimer) clearTimeout(toast._hideTimer);
    
    toast._hideTimer = setTimeout(() => {
        toast.classList.remove('show');
    }, duration);
}

// ========== 表单验证 ==========
function validateRequired(input, message) {
    const value = input.value.trim();
    if (!value) {
        setInvalid(input, message || '此字段为必填');
        return false;
    }
    setValid(input);
    return true;
}

function validateUrl(input, message) {
    const value = input.value.trim();
    if (value && !value.match(/^https?:\/\/.+/)) {
        setInvalid(input, message || '请输入有效的 URL');
        return false;
    }
    if (value) setValid(input);
    return true;
}

function setInvalid(input, message) {
    input.classList.remove('valid');
    input.classList.add('invalid');
    
    // 显示错误提示
    const hint = input.parentElement.querySelector('.form-hint');
    if (hint && message) {
        hint._originalText = hint._originalText || hint.textContent;
        hint.textContent = message;
        hint.classList.add('error');
    }
}

function setValid(input) {
    input.classList.remove('invalid');
    input.classList.add('valid');
    
    // 恢复提示文本
    const hint = input.parentElement.querySelector('.form-hint');
    if (hint && hint._originalText) {
        hint.textContent = hint._originalText;
        hint.classList.remove('error');
    }
}

function clearValidation(input) {
    input.classList.remove('invalid', 'valid');
    const hint = input.parentElement.querySelector('.form-hint');
    if (hint && hint._originalText) {
        hint.textContent = hint._originalText;
        hint.classList.remove('error');
    }
}

// ========== 配置变更检测 ==========
let _originalConfig = {};
let _hasChanges = false;
let _trackedFormEl = null;

function trackConfigChanges(formSelectorOrEl) {
    const form = (formSelectorOrEl instanceof HTMLElement)
        ? formSelectorOrEl
        : (document.querySelector(formSelectorOrEl) || null);
    _trackedFormEl = form;
    if (!form) return;
    const inputs = form.querySelectorAll('input, textarea, select');
    
    // 保存原始值
    inputs.forEach(input => {
        const key = input.id || input.name;
        if (key) {
            if (input.type === 'checkbox') {
                _originalConfig[key] = input.checked;
            } else {
                _originalConfig[key] = input.value;
            }
        }
    });
    
    // 监听变化
    inputs.forEach(input => {
        input.addEventListener('input', checkForChanges);
        input.addEventListener('change', checkForChanges);
    });
}

function checkForChanges() {
    const form = _trackedFormEl;
    if (!form) return;
    const inputs = form.querySelectorAll('input, textarea, select');
    let changed = false;
    
    inputs.forEach(input => {
        const key = input.id || input.name;
        if (key && _originalConfig.hasOwnProperty(key)) {
            const currentValue = input.type === 'checkbox' ? input.checked : input.value;
            if (currentValue !== _originalConfig[key]) {
                changed = true;
            }
        }
    });
    
    _hasChanges = changed;
    updateSaveButtonState();
}

function updateSaveButtonState() {
    const saveBtn = document.querySelector('.btn-save');
    if (saveBtn) {
        if (_hasChanges) {
            saveBtn.classList.add('has-changes');
        } else {
            saveBtn.classList.remove('has-changes');
        }
    }
}

function markConfigSaved() {
    // 更新原始值为当前值
    const form = _trackedFormEl;
    if (!form) return;
    const inputs = form.querySelectorAll('input, textarea, select');
    inputs.forEach(input => {
        const key = input.id || input.name;
        if (key) {
            if (input.type === 'checkbox') {
                _originalConfig[key] = input.checked;
            } else {
                _originalConfig[key] = input.value;
            }
        }
    });
    _hasChanges = false;
    updateSaveButtonState();
}

function hasUnsavedChanges() {
    return _hasChanges;
}

// ========== 快捷键支持 ==========
function initKeyboardShortcuts(options = {}) {
    document.addEventListener('keydown', (e) => {
        // Ctrl+S / Cmd+S 保存
        if ((e.ctrlKey || e.metaKey) && e.key === 's') {
            e.preventDefault();
            const saveBtn = document.querySelector('.btn-save');
            if (saveBtn && typeof saveConfig === 'function') {
                saveConfig();
            } else if (saveBtn) {
                saveBtn.click();
            }
        }
        
        // Esc 关闭模态框
        if (e.key === 'Escape') {
            const modal = document.querySelector('.modal-overlay.show');
            if (modal) {
                modal.classList.remove('show');
            }
        }
    });
}

// ========== 密码显示/隐藏 ==========
function togglePassword(inputId) {
    const input = document.getElementById(inputId);
    if (!input) return;
    input.type = input.type === 'password' ? 'text' : 'password';
}

// ========== 生成随机令牌 ==========
function generateToken(inputId, length = 32) {
    const input = document.getElementById(inputId);
    if (!input) return;
    
    const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
    let token = '';
    for (let i = 0; i < length; i++) {
        token += chars.charAt(Math.floor(Math.random() * chars.length));
    }
    input.value = token;
    input.type = 'text';
    showToast('已生成随机令牌', 'success');
    checkForChanges();
}

// ========== 离开页面提醒 ==========
function initBeforeUnloadWarning() {
    window.addEventListener('beforeunload', (e) => {
        if (hasUnsavedChanges()) {
            e.preventDefault();
            e.returnValue = '您有未保存的更改，确定要离开吗？';
            return e.returnValue;
        }
    });
}

// ========== 配置导入/导出 ==========
function exportConfig() {
    const inputs = document.querySelectorAll('input, textarea, select');
    const config = {};
    
    inputs.forEach(input => {
        const key = input.id || input.name;
        if (!key) return;
        
        if (input.type === 'checkbox') {
            config[key] = input.checked;
        } else if (input.type === 'password') {
            // 密码字段标记但不导出实际值
            config[key] = '[MASKED]';
        } else {
            config[key] = input.value;
        }
    });
    
    const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `subnotifyhub-config-${new Date().toISOString().slice(0,10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
    
    showToast('配置已导出', 'success');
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
            
            let imported = 0;
            Object.entries(config).forEach(([key, value]) => {
                const el = document.getElementById(key);
                if (!el) return;
                
                // 跳过掩码密码
                if (value === '[MASKED]') return;
                
                if (el.type === 'checkbox') {
                    el.checked = !!value;
                } else {
                    el.value = value;
                }
                imported++;
            });
            
            checkForChanges();
            showToast(`已导入 ${imported} 项配置`, 'success');
        } catch (err) {
            showToast('导入失败：无效的配置文件', 'error');
        }
    };
    
    input.click();
}

// ========== 连接状态检测 ==========
async function checkServiceStatus(serviceName, testUrl) {
    try {
        const res = await fetch(testUrl, { method: 'GET' });
        const data = await res.json();
        return data.ok ? 'online' : 'offline';
    } catch {
        return 'offline';
    }
}

function updateServiceIndicator(serviceName, status) {
    const indicator = document.querySelector(`[data-service="${serviceName}"]`);
    if (!indicator) return;
    
    const dot = indicator.querySelector('.status-dot');
    const text = indicator.querySelector('.status-text');
    
    if (dot) {
        dot.className = 'status-dot';
        if (status === 'online') dot.classList.add('online');
        else if (status === 'pending') dot.classList.add('pending');
        else dot.classList.add('offline');
    }
    
    if (text) {
        const labels = { online: '已连接', offline: '未连接', pending: '检测中' };
        text.textContent = labels[status] || status;
    }
}

// ========== 空状态组件 ==========
function showEmptyState(container, options = {}) {
    const {
        icon = 'inbox',
        title = '暂无数据',
        description = '',
        action = null,
        actionText = '添加'
    } = options;
    
    const icons = {
        inbox: '<path d="M20 13V6a2 2 0 00-2-2H6a2 2 0 00-2 2v7m16 0v5a2 2 0 01-2 2H6a2 2 0 01-2-2v-5m16 0h-2.586a1 1 0 00-.707.293l-2.414 2.414a1 1 0 01-.707.293h-3.172a1 1 0 01-.707-.293l-2.414-2.414A1 1 0 006.586 13H4"/>',
        search: '<path d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"/>',
        list: '<path d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2"/>'
    };
    
    container.innerHTML = `
        <div class="empty-state">
            <div class="empty-icon">
                <svg fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24">
                    ${icons[icon] || icons.inbox}
                </svg>
            </div>
            <div class="empty-title">${title}</div>
            ${description ? `<div class="empty-desc">${description}</div>` : ''}
            ${action ? `<button class="empty-action" onclick="${action}">${actionText}</button>` : ''}
        </div>
    `;
}

// ========== 本地缓存 ==========
const ConfigCache = {
    PREFIX: 'snh_cache_',
    TTL: 5 * 60 * 1000, // 5分钟
    
    set(key, data) {
        try {
            const item = {
                data,
                timestamp: Date.now()
            };
            localStorage.setItem(this.PREFIX + key, JSON.stringify(item));
        } catch (e) {
            console.warn('Cache set failed:', e);
        }
    },
    
    get(key) {
        try {
            const raw = localStorage.getItem(this.PREFIX + key);
            if (!raw) return null;
            
            const item = JSON.parse(raw);
            if (Date.now() - item.timestamp > this.TTL) {
                this.remove(key);
                return null;
            }
            return item.data;
        } catch (e) {
            return null;
        }
    },
    
    remove(key) {
        localStorage.removeItem(this.PREFIX + key);
    },
    
    clear() {
        Object.keys(localStorage)
            .filter(k => k.startsWith(this.PREFIX))
            .forEach(k => localStorage.removeItem(k));
    }
};

// ========== 加载状态组件 ==========
function showLoading(container, text = '加载中...') {
    if (typeof container === 'string') {
        container = document.querySelector(container);
    }
    if (!container) return;
    
    container.innerHTML = `
        <div class="loading-state">
            <div class="spinner"></div>
            <div class="loading-text">${text}</div>
        </div>
    `;
}

function hideLoading(container) {
    if (typeof container === 'string') {
        container = document.querySelector(container);
    }
    if (!container) return;
    
    const loading = container.querySelector('.loading-state');
    if (loading) loading.remove();
}

// ========== 防抖函数 ==========
function debounce(fn, delay = 300) {
    let timer = null;
    return function(...args) {
        clearTimeout(timer);
        timer = setTimeout(() => fn.apply(this, args), delay);
    };
}

// ========== 节流函数 ==========
function throttle(fn, delay = 300) {
    let last = 0;
    return function(...args) {
        const now = Date.now();
        if (now - last >= delay) {
            last = now;
            fn.apply(this, args);
        }
    };
}

function applyAriaLabelFromTitle(root = document) {
    try {
        const nodes = root.querySelectorAll('[title]');
        nodes.forEach(el => {
            if (el.hasAttribute('aria-label') || el.hasAttribute('aria-labelledby')) return;
            const title = (el.getAttribute('title') || '').trim();
            if (!title) return;
            el.setAttribute('aria-label', title);
        });
    } catch (e) {
        // 静默失败，避免影响页面功能
    }
}

// ========== 主题切换 ==========
const ThemeManager = {
    STORAGE_KEY: 'snh_theme',
    
    init() {
        const saved = localStorage.getItem(this.STORAGE_KEY) || 'dark';
        this.apply(saved);
    },
    
    toggle() {
        const current = document.documentElement.dataset.theme || 'dark';
        const next = current === 'dark' ? 'light' : 'dark';
        this.apply(next);
        showToast(`已切换到${next === 'dark' ? '深色' : '浅色'}主题`, 'success');
    },
    
    apply(theme) {
        document.documentElement.dataset.theme = theme;
        localStorage.setItem(this.STORAGE_KEY, theme);
        
        // 交由 CSS 主题变量控制，避免内联变量覆盖导致文字对比度不足
        document.documentElement.style.removeProperty('--bg');
        document.documentElement.style.removeProperty('--text');
        document.documentElement.style.removeProperty('--muted');
        
        // 同步主题到 iframe 子页面
        this.syncToIframes(theme);
    },
    
    syncToIframes(theme) {
        document.querySelectorAll('iframe').forEach(iframe => {
            try {
                if (iframe.contentDocument) {
                    iframe.contentDocument.documentElement.dataset.theme = theme;
                    // 交由 CSS 主题变量控制，避免内联变量覆盖
                    iframe.contentDocument.documentElement.style.removeProperty('--bg');
                    iframe.contentDocument.documentElement.style.removeProperty('--text');
                    iframe.contentDocument.documentElement.style.removeProperty('--muted');
                }
            } catch (e) {
                // 跨域 iframe 无法访问
            }
        });
    }
};

// ========== 配置变更对比 ==========
function getConfigDiff() {
    const changes = [];
    const inputs = document.querySelectorAll('input, textarea, select');
    
    inputs.forEach(input => {
        const key = input.id || input.name;
        if (!key || !_originalConfig.hasOwnProperty(key)) return;
        
        const original = _originalConfig[key];
        const current = input.type === 'checkbox' ? input.checked : input.value;
        
        if (current !== original) {
            const labelEl = document.querySelector(`label[for="${key}"]`);
            const label = labelEl ? labelEl.textContent : key;
            changes.push({
                field: label,
                from: input.type === 'password' ? '***' : String(original),
                to: input.type === 'password' ? '***' : String(current)
            });
        }
    });
    
    return changes;
}

function showConfigDiff() {
    const changes = getConfigDiff();
    if (changes.length === 0) {
        showToast('没有配置变更', 'info');
        return;
    }
    
    const diffHtml = changes.map(c => 
        `<div class="diff-item">
            <span class="diff-field">${c.field}</span>
            <span class="diff-from">${c.from || '(空)'}</span>
            <span class="diff-arrow">→</span>
            <span class="diff-to">${c.to || '(空)'}</span>
        </div>`
    ).join('');
    
    // 创建对比弹窗
    let modal = document.getElementById('diffModal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'diffModal';
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal">
                <div class="modal-header">
                    <h3>配置变更预览</h3>
                    <button class="modal-close" onclick="closeDiffModal()">&times;</button>
                </div>
                <div class="modal-body">
                    <div id="diffContent" class="diff-list"></div>
                </div>
                <div class="modal-footer">
                    <button class="btn-secondary" onclick="closeDiffModal()">取消</button>
                    <button class="btn-save" onclick="closeDiffModal();saveConfig();">确认保存</button>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
    }
    
    document.getElementById('diffContent').innerHTML = diffHtml;
    modal.classList.add('show');
}

function closeDiffModal() {
    const modal = document.getElementById('diffModal');
    if (modal) modal.classList.remove('show');
}

// ========== 骨架屏加载 ==========
function showSkeleton(container, count = 3) {
    if (typeof container === 'string') {
        container = document.querySelector(container);
    }
    if (!container) return;
    
    const skeletons = Array(count).fill(0).map(() => `
        <div class="skeleton-item">
            <div class="skeleton-avatar"></div>
            <div class="skeleton-content">
                <div class="skeleton-line skeleton-title"></div>
                <div class="skeleton-line skeleton-text"></div>
            </div>
        </div>
    `).join('');
    
    container.innerHTML = `<div class="skeleton-list">${skeletons}</div>`;
}

function hideSkeleton(container) {
    if (typeof container === 'string') {
        container = document.querySelector(container);
    }
    if (!container) return;
    
    const skeleton = container.querySelector('.skeleton-list');
    if (skeleton) skeleton.remove();
}

// ========== 操作日志面板 ==========
const ActivityLog = {
    MAX_ITEMS: 20,
    logs: [],
    
    add(message, type = 'info') {
        const now = new Date();
        const time = now.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
        
        this.logs.unshift({ time, message, type });
        if (this.logs.length > this.MAX_ITEMS) {
            this.logs.pop();
        }
        
        this.render();
        this.save();
    },
    
    render() {
        const container = document.getElementById('activityLogList');
        if (!container) return;
        
        if (this.logs.length === 0) {
            container.innerHTML = '<div class="activity-empty">暂无操作记录</div>';
            return;
        }
        
        container.innerHTML = this.logs.map(log => `
            <div class="activity-log-item ${log.type}">
                <span class="activity-time">${log.time}</span>
                <span class="activity-msg">${log.message}</span>
            </div>
        `).join('');
    },
    
    save() {
        try {
            localStorage.setItem('snh_activity_log', JSON.stringify(this.logs.slice(0, 10)));
        } catch (e) {}
    },
    
    load() {
        try {
            const saved = localStorage.getItem('snh_activity_log');
            if (saved) this.logs = JSON.parse(saved);
        } catch (e) {}
        this.render();
    },
    
    clear() {
        this.logs = [];
        localStorage.removeItem('snh_activity_log');
        this.render();
        showToast('操作日志已清空', 'success');
    }
};

// ========== SVG 图标组件 ==========
const Icons = {
    check: '<path d="M5 13l4 4L19 7"/>',
    close: '<path d="M6 18L18 6M6 6l12 12"/>',
    save: '<path d="M8 7H5a2 2 0 00-2 2v9a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-3m-1 4l-3 3m0 0l-3-3m3 3V4"/>',
    upload: '<path d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12"/>',
    download: '<path d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4"/>',
    settings: '<path d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z"/><path d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/>',
    refresh: '<path d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/>',
    search: '<path d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"/>',
    user: '<path d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"/>',
    bell: '<path d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9"/>',
    cloud: '<path d="M3 15a4 4 0 004 4h9a5 5 0 10-.1-9.999 5.002 5.002 0 10-9.78 2.096A4.001 4.001 0 003 15z"/>',
    link: '<path d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1"/>',
    trash: '<path d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/>',
    plus: '<path d="M12 4v16m8-8H4"/>',
    minus: '<path d="M20 12H4"/>',
    eye: '<path d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/><path d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"/>',
    eyeOff: '<path d="M13.875 18.825A10.05 10.05 0 0112 19c-4.478 0-8.268-2.943-9.543-7a9.97 9.97 0 011.563-3.029m5.858.908a3 3 0 114.243 4.243M9.878 9.878l4.242 4.242M9.88 9.88l-3.29-3.29m7.532 7.532l3.29 3.29M3 3l3.59 3.59m0 0A9.953 9.953 0 0112 5c4.478 0 8.268 2.943 9.543 7a10.025 10.025 0 01-4.132 5.411m0 0L21 21"/>',
    moon: '<path d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"/>',
    sun: '<path d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"/>'
};

function icon(name, className = '') {
    const path = Icons[name] || Icons.check;
    return `<svg class="icon ${className}" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">${path}</svg>`;
}

// ========== API 请求封装 ==========

/**
 * 发送 POST 请求保存配置
 * @param {string} url - API 地址
 * @param {object} data - 配置数据
 * @param {object} options - 可选配置
 * @returns {Promise<{ok: boolean, data?: any, error?: string}>}
 */
async function postConfig(url, data, options = {}) {
    const { 
        successMsg = '配置保存成功', 
        errorMsg = '保存失败',
        showToastOnSuccess = true,
        showToastOnError = true 
    } = options;
    
    try {
        const res = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        const result = await res.json();
        
        if (result.ok) {
            if (showToastOnSuccess) showToast(successMsg, 'success');
            return { ok: true, data: result };
        } else {
            const errDetail = result.detail || result.error || '未知错误';
            if (showToastOnError) showToast(`${errorMsg}: ${errDetail}`, 'error');
            return { ok: false, error: errDetail };
        }
    } catch (err) {
        if (showToastOnError) showToast('网络错误，请检查连接', 'error');
        return { ok: false, error: err.message };
    }
}

/**
 * 发送 GET 请求获取数据
 * @param {string} url - API 地址
 * @param {object} options - 可选配置
 * @returns {Promise<{ok: boolean, data?: any, error?: string}>}
 */
async function fetchData(url, options = {}) {
    const { showToastOnError = false } = options;
    
    try {
        const res = await fetch(url);
        if (!res.ok) {
            return { ok: false, error: `HTTP ${res.status}` };
        }
        const data = await res.json();
        return { ok: data.ok !== false, data };
    } catch (err) {
        if (showToastOnError) showToast('网络错误', 'error');
        return { ok: false, error: err.message };
    }
}

// ========== 表单工具函数 ==========

/**
 * 获取输入框值
 */
function getInputValue(id, defaultValue = '') {
    const el = document.getElementById(id);
    return el ? el.value.trim() : defaultValue;
}

/**
 * 获取数字输入框值
 */
function getInputNumber(id, defaultValue = 0) {
    const el = document.getElementById(id);
    return el ? (parseInt(el.value) || defaultValue) : defaultValue;
}

/**
 * 获取复选框值
 */
function getCheckbox(id) {
    const el = document.getElementById(id);
    return el ? el.checked : false;
}

/**
 * 设置输入框值
 */
function setInputValue(id, value) {
    const el = document.getElementById(id);
    if (el) el.value = (value === null || value === undefined) ? '' : value;
}

/**
 * 设置复选框值
 */
function setCheckbox(id, checked) {
    const el = document.getElementById(id);
    if (el) el.checked = !!checked;
}

/**
 * 收集表单数据
 * @param {object} fieldMap - 字段映射 {configKey: {id, type, default}}
 * @returns {object} 配置对象
 */
function collectFormData(fieldMap) {
    const result = {};
    for (const [key, field] of Object.entries(fieldMap)) {
        const { id, type = 'text', default: defaultVal } = field;
        switch (type) {
            case 'number':
                result[key] = getInputNumber(id, defaultVal);
                break;
            case 'checkbox':
                result[key] = getCheckbox(id);
                break;
            case 'radio':
                const radio = document.querySelector(`input[name="${id}"]:checked`);
                result[key] = radio ? radio.value : defaultVal;
                break;
            default:
                result[key] = getInputValue(id, defaultVal);
        }
    }
    return result;
}

// ========== 移动端汉堡菜单 ==========

function toggleMobileNav() {
    const nav = document.getElementById('mainNav');
    let overlay = document.querySelector('.nav-overlay');
    
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.className = 'nav-overlay';
        overlay.onclick = toggleMobileNav;
        document.body.appendChild(overlay);
    }
    
    if (nav) {
        const isOpen = nav.classList.toggle('open');
        overlay.classList.toggle('show', isOpen);
        document.body.style.overflow = isOpen ? 'hidden' : '';
        document.body.classList.toggle('mobile-nav-open', isOpen);
    }
}

function closeMobileNav() {
    const nav = document.getElementById('mainNav');
    const overlay = document.querySelector('.nav-overlay');
    if (!nav) return;
    nav.classList.remove('open');
    if (overlay) overlay.classList.remove('show');
    document.body.style.overflow = '';
    document.body.classList.remove('mobile-nav-open');
}

// ========== Ctrl+S 保存快捷键 ==========

document.addEventListener('keydown', (e) => {
    // Ctrl+S 或 Cmd+S 保存
    if ((e.ctrlKey || e.metaKey) && e.key === 's') {
        e.preventDefault();
        
        // 查找保存按钮并触发点击
        const saveBtn = document.querySelector('.btn-save, .btn-save-all');
        if (saveBtn) {
            saveBtn.click();
            showToast('已触发保存', 'info');
        }
    }
    
    // Escape 关闭模态框
    if (e.key === 'Escape') {
        const modal = document.querySelector('.modal-overlay.show');
        if (modal) {
            modal.classList.remove('show');
        }
        
        // 关闭移动端导航
        const nav = document.getElementById('mainNav');
        if (nav && nav.classList.contains('open')) {
            toggleMobileNav();
        }
    }
});

// ========== Loading Spinner ==========

/**
 * 显示按钮 loading 状态
 * @param {HTMLElement|string} btn - 按钮元素或选择器
 * @param {boolean} loading - 是否显示 loading
 * @param {string} loadingText - loading 时的文字
 */
function setBtnLoading(btn, loading = true, loadingText = '保存中...') {
    const el = typeof btn === 'string' ? document.querySelector(btn) : btn;
    if (!el) return;
    
    if (loading) {
        el._originalText = el.innerHTML;
        el.disabled = true;
        el.innerHTML = `<span class="spinner-small"></span>${loadingText}`;
    } else {
        el.disabled = false;
        el.innerHTML = el._originalText || el.innerHTML;
    }
}

// ========== 数字滚动动画 ==========

/**
 * 数字滚动动画
 * @param {HTMLElement|string} el - 元素或选择器
 * @param {number} target - 目标数字
 * @param {number} duration - 动画时长(ms)
 */
function countUp(el, target, duration = 1500) {
    const element = typeof el === 'string' ? document.querySelector(el) : el;
    if (!element) return;
    
    const start = 0;
    const startTime = performance.now();
    
    element.classList.add('count-up', 'counting');
    
    function update(currentTime) {
        const elapsed = currentTime - startTime;
        const progress = Math.min(elapsed / duration, 1);
        
        // easeOutExpo 缓动
        const eased = progress === 1 ? 1 : 1 - Math.pow(2, -10 * progress);
        const current = Math.floor(start + (target - start) * eased);
        
        element.textContent = current.toLocaleString();
        
        if (progress < 1) {
            requestAnimationFrame(update);
        } else {
            element.classList.remove('counting');
        }
    }
    
    requestAnimationFrame(update);
}

/**
 * 自动初始化页面上的数字动画
 */
function initCountUpElements() {
    document.querySelectorAll('[data-count-up]').forEach(el => {
        const target = parseInt(el.dataset.countUp) || parseInt(el.textContent) || 0;
        const duration = parseInt(el.dataset.countDuration) || 1500;
        
        // 使用 IntersectionObserver 在元素进入视口时触发
        const observer = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    countUp(el, target, duration);
                    observer.unobserve(el);
                }
            });
        }, { threshold: 0.5 });
        
        observer.observe(el);
    });
}

// ========== 骨架屏加载 ==========

/**
 * 创建骨架屏 HTML
 * @param {string} type - 类型: card, list, text
 * @param {number} count - 数量
 */
function createSkeleton(type = 'card', count = 3) {
    const templates = {
        card: `
            <div class="skeleton-card">
                <div class="skeleton skeleton-avatar"></div>
                <div class="skeleton skeleton-text" style="width: 80%; margin-top: 12px;"></div>
                <div class="skeleton skeleton-text short"></div>
            </div>
        `,
        list: `
            <div style="display: flex; gap: 12px; padding: 16px 0; border-bottom: 1px solid rgba(255,255,255,0.06);">
                <div class="skeleton skeleton-avatar"></div>
                <div style="flex: 1;">
                    <div class="skeleton skeleton-text" style="width: 70%;"></div>
                    <div class="skeleton skeleton-text short"></div>
                </div>
            </div>
        `,
        text: `
            <div class="skeleton skeleton-text"></div>
            <div class="skeleton skeleton-text" style="width: 90%;"></div>
            <div class="skeleton skeleton-text short"></div>
        `
    };
    
    return Array(count).fill(templates[type] || templates.card).join('');
}

/**
 * 显示骨架屏
 * @param {string} selector - 容器选择器
 * @param {string} type - 骨架类型
 * @param {number} count - 数量
 */
function showSkeleton(selector, type = 'card', count = 3) {
    const container = document.querySelector(selector);
    if (container) {
        container.innerHTML = createSkeleton(type, count);
    }
}

// ========== 交互反馈动画 ==========

/**
 * 保存成功动画
 * @param {HTMLElement|string} btn - 按钮元素或选择器
 */
function showSaveSuccess(btn) {
    const el = typeof btn === 'string' ? document.querySelector(btn) : btn;
    if (!el) return;
    
    el.classList.add('success');
    const originalHTML = el.innerHTML;
    el.innerHTML = `<svg width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg> 已保存`;
    
    setTimeout(() => {
        el.classList.remove('success');
        el.innerHTML = originalHTML;
    }, 2000);
}

/**
 * 输入框验证抖动
 * @param {HTMLElement|string} input - 输入框元素或选择器
 */
function shakeInput(input) {
    const el = typeof input === 'string' ? document.querySelector(input) : input;
    if (!el) return;
    
    el.classList.add('shake');
    el.focus();
    
    setTimeout(() => {
        el.classList.remove('shake');
    }, 500);
}

/**
 * 删除项滑出动画
 * @param {HTMLElement} el - 元素
 * @param {Function} callback - 动画结束后回调
 */
function slideOutAndRemove(el, callback) {
    el.classList.add('slide-out-right');
    
    el.addEventListener('animationend', () => {
        el.remove();
        if (callback) callback();
    }, { once: true });
}

/**
 * 新增项淡入动画
 * @param {HTMLElement} el - 元素
 */
function fadeInElement(el) {
    el.classList.add('fade-in-up');
    
    el.addEventListener('animationend', () => {
        el.classList.remove('fade-in-up');
    }, { once: true });
}

/**
 * 海报墙视差滚动（已禁用）
 */
function initPosterParallax() {
    // 视差效果已禁用，海报墙保持静止
}

// ========== 卡片折叠功能 ==========

/**
 * 初始化可折叠卡片
 */
function initCollapsibleCards() {
    document.querySelectorAll('.config-card.collapsible').forEach(card => {
        const header = card.querySelector('.config-card-header');
        const body = card.querySelector('.config-card-body');
        
        if (header && body) {
            // 设置初始最大高度
            body.style.maxHeight = body.scrollHeight + 'px';
            
            header.addEventListener('click', () => {
                card.classList.toggle('collapsed');
                if (card.classList.contains('collapsed')) {
                    body.style.maxHeight = '0';
                } else {
                    body.style.maxHeight = body.scrollHeight + 'px';
                }
            });
        }
    });
}

// ========== 密码强度检测 ==========

/**
 * 检测密码强度
 * @param {string} password - 密码
 * @returns {object} - {level: 0-3, label: string}
 */
function checkPasswordStrength(password) {
    let score = 0;
    if (password.length >= 8) score++;
    if (password.length >= 12) score++;
    if (/[A-Z]/.test(password)) score++;
    if (/[0-9]/.test(password)) score++;
    if (/[^A-Za-z0-9]/.test(password)) score++;
    
    if (score <= 1) return { level: 1, label: '弱' };
    if (score <= 3) return { level: 2, label: '中' };
    return { level: 3, label: '强' };
}

/**
 * 更新密码强度显示
 * @param {string} inputId - 密码输入框ID
 * @param {string} strengthId - 强度条容器ID
 */
function updatePasswordStrength(inputId, strengthId) {
    const input = document.getElementById(inputId);
    const container = document.getElementById(strengthId);
    if (!input || !container) return;
    
    const { level, label } = checkPasswordStrength(input.value);
    const bars = container.querySelectorAll('.strength-bar');
    const labelEl = container.querySelector('.strength-label');
    
    bars.forEach((bar, i) => {
        bar.className = 'strength-bar';
        if (i < level) {
            if (level === 1) bar.classList.add('weak');
            else if (level === 2) bar.classList.add('medium');
            else bar.classList.add('strong');
        }
    });
    
    if (labelEl) labelEl.textContent = input.value ? `密码强度: ${label}` : '';
}

// ========== 未保存更改提示 ==========

let _hasUnsavedChanges = false;

/**
 * 标记有未保存更改
 */
function markUnsaved() {
    if (!_hasUnsavedChanges) {
        _hasUnsavedChanges = true;
        showUnsavedIndicator();
    }
}

/**
 * 清除未保存标记
 */
function clearUnsaved() {
    _hasUnsavedChanges = false;
    hideUnsavedIndicator();
}

/**
 * 显示未保存提示条
 */
function showUnsavedIndicator() {
    let indicator = document.querySelector('.unsaved-indicator');
    if (!indicator) {
        indicator = document.createElement('div');
        indicator.className = 'unsaved-indicator';
        indicator.innerHTML = `
            <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
                <path d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"/>
            </svg>
            <span>有未保存的更改</span>
            <button onclick="(function(){var btn=document.querySelector('.btn-save, .btn-save-all'); if(btn) btn.click();})();">保存</button>
        `;
        document.body.appendChild(indicator);
    }
    
    requestAnimationFrame(() => {
        indicator.classList.add('show');
    });
}

/**
 * 隐藏未保存提示条
 */
function hideUnsavedIndicator() {
    const indicator = document.querySelector('.unsaved-indicator');
    if (indicator) {
        indicator.classList.remove('show');
    }
}

// ========== 输入验证 ==========

/**
 * 验证输入并显示提示
 * @param {HTMLElement} input - 输入元素
 * @param {Function} validator - 验证函数，返回 {valid, message}
 */
function validateInput(input, validator) {
    const result = validator(input.value);
    
    input.classList.remove('valid', 'invalid');
    input.classList.add(result.valid ? 'valid' : 'invalid');
    
    // 显示提示
    let hint = input.parentElement.querySelector('.input-hint');
    if (!hint) {
        hint = document.createElement('div');
        hint.className = 'input-hint';
        input.parentElement.appendChild(hint);
    }
    
    hint.textContent = result.message || '';
    hint.classList.remove('error', 'success');
    hint.classList.add(result.valid ? 'success' : 'error');
    hint.classList.toggle('show', !!result.message);
    
    return result.valid;
}

/**
 * 常用验证器
 */
const Validators = {
    required: (value) => ({
        valid: !!value.trim(),
        message: value.trim() ? '' : '此字段为必填'
    }),
    url: (value) => {
        if (!value) return { valid: true, message: '' };
        try {
            new URL(value);
            return { valid: true, message: '' };
        } catch {
            return { valid: false, message: '请输入有效的 URL' };
        }
    },
    number: (value) => ({
        valid: !value || !isNaN(Number(value)),
        message: isNaN(Number(value)) ? '请输入数字' : ''
    })
};

// ========== 涟漪效果 ==========

/**
 * 为按钮添加涟漪效果
 * @param {HTMLElement} button - 按钮元素
 * @param {MouseEvent} e - 点击事件
 */
function createRipple(button, e) {
    const ripple = document.createElement('span');
    ripple.className = 'ripple';
    
    const rect = button.getBoundingClientRect();
    const size = Math.max(rect.width, rect.height);
    
    ripple.style.width = ripple.style.height = size + 'px';
    ripple.style.left = (e.clientX - rect.left - size / 2) + 'px';
    ripple.style.top = (e.clientY - rect.top - size / 2) + 'px';
    
    button.appendChild(ripple);
    
    ripple.addEventListener('animationend', () => ripple.remove());
}

/**
 * 初始化涟漪效果
 */
function initRippleEffect() {
    document.querySelectorAll('.quick-btn, .btn-primary, .btn-save').forEach(btn => {
        btn.addEventListener('click', (e) => createRipple(btn, e));
    });
}

// ========== 测试连接按钮 ==========

/**
 * 测试连接按钮状态
 * @param {HTMLElement} btn - 按钮元素
 * @param {string} status - 'loading' | 'success' | 'error' | 'reset'
 */
function setTestButtonState(btn, status) {
    btn.classList.remove('loading', 'success', 'error');
    
    if (status === 'loading') {
        btn.classList.add('loading');
        btn.dataset.originalText = btn.innerHTML;
        btn.innerHTML = '<span class="btn-spinner"></span> 测试中...';
    } else if (status === 'success') {
        btn.classList.add('success');
        btn.innerHTML = '<svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg> 连接成功';
        setTimeout(() => setTestButtonState(btn, 'reset'), 2000);
    } else if (status === 'error') {
        btn.classList.add('error');
        btn.innerHTML = '<svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M6 18L18 6M6 6l12 12"/></svg> 连接失败';
        setTimeout(() => setTestButtonState(btn, 'reset'), 2000);
    } else {
        btn.innerHTML = btn.dataset.originalText || '<svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"/></svg> 测试连接';
    }
}

// ========== 页面进度条 ==========

/**
 * 显示页面加载进度条
 */
function showPageProgress() {
    let progress = document.querySelector('.page-progress');
    if (!progress) {
        progress = document.createElement('div');
        progress.className = 'page-progress';
        document.body.prepend(progress);
    }
    progress.classList.remove('done');
    progress.classList.add('loading');
}

/**
 * 隐藏页面加载进度条
 */
function hidePageProgress() {
    const progress = document.querySelector('.page-progress');
    if (progress) {
        progress.classList.remove('loading');
        progress.classList.add('done');
    }
}

// ========== Modal 弹窗 ==========

/**
 * 打开弹窗
 * @param {string} modalId - 弹窗元素ID
 */
function openModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.add('show');
        document.body.style.overflow = 'hidden';
    }
}

/**
 * 关闭弹窗
 * @param {string} modalId - 弹窗元素ID
 */
function closeModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.remove('show');
        document.body.style.overflow = '';
    }
}

/**
 * 初始化弹窗关闭事件
 */
function initModals() {
    // 点击遮罩关闭
    document.querySelectorAll('.modal-overlay').forEach(overlay => {
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) {
                overlay.classList.remove('show');
                document.body.style.overflow = '';
            }
        });
    });
    
    // ESC 键关闭
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            document.querySelectorAll('.modal-overlay.show').forEach(modal => {
                modal.classList.remove('show');
            });
            document.body.style.overflow = '';
        }
    });
}

// ========== 骨架屏 ==========

/**
 * 显示骨架屏
 * @param {string} containerId - 容器ID
 * @param {number} count - 骨架数量
 */
function showSkeletonLoader(containerId, count = 3) {
    const container = document.getElementById(containerId);
    if (!container) return;
    
    container.innerHTML = '';
    for (let i = 0; i < count; i++) {
        const skeleton = document.createElement('div');
        skeleton.className = 'skeleton skeleton-card';
        container.appendChild(skeleton);
    }
}

/**
 * 隐藏骨架屏并显示内容
 * @param {string} containerId - 容器ID
 * @param {string} content - HTML内容
 */
function hideSkeletonLoader(containerId, content) {
    const container = document.getElementById(containerId);
    if (!container) return;
    
    container.innerHTML = content;
    container.querySelectorAll(':scope > *').forEach((item, i) => {
        item.classList.add('stagger-item');
        item.style.animationDelay = (i * 0.05) + 's';
    });
}

// ========== 活动日志时间轴 ==========

/**
 * 启用活动日志时间轴样式
 */
function enableTimelineStyle() {
    document.querySelectorAll('.activity-log').forEach(log => {
        log.classList.add('timeline');
    });
}

// ========== HTML 转义函数 ==========

/**
 * HTML 转义函数
 * 将特殊字符转换为 HTML 实体，防止 XSS 攻击
 * @param {string} str - 需要转义的字符串
 * @returns {string} 转义后的字符串
 * _Requirements: 5.1_
 */
if (typeof escapeHtml !== 'function') {
    window.escapeHtml = function(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    };
}

// ========== 离线状态指示器 ==========

/**
 * 更新离线状态指示器
 * 根据网络状态显示或隐藏离线提示
 * _Requirements: 5.4_
 */
function updateOfflineIndicator() {
    let indicator = document.getElementById('offlineIndicator');
    const isOnline = navigator.onLine;
    
    if (!isOnline) {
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

// 监听网络状态变化
window.addEventListener('online', updateOfflineIndicator);
window.addEventListener('offline', updateOfflineIndicator);

// ========== 页面初始化 ==========
document.addEventListener('DOMContentLoaded', () => {
    // 初始化主题
    ThemeManager.init();

    applyAriaLabelFromTitle(document);
    
    // 加载操作日志
    ActivityLog.load();
    
    // 自动初始化快捷键
    initKeyboardShortcuts();
    
    // 初始化数字滚动动画
    initCountUpElements();
    
    // 初始化海报墙视差
    initPosterParallax();
    
    // 初始化可折叠卡片
    initCollapsibleCards();
    
    // 初始化涟漪效果
    initRippleEffect();
    
    // 初始化弹窗
    initModals();
    
    // 启用时间轴样式
    enableTimelineStyle();
    
    // 初始化离线状态指示器
    updateOfflineIndicator();
    
    // 监听表单变化标记未保存（仅在存在全局保存按钮的配置页启用，避免把筛选器当作“未保存更改”）
const globalSaveBtn = document.querySelector('.btn-save, .btn-save-all');
if (globalSaveBtn) {
    // 尽量将范围限制在最近的表单/配置容器内
    const scope =
        globalSaveBtn.closest('form') ||
        document.querySelector('.config-container') ||
        document.querySelector('#tab-config') ||
        document.body;

    scope.querySelectorAll('input, textarea, select').forEach(el => {
        el.addEventListener('change', markUnsaved);
        el.addEventListener('input', markUnsaved);
    });

    // 自动跟踪配置变化（同样只跟踪 scope 内部，避免误伤页面筛选器）
    setTimeout(() => {
        trackConfigChanges(scope);
    }, 200);
}
});
