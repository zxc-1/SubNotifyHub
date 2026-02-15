/**
 * Dashboard API 模块
 * 封装仪表盘数据获取和缓存逻辑
 */

function snhFetch(url, options = {}, timeoutMs = 8000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const finalOpts = {
        cache: 'no-store',
        credentials: 'same-origin',
        ...options,
        signal: controller.signal,
    };
    return fetch(url, finalOpts).finally(() => clearTimeout(timer));
}

// ========== Dashboard API ==========
const DashboardAPI = {
    BASE_URL: '/api/dashboard',
    RECENT_URL: '/admin/recent.json',
    
    /**
     * 获取统计数据
     */
    async fetchStats() {
        const res = await snhFetch(`${this.BASE_URL}/stats`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    },
    
    /**
     * 获取最近入库列表
     */
    async fetchRecent(limit = 12) {
        const res = await snhFetch(`${this.RECENT_URL}?limit=${limit}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    },
    
    /**
     * 获取服务状态
     */
    async fetchServices() {
        const res = await snhFetch(`${this.BASE_URL}/services`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    },

    /**
     * 手动刷新服务状态（触发后端立即 healthcheck）
     */
    async refreshServices() {
        const res = await snhFetch(`${this.BASE_URL}/services/refresh`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}'
        }, 10000);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    },
    
    /**
     * 获取热榜预览
     */
    async fetchHotlist(limit = 3) {
        const res = await snhFetch(`${this.BASE_URL}/hotlist?limit=${limit}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    },
    
    /**
     * 获取图表数据
     * @param {string} range - 'week' 或 'month'
     */
    async fetchChart(range = 'week') {
        const res = await snhFetch(`${this.BASE_URL}/chart?range=${range}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    },
    
    /**
     * 获取海报列表（用于海报墙）
     */
    async fetchPosters(limit = 24) {
        const data = await this.fetchRecent(limit);
        if (!data.ok) return [];
        const uniquePosters = [];
        const seen = new Set();
        data.items
            .map(item => item.poster_url || item.web_cover_url || item.cover_url)
            .filter(Boolean)
            .forEach((url) => {
                const normalized = String(url).trim();
                if (!normalized || seen.has(normalized)) return;
                seen.add(normalized);
                uniquePosters.push(normalized);
            });
        return uniquePosters;
    }
};

// ========== Dashboard Cache ==========
const DashboardCache = {
    PREFIX: 'snh_dash_',
    TTL: 5 * 60 * 1000,  // 5 分钟
    
    /**
     * 设置缓存
     */
    set(key, data) {
        try {
            const item = {
                data,
                timestamp: Date.now(),
                ttl: this.TTL
            };
            localStorage.setItem(this.PREFIX + key, JSON.stringify(item));
        } catch (e) {
            console.warn('DashboardCache set failed:', e);
        }
    },
    
    /**
     * 获取缓存（如果有效）
     */
    get(key) {
        try {
            const raw = localStorage.getItem(this.PREFIX + key);
            if (!raw) return null;
            
            const item = JSON.parse(raw);
            // 检查是否过期
            if (Date.now() - item.timestamp > (item.ttl || this.TTL)) {
                return null;  // 过期返回 null，但不删除（用于 stale-while-revalidate）
            }
            return item.data;
        } catch (e) {
            return null;
        }
    },
    
    /**
     * 获取缓存（即使过期也返回，用于 stale-while-revalidate）
     */
    getStale(key) {
        try {
            const raw = localStorage.getItem(this.PREFIX + key);
            if (!raw) return null;
            const item = JSON.parse(raw);
            return {
                data: item.data,
                timestamp: item.timestamp,
                isStale: Date.now() - item.timestamp > (item.ttl || this.TTL)
            };
        } catch (e) {
            return null;
        }
    },
    
    /**
     * 检查缓存是否有效
     */
    isValid(key) {
        return this.get(key) !== null;
    },
    
    /**
     * 删除缓存
     */
    remove(key) {
        localStorage.removeItem(this.PREFIX + key);
    },
    
    /**
     * 清除所有 Dashboard 缓存
     */
    clear() {
        Object.keys(localStorage)
            .filter(k => k.startsWith(this.PREFIX))
            .forEach(k => localStorage.removeItem(k));
    },
    
    /**
     * 获取缓存时间戳
     */
    getTimestamp(key) {
        try {
            const raw = localStorage.getItem(this.PREFIX + key);
            if (!raw) return null;
            const item = JSON.parse(raw);
            return item.timestamp;
        } catch (e) {
            return null;
        }
    }
};

// ========== 带缓存的数据获取 ==========

/**
 * 带缓存和降级的数据获取
 * 实现 stale-while-revalidate 模式
 */
async function fetchWithCache(cacheKey, fetcher, options = {}) {
    const { forceRefresh = false, onStale = null } = options;
    
    // 1. 尝试获取缓存
    const cached = DashboardCache.getStale(cacheKey);
    
    // 2. 如果有有效缓存且不强制刷新，直接返回
    if (cached && !cached.isStale && !forceRefresh) {
        return { data: cached.data, fromCache: true, isStale: false };
    }
    
    // 3. 如果有过期缓存，先返回过期数据，后台刷新
    if (cached && cached.isStale && !forceRefresh) {
        // 通知调用方数据是过期的
        if (onStale) onStale(cached.data);
        
        // 后台刷新
        fetcher().then(freshData => {
            DashboardCache.set(cacheKey, freshData);
        }).catch(err => {
            console.warn(`Background refresh failed for ${cacheKey}:`, err);
        });
        
        return { data: cached.data, fromCache: true, isStale: true };
    }
    
    // 4. 没有缓存或强制刷新，发起请求
    try {
        const data = await fetcher();
        DashboardCache.set(cacheKey, data);
        return { data, fromCache: false, isStale: false };
    } catch (error) {
        // 5. 请求失败，尝试返回过期缓存
        if (cached) {
            return { data: cached.data, fromCache: true, isStale: true, error };
        }
        throw error;
    }
}

// ========== Dashboard 数据加载器 ==========
const DashboardLoader = {
    /**
     * 加载统计数据
     */
    async loadStats(options = {}) {
        return fetchWithCache('stats', () => DashboardAPI.fetchStats(), options);
    },
    
    /**
     * 加载最近入库
     */
    async loadRecent(limit = 12, options = {}) {
        return fetchWithCache(`recent_${limit}`, () => DashboardAPI.fetchRecent(limit), options);
    },
    
    /**
     * 加载服务状态
     */
    async loadServices(options = {}) {
        return fetchWithCache('services', () => DashboardAPI.fetchServices(), options);
    },
    
    /**
     * 加载热榜预览
     */
    async loadHotlist(limit = 3, options = {}) {
        return fetchWithCache(`hotlist_${limit}`, () => DashboardAPI.fetchHotlist(limit), options);
    },
    
    /**
     * 加载图表数据
     */
    async loadChart(range = 'week', options = {}) {
        return fetchWithCache(`chart_${range}`, () => DashboardAPI.fetchChart(range), options);
    },
    
    /**
     * 加载海报列表
     */
    async loadPosters(limit = 24, options = {}) {
        return fetchWithCache(`posters_${limit}`, () => DashboardAPI.fetchPosters(limit), options);
    }
};

// ========== 时间格式化工具 ==========
function formatCacheAge(timestamp) {
    if (!timestamp) return '';
    const seconds = Math.floor((Date.now() - timestamp) / 1000);
    if (seconds < 60) return '刚刚';
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}分钟前`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}小时前`;
    return `${Math.floor(hours / 24)}天前`;
}

// ========== 默认海报 URL ==========
const DEFAULT_POSTERS = [
    'https://image.tmdb.org/t/p/w342/8b8R8l88Qje9dn9OE8PY05Nxl1X.jpg',
    'https://image.tmdb.org/t/p/w342/qhb1qOilapbapxWQn9jtRCMwXJF.jpg',
    'https://image.tmdb.org/t/p/w342/mBaXZ95R2OxueZhvQbcEWy2DqyO.jpg',
    'https://image.tmdb.org/t/p/w342/vZloFAK7NmvMGKE7VkF5UHaz0I.jpg',
    'https://image.tmdb.org/t/p/w342/ncKCQVXgk4BcQV6XbvesgZ2zLvZ.jpg',
    'https://image.tmdb.org/t/p/w342/lkgNfnbLRGweoEJbKeTsIhSRo4E.jpg',
    'https://image.tmdb.org/t/p/w342/cSf0pdLiLOFvaJRgVTgkXGHKWaA.jpg',
    'https://image.tmdb.org/t/p/w342/zb0j31D0bYCu2uLZbBG1C3sQi5f.jpg',
    'https://image.tmdb.org/t/p/w342/A4j8S6moJS2zNtRR8oWF08gRnL5.jpg',
    'https://image.tmdb.org/t/p/w342/t6HIqrRAclMCA60NsSmeqe9RmNV.jpg',
    'https://image.tmdb.org/t/p/w342/gPbM0MK8CP8A174rmUwGsADNYKD.jpg',
    'https://image.tmdb.org/t/p/w342/vpnVM9B6NMmQpWeZvzLvDESb2QY.jpg'
];

/**
 * 填充海报列表到指定数量
 * @param {string[]} posters - 实际海报 URL 列表
 * @param {number} targetCount - 目标数量
 * @returns {string[]} 填充后的海报列表
 */
function fillPosters(posters, targetCount = 24) {
    const uniquePosters = [];
    const seen = new Set();
    (posters || []).forEach((url) => {
        const normalized = String(url || '').trim();
        if (!normalized || seen.has(normalized)) return;
        seen.add(normalized);
        uniquePosters.push(normalized);
    });

    const result = [...uniquePosters];
    let defaultIndex = 0;
    while (result.length < targetCount) {
        const candidate = DEFAULT_POSTERS[defaultIndex % DEFAULT_POSTERS.length];
        defaultIndex++;
        if (seen.has(candidate)) continue;
        seen.add(candidate);
        result.push(candidate);
    }

    if (result.length >= targetCount) return result.slice(0, targetCount);

    let recycleIndex = 0;
    while (result.length < targetCount && result.length > 0) {
        result.push(result[recycleIndex % result.length]);
        recycleIndex++;
    }

    return result.slice(0, targetCount);
}

// 导出到全局（兼容非模块化环境）
if (typeof window !== 'undefined') {
    window.DashboardAPI = DashboardAPI;
    window.DashboardCache = DashboardCache;
    window.DashboardLoader = DashboardLoader;
    window.fetchWithCache = fetchWithCache;
    window.formatCacheAge = formatCacheAge;
    window.fillPosters = fillPosters;
    window.DEFAULT_POSTERS = DEFAULT_POSTERS;
}


// ========== 错误处理和降级 ==========

/**
 * 显示错误提示
 */
function showDashboardError(message, retryFn = null) {
    // 使用 common.js 的 showToast
    if (typeof showToast === 'function') {
        showToast(message, 'error');
    } else {
        console.error(message);
    }
    
    // 如果有重试函数，可以在 UI 上显示重试按钮
    if (retryFn) {
        console.log('可重试操作:', retryFn.name || 'anonymous');
    }
}

/**
 * 显示缓存状态指示器
 */
function showCacheIndicator(isStale = false) {
    let indicator = document.getElementById('cacheIndicator');
    if (!indicator) {
        indicator = document.createElement('div');
        indicator.id = 'cacheIndicator';
        indicator.className = 'cache-indicator';
        indicator.style.cssText = `
            position: fixed;
            bottom: 20px;
            right: 20px;
            padding: 8px 16px;
            background: rgba(0,0,0,0.7);
            color: #fff;
            border-radius: 20px;
            font-size: 12px;
            z-index: 1000;
            opacity: 0;
            transition: opacity 0.3s;
        `;
        document.body.appendChild(indicator);
    }
    
    if (isStale) {
        indicator.innerHTML = '⚠️ 离线模式 - 显示缓存数据';
        indicator.style.background = 'rgba(255, 152, 0, 0.9)';
    } else {
        indicator.innerHTML = '✓ 数据已更新';
        indicator.style.background = 'rgba(76, 175, 80, 0.9)';
    }
    
    indicator.style.opacity = '1';
    setTimeout(() => {
        indicator.style.opacity = '0';
    }, 3000);
}

/**
 * 更新缓存时间显示
 */
function updateCacheTimeDisplay() {
    const cacheTimeEl = document.getElementById('cacheTime');
    if (!cacheTimeEl) return;
    
    const statsTimestamp = DashboardCache.getTimestamp('stats');
    if (statsTimestamp) {
        cacheTimeEl.textContent = `上次更新: ${formatCacheAge(statsTimestamp)}`;
    }
}

// 导出到全局
if (typeof window !== 'undefined') {
    window.showDashboardError = showDashboardError;
    window.showCacheIndicator = showCacheIndicator;
    window.updateCacheTimeDisplay = updateCacheTimeDisplay;
}
