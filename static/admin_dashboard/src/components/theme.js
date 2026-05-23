const KEY = 'snh_theme';
const ACCENT_KEY = 'snh_accent';
const root = document.documentElement;

// 调色板：优先使用全局共享（window.ACCENT_THEMES，由 accent-palette.js 注入），
// 兜底硬编码副本——保证脱离全局脚本时仍可独立运行。
const FALLBACK_PALETTE = [
    { accent: '#e85d04', accent2: '#ffba08', name: '沙漠金' },
    { accent: '#f97316', accent2: '#fb923c', name: '爆炸橙' },
    { accent: '#3b82f6', accent2: '#60a5fa', name: '星空蓝' },
    { accent: '#10b981', accent2: '#34d399', name: '阴郁绿' },
    { accent: '#06b6d4', accent2: '#22d3ee', name: '梦境青' },
    { accent: '#8b5cf6', accent2: '#a78bfa', name: '自由紫' },
];

function getPalette() {
    return (typeof window !== 'undefined' && window.ACCENT_THEMES) || FALLBACK_PALETTE;
}

function normalizeIndex(i) {
    const len = getPalette().length;
    const n = (Number(i) || 0) | 0;
    return ((n % len) + len) % len;
}

let accentTimer = null;
let accentIndex = 0;

function parentShell() {
    try {
        if (window.parent && window.parent !== window) return window.parent;
    } catch {}
    return null;
}

function dispatchThemeChange(theme) {
    document.dispatchEvent(new CustomEvent('themechange', { detail: { theme } }));
}

function postToShell(payload) {
    const p = parentShell();
    if (!p) return false;
    try {
        p.postMessage({ source: 'snh-subpage', ...payload }, '*');
        return true;
    } catch {
        return false;
    }
}

function applyThemeLocal(theme) {
    root.setAttribute('data-theme', theme);
    try { localStorage.setItem(KEY, theme); } catch {}
    dispatchThemeChange(theme);
}

function applyTheme(theme, { syncParent = false } = {}) {
    applyThemeLocal(theme);
    if (syncParent) {
        // 同源优先：直接调用父 ThemeManager（广播效率更高）
        const p = parentShell();
        try {
            if (p?.ThemeManager?.apply) {
                p.ThemeManager.apply(theme);
                return;
            }
        } catch {}
        // 跨域兜底：postMessage 上报
        postToShell({ kind: 'theme', theme });
    }
}

function applyAccentLocal(index) {
    const i = normalizeIndex(index);
    const palette = getPalette();
    const t = palette[i];
    root.style.setProperty('--accent', t.accent);
    root.style.setProperty('--accent2', t.accent2);
    root.style.setProperty('--accent-glow', t.accent + '33');
    root.dataset.accentIndex = String(i);
    accentIndex = i;
    document.dispatchEvent(new CustomEvent('accentchange', { detail: { ...t, index: i } }));
}

function applyAccent(index) {
    const i = normalizeIndex(index);
    // 父代理：优先让外壳 ThemeManager 广播，避免 5 个 iframe 各自漂移
    const p = parentShell();
    try {
        if (p?.ThemeManager?.applyAccent) {
            p.ThemeManager.applyAccent(i);
            accentIndex = i;
            return;
        }
    } catch {}
    // 跨域兜底
    if (postToShell({ kind: 'accent', index: i })) {
        accentIndex = i;
        return;
    }
    // 独立访问态：本地应用 + 持久化
    applyAccentLocal(i);
    try { localStorage.setItem(ACCENT_KEY, String(i)); } catch {}
}

export function getTheme() {
    return root.getAttribute('data-theme') || 'dark';
}

export function toggleTheme() {
    applyTheme(getTheme() === 'dark' ? 'light' : 'dark', { syncParent: true });
}

export function initTheme() {
    let theme = root.getAttribute('data-theme') || 'dark';
    try { theme = localStorage.getItem(KEY) || theme; } catch {}
    try {
        const parentTheme = window.parent?.document?.documentElement?.dataset?.theme;
        if (parentTheme) theme = parentTheme;
    } catch {}
    applyThemeLocal(theme);

    // 初始 accent：优先继承父 → 否则读 localStorage → 否则 0
    let idx = 0;
    try {
        const parentIdx = window.parent?.document?.documentElement?.dataset?.accentIndex;
        if (parentIdx != null && parentIdx !== '') idx = Number(parentIdx);
        else idx = Number(localStorage.getItem(ACCENT_KEY) || 0);
    } catch {
        try { idx = Number(localStorage.getItem(ACCENT_KEY) || 0); } catch {}
    }
    applyAccentLocal(idx);

    window.addEventListener('storage', (event) => {
        if (event.key === KEY && event.newValue && event.newValue !== getTheme()) {
            applyThemeLocal(event.newValue);
        }
        if (event.key === ACCENT_KEY && event.newValue != null) {
            applyAccentLocal(Number(event.newValue));
        }
    });

    // 外壳广播（跨域兜底）
    window.addEventListener('message', (event) => {
        const d = event.data;
        if (!d || typeof d !== 'object' || d.source !== 'snh-shell') return;
        if (d.kind === 'theme' && (d.theme === 'dark' || d.theme === 'light')) applyThemeLocal(d.theme);
        if (d.kind === 'accent') applyAccentLocal(d.index);
    });
}

export function switchAccent(index) {
    applyAccent(index);
    return getPalette()[normalizeIndex(index)];
}

export function initAccentCycle(intervalMs = 15000) {
    if (accentTimer) window.clearInterval(accentTimer);
    accentTimer = window.setInterval(() => {
        const next = (accentIndex + 1) % getPalette().length;
        applyAccent(next);
        const t = getPalette()[next];
        document.dispatchEvent(new CustomEvent('accentcycle', { detail: { ...t, index: next } }));
    }, intervalMs);
}

export const ACCENT_THEMES = getPalette();
