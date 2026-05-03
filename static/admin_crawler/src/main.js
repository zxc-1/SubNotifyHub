// 应用入口：tab 切换 + 全局快捷键 + 命令面板 + 同步状态 + 滚动反馈
import { $, $$, on } from './utils/dom.js';
import { bindGlobalCloseHandlers, openModal } from './components/modal.js';
import { initTheme, getTheme, toggleTheme } from './components/theme.js';
import { Icons } from './components/icons.js';
import { initCmdPalette, open as openCmd, toggle as toggleCmd } from './components/cmdPalette.js';
import { initSyncStatus, markSynced, markLoading } from './components/syncStatus.js';
import { initRangeSwitches, refreshRangeSwitches } from './components/rangeSwitch.js';
import { toast } from './components/toast.js';
import { state } from './store/state.js';
import * as Posters from './api/posters.js';
import * as Settings from './api/settings.js';
import * as Wall  from './pages/wall.js';
import * as Tasks from './pages/tasks.js';
import { SOURCE_MAP } from './utils/sourceMap.js';

// 把 SOURCE_MAP 注入到海报筛选 popover + 任务表单 chip 容器
// 之前是 hardcoded 的"色花堂/91Porn/JavBus"（其中后两个后端不存在）
function injectSources() {
    // 海报筛选 popover：保留容器内已有的"全部"按钮（data-value=""），追加 SOURCE_MAP
    const posterPopover = document.querySelector('.filter-chip[data-filter="source"] .popover');
    if (posterPopover) {
        const html = SOURCE_MAP
            .map(s => `<button class="popover-item" data-value="${s.id}">${s.label}</button>`)
            .join('');
        // 保留 data-value="" 的"全部"按钮，删除其余
        Array.from(posterPopover.querySelectorAll('.popover-item'))
            .filter(b => (b.dataset.value || '') !== '')
            .forEach(b => b.remove());
        posterPopover.insertAdjacentHTML('beforeend', html);
    }
    // 任务表单 chip 容器：清空后重渲染
    const taskSources = document.querySelector('#taskSources');
    if (taskSources) {
        taskSources.innerHTML = SOURCE_MAP
            .map(s => `<label class="chip-check"><input type="checkbox" value="${s.id}"><span>${s.label}</span></label>`)
            .join('');
    }
}

const PAGES = {
    wall:  '#page-wall',
    tasks: '#page-tasks',
};

function showPage(target) {
    Object.entries(PAGES).forEach(([key, sel]) => {
        const el = $(sel);
        if (!el) return;
        if (key === target) {
            el.style.display = '';
            el.classList.remove('is-leaving');
            void el.offsetWidth;
            el.classList.add('is-entering');
            setTimeout(() => el.classList.remove('is-entering'), 240);
        } else {
            el.classList.add('is-leaving');
            setTimeout(() => {
                if (el.classList.contains('is-leaving')) el.style.display = 'none';
            }, 220);
        }
    });
}

function updateBrandContext(tab) {
    const el = $('#brandContext');
    if (!el) return;
    const next = tab === 'wall' ? 'WALL' : 'TASKS';
    if (el.textContent === next) return;
    el.classList.remove('is-flipping');
    void el.offsetWidth; // 强制重排重启动画
    el.classList.add('is-flipping');
    // 在动画中点（40% ≈ 112ms）切换文字
    setTimeout(() => { el.textContent = next; }, 110);
}

