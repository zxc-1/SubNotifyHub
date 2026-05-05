// pages/settings/notifyCard.js —— Telegram 通知配置卡
import { $, $$, on } from '../../utils/dom.js';
import { Icons } from '../../components/icons.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError } from '../../components/toast.js';
import * as Notify from '../../api/notify.js';

let _root = null;

export function renderNotifyCard(containerSelector) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('notify-card');
    _root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.bell} <span>Telegram 通知</span></div>
            </div>
            <div class="dedup-card-body">
                <div class="nf-row">
                    <span>启用通知</span>
                    <label class="switch"><input type="checkbox" id="nf-enabled" /><span class="switch-slider"></span></label>
                </div>
                <div class="nf-sub" id="nf-sub">
                    <label class="form-check"><input type="checkbox" id="nf-on-scan" checked> <span>扫描完成时通知</span></label>
                    <label class="form-check"><input type="checkbox" id="nf-on-clean" checked> <span>清理完成时通知</span></label>
                    <label class="form-check"><input type="checkbox" id="nf-on-dup"> <span>发现重复时通知</span></label>
                </div>
                <div class="nf-actions">
                    <button class="btn btn-primary btn-sm" data-act="save">${Icons.check} 保存</button>
                </div>
            </div>
        </div>
    `;
    on(_root, 'click', handleClick);
    on($('#nf-enabled', _root), 'change', updateSubState);
}

function updateSubState() {
    const enabled = $('#nf-enabled').checked;
    $('#nf-sub').classList.toggle('is-disabled', !enabled);
}

export async function reload() {
    markLoading();
    try {
        const cfg = await Notify.getConfig();
        markSynced();
        $('#nf-enabled').checked = !!cfg.enabled;
        $('#nf-on-scan').checked = cfg.on_scan_complete !== false;
        $('#nf-on-clean').checked = cfg.on_clean_complete !== false;
        $('#nf-on-dup').checked = !!cfg.on_duplicate_found;
        updateSubState();
    } catch (err) {
        markError(err.code);
        toastError(`加载通知配置失败: ${err.message}`);
    }
}

async function handleClick(e) {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    if (btn.getAttribute('data-act') !== 'save') return;
    btn.disabled = true;
    try {
        const body = {
            enabled: $('#nf-enabled').checked,
            on_scan_complete: $('#nf-on-scan').checked,
            on_clean_complete: $('#nf-on-clean').checked,
            on_duplicate_found: $('#nf-on-dup').checked,
        };
        markLoading();
        await Notify.updateConfig(body);
        markSynced();
        toastSuccess('通知配置已保存');
    } catch (err) {
        markError(err.code);
        toastError(err.message);
    } finally {
        btn.disabled = false;
    }
}
