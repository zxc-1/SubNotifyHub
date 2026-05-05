// pages/duplicates.js —— Tab1 容器: 编排 filterBar / groupGrid / groupDrawer + 扫描启动
import { bytes } from '../utils/format.js';
import { state } from '../store/state.js';
import { markLoading, markSynced, markError } from '../components/syncStatus.js';
import { toastSuccess, toastError, toastInfo } from '../components/toast.js';
import { initFilterBar, updateMeta as updateFilterMeta } from './duplicates/filterBar.js';
import { initGroupGrid, renderGroupGrid, setLoading as setGridLoading } from './duplicates/groupGrid.js';
import { initGroupDrawer, openGroupDrawer } from './duplicates/groupDrawer.js';
import { open115Picker, openEmbyPicker, isPickerCancelled } from '../components/treePicker.js';
import { showDock, updateDock, hide as hideDock } from '../components/progressDock.js';
import * as Scan from '../api/scan.js';
import * as Groups from '../api/groups.js';

let _currentPoll = null;
let _initialized = false;

function applyFilterPatch(patch) {
    if ('media_type'  in patch) state.groups.filters.media_type  = patch.media_type;
    if ('match_type'  in patch) state.groups.filters.match_type  = patch.match_type;
    if ('path_filter' in patch) state.groups.filters.path_filter = patch.path_filter;
    if ('density'     in patch) state.groups.density = patch.density;
    if ('sort'        in patch) state.groups.sort    = patch.sort;
    state.groups.page = 1;
    loadGroups();
}

function parseSort(sortStr) {
    const [by, order] = String(sortStr || 'reclaimable_size:desc').split(':');
    return {
        sort_by: by || 'reclaimable_size',
        sort_order: order === 'asc' ? 'asc' : 'desc',
    };
}

export async function loadGroups() {
    setGridLoading(true);
    markLoading();
    const f = state.groups.filters;
    const { sort_by, sort_order } = parseSort(state.groups.sort);
    try {
        const res = await Groups.listGroups({
            task_id: state.scan.jobId || null,
            page: state.groups.page,
            page_size: state.groups.pageSize,
            sort_by, sort_order,
            media_type: f.media_type || null,
            match_type: f.match_type || null,
            path_filter: f.path_filter || null,
        });
        markSynced();
        state.groups.items = res.groups || [];
        state.groups.total = res.total_count || 0;

        // 重算 KPI (从 groups 累加)
        let files = 0;
        let recl = 0;
        for (const g of state.groups.items) {
            files += g.file_count || 0;
            recl  += g.reclaimable_size || 0;
        }
        state.kpi.groups = res.total_count || 0;
        state.kpi.files = files;
        state.kpi.releasable = recl;

        renderGroupGrid({
            items: state.groups.items,
            total: state.groups.total,
            page: state.groups.page,
            pageSize: state.groups.pageSize,
            density: state.groups.density,
        });
        updateFilterMeta({
            groups: state.kpi.groups,
            files: state.kpi.files,
            releasable: bytes(state.kpi.releasable),
        });
        // 通知 hero 刷新
        document.dispatchEvent(new CustomEvent('dedup:kpi-changed'));
    } catch (err) {
        markError(err.code);
        toastError(`加载列表失败: ${err.message}`);
    } finally {
        setGridLoading(false);
    }
}

async function startScanFlow(target) {
    // 选目录: 115 走 picker, emby 走 lib picker, all 直接启动
    let scope_cid = null;
    let emby_library = null;
    if (target === '115') {
        const pick = await new Promise(resolve => open115Picker(resolve));
        if (isPickerCancelled(pick)) return;
        if (pick && pick.cid) scope_cid = pick.cid;
    } else if (target === 'emby') {
        const pick = await new Promise(resolve => openEmbyPicker(resolve));
        if (isPickerCancelled(pick)) return;
        if (pick && pick.name) emby_library = pick.name;
    }
    await launchScan({ target, scope_cid, emby_library });
}

