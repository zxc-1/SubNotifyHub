// components/theme.js —— 主题切换 (snh_theme localStorage key)
// 与 admin_config / admin_crawler / admin_hotlist 联动
// NSFW 用 ui-theme, 我们这里走 snh_theme (与三页一致)

const KEY = 'snh_theme';
const root = document.documentElement;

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

    // 跨页同步 (admin_config / admin_crawler / admin_hotlist 主题切换实时反映)
    window.addEventListener('storage', (e) => {
        if (e.key === KEY && e.newValue && e.newValue !== getTheme()) {
            setTheme(e.newValue);
        }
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
