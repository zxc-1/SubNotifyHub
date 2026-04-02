/**
 * 媒体管理页面 - 前端交互逻辑
 * 集成后端 API 调用
 */
(function() {
    'use strict';
    // ========== API 基础配置 ==========
    const API_BASE = '/admin/api/dedup';
    
    const dedupRequest = (endpoint, options = {}) => window.adminApi.dedup.request(endpoint, options, 30000);
    function mustEl(id) {
        const el = document.getElementById(id);
        if (!el) {
            throw new Error(`dedup page missing required element: #${id}`);
        }
        return el;
    }
    // ========== Tab 切换 ==========
    const pageTabs = document.querySelectorAll('.page-tab');
    const tabContents = document.querySelectorAll('.tab-content');
    const tabLoaders = {
        dedup: () => {},
        realtime: () => loadMonitorData(),
        settings: () => loadSettingsData(),
    };
    function syncDedupTabQuery(tab) {
        try {
            const url = new URL(window.location.href);
            url.searchParams.set('page', 'dedup');
            url.searchParams.set('tab', tab);
            history.replaceState(null, '', `${url.pathname}?${url.searchParams.toString()}`);
        } catch (e) {}
    }
    function activateTab(targetTab, opts = {}) {
        pageTabs.forEach(t => t.classList.toggle('active', t.dataset.tab === targetTab));
        tabContents.forEach(content => {
            content.classList.toggle('active', content.id === `tab-${targetTab}`);
        });
        if (!opts.silent) {
            syncDedupTabQuery(targetTab);
        }
        if (tabLoaders[targetTab]) {
            tabLoaders[targetTab]();
        }
    }
    pageTabs.forEach(tab => {
        tab.addEventListener('click', () => {
            const targetTab = tab.dataset.tab;
            activateTab(targetTab);
        });
    });
    let initialTab = 'dedup';
    try {
        const params = new URLSearchParams(window.location.search || '');
        const queryTab = String(params.get('tab') || params.get('page') || '').trim().toLowerCase();
        if (['dedup', 'realtime', 'settings'].includes(queryTab)) {
            initialTab = queryTab;
        }
    } catch (e) {}
    activateTab(initialTab, { silent: true });
    function initDedupActions() {
        document.addEventListener('click', (e) => {
            const actionEl = e.target.closest('[data-action]');
            if (!actionEl) return;
            const action = actionEl.dataset.action;
            switch (action) {
                case 'toggle-dedup-config': e.preventDefault(); window.toggleDedupConfig(); break;
                case 'open-115-dir-picker': e.preventDefault(); window.open115DirPicker(); break;
                case 'clear-115-scope': e.preventDefault(); window.clear115Scope(); break;
                case 'open-emby-lib-picker': e.preventDefault(); window.openEmbyLibPicker(); break;
                case 'clear-emby-lib': e.preventDefault(); window.clearEmbyLib(); break;
                case 'start-scan': e.preventDefault(); window.startScan(); break;
                case 'save-config': e.preventDefault(); window.saveConfig(); break;
                case 'pause-scan': e.preventDefault(); window.pauseScan(); break;
                case 'resume-scan': e.preventDefault(); window.resumeScan(); break;
                case 'cancel-scan': e.preventDefault(); window.cancelScan(); break;
                case 'close-115-dir-picker': e.preventDefault(); window.close115DirPicker(); break;
                case 'dir115-back': e.preventDefault(); window.dir115Back(); break;
                case 'select-115-current-dir': e.preventDefault(); window.select115CurrentDir(); break;
                case 'close-emby-lib-picker': e.preventDefault(); window.closeEmbyLibPicker(); break;
                case 'export-results': e.preventDefault(); window.exportResults(); break;
                case 'clean-all': e.preventDefault(); window.cleanAll(); break;
                case 'update-monitor-config': e.preventDefault(); window.updateMonitorConfig(); break;
                case 'trigger-scheduled-task': e.preventDefault(); window.triggerScheduledTask(actionEl.dataset.task); break;
                case 'save-schedule-config': e.preventDefault(); window.saveScheduleConfig(); break;
                case 'save-notify-config': e.preventDefault(); window.saveNotifyConfig(); break;
                case 'show-add-whitelist-modal': e.preventDefault(); window.showAddWhitelistModal(); break;
                case 'batch-approve-pending': e.preventDefault(); window.batchApprovePending(); break;
                case 'batch-reject-pending': e.preventDefault(); window.batchRejectPending(); break;
            }
        });
    }

    initDedupActions();


    function registerDedupActionHandlers() {
        if (typeof window.registerActionHandlers !== 'function') return;
        window.registerActionHandlers({
            viewGroupDetail: ({ dataset }) => window.viewGroupDetail(dataset.groupId || ''),
            cleanGroup: ({ dataset }) => window.cleanGroup(dataset.groupId || ''),
            loadDuplicateGroups: ({ dataset }) => window.loadDuplicateGroups(Number(dataset.page || 1)),
            cleanFile: ({ dataset }) => window.cleanFile(dataset.fileId || ''),
            addToWhitelist: ({ dataset }) => window.addToWhitelist(dataset.fileId || '', dataset.path || ''),
            setActiveTemplate: ({ dataset }) => window.setActiveTemplate(dataset.templateName || ''),
            deleteTemplate: ({ dataset }) => window.deleteTemplate(dataset.templateName || ''),
            removeFromWhitelist: ({ dataset }) => window.removeFromWhitelist(dataset.itemId || ''),
            loadWhitelist: ({ dataset }) => window.loadWhitelist(Number(dataset.page || 1)),
            addToWhitelistFromModal: () => window.addToWhitelistFromModal(),
            undoOperation: ({ dataset }) => window.undoOperation(dataset.opId || ''),
            viewOperationDetail: ({ dataset }) => window.viewOperationDetail(dataset.opId || ''),
            loadOperationLogs: ({ dataset }) => window.loadOperationLogs(Number(dataset.page || 1)),
            approvePending: ({ dataset }) => window.approvePending(dataset.itemId || ''),
            rejectPending: ({ dataset }) => window.rejectPending(dataset.itemId || ''),
            loadPendingQueue: ({ dataset }) => window.loadPendingQueue(Number(dataset.page || 1)),
        });
    }

    // ========== 扫描目标选择 ==========
    const scanTargets = document.querySelectorAll('.scan-target');
    let selectedTarget = '115';
    // 115 scope (directory tree selection)
    let selected115Cid = null;
    // Emby scope (library selection)
    let selectedEmbyLibName = null;
    let dir115Stack = []; // [{cid,name}]
    let dir115CurrentCid = 0;
    let dir115Mode = 'downpath'; // downpath | browse
    function update115ScopeUI() {
        const btnBrowse = document.getElementById('btnBrowse115');
        const btnClear = document.getElementById('btnClearScope');
        const input = document.getElementById('pathFilter');
        const is115 = String(selectedTarget) === '115';
        const isEmby = String(selectedTarget) === 'emby';
        if (btnBrowse) btnBrowse.style.display = is115 ? 'inline-flex' : 'none';
        if (btnClear) btnClear.style.display = (is115 && selected115Cid !== null) ? 'inline-flex' : 'none';
        // Emby library buttons & hint
        const btnBrowseEmby = document.getElementById('btnBrowseEmby');
        const btnClearEmby = document.getElementById('btnClearEmbyLib');
        const embyHint = document.getElementById('embyLibHint');
        const embyName = document.getElementById('embyLibName');
        if (btnBrowseEmby) btnBrowseEmby.style.display = isEmby ? 'inline-flex' : 'none';
        if (btnClearEmby) btnClearEmby.style.display = (isEmby && selectedEmbyLibName) ? 'inline-flex' : 'none';
        if (embyHint) embyHint.style.display = (isEmby && selectedEmbyLibName) ? 'block' : 'none';
        if (embyName) embyName.textContent = selectedEmbyLibName || '--';
        if (!is115) {
            // If user switches away from 115, keep state but do not bind input.
            return;
        }
        // When user edits input manually, clear cid selection
        if (input && !input._snhBound) {
            input.addEventListener('input', () => {
                // If they type, treat as keyword filter, not cid scope
                if (selected115Cid !== null) {
                    selected115Cid = null;
                    update115ScopeUI();
                }
            });
            input._snhBound = true;
        }
    }
    scanTargets.forEach(target => {
        target.addEventListener('click', () => {
            scanTargets.forEach(t => t.classList.remove('active'));
            target.classList.add('active');
            selectedTarget = target.dataset.target;
            update115ScopeUI();
        });
    });
    // initialize
    update115ScopeUI();
    // ========== 配置面板切换 ==========
    window.toggleDedupConfig = function() {
        const panel = document.getElementById('dedupConfig');
        if (panel.style.display === 'none') {
            panel.style.display = 'block';
            loadConfig();
        } else {
            panel.style.display = 'none';
        }
    };
    // ========== 扫描功能 ==========
    let isScanning = false;
    let currentTaskId = null;
    let sseSource = null;
    const LS_SCAN_TASK_KEY = 'snh_dedup_scan_task_id';
    function saveScanTaskId(taskId) {
        try {
            if (taskId) localStorage.setItem(LS_SCAN_TASK_KEY, String(taskId));
        } catch (e) {}
    }
    function clearScanTaskId() {
        try {
            localStorage.removeItem(LS_SCAN_TASK_KEY);
        } catch (e) {}
    }
    function setScanButtons(status) {
        const btnPause = document.getElementById('btnPause');
        const btnResume = document.getElementById('btnResume');
        const btnCancel = document.getElementById('btnCancel');
        if (!btnPause || !btnResume || !btnCancel) return;
        // default all hidden
        btnPause.style.display = 'none';
        btnResume.style.display = 'none';
        btnCancel.style.display = 'none';
        if (!status) return;
        const s = String(status).toLowerCase();
        if (s === 'running' || s === 'pending') {
            btnPause.style.display = 'inline-flex';
            btnCancel.style.display = 'inline-flex';
        } else if (s === 'paused') {
            btnResume.style.display = 'inline-flex';
            btnCancel.style.display = 'inline-flex';
        }
    }
    async function restoreScanState() {
        // 1) Prefer localStorage task id (same browser back/forward)
        let taskId = null;
        try {
            taskId = localStorage.getItem(LS_SCAN_TASK_KEY);
        } catch (e) {
            taskId = null;
        }
        // 2) If none, ask backend for latest active task (跨刷新/多标签页更稳)
        if (!taskId) {
            try {
                const active = await dedupRequest('/scan/active');
                if (active && active.has_active && active.task_id) {
                    taskId = active.task_id;
                    saveScanTaskId(taskId);
                }
            } catch (e) {
                // ignore
            }
        }
        if (!taskId) return;
        try {
            const status = await dedupRequest(`/scan/${taskId}`);
            if (!status || !status.status) {
                clearScanTaskId();
                return;
            }
            if (status.status === 'running' || status.status === 'pending' || status.status === 'paused') {
                // 恢复进度 UI
                isScanning = true;
                currentTaskId = taskId;
                const progressCard = document.getElementById('scanProgress');
                const progressBar = document.getElementById('progressBar');
                const progressCount = document.getElementById('progressCount');
                const progressStatus = document.getElementById('progressStatus');
                const emptyState = document.getElementById('emptyState');
                if (progressCard) progressCard.style.display = 'block';
                if (emptyState) emptyState.style.display = 'none';
                if (progressBar) progressBar.style.width = `${status.progress || 0}%`;
                if (progressCount) progressCount.textContent = `${status.scanned_count || 0} / ${status.total_count || '--'}`;
                if (progressStatus) progressStatus.textContent = status.current_path ? `正在扫描 ${status.current_path} ...` : (status.status === 'paused' ? '已暂停' : '正在扫描...');
                // 根据状态显示 暂停/继续/取消
                setScanButtons(status.status);
                // 重新连接 SSE（断了就轮询）
                connectSSE(taskId);
            } else {
                // 已结束：清理状态
                clearScanTaskId();
            }
        } catch (e) {
            // 取状态失败：不影响页面使用
        }
    }
    // 页面加载完成后尝试恢复扫描状态
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', restoreScanState);
    } else {
        restoreScanState();
    }
    // ========== 115 目录树选择器 ==========
    let dir115Paging = { offset: 0, limit: 200, total: null };
    function breadcrumb115Text() {
        if (dir115Mode === 'downpath') return '/下载路径';
        if (!dir115Stack || dir115Stack.length === 0) return '/下载路径';
        return '/' + dir115Stack.map(x => x.name).join('/');
    }
    
    async function load115Downpaths() {
        const listEl = document.getElementById('dir115List');
        if (listEl) listEl.innerHTML = '<div class="dir-loading" id="dir115Loading">加载中...</div>';
        dir115Mode = 'downpath';
        dir115Stack = [];
        dir115CurrentCid = 0;
        update115DirBreadcrumb();
        update115DirBackBtn();
        let data;
        try {
            data = await dedupRequest(`/sources/115/downpaths`);
        } catch (e) {
            const msg = (e && e.message) ? e.message : '加载失败';
            if (listEl) listEl.innerHTML = `<div class="dir-empty">加载失败：${escapeHtml(msg)}</div>`;
            return;
        }
        const folders = Array.isArray(data.folders) ? data.folders : [];
        render115DownpathList(folders);
    }
    function render115DownpathList(folders) {
        const listEl = document.getElementById('dir115List');
        if (!listEl) return;
        listEl.innerHTML = '';
        if (!folders || folders.length === 0) {
            listEl.innerHTML = '<div class="dir-loading">未获取到下载路径（请先在 115 客户端设置“离线下载保存目录”）</div>';
            return;
        }
        folders.forEach(f => {
            const cid = f.cid;
            const name = f.name || '(未命名)';
            const item = document.createElement('div');
            item.className = 'dir-item';
            item.innerHTML = `
                <div class="dir-item-name">
                    <svg class="dir-item-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h5l2 2h9a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/></svg>
                    <span>${escapeHtml(name)}</span>
                </div>
                <div class="dir-item-caret">›</div>
            `;
            item.addEventListener('click', () => {
                if (cid === null || cid === undefined) return;
                // 进入该下载路径后再浏览子目录（避免从 cid=0 开始触发 115 “开小差”）
                dir115Mode = 'browse';
                dir115Stack = [{ cid: Number(cid), name: String(name) }];
                load115Dir(Number(cid), 0);
            });
            listEl.appendChild(item);
        });
    }
async function load115Dir(cid, offset = 0) {
        const listEl = document.getElementById('dir115List');
        const loadingEl = document.getElementById('dir115Loading');
        if (loadingEl) loadingEl.style.display = 'block';
        if (listEl) listEl.innerHTML = '<div class="dir-loading" id="dir115Loading">加载中...</div>';
        const params = new URLSearchParams({
            cid: String(cid || 0),
            offset: String(offset || 0),
            limit: String(dir115Paging.limit || 200),
        });
        let data;
        try {
            data = await dedupRequest(`/sources/115/folders?${params.toString()}`);
        } catch (e) {
            const msg = (e && e.message) ? e.message : '加载失败';
            if (listEl) listEl.innerHTML = `<div class="dir-empty">加载失败：${escapeHtml(msg)}</div>`;
            return;
        }
        dir115CurrentCid = Number(data.cid || 0);
        dir115Paging.offset = Number(data.offset || 0);
        dir115Paging.limit = Number(data.limit || 200);
        dir115Paging.total = (data.total === null || data.total === undefined) ? null : Number(data.total);
        const folders = Array.isArray(data.folders) ? data.folders : [];
        render115DirList(folders);
        update115DirBreadcrumb();
        update115DirBackBtn();
    }
    function render115DirList(folders) {
        const listEl = document.getElementById('dir115List');
        if (!listEl) return;
        listEl.innerHTML = '';
        if (!folders || folders.length === 0) {
            listEl.innerHTML = '<div class="dir-loading">此目录没有子文件夹</div>';
            return;
        }
        folders.forEach(f => {
            const cid = f.cid;
            const name = f.name || '(未命名)';
            const item = document.createElement('div');
            item.className = 'dir-item';
            item.innerHTML = `
                <div class="dir-item-name">
                    <svg class="dir-item-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h5l2 2h9a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/></svg>
                    <span>${escapeHtml(name)}</span>
                </div>
                <div class="dir-item-caret">›</div>
            `;
            item.addEventListener('click', () => {
                if (cid === null || cid === undefined) return;
                dir115Stack.push({ cid: Number(cid), name: String(name) });
                load115Dir(Number(cid), 0);
            });
            listEl.appendChild(item);
        });
        // NOTE: If a folder has >limit subfolders, we intentionally keep UI simple.
        // Users can type keyword filter instead, or we can add pagination later.
    }
    function update115DirBreadcrumb() {
        const el = document.getElementById('dirBreadcrumb');
        if (el) el.textContent = breadcrumb115Text();
    }
    function update115DirBackBtn() {
        const btn = document.getElementById('btnDirBack');
        if (!btn) return;
        if (dir115Mode === 'downpath') {
            btn.disabled = true;
            return;
        }
        // in browse mode, allow back when stack has at least 1 (go back to downpaths)
        btn.disabled = false;
    }
    // basic HTML escape
    function escapeHtml(str) {
        return String(str)
            .replaceAll('&', '&amp;')
            .replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;')
            .replaceAll('"', '&quot;')
            .replaceAll("'", '&#39;');
    }
    // ========== Emby 媒体库选择 ==========
    function renderEmbyLibList(libs) {
        const listEl = document.getElementById('embyLibList');
        if (!listEl) return;
        listEl.innerHTML = '';
        if (!libs || libs.length === 0) {
            listEl.innerHTML = '<div class="dir-loading">未获取到媒体库（请检查 EMBY_BASE_URL / EMBY_API_KEY）</div>';
            return;
        }
        libs.forEach(lib => {
            const name = lib.name || '(未命名)';
            const item = document.createElement('div');
            item.className = 'dir-item';
            item.innerHTML = `
                <div class="dir-item-name">
                    <svg class="dir-item-icon" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M4 4h16v16H4z"/></svg>
                    <span>${escapeHtml(name)}</span>
                </div>
                <div class="dir-item-caret">✓</div>
            `;
            item.addEventListener('click', () => {
                selectedEmbyLibName = String(name);
                update115ScopeUI();
                closeEmbyLibPicker();
            });
            listEl.appendChild(item);
        });
    }
    window.openEmbyLibPicker = async function() {
        if (String(selectedTarget) !== 'emby') return;
        const modal = document.getElementById('modalEmbyLib');
        if (modal) modal.style.display = 'block';
        const listEl = document.getElementById('embyLibList');
        if (listEl) listEl.innerHTML = '<div class="dir-loading">加载中...</div>';
        try {
            const res = await dedupRequest('/sources/emby/libraries');
            renderEmbyLibList(res.libraries || []);
        } catch (e) {
            if (listEl) listEl.innerHTML = `<div class="dir-loading">加载失败：${escapeHtml(e.message || e)}</div>`;
        }
    };
    window.closeEmbyLibPicker = function() {
        const modal = document.getElementById('modalEmbyLib');
        if (modal) modal.style.display = 'none';
    };
    window.clearEmbyLib = function() {
        selectedEmbyLibName = null;
        update115ScopeUI();
    };
    window.open115DirPicker = function() {
        if (String(selectedTarget) !== '115') return;
        const modal = document.getElementById('modal115Dir');
        if (modal) modal.style.display = 'block';
        // reset to TG-style root (downpaths)
        dir115Stack = [];
        dir115CurrentCid = 0;
        dir115Paging = { offset: 0, limit: 200, total: null };
        load115Downpaths().catch((e) => {
            const listEl = document.getElementById('dir115List');
            if (listEl) listEl.innerHTML = `<div class="dir-loading">加载失败：${escapeHtml(e.message || e)}</div>`;
        });
    };
    window.close115DirPicker = function() {
        const modal = document.getElementById('modal115Dir');
        if (modal) modal.style.display = 'none';
    };
    window.dir115Back = function() {
        // TG-style: top-level is "downpaths"
        if (dir115Mode === 'downpath') return;
        if (!dir115Stack || dir115Stack.length <= 1) {
            load115Downpaths().catch(() => {});
            return;
        }
        dir115Stack.pop();
        const prev = dir115Stack[dir115Stack.length - 1].cid;
        load115Dir(prev, 0).catch(() => {});
    };
    window.select115CurrentDir = function() {
        // selecting root means clear
        if (dir115CurrentCid === 0) {
            selected115Cid = null;
            const input = document.getElementById('pathFilter');
            if (input) input.value = '';
        } else {
            selected115Cid = Number(dir115CurrentCid);
            const input = document.getElementById('pathFilter');
            if (input) input.value = breadcrumb115Text();
        }
        update115ScopeUI();
    };
    window.clear115Scope = function() {
        selected115Cid = null;
        const input = document.getElementById('pathFilter');
        if (input) input.value = '';
        update115ScopeUI();
    };
    window.startScan = async function() {
        if (isScanning) return;
        
        isScanning = true;
        const progressCard = document.getElementById('scanProgress');
        const progressBar = document.getElementById('progressBar');
        const progressCount = document.getElementById('progressCount');
        const progressStatus = document.getElementById('progressStatus');
        const emptyState = document.getElementById('emptyState');
        const resultsList = document.getElementById('resultsList');
        
        // 显示进度条
        progressCard.style.display = 'block';
        emptyState.style.display = 'none';
        progressBar.style.width = '0%';
        progressCount.textContent = '0 / --';
        progressStatus.textContent = '正在启动扫描...';
        setScanButtons('pending');
        
        try {
            // 调用后端 API 启动扫描（用 Query 参数，后端是 FastAPI Query）
            const videoOnly = document.getElementById('videoOnly')?.checked ?? true;
            const recursive = document.getElementById('recursive')?.checked ?? true;
            const pathFilter = (document.getElementById('pathFilter')?.value || '').trim();
            const params = new URLSearchParams({
                target: String(selectedTarget || 'all'),
                video_only: videoOnly ? 'true' : 'false',
                recursive: recursive ? 'true' : 'false',
            });
            // 115 directory selection: prefer cid scope over keyword path filter
            if (String(selectedTarget) === '115' && selected115Cid !== null && selected115Cid !== undefined) {
                params.append('scope_cid', String(selected115Cid));
            }
            // Emby library selection
            if (String(selectedTarget) === 'emby' && selectedEmbyLibName) {
                params.append('emby_library', String(selectedEmbyLibName));
            }
            if (pathFilter) params.append('path_filter', pathFilter);
            const result = await dedupRequest(`/scan/start?${params.toString()}`, {
                method: 'POST',
            });
            
            currentTaskId = result.task_id;
            saveScanTaskId(currentTaskId);
            showToast(`扫描任务已创建: ${currentTaskId}`);
            
            // 使用 SSE 监听进度
            connectSSE(currentTaskId);
            
        } catch (error) {
            console.error('启动扫描失败:', error);
            showToast('启动扫描失败: ' + error.message);
            isScanning = false;
            progressCard.style.display = 'none';
            emptyState.style.display = 'flex';
        }
    };
    
    function connectSSE(taskId) {
        if (sseSource) {
            sseSource.close();
        }
        
        const progressBar = document.getElementById('progressBar');
        const progressCount = document.getElementById('progressCount');
        const progressStatus = document.getElementById('progressStatus');
        const progressCard = document.getElementById('scanProgress');
        const resultsList = document.getElementById('resultsList');
        
        sseSource = new EventSource(`${API_BASE}/scan/${taskId}/sse`);
        
        sseSource.addEventListener('progress', (event) => {
            const data = JSON.parse(event.data);
            const progress = data.progress || 0;
            
            progressBar.style.width = `${progress}%`;
            progressCount.textContent = `${data.scanned_count || 0} / ${data.total_count || '--'}`;
            progressStatus.textContent = data.current_path ? `正在扫描 ${data.current_path} ...` : '正在扫描...';
            setScanButtons('running');
        });
        
        sseSource.addEventListener('complete', (event) => {
            const data = JSON.parse(event.data);
            sseSource.close();
            sseSource = null;
            
            progressCard.style.display = 'none';
            isScanning = false;
            setScanButtons(null);
            clearScanTaskId();
            
            if (data.status === 'completed') {
                resultsList.style.display = 'block';
                updateStats(data.duplicate_groups, data.duplicate_files, formatSize(data.reclaimable_size));
                showToast(`扫描完成，发现 ${data.duplicate_groups} 组重复文件`);
                loadDuplicateGroups();
            } else if (data.status === 'failed') {
                showToast('扫描失败: ' + (data.error_message || '未知错误'));
                document.getElementById('emptyState').style.display = 'flex';
            } else if (data.status === 'cancelled') {
                showToast('扫描已取消');
                document.getElementById('emptyState').style.display = 'flex';
            }
        });
        
        sseSource.addEventListener('error', (event) => {
            const data = JSON.parse(event.data);
            sseSource.close();
            sseSource = null;
            
            progressCard.style.display = 'none';
            isScanning = false;
            setScanButtons(null);
            clearScanTaskId();
            showToast('扫描出错: ' + (data.message || '连接中断'));
            document.getElementById('emptyState').style.display = 'flex';
        });
        
        sseSource.onerror = () => {
            if (sseSource) {
                sseSource.close();
                sseSource = null;
            }
            // 尝试轮询获取状态
            pollScanStatus(taskId);
        };
    }
    
    async function pollScanStatus(taskId) {
        const progressBar = document.getElementById('progressBar');
        const progressCount = document.getElementById('progressCount');
        const progressStatus = document.getElementById('progressStatus');
        const progressCard = document.getElementById('scanProgress');
        const resultsList = document.getElementById('resultsList');
        
        try {
            const status = await dedupRequest(`/scan/${taskId}`);
            
            if (status.status === 'running' || status.status === 'pending' || status.status === 'paused') {
                progressBar.style.width = `${status.progress || 0}%`;
                progressCount.textContent = `${status.scanned_count || 0} / ${status.total_count || '--'}`;
                progressStatus.textContent = status.current_path ? `正在扫描 ${status.current_path} ...` : (status.status === 'paused' ? '已暂停' : '正在扫描...');
                setScanButtons(status.status);
                
                // 继续轮询
                setTimeout(() => pollScanStatus(taskId), 1000);
            } else {
                progressCard.style.display = 'none';
                isScanning = false;
                setScanButtons(null);
                clearScanTaskId();
                
                if (status.status === 'completed') {
                    resultsList.style.display = 'block';
                    updateStats(status.duplicate_groups, status.duplicate_files, formatSize(status.reclaimable_size));
                    showToast(`扫描完成，发现 ${status.duplicate_groups} 组重复文件`);
                    loadDuplicateGroups();
                } else {
                    showToast('扫描结束: ' + status.status);
                    document.getElementById('emptyState').style.display = 'flex';
                }
            }
        } catch (error) {
            console.error('获取扫描状态失败:', error);
            progressCard.style.display = 'none';
            isScanning = false;
            setScanButtons(null);
            clearScanTaskId();
            document.getElementById('emptyState').style.display = 'flex';
        }
    }
    
    window.pauseScan = async function() {
        if (!currentTaskId) return;
        try {
            await dedupRequest(`/scan/${currentTaskId}/pause`, { method: 'POST' });
            showToast('已请求暂停...');
            setScanButtons('paused');
            // SSE 可能会断开，补一个轮询兜底
            pollScanStatus(currentTaskId);
        } catch (error) {
            showToast('暂停失败: ' + error.message);
        }
    };
    window.resumeScan = async function() {
        if (!currentTaskId) return;
        try {
            await dedupRequest(`/scan/${currentTaskId}/resume`, { method: 'POST' });
            showToast('已请求继续...');
            setScanButtons('running');
            connectSSE(currentTaskId);
        } catch (error) {
            showToast('继续失败: ' + error.message);
        }
    };
    window.cancelScan = async function() {
        if (!currentTaskId) return;
        
        try {
            await dedupRequest(`/scan/${currentTaskId}/cancel`, { method: 'POST' });
            showToast('正在取消扫描...');
            setScanButtons(null);
        } catch (error) {
            showToast('取消扫描失败: ' + error.message);
        }
    };
    function updateStats(groups, files, size) {
        document.getElementById('statGroups').textContent = groups;
        document.getElementById('statFiles').textContent = files;
        document.getElementById('statSize').textContent = size;
    }
    
    function formatSize(bytes) {
        if (!bytes || bytes === 0) return '0 B';
        const units = ['B', 'KB', 'MB', 'GB', 'TB'];
        const i = Math.floor(Math.log(bytes) / Math.log(1024));
        return (bytes / Math.pow(1024, i)).toFixed(1) + ' ' + units[i];
    }
    
    // ========== 重复组列表 ==========
    let currentPage = 1;
    let pageSize = 20;
    
    async function loadDuplicateGroups(page = 1) {
        try {
            const params = new URLSearchParams({
                page: page,
                page_size: pageSize,
                sort_by: 'reclaimable_size',
                sort_order: 'desc',
            });
            
            if (currentTaskId) {
                params.append('task_id', currentTaskId);
            }
            
            const result = await dedupRequest(`/groups?${params}`);
            renderDuplicateGroups(result.groups);
            renderPagination(result.page, result.total_pages, result.total_count);
            currentPage = page;
        } catch (error) {
            console.error('加载重复组失败:', error);
            showToast('加载重复组失败: ' + error.message);
        }
    }
    
    function renderDuplicateGroups(groups) {
        const container = mustEl('duplicateGroupsList');
        
        if (!groups || groups.length === 0) {
            container.innerHTML = '<div class="empty-state"><p>暂无重复文件</p></div>';
            return;
        }
        
        container.innerHTML = groups.map(group => `
            <div class="duplicate-group" data-group-id="${group.group_id}">
                <div class="group-header">
                    <div class="group-title">
                        <span class="media-type ${group.media_type}">${group.media_type === 'adult' ? '🔞' : '🎬'}</span>
                        <span class="title">${escapeHtml(group.media_title)}</span>
                        <span class="match-type ${group.match_type}">${getMatchTypeLabel(group.match_type)}</span>
                    </div>
                    <div class="group-stats">
                        <span class="file-count">${group.file_count} 个文件</span>
                        <span class="reclaimable">${formatSize(group.reclaimable_size)}</span>
                    </div>
                </div>
                <div class="group-actions">
                    <button class="btn btn-sm" data-action="viewGroupDetail" data-group-id="${escapeHtml(group.group_id)}">查看详情</button>
                    <button class="btn btn-sm btn-primary" data-action="cleanGroup" data-group-id="${escapeHtml(group.group_id)}">清理</button>
                </div>
            </div>
        `).join('');
    }
    
    function getMatchTypeLabel(matchType) {
        const labels = {
            'sha1': 'SHA1 完全相同',
            'tmdb': 'TMDB ID 匹配',
            'av_id': '番号匹配',
            'similar': '相似度匹配',
        };
        return labels[matchType] || matchType;
    }
    
    function renderPagination(page, totalPages, totalCount) {
        const container = mustEl('pagination');
        
        if (totalPages <= 1) {
            container.innerHTML = '';
            return;
        }
        
        let html = `<span class="page-info">共 ${totalCount} 组</span>`;
        
        if (page > 1) {
            html += `<button class="btn btn-sm" data-action="loadDuplicateGroups" data-page="${page - 1}">上一页</button>`;
        }
        
        html += `<span class="page-current">${page} / ${totalPages}</span>`;
        
        if (page < totalPages) {
            html += `<button class="btn btn-sm" data-action="loadDuplicateGroups" data-page="${page + 1}">下一页</button>`;
        }
        
        container.innerHTML = html;
    }
    
    window.viewGroupDetail = async function(groupId) {
        try {
            const group = await dedupRequest(`/groups/${groupId}`);
            showGroupDetailModal(group);
        } catch (error) {
            showToast('获取详情失败: ' + error.message);
        }
    };
    
    function showGroupDetailModal(group) {
        // 创建模态框显示详情
        const modal = document.createElement('div');
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal-content">
                <div class="modal-header">
                    <h3>${escapeHtml(group.media_title)}</h3>
                    <button class="modal-close" data-action="remove-closest" data-selector=".modal-overlay">×</button>
                </div>
                <div class="modal-body">
                    <div class="group-info">
                        <p><strong>匹配类型:</strong> ${getMatchTypeLabel(group.match_type)}</p>
                        <p><strong>文件数量:</strong> ${group.file_count}</p>
                        <p><strong>总大小:</strong> ${formatSize(group.total_size)}</p>
                        <p><strong>可释放:</strong> ${formatSize(group.reclaimable_size)}</p>
                    </div>
                    <div class="files-list">
                        <h4>文件列表</h4>
                        ${group.files.map(f => `
                            <div class="file-item ${f.is_recommended ? 'recommended' : ''}">
                                <div class="file-info">
                                    <span class="file-name">${escapeHtml(f.name)}</span>
                                    <span class="file-path">${escapeHtml(f.path)}</span>
                                </div>
                                <div class="file-meta">
                                    <span class="resolution">${f.resolution || '--'}</span>
                                    <span class="codec">${f.codec || '--'}</span>
                                    <span class="size">${formatSize(f.size)}</span>
                                    <span class="score">评分: ${f.quality_score?.toFixed(1) || '--'}</span>
                                </div>
                                <div class="file-actions">
                                    ${f.is_recommended ? '<span class="badge recommended">推荐保留</span>' : `
                                        <button class="btn btn-sm" data-action="cleanFile" data-file-id="${escapeHtml(f.file_id)}">清理</button>
                                        <button class="btn btn-sm" data-action="addToWhitelist" data-file-id="${escapeHtml(f.file_id)}" data-path="${escapeHtml(f.path)}">加入白名单</button>
                                    `}
                                </div>
                            </div>
                        `).join('')}
                    </div>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
        modal.addEventListener('click', (e) => {
            if (e.target === modal) modal.remove();
        });
    }
    // ========== 清理功能 ==========
    window.cleanAll = async function() {
        if (!confirm('确定按推荐策略清理所有重复文件吗？\n\n此操作会将重复文件移动到待清理目录。')) {
            return;
        }
        
        showToast('正在处理...');
        
        try {
            // 获取所有非推荐文件的 ID
            const groups = await dedupRequest('/groups');
            const fileIds = [];
            
            for (const group of groups.groups) {
                const detail = await dedupRequest(`/groups/${group.group_id}`);
                for (const file of detail.files) {
                    if (!file.is_recommended) {
                        fileIds.push(file.file_id);
                    }
                }
            }
            
            if (fileIds.length === 0) {
                showToast('没有需要清理的文件');
                return;
            }
            
            const result = await dedupRequest('/clean', {
                method: 'POST',
                body: JSON.stringify({
                    file_ids: fileIds,
                    action: 'move',
                }),
            });
            
            showToast(`已清理 ${result.success_count} 个文件，释放 ${formatSize(result.released_size)} 空间`);
            
            // 刷新列表
            loadDuplicateGroups();
            
        } catch (error) {
            showToast('清理失败: ' + error.message);
        }
    };
    
    window.cleanGroup = async function(groupId) {
        if (!confirm('确定清理此组的非推荐文件吗？')) {
            return;
        }
        
        try {
            const group = await dedupRequest(`/groups/${groupId}`);
            const fileIds = group.files.filter(f => !f.is_recommended).map(f => f.file_id);
            
            if (fileIds.length === 0) {
                showToast('没有需要清理的文件');
                return;
            }
            
            const result = await dedupRequest('/clean', {
                method: 'POST',
                body: JSON.stringify({
                    file_ids: fileIds,
                    action: 'move',
                }),
            });
            
            showToast(`已清理 ${result.success_count} 个文件`);
            loadDuplicateGroups(currentPage);
            
        } catch (error) {
            showToast('清理失败: ' + error.message);
        }
    };
    
    window.cleanFile = async function(fileId) {
        if (!confirm('确定清理此文件吗？')) {
            return;
        }
        
        try {
            const result = await dedupRequest('/clean', {
                method: 'POST',
                body: JSON.stringify({
                    file_ids: [fileId],
                    action: 'move',
                }),
            });
            
            showToast(result.success_count > 0 ? '文件已清理' : '清理失败');
            document.querySelector('.modal-overlay')?.remove();
            loadDuplicateGroups(currentPage);
            
        } catch (error) {
            showToast('清理失败: ' + error.message);
        }
    };
    window.exportResults = async function() {
        showToast('正在导出扫描结果...');
        
        try {
            const result = await dedupRequest('/export?format=json');
            
            // 下载 JSON 文件
            const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `dedup_report_${new Date().toISOString().slice(0, 10)}.json`;
            a.click();
            URL.revokeObjectURL(url);
            
            showToast('导出完成');
        } catch (error) {
            showToast('导出失败: ' + error.message);
        }
    };
    // ========== 入库监控 ==========
    async function loadMonitorData() {
        try {
            const config = await dedupRequest('/monitor/config');
            updateMonitorConfigDisplay(config);
            const logs = await dedupRequest('/monitor/logs?limit=50');
            updateMonitorLogsDisplay(logs.logs || []);
        } catch (error) {
            console.error('加载监控数据失败:', error);
        }
    }
    function updateMonitorConfigDisplay(config) {
        mustEl('monitorEnabled').checked = !!config.enabled;
        mustEl('monitorStrategy').value = config.strategy || 'notify';
        mustEl('scoreThreshold').value = Math.round((Number(config.score_threshold) || 0.8) * 10);
    }
    function updateMonitorLogsDisplay(logs) {
        const container = mustEl('monitorLogsList');
        if (!logs || logs.length === 0) {
            container.innerHTML = '<div class="empty-state" style="padding: 40px;"><p>暂无检测记录</p></div>';
            return;
        }
        container.innerHTML = logs.map(log => `
            <div class="record-item ${escapeHtml(log.result || log.action_taken || 'detected')}">
                <div class="record-time">${escapeHtml(new Date(log.timestamp).toLocaleString())}</div>
                <div class="record-file">${escapeHtml(log.file_name || log.file_path || '')}</div>
                <div class="record-action">${escapeHtml(getActionLabel(log.action_taken || log.result))}</div>
                <div class="record-scores">
                    新: ${log.new_score?.toFixed?.(1) ?? '--'} / 旧: ${log.existing_score?.toFixed?.(1) ?? '--'}
                </div>
            </div>
        `).join('');
    }
    function getActionLabel(action) {
        const labels = {
            notify: '已通知',
            merge: '已合并',
            keep_best: '已保留最优',
            pending: '待确认',
            detected: '已检测',
            merged: '已合并',
            kept_new: '保留新版',
            kept_existing: '保留旧版',
            ignored: '已忽略',
        };
        return labels[action] || action || '未知';
    }
    window.updateMonitorConfig = async function() {
        const enabled = mustEl('monitorEnabled').checked;
        const strategy = mustEl('monitorStrategy').value || 'notify';
        const scorePoints = Number(mustEl('scoreThreshold').value || 8);
        try {
            await dedupRequest('/monitor/config', {
                method: 'PUT',
                body: JSON.stringify({ enabled, strategy, score_threshold: scorePoints / 10 }),
            });
            showToast('监控配置已更新');
        } catch (error) {
            showToast('更新失败: ' + error.message);
        }
    };
    // ========== 配置管理 ==========
    async function loadConfig() {
        try {
            const config = await dedupRequest('/config');
            const adultDirsEl = document.getElementById('adultDirs');
            const cleanModeEl = document.getElementById('cleanMode');
            const cleanTargetEl = document.getElementById('cleanTargetDir');
            if (adultDirsEl) adultDirsEl.value = config.adult_dirs?.join('\n') || '';
            if (cleanModeEl) cleanModeEl.value = config.clean_mode || 'move';
            if (cleanTargetEl) cleanTargetEl.value = config.clean_target_dir || '/待清理';
        } catch (error) {
            console.error('加载配置失败:', error);
        }
    }
    window.saveConfig = async function() {
        const rawAdultDirs = document.getElementById('adultDirs')?.value || '';
        const adultDirs = rawAdultDirs
            .split(/[\n,]+/)
            .map(v => v.trim())
            .filter(Boolean);
        const cleanMode = document.getElementById('cleanMode')?.value || 'move';
        const cleanTargetDir = mustEl('cleanTargetDir').value || '/待清理';
        try {
            await dedupRequest('/config', {
                method: 'PUT',
                body: JSON.stringify({
                    adult_dirs: adultDirs,
                    clean_mode: cleanMode,
                    clean_target_dir: cleanTargetDir,
                }),
            });
            showToast('配置已保存');
        } catch (error) {
            showToast('保存失败: ' + error.message);
        }
    };
    // ========== 白名单管理 ========== 
    window.addToWhitelist = async function(fileId, path) {
        try {
            await dedupRequest('/whitelist/file', {
                method: 'POST',
                body: JSON.stringify({ file_id: fileId, path: path }),
            });
            showToast('已添加到白名单');
        } catch (error) {
            showToast('添加失败: ' + error.message);
        }
    };
    
    // ========== 工具函数 ==========
    // escapeHtml 统一复用前面定义，避免同文件重复定义。
    // ========== 统一 Toast 提示 ==========
    // 统一使用 common.js 的 showToast（样式/行为一致）。
    // admin_dedup.html 已先于 dedup.js 引入 common.js。
    const style = document.createElement('style');
    style.textContent = `
        .modal-overlay {
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: rgba(0,0,0,0.5);
            display: flex;
            align-items: center;
            justify-content: center;
            z-index: 9999;
        }
        .modal-content {
            background: var(--bg-card, #1e1e1e);
            border-radius: 12px;
            max-width: 800px;
            max-height: 80vh;
            width: 90%;
            overflow: hidden;
            display: flex;
            flex-direction: column;
        }
        .modal-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 16px 20px;
            border-bottom: 1px solid var(--border-color, #333);
        }
        .modal-header h3 {
            margin: 0;
            font-size: 18px;
        }
        .modal-close {
            background: none;
            border: none;
            font-size: 24px;
            cursor: pointer;
            color: var(--text-secondary, #888);
        }
        .modal-body {
            padding: 20px;
            overflow-y: auto;
        }
        .group-info {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 12px;
            margin-bottom: 20px;
        }
        .files-list h4 {
            margin: 0 0 12px 0;
            font-size: 14px;
            color: var(--text-secondary, #888);
        }
        .file-item {
            background: var(--bg-secondary, #252525);
            border-radius: 8px;
            padding: 12px;
            margin-bottom: 8px;
        }
        .file-item.recommended {
            border: 1px solid var(--color-success, #10b981);
        }
        .file-info {
            margin-bottom: 8px;
        }
        .file-name {
            font-weight: 500;
            display: block;
        }
        .file-path {
            font-size: 12px;
            color: var(--text-secondary, #888);
        }
        .file-meta {
            display: flex;
            gap: 12px;
            font-size: 12px;
            color: var(--text-secondary, #888);
            margin-bottom: 8px;
        }
        .file-actions {
            display: flex;
            gap: 8px;
        }
        .badge.recommended {
            background: var(--color-success, #10b981);
            color: white;
            padding: 4px 8px;
            border-radius: 4px;
            font-size: 12px;
        }
        .duplicate-group {
            background: var(--bg-card, #1e1e1e);
            border-radius: 8px;
            padding: 16px;
            margin-bottom: 12px;
        }
        .group-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 12px;
        }
        .group-title {
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .match-type {
            font-size: 12px;
            padding: 2px 6px;
            border-radius: 4px;
            background: var(--bg-secondary, #252525);
        }
        .group-stats {
            display: flex;
            gap: 16px;
            font-size: 14px;
        }
        .reclaimable {
            color: var(--color-warning, #f59e0b);
            font-weight: 500;
        }
    `;
    document.head.appendChild(style);
    // ========== 图表初始化 ==========
    // NOTE: v1.6.1.3 曾残留多余的括号导致脚本语法错误（整页点击无响应）。
    // 如需图表初始化，请在此处补充实现。
    // ========== 设置 Tab 功能 ==========
    
    // 规则模板
    async function loadTemplates() {
        try {
            const result = await dedupRequest('/templates');
            renderTemplates(result.templates, result.active_template);
        } catch (error) {
            console.error('加载规则模板失败:', error);
        }
    }
    
    function renderTemplates(templates, activeTemplate) {
        const container = document.getElementById('templatesGrid');
        if (!container) return;
        
        container.innerHTML = templates.map(t => `
            <div class="template-card ${t.name === activeTemplate ? 'active' : ''}" data-template="${t.name}">
                <div class="template-header">
                    <span class="template-name">${escapeHtml(t.display_name)}</span>
                    ${t.is_builtin ? '<span class="badge builtin">内置</span>' : ''}
                </div>
                <p class="template-desc">${escapeHtml(t.description)}</p>
                <div class="template-actions">
                    ${t.name === activeTemplate ? 
                        '<span class="badge active">当前使用</span>' : 
                        `<button class="btn-sm btn-primary" data-action="setActiveTemplate" data-template-name="${escapeHtml(t.name)}">使用</button>`
                    }
                    ${!t.is_builtin ? `<button class="btn-sm btn-text" data-action="deleteTemplate" data-template-name="${escapeHtml(t.name)}">删除</button>` : ''}
                </div>
            </div>
        `).join('');
    }
    
    window.setActiveTemplate = async function(name) {
        try {
            await dedupRequest('/templates/active', {
                method: 'PUT',
                body: JSON.stringify({ name }),
            });
            showToast('模板已切换');
            loadTemplates();
        } catch (error) {
            showToast('切换失败: ' + error.message);
        }
    };
    
    window.deleteTemplate = async function(name) {
        if (!confirm('确定删除此模板吗？')) return;
        
        try {
            await dedupRequest(`/templates/${name}`, { method: 'DELETE' });
            showToast('模板已删除');
            loadTemplates();
        } catch (error) {
            showToast('删除失败: ' + error.message);
        }
    };
    
    // 定时任务
    async function loadScheduleConfig() {
        try {
            const config = await dedupRequest('/schedule/config');
            document.getElementById('scheduleEnabled').checked = config.enabled;
            document.getElementById('scanCron').value = config.scan_cron || '0 3 * * *';
            document.getElementById('cleanEnabled').checked = config.clean_enabled;
            document.getElementById('cleanCron').value = config.clean_cron || '';
            document.getElementById('useIncremental').checked = config.use_incremental;
            
            // 加载状态
            const status = await dedupRequest('/schedule/status');
            renderScheduleStatus(status);
        } catch (error) {
            console.error('加载定时任务配置失败:', error);
        }
    }
    
    function renderScheduleStatus(status) {
        const container = document.getElementById('scheduleStatus');
        if (!container) return;
        
        container.innerHTML = `
            <div class="status-item">
                <span class="label">运行状态</span>
                <span class="value ${status.running ? 'running' : ''}">${status.running ? '运行中' : '空闲'}</span>
            </div>
            <div class="status-item">
                <span class="label">上次扫描</span>
                <span class="value">${status.last_scan_time ? new Date(status.last_scan_time).toLocaleString() : '--'}</span>
            </div>
            <div class="status-item">
                <span class="label">下次扫描</span>
                <span class="value">${status.next_scan_time ? new Date(status.next_scan_time).toLocaleString() : '--'}</span>
            </div>
        `;
    }
    
    window.saveScheduleConfig = async function() {
        try {
            await dedupRequest('/schedule/config', {
                method: 'PUT',
                body: JSON.stringify({
                    enabled: document.getElementById('scheduleEnabled').checked,
                    scan_cron: document.getElementById('scanCron').value,
                    clean_enabled: document.getElementById('cleanEnabled').checked,
                    clean_cron: document.getElementById('cleanCron').value,
                    use_incremental: document.getElementById('useIncremental').checked,
                }),
            });
            showToast('定时任务配置已保存');
            loadScheduleConfig();
        } catch (error) {
            showToast('保存失败: ' + error.message);
        }
    };
    
    window.triggerScheduledTask = async function(taskType) {
        try {
            const result = await dedupRequest('/schedule/trigger', {
                method: 'POST',
                body: JSON.stringify({ task_type: taskType }),
            });
            showToast(`已触发 ${taskType} 任务`);
            loadScheduleConfig();
        } catch (error) {
            showToast('触发失败: ' + error.message);
        }
    };
    
    // 通知配置
    async function loadNotifyConfig() {
        try {
            const config = await dedupRequest('/notify/config');
            document.getElementById('notifyEnabled').checked = config.enabled;
            document.getElementById('notifyOnScanComplete').checked = config.on_scan_complete;
            document.getElementById('notifyOnCleanComplete').checked = config.on_clean_complete;
            document.getElementById('notifyOnDuplicateFound').checked = config.on_duplicate_found;
        } catch (error) {
            console.error('加载通知配置失败:', error);
        }
    }
    
    window.saveNotifyConfig = async function() {
        try {
            await dedupRequest('/notify/config', {
                method: 'PUT',
                body: JSON.stringify({
                    enabled: document.getElementById('notifyEnabled').checked,
                    on_scan_complete: document.getElementById('notifyOnScanComplete').checked,
                    on_clean_complete: document.getElementById('notifyOnCleanComplete').checked,
                    on_duplicate_found: document.getElementById('notifyOnDuplicateFound').checked,
                }),
            });
            showToast('通知配置已保存');
        } catch (error) {
            showToast('保存失败: ' + error.message);
        }
    };
    
    // 白名单管理
    let whitelistPage = 1;
    
    async function loadWhitelist(page = 1) {
        try {
            const result = await dedupRequest(`/whitelist?page=${page}&page_size=10`);
            renderWhitelist(result.items);
            renderWhitelistPagination(result.page, result.total_pages);
            whitelistPage = page;
        } catch (error) {
            console.error('加载白名单失败:', error);
        }
    }
    
    function renderWhitelist(items) {
        const container = document.getElementById('whitelistList');
        if (!container) return;
        
        if (!items || items.length === 0) {
            container.innerHTML = '<div class="empty-state"><p>白名单为空</p></div>';
            return;
        }
        
        container.innerHTML = items.map(item => `
            <div class="whitelist-item">
                <div class="item-icon ${item.item_type}">
                    ${item.item_type === 'file' ? 
                        '<svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/></svg>' :
                        '<svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z"/></svg>'
                    }
                </div>
                <div class="item-info">
                    <span class="item-path">${escapeHtml(item.path)}</span>
                    <span class="item-meta">${item.reason || ''} · ${new Date(item.added_at).toLocaleDateString()}</span>
                </div>
                <button class="btn-icon" data-action="removeFromWhitelist" data-item-id="${escapeHtml(item.item_id)}" title="移除">
                    <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M6 18L18 6M6 6l12 12"/></svg>
                </button>
            </div>
        `).join('');
    }
    
    function renderWhitelistPagination(page, totalPages) {
        const container = document.getElementById('whitelistPagination');
        if (!container || totalPages <= 1) {
            if (container) container.innerHTML = '';
            return;
        }
        
        let html = '';
        if (page > 1) html += `<button class="btn-sm" data-action="loadWhitelist" data-page="${page - 1}">上一页</button>`;
        html += `<span>${page} / ${totalPages}</span>`;
        if (page < totalPages) html += `<button class="btn-sm" data-action="loadWhitelist" data-page="${page + 1}">下一页</button>`;
        container.innerHTML = html;
    }
    
    window.showAddWhitelistModal = function() {
        const modal = document.createElement('div');
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal-content" style="max-width: 400px;">
                <div class="modal-header">
                    <h3>添加到白名单</h3>
                    <button class="modal-close" data-action="remove-closest" data-selector=".modal-overlay">×</button>
                </div>
                <div class="modal-body">
                    <div class="form-group">
                        <label>类型</label>
                        <select class="form-select" id="whitelistType">
                            <option value="file">文件</option>
                            <option value="directory">目录</option>
                        </select>
                    </div>
                    <div class="form-group">
                        <label>路径</label>
                        <input type="text" class="form-input" id="whitelistPath" placeholder="/path/to/file">
                    </div>
                    <div class="form-group" id="whitelistFileIdGroup">
                        <label>文件 ID (可选)</label>
                        <input type="text" class="form-input" id="whitelistFileId" placeholder="115 文件 ID">
                    </div>
                    <div class="form-group">
                        <label>备注 (可选)</label>
                        <input type="text" class="form-input" id="whitelistReason" placeholder="添加原因">
                    </div>
                    <div class="form-actions">
                        <button class="btn-secondary" data-action="remove-closest" data-selector=".modal-overlay">取消</button>
                        <button class="btn-primary" data-action="addToWhitelistFromModal">添加</button>
                    </div>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
        
        // 切换类型时显示/隐藏文件 ID 输入框
        document.getElementById('whitelistType').addEventListener('change', (e) => {
            document.getElementById('whitelistFileIdGroup').style.display = 
                e.target.value === 'file' ? 'block' : 'none';
        });
    };
    
    window.addToWhitelistFromModal = async function() {
        const type = document.getElementById('whitelistType').value;
        const path = document.getElementById('whitelistPath').value;
        const fileId = document.getElementById('whitelistFileId')?.value;
        const reason = document.getElementById('whitelistReason').value;
        
        if (!path) {
            showToast('请输入路径');
            return;
        }
        
        try {
            if (type === 'file') {
                await dedupRequest('/whitelist/file', {
                    method: 'POST',
                    body: JSON.stringify({ file_id: fileId || path, path, reason }),
                });
            } else {
                await dedupRequest('/whitelist/directory', {
                    method: 'POST',
                    body: JSON.stringify({ path, reason }),
                });
            }
            showToast('已添加到白名单');
            document.querySelector('.modal-overlay').remove();
            loadWhitelist(whitelistPage);
        } catch (error) {
            showToast('添加失败: ' + error.message);
        }
    };
    
    window.removeFromWhitelist = async function(itemId) {
        if (!confirm('确定从白名单移除吗？')) return;
        
        try {
            await dedupRequest(`/whitelist/${itemId}`, { method: 'DELETE' });
            showToast('已从白名单移除');
            loadWhitelist(whitelistPage);
        } catch (error) {
            showToast('移除失败: ' + error.message);
        }
    };
    
    // 操作日志
    let operationsPage = 1;
    
    async function loadOperationLogs(page = 1) {
        try {
            const result = await dedupRequest(`/operations?page=${page}&page_size=10`);
            renderOperationLogs(result.logs);
            renderOperationsPagination(result.page, result.total_pages);
            operationsPage = page;
        } catch (error) {
            console.error('加载操作日志失败:', error);
        }
    }
    
    function renderOperationLogs(logs) {
        const container = document.getElementById('operationLogs');
        if (!container) return;
        
        if (!logs || logs.length === 0) {
            container.innerHTML = '<div class="empty-state"><p>暂无操作记录</p></div>';
            return;
        }
        
        container.innerHTML = logs.map(log => `
            <div class="operation-item ${log.status}">
                <div class="op-info">
                    <span class="op-type">${getOpTypeLabel(log.op_type)}</span>
                    <span class="op-meta">${log.file_count} 个文件 · ${formatSize(log.total_size)}</span>
                </div>
                <div class="op-time">${new Date(log.created_at).toLocaleString()}</div>
                <div class="op-actions">
                    ${log.can_undo ? `<button class="btn-sm btn-secondary" data-action="undoOperation" data-op-id="${escapeHtml(log.op_id)}">撤销</button>` : ''}
                    <button class="btn-sm" data-action="viewOperationDetail" data-op-id="${escapeHtml(log.op_id)}">详情</button>
                </div>
            </div>
        `).join('');
    }
    
    function getOpTypeLabel(opType) {
        const labels = { 'move': '移动', 'trash': '删除到回收站', 'delete': '永久删除' };
        return labels[opType] || opType;
    }
    
    function renderOperationsPagination(page, totalPages) {
        const container = document.getElementById('operationsPagination');
        if (!container || totalPages <= 1) {
            if (container) container.innerHTML = '';
            return;
        }
        
        let html = '';
        if (page > 1) html += `<button class="btn-sm" data-action="loadOperationLogs" data-page="${page - 1}">上一页</button>`;
        html += `<span>${page} / ${totalPages}</span>`;
        if (page < totalPages) html += `<button class="btn-sm" data-action="loadOperationLogs" data-page="${page + 1}">下一页</button>`;
        container.innerHTML = html;
    }
    
    window.undoOperation = async function(opId) {
        if (!confirm('确定撤销此操作吗？')) return;
        
        try {
            const result = await dedupRequest(`/operations/${opId}/undo`, { method: 'POST' });
            showToast(result.success ? `已恢复 ${result.restored_count} 个文件` : '撤销失败');
            loadOperationLogs(operationsPage);
        } catch (error) {
            showToast('撤销失败: ' + error.message);
        }
    };
    
    window.viewOperationDetail = async function(opId) {
        try {
            const log = await dedupRequest(`/operations/${opId}`);
            
            const modal = document.createElement('div');
            modal.className = 'modal-overlay';
            modal.innerHTML = `
                <div class="modal-content">
                    <div class="modal-header">
                        <h3>操作详情</h3>
                        <button class="modal-close" data-action="remove-closest" data-selector=".modal-overlay">×</button>
                    </div>
                    <div class="modal-body">
                        <div class="op-detail-info">
                            <p><strong>操作类型:</strong> ${getOpTypeLabel(log.op_type)}</p>
                            <p><strong>文件数量:</strong> ${log.file_count}</p>
                            <p><strong>总大小:</strong> ${formatSize(log.total_size)}</p>
                            <p><strong>状态:</strong> ${log.status}</p>
                            <p><strong>时间:</strong> ${new Date(log.created_at).toLocaleString()}</p>
                        </div>
                        <div class="op-files-list">
                            <h4>文件列表</h4>
                            ${log.files.map(f => `
                                <div class="op-file-item">
                                    <span class="file-path">${escapeHtml(f.original_path)}</span>
                                    <span class="file-size">${formatSize(f.size)}</span>
                                    <span class="file-status ${f.status}">${f.status}</span>
                                </div>
                            `).join('')}
                        </div>
                    </div>
                </div>
            `;
            document.body.appendChild(modal);
            modal.addEventListener('click', (e) => { if (e.target === modal) modal.remove(); });
        } catch (error) {
            showToast('获取详情失败: ' + error.message);
        }
    };
    
    // 待确认队列
    let pendingPage = 1;
    let selectedPendingIds = [];
    
    async function loadPendingQueue(page = 1) {
        try {
            const result = await dedupRequest(`/pending?page=${page}&page_size=10`);
            renderPendingQueue(result.items);
            renderPendingPagination(result.page, result.total_pages);
            pendingPage = page;
            selectedPendingIds = [];
        } catch (error) {
            console.error('加载待确认队列失败:', error);
        }
    }
    
    function renderPendingQueue(items) {
        const container = document.getElementById('pendingQueue');
        if (!container) return;
        
        if (!items || items.length === 0) {
            container.innerHTML = '<div class="empty-state"><p>暂无待确认项</p></div>';
            return;
        }
        
        container.innerHTML = items.map(item => `
            <div class="pending-item" data-item-id="${item.item_id}">
                <div class="pending-checkbox">
                    <input type="checkbox" onchange="togglePendingSelection('${item.item_id}', this.checked)">
                </div>
                <div class="pending-info">
                    <div class="pending-new">
                        <span class="label">新文件:</span>
                        <span class="path">${escapeHtml(item.new_file.name)}</span>
                        <span class="score">评分 ${item.new_file.quality_score?.toFixed(1) || '--'}</span>
                    </div>
                    <div class="pending-existing">
                        <span class="label">已有 ${item.existing_files.length} 个版本</span>
                        <span class="match-type">${getMatchTypeLabel(item.match_type)}</span>
                    </div>
                </div>
                <div class="pending-actions">
                    <button class="btn-sm btn-primary" data-action="approvePending" data-item-id="${escapeHtml(item.item_id)}">确认</button>
                    <button class="btn-sm btn-secondary" data-action="rejectPending" data-item-id="${escapeHtml(item.item_id)}">拒绝</button>
                </div>
            </div>
        `).join('');
    }
    
    function renderPendingPagination(page, totalPages) {
        const container = document.getElementById('pendingPagination');
        if (!container || totalPages <= 1) {
            if (container) container.innerHTML = '';
            return;
        }
        
        let html = '';
        if (page > 1) html += `<button class="btn-sm" data-action="loadPendingQueue" data-page="${page - 1}">上一页</button>`;
        html += `<span>${page} / ${totalPages}</span>`;
        if (page < totalPages) html += `<button class="btn-sm" data-action="loadPendingQueue" data-page="${page + 1}">下一页</button>`;
        container.innerHTML = html;
    }
    
    window.togglePendingSelection = function(itemId, checked) {
        if (checked) {
            selectedPendingIds.push(itemId);
        } else {
            selectedPendingIds = selectedPendingIds.filter(id => id !== itemId);
        }
    };
    
    window.approvePending = async function(itemId) {
        try {
            await dedupRequest(`/pending/${itemId}/approve`, {
                method: 'POST',
                body: JSON.stringify({ action: 'keep_new' }),
            });
            showToast('已确认');
            loadPendingQueue(pendingPage);
        } catch (error) {
            showToast('确认失败: ' + error.message);
        }
    };
    
    window.rejectPending = async function(itemId) {
        try {
            await dedupRequest(`/pending/${itemId}/reject`, {
                method: 'POST',
                body: JSON.stringify({ add_to_whitelist: false }),
            });
            showToast('已拒绝');
            loadPendingQueue(pendingPage);
        } catch (error) {
            showToast('拒绝失败: ' + error.message);
        }
    };
    
    window.batchApprovePending = async function() {
        if (selectedPendingIds.length === 0) {
            showToast('请先选择要确认的项');
            return;
        }
        
        try {
            const result = await dedupRequest('/pending/batch/approve', {
                method: 'POST',
                body: JSON.stringify({ item_ids: selectedPendingIds, action: 'keep_new' }),
            });
            showToast(`已确认 ${result.success_count} 项`);
            loadPendingQueue(pendingPage);
        } catch (error) {
            showToast('批量确认失败: ' + error.message);
        }
    };
    
    window.batchRejectPending = async function() {
        if (selectedPendingIds.length === 0) {
            showToast('请先选择要拒绝的项');
            return;
        }
        
        try {
            const result = await dedupRequest('/pending/batch/reject', {
                method: 'POST',
                body: JSON.stringify({ item_ids: selectedPendingIds, add_to_whitelist: false }),
            });
            showToast(`已拒绝 ${result.success_count} 项`);
            loadPendingQueue(pendingPage);
        } catch (error) {
            showToast('批量拒绝失败: ' + error.message);
        }
    };
    
    // 设置 Tab 数据加载
    function loadSettingsData() {
        loadTemplates();
        loadScheduleConfig();
        loadNotifyConfig();
        loadWhitelist();
        loadOperationLogs();
        loadPendingQueue();
    }
    registerDedupActionHandlers();
    const initialActiveTab = document.querySelector('.page-tab.active')?.dataset?.tab || 'dedup';
    activateTab(initialActiveTab);
})();
