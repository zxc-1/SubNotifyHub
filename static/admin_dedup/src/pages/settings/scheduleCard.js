// pages/settings/scheduleCard.js —— 定时任务卡 (cron 输入 + 增量 toggle + 立即触发)
//
// 注意: 后端调度器仅支持单个 cron (用于扫描)，并通过 auto_clean 决定扫描后是否
// 自动跑清理。它不支持独立的"清理 cron"。所以这里不再渲染独立 clean cron 输入,
// 仅保留"扫描后自动清理" toggle。详见 services/dedup/api/schedule.py 的注释。
import { $, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { Icons } from '../../components/icons.js';
import { state } from '../../store/state.js';
import { dateTime } from '../../utils/format.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError, toastInfo } from '../../components/toast.js';
import { createCronInput } from '../../components/cronInput.js';
import * as Schedule from '../../api/schedule.js';

let _root = null;
let _scanCronCtl = null;
let _initialCfg = null;

export function renderScheduleCard(containerSelector) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('schedule-card');
    _root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.clock} <span>定时任务</span></div>
                <div class="dedup-card-actions">
                    <span class="sc-status" id="sc-status"></span>
                </div>
            </div>
            <div class="dedup-card-body">
                <div class="sc-row">
                    <label class="form-check"><input type="checkbox" id="sc-enabled"> <span>启用定时扫描</span></label>
                </div>
                <div id="sc-scan-cron" style="margin-top:12px"></div>
                <div class="sc-row" style="margin-top:14px">
                    <label class="form-check"><input type="checkbox" id="sc-clean-enabled"> <span>扫描完成后自动清理 (使用扫描的同一 cron)</span></label>
                </div>
                <div class="sc-row" style="margin-top:14px">
                    <label class="form-check"><input type="checkbox" id="sc-incremental" checked> <span>使用增量扫描 (跳过已记录文件)</span></label>
                </div>
                <div class="sc-actions">
                    <button class="btn btn-secondary btn-sm" data-act="trigger">${Icons.play} 立即触发</button>
                    <button class="btn btn-primary btn-sm"   data-act="save">${Icons.check} 保存配置</button>
                </div>
            </div>
        </div>
    `;
    _scanCronCtl = createCronInput($('#sc-scan-cron', _root), { label: '扫描 cron', value: '0 3 * * *' });
    on(_root, 'click', handleClick);
}

export async function reload() {
    markLoading();
    try {
        const cfg = await Schedule.getConfig();
        markSynced();
        _initialCfg = cfg;
        $('#sc-enabled').checked = !!cfg.enabled;
        $('#sc-clean-enabled').checked = !!cfg.clean_enabled;
        $('#sc-incremental').checked = cfg.use_incremental !== false;
        if (_scanCronCtl) _scanCronCtl.setValue(cfg.scan_cron || '0 3 * * *');
        await loadStatus();
    } catch (err) {
        markError(err.code);
        toastError(`加载定时配置失败: ${err.message}`);
    }
}

async function loadStatus() {
    const el = $('#sc-status');
    if (!el) return;
    try {
        const status = await Schedule.getStatus();
        const running = !!status.running;
        const next = status.next_scan_time ? dateTime(status.next_scan_time) : '--';
        const last = status.last_scan_time ? dateTime(status.last_scan_time) : '--';
        el.innerHTML = `
            <span class="chip ${running ? 'success' : ''}">${running ? '运行中' : '空闲'}</span>
            <span class="muted">下次: ${escapeHtml(next)} · 上次: ${escapeHtml(last)}</span>
        `;
    } catch {
        el.innerHTML = '';
    }
}

async function handleClick(e) {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');
    btn.disabled = true;
    try {
        if (act === 'save') {
            const scanCron = _scanCronCtl ? _scanCronCtl.getValue() : '';
            if (_scanCronCtl && !_scanCronCtl.isValid() && $('#sc-enabled').checked) {
                toastError('扫描 cron 无效, 请检查');
                $('#sc-scan-cron .form-input')?.focus();
                return;
            }
            const body = {
                enabled: $('#sc-enabled').checked,
                scan_cron: scanCron,
                clean_enabled: $('#sc-clean-enabled').checked,
                use_incremental: $('#sc-incremental').checked,
            };
            markLoading();
            await Schedule.updateConfig(body);
            markSynced();
            toastSuccess('定时配置已保存');
            await reload();
        } else if (act === 'trigger') {
            markLoading();
            const res = await Schedule.triggerNow('scan');
            markSynced();
            toastInfo(res.message || '已触发扫描');
            setTimeout(loadStatus, 1500);
        }
    } catch (err) {
        markError(err.code);
        toastError(err.message);
    } finally {
        btn.disabled = false;
    }
}
