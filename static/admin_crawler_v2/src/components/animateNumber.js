// 数字滚动动画（KPI 入场用）—— 自动跳过 prefers-reduced-motion
const PREFERS_REDUCED = window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

export function animateNumber(el, targetRaw, duration = 320) {
    if (!el) return;
    // 非数字（如 "X/N"）直接 set
    if (typeof targetRaw === 'string' && /\D/.test(targetRaw)) {
        el.textContent = targetRaw;
        return;
    }
    const target = Number(String(targetRaw).replace(/,/g, ''));
    if (PREFERS_REDUCED) {
        el.textContent = target.toLocaleString();
        return;
    }
    const start = parseFloat(String(el.textContent).replace(/,/g, '')) || 0;
    if (start === target) {
        el.textContent = target.toLocaleString();
        return;
    }
    const t0 = performance.now();
    const easeOut = (t) => 1 - Math.pow(1 - t, 3);
    function tick(now) {
        const t = Math.min(1, (now - t0) / duration);
        const v = Math.round(start + (target - start) * easeOut(t));
        el.textContent = v.toLocaleString();
        if (t < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
}
