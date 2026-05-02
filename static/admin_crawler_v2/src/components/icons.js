// Lucide 风格单色 SVG 图标集
// 全部 24×24，stroke=currentColor，可用 font-size 控制大小
const w = (path, extra = '') =>
    `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${path}</svg>`;

export const Icons = {
    clock:        w('<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>'),
    arrowUp:      w('<line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/>'),
    arrowDown:    w('<line x1="12" y1="5" x2="12" y2="19"/><polyline points="19 12 12 19 5 12"/>'),
    trendingUp:   w('<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>'),
    trendingDown: w('<polyline points="22 17 13.5 8.5 8.5 13.5 2 7"/><polyline points="16 17 22 17 22 11"/>'),
    check:        w('<polyline points="20 6 9 17 4 12"/>'),
    checkCircle:  w('<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>'),
    alertTri:     w('<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>'),
    alertCircle:  w('<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>'),
    circle:       w('<circle cx="12" cy="12" r="9"/>'),
    minus:        w('<line x1="5" y1="12" x2="19" y2="12"/>'),
    sun:          w('<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>'),
    moon:         w('<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'),
    play:         w('<polygon points="5 3 19 12 5 21 5 3" fill="currentColor"/>'),
};

// 便捷调用：icon('clock') / icon('clock', { cls: 'icon-sm' })
export function icon(name, opts = {}) {
    const { cls = 'icon' } = opts;
    return `<span class="${cls}">${Icons[name] || ''}</span>`;
}
