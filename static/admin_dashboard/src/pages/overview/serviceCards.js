import { fetchServices, refreshServices } from '../../api/services.js';
import { state } from '../../store/state.js';

const SERVICE_KEYS = [
    ['Emby', 'emby'],
    ['TG Bot', 'telegram'],
    ['115云盘', 'cloud115'],
    ['MediaHelp', 'mediahelp'],
];

function updateCard(card, payload) {
    if (!card || !payload) return;
    card.classList.remove('online', 'offline', 'warning');
    card.classList.add(payload.status === 'online' ? 'online' : payload.status === 'offline' ? 'offline' : 'warning');
    const statusEl = card.querySelector('.service-poster-status');
    if (statusEl) statusEl.textContent = payload.detail || payload.mode || payload.status || '未知';
    const detailBits = [];
    if (payload.detail) detailBits.push(payload.detail);
    if (payload.mode) detailBits.push(payload.mode);
    if (payload.latency_ms) detailBits.push(`${payload.latency_ms}ms`);
    if (payload.error) detailBits.push(`error=${payload.error}`);
    card.title = detailBits.join(' · ');
}

function render(payload) {
    state.services = payload || null;
    const cards = Array.from(document.querySelectorAll('.service-poster'));
    SERVICE_KEYS.forEach(([label, key]) => {
        const card = cards.find((node) => node.querySelector('.service-poster-name')?.textContent?.trim() === label);
        updateCard(card, payload?.[key]);
    });
}

async function hardRefresh() {
    const result = await refreshServices();
    render(result?.data || result || null);
    return result;
}

export async function init() {
    const btn = document.getElementById('btnRefreshServices');
    if (btn && !btn.dataset.bound) {
        btn.dataset.bound = 'true';
        btn.addEventListener('click', async () => {
            btn.disabled = true;
            btn.classList.add('spin');
            try {
                await hardRefresh();
            } finally {
                btn.classList.remove('spin');
                btn.disabled = false;
            }
        });
    }
    return refresh();
}

export async function refresh(opts = {}) {
    const result = await fetchServices(opts);
    render(result?.data || null);
    return result;
}
