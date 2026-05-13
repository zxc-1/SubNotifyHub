const KEY = 'snh_theme';
const root = document.documentElement;

export const ACCENT_THEMES = [
    { accent: '#e85d04', accent2: '#ffba08', name: '沙漠金' },
    { accent: '#f97316', accent2: '#fb923c', name: '爆炸橙' },
    { accent: '#3b82f6', accent2: '#60a5fa', name: '星空蓝' },
    { accent: '#10b981', accent2: '#34d399', name: '阴郁绿' },
    { accent: '#06b6d4', accent2: '#22d3ee', name: '梦境青' },
    { accent: '#8b5cf6', accent2: '#a78bfa', name: '自由紫' },
];

let accentTimer = null;
let accentIndex = 0;

function dispatchThemeChange(theme) {
    document.dispatchEvent(new CustomEvent('themechange', { detail: { theme } }));
}

function applyTheme(theme, { syncParent = false } = {}) {
    root.setAttribute('data-theme', theme);
    try { localStorage.setItem(KEY, theme); } catch {}
    if (syncParent) {
        try {
            if (window.parent && window.parent !== window && window.parent.ThemeManager?.apply) {
                window.parent.ThemeManager.apply(theme);
            }
        } catch {}
    }
    dispatchThemeChange(theme);
}

function applyAccent(index) {
    accentIndex = ((Number(index) || 0) + ACCENT_THEMES.length) % ACCENT_THEMES.length;
    const theme = ACCENT_THEMES[accentIndex];
    root.style.setProperty('--accent', theme.accent);
    root.style.setProperty('--accent2', theme.accent2);
    root.style.setProperty('--accent-glow', `${theme.accent}33`);
    document.dispatchEvent(new CustomEvent('accentchange', { detail: { ...theme, index: accentIndex } }));
    return theme;
}

export function getTheme() {
    return root.getAttribute('data-theme') || 'dark';
}

export function toggleTheme() {
    applyTheme(getTheme() === 'dark' ? 'light' : 'dark', { syncParent: true });
}

export function initTheme() {
    let theme = root.getAttribute('data-theme') || 'dark';
    try {
        theme = localStorage.getItem(KEY) || theme;
    } catch {}
    try {
        const parentTheme = window.parent?.document?.documentElement?.dataset?.theme;
        if (parentTheme) theme = parentTheme;
    } catch {}
    applyTheme(theme);
    applyAccent(accentIndex);
    window.addEventListener('storage', (event) => {
        if (event.key === KEY && event.newValue && event.newValue !== getTheme()) {
            applyTheme(event.newValue);
        }
    });
}

export function switchAccent(index) {
    return applyAccent(index);
}

export function initAccentCycle(intervalMs = 15000) {
    if (accentTimer) window.clearInterval(accentTimer);
    accentTimer = window.setInterval(() => {
        const next = applyAccent(accentIndex + 1);
        document.dispatchEvent(new CustomEvent('accentcycle', { detail: { ...next, index: accentIndex } }));
    }, intervalMs);
}
