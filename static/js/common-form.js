/**
 * 表单辅助函数模块 (common-form.js)
 * 
 * 提供统一的表单值读写操作、操作反馈函数和配置导入导出功能。
 * 
 * @module common-form
 * 
 * 使用示例:
 * ```javascript
 * // 表单值操作
 * setInputValue('username', 'admin');
 * const username = getInputValue('username');
 * 
 * // 复选框操作
 * setCheckbox('enabled', true);
 * const enabled = getCheckbox('enabled');
 * 
 * // 数字值获取
 * const timeout = getNumberValue('timeout', 30);
 * 
 * // 操作反馈
 * await withMutationFeedback(btn, 'save', async () => {
 *     return await api.save(data);
 * }, '保存成功', '保存失败', state);
 * 
 * // 配置导入导出
 * const configIO = createConfigIO(collectFn, fillFn, 'config.json');
 * configIO.export();
 * configIO.import();
 * ```
 * 
 * _Requirements: 3.1-3.7, 4.1-4.6, 6.1-6.5_
 */

// ==================== 表单辅助函数 ====================

/**
 * 设置输入框值
 * 
 * @param {string} id - 输入框元素 ID
 * @param {string|number|null|undefined} value - 要设置的值
 * 
 * @example
 * setInputValue('username', 'admin');
 * setInputValue('email', null); // 设置为空字符串
 * 
 * _Requirements: 3.1, 3.7_
 */
function setInputValue(id, value) {
    const el = document.getElementById(id);
    if (el) el.value = value || '';
}

/**
 * 获取输入框值（自动 trim）
 * 
 * @param {string} id - 输入框元素 ID
 * @returns {string} 输入框的值（已 trim），元素不存在时返回空字符串
 * 
 * @example
 * const username = getInputValue('username');
 * 
 * _Requirements: 3.2, 3.7_
 */
function getInputValue(id) {
    const el = document.getElementById(id);
    return el ? el.value.trim() : '';
}

/**
 * 设置复选框状态
 * 
 * @param {string} id - 复选框元素 ID
 * @param {boolean|any} checked - 是否选中（会转换为布尔值）
 * 
 * @example
 * setCheckbox('enabled', true);
 * setCheckbox('autoSave', config.auto_save);
 * 
 * _Requirements: 3.3, 3.7_
 */
function setCheckbox(id, checked) {
    const el = document.getElementById(id);
    if (el) el.checked = !!checked;
}

/**
 * 获取复选框状态
 * 
 * @param {string} id - 复选框元素 ID
 * @returns {boolean} 复选框是否选中，元素不存在时返回 false
 * 
 * @example
 * const enabled = getCheckbox('enabled');
 * 
 * _Requirements: 3.4, 3.7_
 */
function getCheckbox(id) {
    const el = document.getElementById(id);
    return el ? el.checked : false;
}

/**
 * 获取数字值
 * 
 * @param {string} id - 输入框元素 ID
 * @param {number} defaultVal - 默认值（当值无效或元素不存在时返回）
 * @returns {number} 解析后的数字值或默认值
 * 
 * @example
 * const timeout = getNumberValue('timeout', 30);
 * const retries = getNumberValue('maxRetries', 3);
 * 
 * _Requirements: 3.5, 3.7_
 */
function getNumberValue(id, defaultVal) {
    const el = document.getElementById(id);
    const val = parseFloat(el?.value);
    return isNaN(val) ? defaultVal : val;
}

/**
 * 设置下拉框值
 * 
 * @param {string} id - 下拉框元素 ID
 * @param {string|null|undefined} value - 要设置的值
 * 
 * @example
 * setSelectValue('logLevel', 'INFO');
 * setSelectValue('theme', config.theme);
 * 
 * _Requirements: 3.6, 3.7_
 */
function setSelectValue(id, value) {
    const el = document.getElementById(id);
    if (el) el.value = value || '';
}

// ==================== 操作反馈辅助函数 ====================

/**
 * 带反馈的异步操作包装器
 * 
 * 用于处理异步操作的 UI 状态管理，包括：
 * - 防止重复提交
 * - 按钮禁用和 loading 状态
 * - 成功/失败 toast 提示
 * - 网络错误处理
 * 
 * @param {HTMLElement|null} btn - 按钮元素（可为 null）
 * @param {string} loadingKey - 状态键（用于防重复提交）
 * @param {Function} asyncFn - 异步操作函数，应返回 {ok: boolean, detail?: string}
 * @param {string} successMsg - 成功消息
 * @param {string} errorPrefix - 错误消息前缀
 * @param {Object} [state={}] - 状态对象（包含 loading 属性）
 * @returns {Promise<Object>} 操作结果 {ok: boolean, detail?: string}
 * 
 * @example
 * // 基本用法
 * const result = await withMutationFeedback(
 *     document.querySelector('.btn-save'),
 *     'save',
 *     async () => await api.saveConfig(config),
 *     '配置保存成功',
 *     '保存失败',
 *     state
 * );
 * 
 * @example
 * // 无状态对象用法
 * const result = await withMutationFeedback(
 *     btn,
 *     'test',
 *     async () => await api.testConnection(),
 *     '连接成功',
 *     '连接失败'
 * );
 * 
 * _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_
 */
