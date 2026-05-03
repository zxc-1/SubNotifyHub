// rangeSwitch.js —— 给 .range-switch 注入一个滑动高亮条
// 替代原来 .range-btn.active 上的渐变背景，让切换是"滑动"而非"瞬切"
import { $$, on } from '../utils/dom.js';

function placeIndicator(sw) {
    const ind = sw.querySelector(':scope > .range-switch-indicator');
    const active = sw.querySelector(':scope > .range-btn.active');
    if (!ind || !active) return;
    // 首次设置时禁用过渡，避免从 (0,0) 滑到目标位置
    if (!sw.dataset.indicatorReady) {
        ind.style.transition = 'none';
        // eslint-disable-next-line no-unused-expressions
        ind.offsetWidth;
        sw.dataset.indicatorReady = '1';
        requestAnimationFrame(() => { ind.style.transition = ''; });
    }
    ind.style.width = `${active.offsetWidth}px`;
    ind.style.height = `${active.offsetHeight}px`;
    ind.style.transform = `translate(${active.offsetLeft}px, ${active.offsetTop}px)`;
}

function enhance(sw) {
    if (sw.dataset.enhanced) return;
    sw.dataset.enhanced = '1';

    const ind = document.createElement('span');
    ind.className = 'range-switch-indicator';
    ind.setAttribute('aria-hidden', 'true');
    sw.insertBefore(ind, sw.firstChild);

    // 点击：先切 active 再重定位（用 capture 抢在外部 handler 之前不必要——外部 handler 切完 active 我们用 microtask 跟进）
    on(sw, 'click', (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn || btn === ind) return;
        // 让外部业务 handler 先把 .active 切到 btn 上，然后我们重定位
        queueMicrotask(() => placeIndicator(sw));
    });

    // 兜底：监听 active 变化（若外部以编程方式切换，不通过点击）
    const mo = new MutationObserver(() => placeIndicator(sw));
    sw.querySelectorAll(':scope > .range-btn').forEach(b => {
        mo.observe(b, { attributes: true, attributeFilter: ['class'] });
    });

    // 字体加载完成后宽度可能变化
    if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(() => placeIndicator(sw));
    }

    // 初始定位（等一帧确保布局已计算）
    requestAnimationFrame(() => placeIndicator(sw));
}

export function initRangeSwitches() {
    $$('.range-switch').forEach(enhance);

    // window resize 时重定位所有 switch
    let raf = 0;
    on(window, 'resize', () => {
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(() => $$('.range-switch').forEach(placeIndicator));
    });
}

// —— 给隐藏 → 可见过渡的 panel 用：例如 tab 切到任务页后，重新定位所有 switch
export function refreshRangeSwitches() {
    requestAnimationFrame(() => {
        $$('.range-switch').forEach(sw => {
            // 如果是新加入的 switch，先 enhance
            if (!sw.dataset.enhanced) enhance(sw);
            placeIndicator(sw);
        });
    });
}
