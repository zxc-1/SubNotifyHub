/* accent-palette.js —— 6 套强调色调色板（外壳 + 各子页共享）
 * 通过同步 <script> 加载，挂载到 window.ACCENT_THEMES。
 * 被 common.js / dashboard.html anti-FOUC / 各子页 theme.js / 子页 anti-FOUC 共用，
 * 避免硬编码漂移。
 *
 * 配色与 SubNotifyHub 主题视觉一致：暖橙黄基调 + 4 个对比方向。
 */
(function () {
    var palette = [
        { accent: '#e85d04', accent2: '#ffba08', name: '沙漠金' },
        { accent: '#f97316', accent2: '#fb923c', name: '爆炸橙' },
        { accent: '#3b82f6', accent2: '#60a5fa', name: '星空蓝' },
        { accent: '#10b981', accent2: '#34d399', name: '阴郁绿' },
        { accent: '#06b6d4', accent2: '#22d3ee', name: '梦境青' },
        { accent: '#8b5cf6', accent2: '#a78bfa', name: '自由紫' },
    ];

    function normalizeIndex(i) {
        var n = (Number(i) || 0) | 0;
        return ((n % palette.length) + palette.length) % palette.length;
    }

    function applyAccentVars(root, index) {
        var t = palette[normalizeIndex(index)];
        if (!root || !root.style) return;
        root.style.setProperty('--accent', t.accent);
        root.style.setProperty('--accent2', t.accent2);
        root.style.setProperty('--accent-glow', t.accent + '33');
        root.dataset.accentIndex = String(normalizeIndex(index));
    }

    if (typeof window !== 'undefined') {
        window.ACCENT_THEMES = palette;
        window.ACCENT_STORAGE_KEY = 'snh_accent';
        window.applyAccentVars = applyAccentVars;
        window.normalizeAccentIndex = normalizeIndex;
    }
})();
