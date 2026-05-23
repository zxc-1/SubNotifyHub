// 主题切换：与 admin_dedup / admin_hotlist / 外壳共享 localStorage 键 'snh_theme'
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

export function setTheme(theme) {
    root.setAttribute('data-theme', theme);
    try { localStorage.setItem(KEY, theme); } catch {}
    // 清掉三页共享脚本可能写入的 inline overrides，避免脏色
    ['--bg', '--text', '--muted'].forEach(k => root.style.removeProperty(k));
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

    // 初始 accent：父继承 → localStorage → 0
    let idx = 0;
    try {
        const parentIdx = window.parent?.document?.documentElement?.dataset?.accentIndex;
        if (parentIdx != null && parentIdx !== '') idx = Number(parentIdx);
        else idx = Number(localStorage.getItem(ACCENT_KEY) || 0);
    } catch {
        try { idx = Number(localStorage.getItem(ACCENT_KEY) || 0); } catch {}
    }
    applyAccentLocal(idx);

    // 跨页同步：其他页改了主题/accent 时刷新本页
    window.addEventListener('storage', (e) => {
        if (e.key === KEY && e.newValue && e.newValue !== getTheme()) {
            setTheme(e.newValue);
        }
        if (e.key === ACCENT_KEY && e.newValue != null) {
            applyAccentLocal(Number(e.newValue));
        }
    });

    // 外壳广播（跨域兜底；同源时外壳已通过 dataset/style 直写完成）
    window.addEventListener('message', (event) => {
        const d = event.data;
        if (!d || typeof d !== 'object' || d.source !== 'snh-shell') return;
        if (d.kind === 'theme' && (d.theme === 'dark' || d.theme === 'light')) setTheme(d.theme);
        if (d.kind === 'accent') applyAccentLocal(d.index);
    });

    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (e) => {
            try {
                if (!localStorage.getItem(KEY)) setTheme(e.matches ? 'light' : 'dark');
            } catch {}
        });
    }
}
