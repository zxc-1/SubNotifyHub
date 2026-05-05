// pages/settings.js —— Tab3 容器: 6 张卡 12 列网格
import { $ } from '../utils/dom.js';
import { renderTemplatesGrid, reload as reloadTemplates } from './settings/templatesGrid.js';
import { renderScheduleCard,  reload as reloadSchedule  } from './settings/scheduleCard.js';
import { renderNotifyCard,    reload as reloadNotify    } from './settings/notifyCard.js';
import { renderWhitelistTable, reload as reloadWhitelist } from './settings/whitelistTable.js';
import { renderOperationsTable, reload as reloadOps      } from './settings/operationsTable.js';
import { renderPendingTable,   reload as reloadPending, getPendingCount } from './settings/pendingTable.js';

let _initialized = false;

function ensureLayout() {
    const root = $('#page-settings');
    if (!root) return;
    if (root.dataset.ready === '1') return;
    root.dataset.ready = '1';
    root.innerHTML = `
        <div class="settings-grid">
            <div class="cell col-6" id="settingsTemplates"></div>
            <div class="cell col-6" id="settingsSchedule"></div>
            <div class="cell col-6" id="settingsNotify"></div>
            <div class="cell col-6" id="settingsWhitelist"></div>
            <div class="cell col-12" id="settingsOperations"></div>
            <div class="cell col-12" id="settingsPending"></div>
        </div>
    `;
    renderTemplatesGrid('#settingsTemplates');
    renderScheduleCard('#settingsSchedule');
    renderNotifyCard('#settingsNotify');
    renderWhitelistTable('#settingsWhitelist');
    renderOperationsTable('#settingsOperations');
    renderPendingTable('#settingsPending');
}

export async function init() {
    ensureLayout();
    if (_initialized) {
        // 切回 Tab3 时只刷新动态数据 (操作日志 / 待确认 / 模板列表)
        Promise.allSettled([reloadOps(), reloadPending(), reloadTemplates()]);
        return;
    }
    _initialized = true;
    // 首次进入并行加载所有卡片
    Promise.allSettled([
        reloadTemplates(),
        reloadSchedule(),
        reloadNotify(),
        reloadWhitelist(),
        reloadOps(),
        reloadPending(),
    ]);
}

/** 给主入口/命令面板用: 刷新所有 */
export function refresh() {
    if (!_initialized) return init();
    Promise.allSettled([
        reloadTemplates(),
        reloadSchedule(),
        reloadNotify(),
        reloadWhitelist(),
        reloadOps(),
        reloadPending(),
    ]);
}

/** 暴露 pending 计数, 供 hero / cmdPalette 使用 */
export { getPendingCount };
