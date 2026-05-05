// 主题切换：与 admin_dedup / admin_hotlist 共享 localStorage 键 'snh_theme'
const KEY = 'snh_theme';
const root = document.documentElement;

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
    // 跨页同步：其他页改了主题时刷新本页
    window.addEventListener('storage', (e) => {
        if (e.key === KEY && e.newValue && e.newValue !== getTheme()) {
            setTheme(e.newValue);
        }
    });
    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (e) => {
            try {
                if (!localStorage.getItem(KEY)) setTheme(e.matches ? 'light' : 'dark');
            } catch {}
        });
    }
}
