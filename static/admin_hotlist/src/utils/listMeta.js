// utils/listMeta.js —— 榜单 key→title→icon (兜底, 不写死中文表)
// 后端 douban_hotlist/builtins.py 是单源; 这里仅做"找不到 title 时降级"

const TYPE_HINTS = [
    { re: /^movie_/,  type: '电影', icon: 'film' },
    { re: /^tv_/,     type: '剧集', icon: 'tv' },
    { re: /^show_/,   type: '综艺', icon: 'tv' },
    { re: /^book_/,   type: '图书', icon: 'book' },
    { re: /^subject_/,type: '综合', icon: 'fire' },
];

/**
 * @param {string} key       - 榜单 key
 * @param {Object} [snapshot]- snapshot 字段（含 list_title 时优先）
 * @param {Array}  [builtins]- 后端 builtins[]（含 title 时优先）
 * @returns {string} 标题
 */
export function getListTitle(key, snapshot, builtins) {
    if (!key) return '';
    const fromSnap = snapshot && (snapshot.list_title || snapshot.title);
    if (fromSnap) return String(fromSnap);
    if (Array.isArray(builtins)) {
        const hit = builtins.find(b => b && b.key === key);
        if (hit && hit.title) return String(hit.title);
    }
    return key;
}

/**
 * 推断榜单元信息（图标/类型）
 */
export function inferMeta(key) {
    const k = String(key || '');
    for (const h of TYPE_HINTS) {
        if (h.re.test(k)) return { type: h.type, icon: h.icon };
    }
    return { type: '榜单', icon: 'fire' };
}
