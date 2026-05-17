// heroStatus.js —— 任务页 Hero LIVE 状态条
// 计数 + 节奏轴渲染 + 现在抓取状态
import { $ } from '../utils/dom.js';

let activeRange = 'day';

function taskStatus(task) {
    if (!task) return '';
    return String(task.healthStatus || task.runStatus || '').toLowerCase();
}

// 渲染计数 + 标题
export function renderCounts(tasks) {
    const total   = tasks.length;
    const enabled = tasks.filter(t => t.enabled).length;
    const running = tasks.filter(t => {
        const status = taskStatus(t);
        return t.enabled && status === 'running';
    }).length;
    const failed  = tasks.filter(t => {
        const status = taskStatus(t);
        return t.enabled && status === 'failed';
    }).length;
    const healthy = tasks.filter(t => {
        const status = taskStatus(t);
        return t.enabled && ['success', 'ready'].includes(status);
    }).length;
    const idle    = tasks.filter(t => {
        const status = taskStatus(t);
        return !t.enabled || status === 'idle';
    }).length;

    const set = (sel, v) => { const el = $(sel); if (el) el.textContent = v; };
    set('#hsTotal',   total);
    set('#hsHealthy', healthy);
    set('#hsIdle',    idle);
    set('#hsFailed',  failed);

    // 同步任务数据表头部计数
    set('#taskCount',    total);
    set('#taskEnabled',  enabled);
    set('#taskDisabled', idle);

    // 标题：根据失败数变文案/颜色
    const titleEl = $('#hsTitle');
    if (titleEl) {
        titleEl.classList.remove('danger', 'warn');
        if (failed > 0) {
            titleEl.classList.add('danger');
            titleEl.textContent = `${failed} 个任务异常`;
        } else if (enabled === 0 && total > 0) {
            titleEl.classList.add('warn');
            titleEl.textContent = '所有任务闲置';
        } else if (running > 0 && healthy === 0) {
            titleEl.textContent = '系统运行中';
        } else {
            titleEl.textContent = '系统正常';
        }
    }
}

// 渲染节奏轴（24h / 7d / 30d）
export function renderRhythm(rhythm, range = 'day') {
    activeRange = range;
    const el = $('#hsRhythm');
    const lblEl = $('#rhythmLabel');
    if (!el || !rhythm) return;

    if (lblEl) {
        lblEl.textContent = ({
            day:   '24h 节奏',
            week:  '7 天节奏',
            month: '30 天节奏',
        })[range] || '节奏';
    }

    const max = Math.max(1, ...rhythm);
    const now = new Date();
    const nowIdx = range === 'day' ? now.getHours()
                 : range === 'week' ? now.getDay()
                 : now.getDate() - 1;

    el.innerHTML = rhythm.map((v, i) => {
        const h = Math.max(2, Math.round((v / max) * 100));
        let cls = 'rhythm-bar';
        if (i === nowIdx) cls += ' now';
        else if (i < nowIdx) cls += ' active';
        else cls += ' future';
        return `<span class="${cls}" style="height:${h}%" title="${rhythmLabel(i, range, v)}"></span>`;
    }).join('');
}

function rhythmLabel(i, range, v) {
    if (range === 'day')   return `${String(i).padStart(2, '0')}:00 · ${v} 条`;
    if (range === 'week')  return `${['日','一','二','三','四','五','六'][i]} · ${v} 条`;
    return `第 ${i + 1} 天 · ${v} 条`;
}

// 渲染"现在抓取"真实状态
export function startNowRunningSim(targets) {
    const current = (targets || [])[0] || null;
    const targetEl = $('#hsTarget');
    const progressTextEl = $('#hsProgressText');
    const progressFillEl = $('#hsProgressFill');

    if (!current) {
        if (targetEl) targetEl.textContent = '暂无运行任务';
        if (progressTextEl) progressTextEl.textContent = '';
        if (progressFillEl) progressFillEl.style.width = '0%';
        return;
    }

    const targetBits = [current.plan_name, current.source, current.section].filter(Boolean);
    if (targetEl) targetEl.textContent = targetBits.join(' / ') || '任务运行中';
    if (progressTextEl) progressTextEl.textContent = current.progress_text || '';
    if (progressFillEl) {
        const pct = Math.max(0, Math.min(100, Number(current.progress_pct) || 0));
        progressFillEl.style.width = `${pct}%`;
    }
}
