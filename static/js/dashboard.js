document.addEventListener('click', (event) => {
    const btn = document.getElementById('userBtn');
    const menu = document.getElementById('userDropdown');
    const wrap = document.getElementById('userMenu');
    if (!btn || !menu) return;
    const inside = btn.contains(event.target) || menu.contains(event.target);
    if (btn.contains(event.target)) {
        const willOpen = !(menu.style.display === 'block');
        menu.style.display = willOpen ? 'block' : 'none';
        btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        wrap?.classList.toggle('open', willOpen);
        return;
    }
    if (!inside) {
        menu.style.display = 'none';
        btn.setAttribute('aria-expanded', 'false');
        wrap?.classList.remove('open');
    }
});

const DASHBOARD_QUERY_PAGE_MAP = {
    home: 'home',
    hotlist: 'hotlist',
    config: 'config',
    dedup: 'dedup',
    crawler: 'crawler',
    nsfw: 'crawler',
    logs: 'crawler',
};

const DASHBOARD_PAGE_TO_QUERY_TAB = {
    home: 'home',
    hotlist: 'hotlist',
    config: 'config',
    dedup: 'dedup',
    crawler: 'crawler',
};

function initDashboardNav() {
    document.querySelectorAll('.nav a[data-page]').forEach((link) => {
        link.addEventListener('click', (event) => {
            event.preventDefault();
            const page = link.dataset.page;
            if (!page) return;
            switchPage(page);
            if (window.innerWidth <= 768 && typeof closeMobileNav === 'function') {
                closeMobileNav();
            }
        });
    });
}

function resolveDashboardEntryFromQuery() {
    try {
        const params = new URLSearchParams(window.location.search || '');
        const raw = String(params.get('tab') || params.get('page') || '').trim().toLowerCase();
        if (!raw) return null;
        const page = DASHBOARD_QUERY_PAGE_MAP[raw];
        if (!page) return null;
        if (raw === 'logs') return { page, src: '/admin/crawler?tab=runs', queryTab: raw };
        return { page, queryTab: raw };
    } catch {
        return null;
    }
}

function applyDashboardQueryEntry(entry) {
    if (!entry || !entry.page) return;
    const target = document.getElementById('page-' + entry.page);
    if (entry.src && target?.dataset) target.dataset.src = entry.src;
    document.body.dataset.page = entry.page;
    document.body.dataset.queryTab = entry.queryTab || '';
}

function updateDashboardQuery(pageName, queryTab = '') {
    try {
        const url = new URL(window.location.href);
        url.searchParams.set('page', pageName);
        const resolvedTab = String(queryTab || DASHBOARD_PAGE_TO_QUERY_TAB[pageName] || '').trim();
        if (resolvedTab) url.searchParams.set('tab', resolvedTab);
        else url.searchParams.delete('tab');
        const qs = url.searchParams.toString();
        window.history.replaceState({}, '', qs ? `${url.pathname}?${qs}` : url.pathname);
    } catch {}
}

function setShellSyncStatus(state, text) {
    const pill = document.getElementById('shellSyncPill');
    const dot = document.getElementById('shellSyncDot');
    const label = document.getElementById('shellSyncText');
    if (!pill || !dot || !label) return;
    pill.classList.remove('is-ok', 'is-loading', 'is-warn', 'is-err');
    dot.classList.remove('ok', 'warn', 'err', 'loading');
    if (state === 'loading') {
        pill.classList.add('is-loading');
        dot.classList.add('loading');
        label.textContent = text || '加载中…';
    } else if (state === 'err') {
        pill.classList.add('is-err');
        dot.classList.add('err');
        label.textContent = text || '加载失败';
    } else if (state === 'warn') {
        pill.classList.add('is-warn');
        dot.classList.add('warn');
        label.textContent = text || '注意';
    } else {
        pill.classList.add('is-ok');
        dot.classList.add('ok');
        label.textContent = text || '已同步';
    }
}

function ensureSubpageLoaded(targetPage) {
    if (!targetPage || targetPage.querySelector('iframe.page-iframe')) return;
    targetPage.querySelector('.iframe-loading')?.remove();
    targetPage.querySelector('.iframe-error')?.remove();

    const loader = document.createElement('div');
    loader.className = 'iframe-loading';
    loader.innerHTML = `
        <div class="iframe-loading-inner">
            <div class="skeleton skeleton-card"></div>
            <div class="skeleton skeleton-text"></div>
            <div class="skeleton skeleton-text short"></div>
        </div>
    `;
    targetPage.appendChild(loader);
    setShellSyncStatus('loading', '加载中…');

    const iframe = document.createElement('iframe');
    iframe.src = targetPage.dataset.src;
    iframe.className = 'page-iframe is-loading';

    let done = false;
    const finish = (ok) => {
        if (done) return;
        done = true;
        if (ok) {
            loader.remove();
            iframe.classList.remove('is-loading');
            iframe.classList.add('is-loaded');
            try {
                if (window.ThemeManager?.syncToIframes) {
                    window.ThemeManager.syncToIframes(document.documentElement.dataset.theme);
                }
                if (window.ThemeManager?.syncAccentToIframes) {
                    window.ThemeManager.syncAccentToIframes(window.ThemeManager.getAccentIndex());
                }
            } catch {}
            try {
                const doc = iframe.contentDocument;
                if (doc?.documentElement) doc.documentElement.dataset.embedded = '1';
            } catch {}
            setShellSyncStatus('ok', '已同步');
            return;
        }
        iframe.remove();
        loader.remove();
        const errorBox = document.createElement('div');
        errorBox.className = 'iframe-error';
        errorBox.innerHTML = `
            <div class="iframe-error-inner">
                <div class="iframe-error-title">页面加载失败</div>
                <div class="iframe-error-desc">请检查网络或稍后重试</div>
                <button type="button" class="btn-save iframe-retry-btn">重试</button>
            </div>
        `;
        targetPage.appendChild(errorBox);
        setShellSyncStatus('err', '加载失败');
        errorBox.querySelector('.iframe-retry-btn')?.addEventListener('click', () => {
            errorBox.remove();
            targetPage.querySelector('iframe.page-iframe')?.remove();
            ensureSubpageLoaded(targetPage);
        });
    };

    const timer = window.setTimeout(() => finish(false), 15000);
    iframe.addEventListener('load', () => { window.clearTimeout(timer); finish(true); });
    iframe.addEventListener('error', () => { window.clearTimeout(timer); finish(false); });
    targetPage.appendChild(iframe);
}

