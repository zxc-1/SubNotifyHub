// 主题切换：light / dark + localStorage 持久化 + prefers-color-scheme 跟随
const KEY = 'ui-theme';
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
    // 通知监听者更新图标等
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
    // 系统主题变化时跟随（仅当用户没主动覆盖）
    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (e) => {
            try {
                if (!localStorage.getItem(KEY)) setTheme(e.matches ? 'light' : 'dark');
            } catch {}
        });
    }
}
