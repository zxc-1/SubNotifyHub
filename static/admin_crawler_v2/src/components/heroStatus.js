// heroStatus.js —— 任务页 Hero LIVE 状态条
// 计数 + 节奏轴渲染 + 现在抓取的活动模拟
import { $ } from '../utils/dom.js';

let nowRunningTimer = null;
let currentTarget = null;
let currentProgress = 0;
let activeRange = 'day';
let nowTargets = [];

// 渲染计数 + 标题
export function renderCounts(tasks) {
    const total   = tasks.length;
    const enabled = tasks.filter(t => t.enabled).length;
    const failed  = tasks.filter(t => t.enabled && !t.lastOk).length;
    const healthy = tasks.filter(t => t.enabled && t.lastOk).length;
    const idle    = tasks.filter(t => !t.enabled).length;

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
        } else if (healthy === 0 && total > 0) {
            titleEl.classList.add('warn');
            titleEl.textContent = '所有任务闲置';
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

// 启动"现在抓取"模拟
export function startNowRunningSim(targets) {
    nowTargets = targets || [];
    if (nowRunningTimer) clearInterval(nowRunningTimer);
    if (!nowTargets.length) {
        // 没有可模拟的任务时，显式渲染空态，避免界面停留在默认占位上
        const t = $('#hsTarget');
        if (t) t.textContent = '暂无运行任务';
        const p = $('#hsProgressText');
        if (p) p.textContent = '';
        const f = $('#hsProgressFill');
        if (f) f.style.width = '0%';
        return;
    }
    pickNext();   // 内部已自动 tick 渲染首帧
    nowRunningTimer = setInterval(tick, 1400);
}

export function stopNowRunningSim() {
    if (nowRunningTimer) {
        clearInterval(nowRunningTimer);
        nowRunningTimer = null;
    }
}

function pickNext() {
    if (!nowTargets.length) return;
    currentTarget = nowTargets[Math.floor(Math.random() * nowTargets.length)];
    currentProgress = 0;
    const t = $('#hsTarget');
    if (t && currentTarget) t.textContent = `${currentTarget.source} / ${currentTarget.section}`;
    // 立刻渲染首帧，避免 1.4s 内显示 "0/N"
    tick();
}

function tick() {
    if (!currentTarget) return;
    currentProgress += Math.floor(Math.random() * 3) + 1;
    if (currentProgress >= currentTarget.total) {
        currentProgress = currentTarget.total;
        const pct = 100;
        $('#hsProgressText').textContent = `第 ${currentProgress} / ${currentTarget.total} 页`;
        $('#hsProgressFill').style.width = `${pct}%`;
        // 暂停 1 秒后切下一个
        setTimeout(pickNext, 800);
        return;
    }
    const pct = Math.round((currentProgress / currentTarget.total) * 100);
    $('#hsProgressText').textContent = `第 ${currentProgress} / ${currentTarget.total} 页`;
    $('#hsProgressFill').style.width = `${pct}%`;
}