async function launchScan(opts) {
    state.scan.status = 'queued';
    state.scan.target = opts.target;
    state.scan.options.scope_cid = opts.scope_cid || null;
    state.scan.options.emby_library = opts.emby_library || null;

    showDock({
        title: '扫描中',
        onCancel: cancelCurrentScan,
        onPause: pauseCurrentScan,
        onResume: resumeCurrentScan,
        onView: () => { hideDock(); loadGroups(); },
    });
    updateDock({ status: 'queued', progress: 0, scanned_count: 0 });

    markLoading();
    try {
        const res = await Scan.startScan({
            target: opts.target,
            scope_cid: opts.scope_cid,
            emby_library: opts.emby_library,
            video_only: state.scan.options.videoOnly,
            recursive: state.scan.options.recursive,
            path_filter: state.scan.options.pathFilter || null,
        });
        markSynced();
        const taskId = res.task_id;
        state.scan.jobId = taskId;
        state.scan.status = 'running';
        toastInfo('扫描任务已启动');
        startPolling(taskId);
    } catch (err) {
        markError(err.code);
        toastError(`启动扫描失败: ${err.message}`);
        state.scan.status = 'error';
        hideDock();
    }
}

function startPolling(taskId) {
    if (_currentPoll) _currentPoll.stop();
    // 优先 SSE, 失败自动回退到轮询; 见 api/scan.js:streamScanStatus.
    _currentPoll = Scan.streamScanStatus(taskId, {
        intervalMs: 1500,
        onTick: (status) => {
            state.scan.status = String(status.status || '').toLowerCase();
            state.scan.scanned = status.scanned_count || 0;
            state.scan.total = status.total_count || 0;
            state.scan.foundGroups = status.duplicate_groups || 0;
            state.scan.currentPath = status.current_path || '';
            updateDock(status);
        },
        onDone: (status) => {
            state.scan.status = String(status.status || '').toLowerCase();
            updateDock(status);
            state.kpi.lastScanAt = Date.now();
            if (status.status === 'completed' || status.status === 'done') {
                toastSuccess(`扫描完成 · ${status.duplicate_groups || 0} 组重复`);
                loadGroups();
            } else if (status.status === 'cancelled') {
                toastInfo('扫描已取消');
            } else if (status.status === 'failed') {
                toastError(status.error_message || '扫描失败');
            }
            document.dispatchEvent(new CustomEvent('dedup:scan-done', { detail: status }));
        },
        onError: (err) => {
            toastError(`轮询中断: ${err.message}`);
        },
    });
}

async function cancelCurrentScan() {
    if (!state.scan.jobId) return;
    try {
        await Scan.cancelScan(state.scan.jobId);
        state.scan.status = 'cancelled';
        toastInfo('已请求取消');
    } catch (err) {
        toastError(err.message);
    }
}
async function pauseCurrentScan() {
    if (!state.scan.jobId) return;
    try { await Scan.pauseScan(state.scan.jobId); toastInfo('已暂停'); }
    catch (err) { toastError(err.message); }
}
async function resumeCurrentScan() {
    if (!state.scan.jobId) return;
    try { await Scan.resumeScan(state.scan.jobId); toastInfo('已继续'); }
    catch (err) { toastError(err.message); }
}

/** 入口: 在切到 Tab1 或首次加载时调 */
export async function init() {
    if (_initialized) return;
    _initialized = true;
    initFilterBar('#filterBar', { onChange: applyFilterPatch });
    initGroupGrid('#groupGridRoot', {
        onOpenGroup: (gid) => openGroupDrawer(gid),
        onPageChange: (p) => { state.groups.page = p; loadGroups(); },
    });
    initGroupDrawer({ onAfterAction: () => loadGroups() });

    // 恢复上次活动扫描
    try {
        const active = await Scan.getActiveScan();
        if (active && active.has_active && active.task_id) {
            state.scan.jobId = active.task_id;
            state.scan.status = String(active.status || 'running').toLowerCase();
            showDock({
                title: '扫描中',
                onCancel: cancelCurrentScan,
                onPause: pauseCurrentScan,
                onResume: resumeCurrentScan,
                onView: () => { hideDock(); loadGroups(); },
            });
            updateDock(active);
            startPolling(active.task_id);
        }
    } catch (e) { /* 静默 */ }

    // 首次加载列表
    loadGroups();
}

/** 给 hero 主 CTA 调用 */
export function startScan(target) {
    startScanFlow(target).catch(err => toastError(err.message));
}

/** 给 cmdPalette 调用 */
export function refresh() { loadGroups(); }