async function withMutationFeedback(btn, loadingKey, asyncFn, successMsg, errorPrefix, state = {}) {
    // 防止重复提交
    if (state.loading?.[loadingKey]) return { ok: false, detail: '操作进行中' };
    
    // 保存按钮原始状态
    const originalHtml = btn?.innerHTML;
    
    // 设置 loading 状态
    if (state.loading) state.loading[loadingKey] = true;
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-small"></span> 处理中...';
    }
    
    try {
        const result = await asyncFn();
        if (result.ok) {
            // 成功提示
            if (typeof showToast === 'function') {
                showToast(successMsg, 'success');
            }
            return result;
        } else {
            // 失败提示
            if (typeof showToast === 'function') {
                showToast(`${errorPrefix}: ${result.detail || '未知错误'}`, 'error');
            }
            return result;
        }
    } catch (err) {
        // 网络错误处理
        if (typeof showToast === 'function') {
            showToast('网络错误，请检查连接', 'error');
        }
        return { ok: false, detail: err.message };
    } finally {
        // 恢复按钮状态
        if (state.loading) state.loading[loadingKey] = false;
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

// ==================== 配置导入导出工厂 ====================

/**
 * 创建配置导入导出实例
 * 
 * @param {Function} collectFn - 收集表单数据的函数，返回配置对象
 * @param {Function} fillFn - 填充表单的函数，接收配置对象
 * @param {string} filename - 导出文件名
 * @param {Object} [options={}] - 配置选项
 * @param {Function} [options.onExport] - 导出成功后的回调
 * @param {Function} [options.onImport] - 导入成功后的回调
 * @param {Function} [options.validate] - 导入前的验证函数，返回 {valid: boolean, error?: string}
 * @returns {ConfigIOInstance} 导入导出实例
 * 
 * @example
 * // 创建配置导入导出实例
 * const configIO = createConfigIO(
 *     () => collectFormData(),
 *     (config) => fillForm(config),
 *     'settings-config.json',
 *     {
 *         onExport: () => ActivityLog.add('配置已导出'),
 *         onImport: () => ActivityLog.add('配置已导入')
 *     }
 * );
 * 
 * // 导出配置
 * configIO.export();
 * 
 * // 导入配置
 * configIO.import();
 * 
 * @typedef {Object} ConfigIOInstance
 * @property {function(): void} export - 导出配置到 JSON 文件
 * @property {function(): void} import - 从 JSON 文件导入配置
 * 
 * _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_
 */
function createConfigIO(collectFn, fillFn, filename, options = {}) {
    const { onExport, onImport, validate } = options;
    
    return {
        /**
         * 导出配置到 JSON 文件
         * 
         * 将当前表单数据收集并导出为 JSON 文件下载。
         * 
         * _Requirements: 6.2_
         */
        export() {
            try {
                const config = collectFn();
                const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = filename;
                a.click();
                URL.revokeObjectURL(url);
                
                if (typeof showToast === 'function') {
                    showToast('配置已导出', 'success');
                }
                
                if (onExport) onExport();
            } catch (err) {
                console.warn('ConfigIO.export failed:', err);
                if (typeof showToast === 'function') {
                    showToast('导出失败：' + err.message, 'error');
                }
            }
        },
        
        /**
         * 从 JSON 文件导入配置
         * 
         * 打开文件选择对话框，读取 JSON 文件并填充表单。
         * 
         * _Requirements: 6.3, 6.4, 6.5_
         */
        import() {
            const input = document.createElement('input');
            input.type = 'file';
            input.accept = '.json';
            
            input.onchange = async (e) => {
                const file = e.target.files[0];
                if (!file) return;
                
                try {
                    const text = await file.text();
                    const config = JSON.parse(text);
                    
                    // 可选的验证步骤
                    if (validate) {
                        const validation = validate(config);
                        if (!validation.valid) {
                            if (typeof showToast === 'function') {
                                showToast(`导入失败：${validation.error || '配置验证失败'}`, 'error');
                            }
                            return;
                        }
                    }
                    
                    fillFn(config);
                    
                    if (typeof showToast === 'function') {
                        showToast('配置已导入，请检查后保存', 'success');
                    }
                    
                    if (onImport) onImport();
                } catch (err) {
                    console.warn('ConfigIO.import failed:', err);
                    if (typeof showToast === 'function') {
                        showToast('导入失败：文件格式错误', 'error');
                    }
                }
            };
            
            input.click();
        }
    };
}

// ==================== 导出到全局作用域 ====================

// 表单辅助函数
window.setInputValue = setInputValue;
window.getInputValue = getInputValue;
window.setCheckbox = setCheckbox;
window.getCheckbox = getCheckbox;
window.getNumberValue = getNumberValue;
window.setSelectValue = setSelectValue;

// 操作反馈函数
window.withMutationFeedback = withMutationFeedback;

// 配置导入导出工厂
window.createConfigIO = createConfigIO;
