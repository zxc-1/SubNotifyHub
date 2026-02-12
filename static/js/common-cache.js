/**
 * 通用缓存工厂模块
 * 提供统一的 localStorage 缓存接口
 * 
 * @module common-cache
 * @description 
 * 本模块提供 createCache 工厂函数，用于创建具有统一接口的缓存实例。
 * 支持 TTL 过期、stale-while-revalidate 模式、缓存年龄格式化等功能。
 * 
 * _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10_
 */

/**
 * 创建缓存实例
 * 
 * @param {string} prefix - 缓存键前缀，如 'settings', 'tgbot', 'forward', 'hotlist'
 * @param {Object} [options={}] - 配置选项
 * @param {Object} [options.keys={}] - 缓存键映射，如 {CONFIG: 'config', STATUS: 'status', ACTIVITY: 'activity_log'}
 * @param {Object} [options.ttls={}] - TTL 映射（毫秒），如 {CONFIG: 120000, STATUS: 30000}
 * @returns {CacheInstance} 缓存实例
 * 
 * @example
 * // 创建 settings 缓存实例
 * const SettingsCache = createCache('settings', {
 *     keys: { CONFIG: 'config', STATUS: 'status', ACTIVITY: 'activity_log' },
 *     ttls: { CONFIG: 2 * 60 * 1000, STATUS: 30 * 1000 }
 * });
 * 
 * // 使用缓存
 * SettingsCache.set(SettingsCache.CONFIG_KEY, data, SettingsCache.CONFIG_TTL);
 * const cached = SettingsCache.get(SettingsCache.CONFIG_KEY);
 * 
 * @typedef {Object} CacheInstance
 * @property {function(string): Object|null} get - 获取缓存数据
 * @property {function(string, Object, number): void} set - 设置缓存数据
 * @property {function(string): boolean} isValid - 检查缓存是否有效
 * @property {function(string): void} invalidate - 清除指定缓存
 * @property {function(string): Object|null} getStale - 获取过期数据
 * @property {function(string): number} getAge - 获取缓存年龄（毫秒）
 * @property {function(string): string} formatAge - 格式化缓存时间
 * @property {function(): void} clearAll - 清除所有缓存
 * @property {string} CONFIG_KEY - 配置缓存键
 * @property {string} STATUS_KEY - 状态缓存键
 * @property {string} ACTIVITY_KEY - 活动日志缓存键
 * @property {number} CONFIG_TTL - 配置 TTL
 * @property {number} STATUS_TTL - 状态 TTL
 */
function createCache(prefix, options = {}) {
    const { keys = {}, ttls = {} } = options;
    
    /**
     * 生成完整缓存键
     * @param {string} key - 短键名
     * @returns {string} 完整缓存键
     */
    const getFullKey = (key) => `snh_${prefix}_${key}_cache`;
    
    // 预定义的缓存键
    const CONFIG_KEY = getFullKey(keys.CONFIG || 'config');
    const STATUS_KEY = getFullKey(keys.STATUS || 'status');
    const ACTIVITY_KEY = getFullKey(keys.ACTIVITY || 'activity_log');
    
    // 预定义的 TTL
    const CONFIG_TTL = ttls.CONFIG || 2 * 60 * 1000;  // 默认 2 分钟
    const STATUS_TTL = ttls.STATUS || 30 * 1000;       // 默认 30 秒
    
    // 存储所有使用过的键，用于 clearAll
    const usedKeys = new Set([CONFIG_KEY, STATUS_KEY, ACTIVITY_KEY]);
    
    return {
        // 预定义键的快捷访问
        CONFIG_KEY,
        STATUS_KEY,
        ACTIVITY_KEY,
        CONFIG_TTL,
        STATUS_TTL,
        
        /**
         * 获取缓存数据
         * @param {string} key - 缓存键
         * @returns {Object|null} 缓存条目（包含 data, timestamp, ttl）或 null
         * 
         * _Requirements: 1.2, 1.10_
         */
        get(key) {
            try {
                const raw = localStorage.getItem(key);
                if (!raw) return null;
                return JSON.parse(raw);
            } catch (e) {
                console.warn(`Cache[${prefix}].get failed:`, e);
                return null;
            }
        },
        
        /**
         * 设置缓存数据
         * @param {string} key - 缓存键
         * @param {Object} data - 要缓存的数据
         * @param {number} ttl - TTL（毫秒）
         * 
         * _Requirements: 1.3, 1.10_
         */
        set(key, data, ttl) {
            try {
                const item = { 
                    data, 
                    timestamp: Date.now(), 
                    ttl 
                };
                localStorage.setItem(key, JSON.stringify(item));
                usedKeys.add(key);
            } catch (e) {
                console.warn(`Cache[${prefix}].set failed:`, e);
                // 静默失败，不影响页面功能
            }
        },
        
        /**
         * 检查缓存是否有效（未过期）
         * @param {string} key - 缓存键
         * @returns {boolean} 缓存是否在 TTL 内有效
         * 
         * _Requirements: 1.4, 1.10_
         */
        isValid(key) {
            try {
                const item = this.get(key);
                if (!item || !item.timestamp || !item.ttl) return false;
                return Date.now() - item.timestamp < item.ttl;
            } catch (e) {
                console.warn(`Cache[${prefix}].isValid failed:`, e);
                return false;
            }
        },
        
        /**
         * 清除指定缓存
         * @param {string} key - 缓存键
         * 
         * _Requirements: 1.5, 1.10_
         */
        invalidate(key) {
            try {
                localStorage.removeItem(key);
            } catch (e) {
                console.warn(`Cache[${prefix}].invalidate failed:`, e);
            }
        },
        
        /**
         * 获取过期数据（用于 stale-while-revalidate 模式）
         * @param {string} key - 缓存键
         * @returns {Object|null} 缓存的数据或 null（忽略 TTL）
         * 
         * _Requirements: 1.6, 1.10_
         */
        getStale(key) {
            try {
                const item = this.get(key);
                return item ? item.data : null;
            } catch (e) {
                console.warn(`Cache[${prefix}].getStale failed:`, e);
                return null;
            }
        },
        
        /**
         * 获取缓存年龄（毫秒）
         * @param {string} key - 缓存键
         * @returns {number} 缓存年龄，无缓存返回 Infinity
         * 
         * _Requirements: 1.7, 1.10_
         */
        getAge(key) {
            try {
                const item = this.get(key);
                if (!item || !item.timestamp) return Infinity;
                return Date.now() - item.timestamp;
            } catch (e) {
                console.warn(`Cache[${prefix}].getAge failed:`, e);
                return Infinity;
            }
        },
        
        /**
         * 格式化缓存时间为用户友好格式
         * @param {string} key - 缓存键
         * @returns {string} 格式化的时间字符串
         * 
         * _Requirements: 1.8, 1.10_
         */
        formatAge(key) {
            try {
                const age = this.getAge(key);
                if (age === Infinity) return '未知';
                if (age < 60000) return '刚刚';
                if (age < 3600000) return `${Math.floor(age / 60000)} 分钟前`;
                return `${Math.floor(age / 3600000)} 小时前`;
            } catch (e) {
                console.warn(`Cache[${prefix}].formatAge failed:`, e);
                return '未知';
            }
        },
        
        /**
         * 清除该实例的所有缓存键
         * 
         * _Requirements: 1.9, 1.10_
         */
        clearAll() {
            usedKeys.forEach(key => {
                this.invalidate(key);
            });
        }
    };
}

// 导出到全局作用域
window.createCache = createCache;
