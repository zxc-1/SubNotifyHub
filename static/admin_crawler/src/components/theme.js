// 主题切换：light / dark + localStorage 持久化 + prefers-color-scheme 跟随
// + accent 强调色同步：'snh_accent'（外壳广播或 storage 同步）
// KEY 统一使用 snh_theme（与外壳 / 其他重构子页一致）；首次访问时迁移旧 ui-theme
const KEY = 'snh_theme';
const LEGACY_KEY = 'ui-theme';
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

function readPersisted() {
    try {
        const cur = localStorage.getItem(KEY);
        if (cur) return cur;
        const legacy = localStorage.getItem(LEGACY_KEY);
        if (legacy) {
            try { localStorage.setItem(KEY, legacy); } catch {}
            return legacy;
        }
    } catch {}
    return null;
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
    let theme = readPersisted();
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

    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (e) => {
            if (!readPersisted()) setTheme(e.matches ? 'light' : 'dark');
        });
    }
}