function switchPage(pageName, opts = {}) {
    if (!pageName) return;
    document.body.dataset.page = pageName;
    document.querySelectorAll('.nav a[data-page]').forEach((link) => {
        link.classList.toggle('active', link.dataset.page === pageName);
    });
    document.querySelectorAll('.page-content').forEach((page) => {
        page.style.display = 'none';
    });
    const targetPage = document.getElementById('page-' + pageName);
    if (!targetPage) return;
    targetPage.style.display = 'block';
    const hadIframe = !!targetPage.querySelector('iframe.page-iframe');
    if (targetPage.dataset?.src) ensureSubpageLoaded(targetPage);
    if (hadIframe && !targetPage.querySelector('.iframe-error')) {
        setShellSyncStatus('ok', '已同步');
    }
    if (opts.syncUrl !== false) updateDashboardQuery(pageName, opts.queryTab || '');
}

function getActiveIframe() {
    const page = document.body.dataset.page;
    if (!page) return null;
    const container = document.getElementById('page-' + page);
    return container?.querySelector('iframe.page-iframe.is-loaded') || null;
}

function forwardCmdPaletteToIframe() {
    const iframe = getActiveIframe();
    if (!iframe) return false;
    let doc;
    try { doc = iframe.contentDocument; } catch { return false; }
    if (!doc) return false;
    try {
        const evt = new KeyboardEvent('keydown', {
            key: 'k',
            code: 'KeyK',
            metaKey: true,
            ctrlKey: true,
            bubbles: true,
            cancelable: true,
        });
        doc.dispatchEvent(evt);
        return true;
    } catch {
        return false;
    }
}

function initShellCmdForwarding() {
    document.addEventListener('keydown', (e) => {
        if (!(e.metaKey || e.ctrlKey) || !e.key || e.key.toLowerCase() !== 'k') return;
        if (e.repeat) return;
        if (forwardCmdPaletteToIframe()) {
            e.preventDefault();
        }
    });
    const cmdBar = document.getElementById('shellCmdBar');
    cmdBar?.addEventListener('click', (e) => {
        if (forwardCmdPaletteToIframe()) e.preventDefault();
    });
}

function initShellMessageBus() {
    window.addEventListener('message', (e) => {
        const d = e.data;
        if (!d || typeof d !== 'object' || d.source !== 'snh-subpage') return;
        const active = getActiveIframe();
        if (d.kind === 'sync') {
            if (!active || e.source !== active.contentWindow) return;
            const state = ['ok', 'loading', 'warn', 'err'].includes(d.state) ? d.state : 'ok';
            setShellSyncStatus(state, typeof d.text === 'string' ? d.text : undefined);
            return;
        }
        if (d.kind === 'theme' && (d.theme === 'dark' || d.theme === 'light')) {
            window.ThemeManager?.apply?.(d.theme);
            return;
        }
        if (d.kind === 'accent') {
            window.ThemeManager?.applyAccent?.(d.index);
            return;
        }
    });
}

function updateTime() {
    const now = new Date();
    const hours = now.getHours();
    const mins = String(now.getMinutes()).padStart(2, '0');
    const timeEl = document.getElementById('currentTime');
    if (timeEl) timeEl.textContent = `${hours}:${mins}`;
    let greeting = '晚上好';
    if (hours < 6) greeting = '夜深了';
    else if (hours < 12) greeting = '早上好';
    else if (hours < 18) greeting = '下午好';
    const greetingEl = document.getElementById('greeting');
    if (greetingEl) greetingEl.textContent = greeting;
}

document.addEventListener('DOMContentLoaded', () => {
    initDashboardNav();
    initShellCmdForwarding();
    initShellMessageBus();
    applyDashboardQueryEntry(resolveDashboardEntryFromQuery());
    updateTime();
    window.setInterval(updateTime, 1000);
    const page = document.body.dataset.page || document.querySelector('.nav a.active[data-page]')?.dataset?.page || 'home';
    switchPage(page, { syncUrl: true, queryTab: document.body.dataset.queryTab || '' });
});
