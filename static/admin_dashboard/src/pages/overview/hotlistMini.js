import { fetchHotlist } from '../../api/hotlist.js';
import { state } from '../../store/state.js';

function render(subscriptions) {
    const root = document.querySelector('.hotlist-mini');
    if (!root) return;
    const items = (subscriptions || []).slice(0, 3);
    state.hotlist = items;
    if (!items.length) {
        root.innerHTML = '<div class="hot-row empty">暂无订阅</div>';
        return;
    }
    root.innerHTML = items.map((sub, index) => `
        <div class="hot-row">
            <span class="hot-num">${index + 1}</span>
            <span>${sub.list_name || sub.list_key || '未命名榜单'}</span>
            <span class="hot-cnt">${Number(sub.item_count || 0)}部</span>
        </div>
    `).join('');
}

export async function init() {
    return refresh();
}

export async function refresh(opts = {}) {
    const result = await fetchHotlist(3, opts);
    render(result?.data?.subscriptions || []);
    return result;
}
