// components/theme.js —— 主题切换 (snh_theme localStorage key)
// 与 admin_config / admin_crawler / admin_hotlist 联动
// + accent 强调色同步：'snh_accent'（外壳广播或 storage 同步）

const KEY = 'snh_theme';
const ACCENT_KEY = 'snh_accent';
const root = document.documentElement;

const FALLBACK_PALETTE = [
    { accent: '#e85d04', accent2: '#ffba08' },
    { accent: '#f97316', accent2: '#fb923c' },
    { accent: '#3b82f6', accent2: '#60a5fa' },
    { accent: '#10b981', accent2: '#34d399' },
    { accent: '#06b6d4', accent2: '#22d3ee' },
    { accent: '#8b5cf6', accent2: '#a78bfa' },
];

function getPalette() {
    return (typeof window !== 'undefined' && window.ACCENT_THEMES) || FALLBACK_PALETTE;
}

function normalizeAccent(i) {
    const len = getPalette().length;
    const n = (Number(i) || 0) | 0;
    return ((n % len) + len) % len;
}

function applyAccentLocal(index) {
    const i = normalizeAccent(index);
    const t = getPalette()[i];
    root.style.setProperty('--accent', t.accent);
    root.style.setProperty('--accent2', t.accent2);
    root.style.setProperty('--accent-glow', t.accent + '33');
    root.dataset.accentIndex = String(i);
}

function getSystem() {
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches)
        ? 'light' : 'dark';
}

export function getTheme() {
    return root.getAttribute('data-theme') || 'dark';
}

function setTheme(theme) {
    root.setAttribute('data-theme', theme);
    try { localStorage.setItem(KEY, theme); } catch {}
    document.dispatchEvent(new CustomEvent('themechange', { detail: { theme } }));
}

export function toggleTheme() {
    setTheme(getTheme() === 'dark' ? 'light' : 'dark');
}

export function initTheme() {
    let theme;
    try { theme = localStorage.getItem(KEY); } catch {}
    if (!theme) theme = getSystem();
    setTheme(theme);

    let idx = 0;
    try {
        const parentIdx = window.parent?.document?.documentElement?.dataset?.accentIndex;
        if (parentIdx != null && parentIdx !== '') idx = Number(parentIdx);
        else idx = Number(localStorage.getItem(ACCENT_KEY) || 0);
    } catch {
        try { idx = Number(localStorage.getItem(ACCENT_KEY) || 0); } catch {}
    }
    applyAccentLocal(idx);

    // 跨页同步 (admin_config / admin_crawler / admin_hotlist 主题切换实时反映)
    window.addEventListener('storage', (e) => {
        if (e.key === KEY && e.newValue && e.newValue !== getTheme()) {
            setTheme(e.newValue);
        }
        if (e.key === ACCENT_KEY && e.newValue != null) {
            applyAccentLocal(Number(e.newValue));
        }
    });

    window.addEventListener('message', (event) => {
        const d = event.data;
        if (!d || typeof d !== 'object' || d.source !== 'snh-shell') return;
        if (d.kind === 'theme' && (d.theme === 'dark' || d.theme === 'light')) setTheme(d.theme);
        if (d.kind === 'accent') applyAccentLocal(d.index);
    });

    // 系统主题变化时跟随 (仅当用户没主动覆盖)
    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (e) => {
            try {
                if (!localStorage.getItem(KEY)) setTheme(e.matches ? 'light' : 'dark');
            } catch {}
        });
    }
}
