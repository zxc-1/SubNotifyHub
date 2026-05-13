import { fetchPosters } from '../api/recent.js';
import { state } from '../store/state.js';

const POSTER_WALL_SNAPSHOT_KEY = 'snh_poster_wall_snapshot_v1';
const DEFAULT_POSTERS = [
    'https://image.tmdb.org/t/p/w342/8b8R8l88Qje9dn9OE8PY05Nxl1X.jpg',
    'https://image.tmdb.org/t/p/w342/qhb1qOilapbapxWQn9jtRCMwXJF.jpg',
    'https://image.tmdb.org/t/p/w342/mBaXZ95R2OxueZhvQbcEWy2DqyO.jpg',
    'https://image.tmdb.org/t/p/w342/vZloFAK7NmvMGKE7VkF5UHaz0I.jpg',
    'https://image.tmdb.org/t/p/w342/ncKCQVXgk4BcQV6XbvesgZ2zLvZ.jpg',
    'https://image.tmdb.org/t/p/w342/lkgNfnbLRGweoEJbKeTsIhSRo4E.jpg',
    'https://image.tmdb.org/t/p/w342/cSf0pdLiLOFvaJRgVTgkXGHKWaA.jpg',
    'https://image.tmdb.org/t/p/w342/zb0j31D0bYCu2uLZbBG1C3sQi5f.jpg',
    'https://image.tmdb.org/t/p/w342/A4j8S6moJS2zNtRR8oWF08gRnL5.jpg',
    'https://image.tmdb.org/t/p/w342/t6HIqrRAclMCA60NsSmeqe9RmNV.jpg',
    'https://image.tmdb.org/t/p/w342/gPbM0MK8CP8A174rmUwGsADNYKD.jpg',
    'https://image.tmdb.org/t/p/w342/vpnVM9B6NMmQpWeZvzLvDESb2QY.jpg',
];
let shuffleTimer = null;
let resizeTimer = null;

function uniquePosterUrls(urls) {
    const out = [];
    const seen = new Set();
    (urls || []).forEach((raw) => {
        const normalized = String(raw || '').trim();
        if (!normalized || seen.has(normalized)) return;
        seen.add(normalized);
        out.push(normalized);
    });
    return out;
}

function readSnapshot() {
    try {
        const raw = localStorage.getItem(POSTER_WALL_SNAPSHOT_KEY);
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return uniquePosterUrls(parsed.items || []);
    } catch {
        return [];
    }
}

function saveSnapshot(posters) {
    try {
        localStorage.setItem(POSTER_WALL_SNAPSHOT_KEY, JSON.stringify({ items: uniquePosterUrls(posters).slice(0, 60), timestamp: Date.now() }));
    } catch (error) {
        console.warn('save poster snapshot failed:', error);
    }
}

function getPosterWall() {
    return document.getElementById('posterWall');
}

function collectDomUrls() {
    const wall = getPosterWall();
    return wall ? uniquePosterUrls(Array.from(wall.querySelectorAll('img')).map((img) => img.getAttribute('src') || img.src)) : [];
}

function getColumns() {
    const width = window.innerWidth || document.documentElement.clientWidth || 1200;
    if (width <= 480) return 3;
    if (width <= 768) return 4;
    if (width <= 1200) return 6;
    return 8;
}

function targetCount() {
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight || 900;
    const rows = Math.ceil(viewportHeight / 220) + 2;
    return Math.max(getColumns() * rows, 24);
}

function expandPosterPool(posters, count = 24) {
    const target = Math.max(0, Number(count) || 24);
    const result = [];
    const seen = new Set();
    [...uniquePosterUrls(posters), ...DEFAULT_POSTERS].forEach((url) => {
        if (!url || seen.has(url) || result.length >= target) return;
        seen.add(url);
        result.push(url);
    });
    while (result.length < target) {
        result.push(result[result.length % Math.max(result.length, 1)] || DEFAULT_POSTERS[result.length % DEFAULT_POSTERS.length]);
    }
    return result.slice(0, target);
}

function ensureSlots(count) {
    const wall = getPosterWall();
    if (!wall) return [];
    const existing = Array.from(wall.querySelectorAll('img'));
    if (existing.length < count) {
        const frag = document.createDocumentFragment();
        for (let i = existing.length; i < count; i += 1) {
            const img = document.createElement('img');
            img.alt = '';
            img.loading = 'lazy';
            img.decoding = 'async';
            img.referrerPolicy = 'no-referrer';
            frag.appendChild(img);
        }
        wall.appendChild(frag);
    } else if (existing.length > count) {
        existing.slice(count).forEach((img) => img.remove());
    }
    return Array.from(wall.querySelectorAll('img'));
}

function render(posters) {
    const wall = getPosterWall();
    if (!wall) return [];
    const urls = expandPosterPool(posters, targetCount());
    const slots = ensureSlots(urls.length);
    slots.forEach((img, index) => {
        const nextSrc = urls[index];
        if (nextSrc && img.src !== nextSrc) img.src = nextSrc;
    });
    state.posters = urls;
    return urls;
}

function shufflePoster() {
    const wall = getPosterWall();
    if (!wall || !state.posters.length) return;
    const images = Array.from(wall.querySelectorAll('img'));
    if (!images.length) return;
    const target = images[Math.floor(Math.random() * images.length)];
    const next = state.posters[Math.floor(Math.random() * state.posters.length)] || DEFAULT_POSTERS[0];
    target.classList.add('fade-out');
    window.setTimeout(() => {
        target.src = next;
        target.classList.remove('fade-out');
    }, 320);
}

export async function init() {
    const initial = collectDomUrls();
    state.posterSnapshot = initial.length ? initial : readSnapshot();
    render(state.posterSnapshot.length ? state.posterSnapshot : DEFAULT_POSTERS);
    if (shuffleTimer) window.clearInterval(shuffleTimer);
    shuffleTimer = window.setInterval(shufflePoster, 15000);
    window.addEventListener('resize', () => {
        if (resizeTimer) window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(() => render(state.posters.length ? state.posters : DEFAULT_POSTERS), 180);
    }, { passive: true });
    return refresh();
}

export async function refresh(opts = {}) {
    try {
        const result = await fetchPosters(24, opts);
        const urls = uniquePosterUrls((result?.data?.items || []).map((item) => item.poster_url || item.web_cover_url || item.cover_url).filter(Boolean));
        if (urls.length) {
            state.posterSnapshot = urls;
            saveSnapshot(urls);
            render(urls);
        }
        return result;
    } catch (error) {
        console.warn('refresh poster wall failed:', error);
        if (!state.posterSnapshot.length) state.posterSnapshot = readSnapshot();
        render(state.posterSnapshot.length ? state.posterSnapshot : DEFAULT_POSTERS);
        return null;
    }
}
