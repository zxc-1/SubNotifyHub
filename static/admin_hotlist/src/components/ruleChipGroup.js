// components/ruleChipGroup.js —— 把规则字典渲染成 chip-group (订阅卡 / 摘要展示)
// 编辑态由 mysubs/editRulesModal.js 提供 select/tag-select 表单
import { escapeHtml } from '../utils/escape.js';
import { normalizeRules, summarizeRules } from '../utils/rules.js';

/**
 * 把规则字典渲染成只读 chip 列表
 * @param {Object} rules - auto_rules 对象
 * @param {Object} [opts]
 * @param {boolean} [opts.inheritedFallback=true] - 空规则时显示"继承默认"
 * @param {string}  [opts.inheritedAction]  - "继承默认" chip 上的 data-action 值
 * @returns {string} HTML
 */
export function renderRuleChips(rules, opts = {}) {
    const { inheritedFallback = true, inheritedAction = 'goto-defaults' } = opts;
    const norm = normalizeRules(rules);
    const tags = summarizeRules(norm);
    if (!tags.length) {
        if (!inheritedFallback) return '';
        return `<div class="sub-card-rules"><span class="rule-chip inherited" role="button" tabindex="0" data-action="${escapeHtml(inheritedAction)}">继承默认 →</span></div>`;
    }
    return `<div class="sub-card-rules">${tags.map(t => `<span class="rule-chip">${escapeHtml(t)}</span>`).join('')}</div>`;
}

/**
 * 简化版: 直接返回 chip 列表 HTML 字符串数组 (供其它组件嵌入使用)
 */
export function renderRuleChipList(rules) {
    const norm = normalizeRules(rules);
    const tags = summarizeRules(norm);
    return tags.map(t => `<span class="rule-chip">${escapeHtml(t)}</span>`);
}
