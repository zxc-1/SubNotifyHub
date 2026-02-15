/**
 * 活动日志工厂模块 (common-activity.js)
 * 
 * 提供统一的活动日志功能，支持多页面复用。
 * 
 * @module common-activity
 * @requires common-cache.js (可选，用于 escapeHtml)
 * 
 * 使用示例:
 * ```javascript
 * const ActivityLog = createActivityLog('snh_settings_activity_log', 'activityLog', { maxEntries: 10 });
 * ActivityLog.init();
 * ActivityLog.add('保存了配置');
 * ```
 * 
 * _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8_
 */

/**
 * 创建活动日志实例
 * 
 * @param {string} cacheKey - localStorage 存储键
 * @param {string} containerId - DOM 容器 ID
 * @param {Object} [options={}] - 配置选项
 * @param {number} [options.maxEntries=10] - 最大条目数
 * @returns {ActivityLogInstance} 日志实例
 * 
 * @example
 * // 创建 settings 页面的活动日志
 * const ActivityLog = createActivityLog('snh_settings_activity_log', 'activityLog');
 * 
 * @example
 * // 创建自定义最大条目数的日志
 * const ActivityLog = createActivityLog('snh_tgbot_activity_log', 'activityLog', { maxEntries: 20 });
 */
function createActivityLog(cacheKey, containerId, options = {}) {
    const { maxEntries = 10 } = options;
    
    /**
     * 内部辅助函数：HTML 转义
     * 如果全局 escapeHtml 存在则使用，否则使用内置实现
     * @param {string} str - 要转义的字符串
     * @returns {string} 转义后的字符串
     */
    function safeEscapeHtml(str) {
        if (typeof escapeHtml === 'function') {
            return escapeHtml(str);
        }
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }
    
    return {
        /**
         * 最大日志条目数
         * @type {number}
         */
        MAX_ENTRIES: maxEntries,
        
        /**
         * 添加日志条目
         * 
         * 添加带时间戳的日志条目到日志列表开头。
         * 如果条目数超过 MAX_ENTRIES，自动移除最旧的条目。
         * 
         * @param {string} msg - 日志消息
         * 
         * @example
         * ActivityLog.add('保存了配置');
         * ActivityLog.add('Emby 连接测试成功');
         * 
         * _Requirements: 2.2, 2.3_
         */
        add(msg) {
            const logs = this.getAll();
            const entry = {
                time: new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
                msg
            };
            logs.unshift(entry);
            if (logs.length > this.MAX_ENTRIES) {
                logs.length = this.MAX_ENTRIES;
            }
            this.save(logs);
            this.render(logs);
        },
        
        /**
         * 获取所有日志条目
         * 
         * 从 localStorage 读取并解析日志数组。
         * 如果读取失败或数据无效，返回空数组。
         * 
         * @returns {Array<{time: string, msg: string}>} 日志条目数组
         * 
         * @example
         * const logs = ActivityLog.getAll();
         * console.log(logs); // [{time: '14:30', msg: '保存了配置'}, ...]
         * 
         * _Requirements: 2.4_
         */
        getAll() {
            try {
                const raw = localStorage.getItem(cacheKey);
                if (!raw) return [];
                return JSON.parse(raw) || [];
            } catch (e) {
                console.warn('ActivityLog.getAll failed:', e);
                return [];
            }
        },
        
        /**
         * 保存日志到 localStorage
         * 
         * 将日志数组序列化并存储到 localStorage。
         * 如果存储失败（如配额超限），静默处理不影响页面功能。
         * 
         * @param {Array<{time: string, msg: string}>} logs - 日志数组
         * 
         * _Requirements: 2.5_
         */
        save(logs) {
            try {
                localStorage.setItem(cacheKey, JSON.stringify(logs));
            } catch (e) {
                console.warn('ActivityLog.save failed:', e);
            }
        },
        
        /**
         * 渲染日志到 DOM 容器
         * 
         * 将日志条目渲染为 HTML 并插入到指定的 DOM 容器。
         * 如果容器不存在，静默跳过不抛出异常。
         * 如果日志为空，显示"暂无活动记录"占位符。
         * 
         * @param {Array<{time: string, msg: string}>} [logs] - 日志数组，不传则自动获取
         * 
         * @example
         * // 渲染当前日志
         * ActivityLog.render();
         * 
         * @example
         * // 渲染指定日志
         * ActivityLog.render([{time: '14:30', msg: '测试'}]);
         * 
         * _Requirements: 2.6, 2.7, 2.8_
         */
        render(logs) {
            const container = document.getElementById(containerId);
            // DOM 容器不存在时静默跳过
            if (!container) return;
            
            // 如果未传入 logs，自动获取
            if (logs === undefined) {
                logs = this.getAll();
            }
            
            // 日志为空时显示占位符
            if (!logs || logs.length === 0) {
                container.innerHTML = '<div class="activity-empty">暂无活动记录</div>';
                return;
            }
            
            // 渲染日志条目
            container.innerHTML = logs.map(log => `
                <div class="activity-item">
                    <span class="activity-time">${safeEscapeHtml(log.time)}</span>
                    <span class="activity-msg">${safeEscapeHtml(log.msg)}</span>
                </div>
            `).join('');
        },
        
        /**
         * 初始化活动日志
         * 
         * 从 localStorage 恢复日志并渲染到 DOM。
         * 应在页面加载时调用。
         * 
         * @example
         * document.addEventListener('DOMContentLoaded', () => {
         *     ActivityLog.init();
         * });
         * 
         * _Requirements: 2.6_
         */
        init() {
            const logs = this.getAll();
            this.render(logs);
        }
    };
}

// 导出到全局作用域
window.createActivityLog = createActivityLog;