function switchTab(tab) {
    $$('.topnav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
    showPage(tab);
    updateBrandContext(tab);
    if (tab === 'tasks') {
        Tasks.onActivate?.();
        // 任务页从隐藏切到可见，range-switch 此时才有可测量的宽度
        setTimeout(refreshRangeSwitches, 260);
    }
}

function syncThemeIcon() {
    const el = $('#themeIcon');
    if (!el) return;
    el.innerHTML = getTheme() === 'dark' ? Icons.sun : Icons.moon;
}

function fillSettingsForm(data) {
    state.settings = data || null;
    const settings = data || {};
    const defaults = settings.defaults || {};
    const target = defaults.target || '115';
    $$('input[name="settingsTarget"]').forEach((rb) => {
        rb.checked = rb.value === target;
    });
    const browserType = settings.browser_type || 'chromium';
    $$('input[name="settingsBrowserType"]').forEach((rb) => {
        rb.checked = rb.value === browserType;
    });
    if ($('#settingsSavePath')) $('#settingsSavePath').value = defaults.save_path || '';
    if ($('#settingsCd2Url')) $('#settingsCd2Url').value = settings.cd2_url || '';
    if ($('#settingsNotifyEnabled')) $('#settingsNotifyEnabled').checked = settings.notify_enabled !== false;
    if ($('#settingsCookie115')) $('#settingsCookie115').value = '';
}

async function loadSettings() {
    try {
        fillSettingsForm(await Settings.load());
        return true;
    } catch (err) {
        console.error(err);
        toast(`设置加载失败：${err.message}`, 'error');
        return false;
    }
}

function readSettingsPayload() {
    const target = $('input[name="settingsTarget"]:checked')?.value || '115';
    const browserType = $('input[name="settingsBrowserType"]:checked')?.value || 'chromium';
    const settings = state.settings || {};
    const defaults = settings.defaults || {};
    const savePath = $('#settingsSavePath')?.value?.trim() || '';
    const cd2Url = $('#settingsCd2Url')?.value?.trim() || '';
    return {
        target,
        save_path: savePath,
        save_path_115: target === '115' ? savePath : (defaults.save_path_115 || ''),
        save_path_cd2: target === 'cd2' ? savePath : (defaults.save_path_cd2 || ''),
        cd2_url: cd2Url,
        notify_enabled: $('#settingsNotifyEnabled')?.checked !== false,
        browser_type: browserType,
    };
}

function bindSettingsEvents() {
    on($('#btnSaveSettings'), 'click', async () => {
        try {
            fillSettingsForm(await Settings.save(readSettingsPayload()));
            markSynced();
            toast('设置已保存', 'success');
        } catch (err) {
            console.error(err);
            toast(`设置保存失败：${err.message}`, 'error');
        }
    });
    on($('#btnTest115'), 'click', async () => {
        try {
            await Settings.test115($('#settingsCookie115')?.value || '');
            toast('115 连通性测试成功', 'success');
        } catch (err) {
            console.error(err);
            toast(`115 连通性测试失败：${err.message}`, 'error');
        }
    });
    on($('#btnTestCd2'), 'click', async () => {
        try {
            await Settings.testCd2({ base_url: $('#settingsCd2Url')?.value?.trim() || '' });
            toast('CD2 连通性测试成功', 'success');
        } catch (err) {
            console.error(err);
            toast(`CD2 连通性测试失败：${err.message}`, 'error');
        }
    });
    on($('#btnSettings'), 'click', async () => {
        if (await loadSettings()) {
            openModal('settingsModal');
        }
    });
}

// 滚动反馈：阴影加深 + page-header 压缩
function bindScrollFeedback() {
    let ticking = false;
    const onScroll = () => {
        if (ticking) return;
        ticking = true;
        requestAnimationFrame(() => {
            const y = window.scrollY;
            document.body.classList.toggle('scrolled', y > 8);
            document.body.classList.toggle('header-compact', y > 120);
            ticking = false;
        });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
}

// 全局刷新：刷海报 + 任务，更新 sync 状态
async function globalRefresh() {
    markLoading();
    try {
        state.posters = await Posters.refresh();
        Wall.render?.();
        await Tasks.onActivate?.();
        markSynced();
    } catch (err) {
        console.error(err);
    }
}

async function boot() {
    initTheme();
    syncThemeIcon();
    document.addEventListener('themechange', syncThemeIcon);

    // 用 SOURCE_MAP 替换 hardcoded 的来源选项（必须在 Wall/Tasks 绑定前执行）
    injectSources();

    bindGlobalCloseHandlers();
    bindScrollFeedback();

    $$('.topnav-btn').forEach(b => on(b, 'click', () => switchTab(b.dataset.tab)));

    on($('#btnTheme'),    'click', () => toggleTheme());
    bindSettingsEvents();

    // —— 海报墙空态 CTA：跳到任务页并打开新建 modal
    on($('#btnEmptyNewTask'), 'click', () => {
        switchTab('tasks');
        setTimeout(() => $('#btnNewTask')?.click(), 260);
    });

    // 命令面板初始化（注册命令 + 海报取值器）
    initCmdPalette({
        commands: [
            {
                label: '跳转 · 海报墙',
                icon: Icons.image || Icons.circle,
                shortcut: '⌘ 1',
                keywords: ['wall', 'poster', '海报'],
                action: () => switchTab('wall'),
            },
            {
                label: '跳转 · 任务',
                icon: Icons.clock,
                shortcut: '⌘ 2',
                keywords: ['tasks', 'job', '任务'],
                action: () => switchTab('tasks'),
            },
            {
                label: '新建任务',
                icon: Icons.play,
                keywords: ['new', 'create', '新建'],
                action: () => {
                    switchTab('tasks');
                    setTimeout(() => $('#btnNewTask')?.click(), 260);
                },
            },
            {
                label: '刷新数据',
                icon: Icons.checkCircle,
                shortcut: 'R',
                keywords: ['refresh', 'reload', '刷新'],
                action: () => globalRefresh(),
            },
            {
                label: '切换主题',
                icon: getTheme() === 'dark' ? Icons.sun : Icons.moon,
                shortcut: 'T',
                keywords: ['theme', 'light', 'dark', '主题'],
                action: () => toggleTheme(),
            },
            {
                label: '打开设置',
                icon: Icons.alertCircle,
                keywords: ['settings', 'config', '设置'],
                action: async () => {
                    if (await loadSettings()) {
                        openModal('settingsModal');
                    }
                },
            },
        ],
        posters: () => state.posters || [],
    });

    // 同步状态启动
    initSyncStatus({ onClick: globalRefresh });

    // 命令面板事件：跳到海报详情
    document.addEventListener('cmd:open-poster', (e) => {
        switchTab('wall');
        setTimeout(() => Wall.openPosterById?.(e.detail.id), 280);
    });

    // 全局快捷键
    on(document, 'keydown', (e) => {
        if (e.key === 'Escape') return; // modal/cmdPalette 自处理
        const inForm = /INPUT|TEXTAREA/.test(document.activeElement.tagName);

        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
            e.preventDefault();
            toggleCmd();
            return;
        }

        if (inForm) return;

        // / → 聚焦海报墙搜索框（局部搜索，不打开命令面板）
        if (e.key === '/') {
            e.preventDefault();
            switchTab('wall');
            const inp = $('#searchInput');
            if (inp) { inp.focus(); inp.select(); }
            return;
        }
        if (e.key.toLowerCase() === 't' && !e.metaKey && !e.ctrlKey) { toggleTheme(); return; }
        if (e.key.toLowerCase() === 'r' && !e.metaKey && !e.ctrlKey) { globalRefresh(); return; }
        // ⌘+1/2 已被浏览器抢，用 1/2 直跳 tab
        if (e.key === '1') switchTab('wall');
        if (e.key === '2') switchTab('tasks');
    });

    // 初始页隐藏另一页
    $('#page-tasks').style.display = 'none';
    updateBrandContext('wall');

    await Promise.all([Wall.init(), Tasks.init()]);
    initRangeSwitches();
    markSynced(); // 首次加载完成
}

boot();
