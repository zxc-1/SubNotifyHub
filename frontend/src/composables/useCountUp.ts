// composables/useCountUp.ts —— 数字滚动动画
// 从 0（或指定起点）平滑滚到目标值，尊重 prefers-reduced-motion（直接落定）。
// 返回一个只读 ref（当前显示值，已取整），目标变化时自动重滚。

import { ref, watch, onBeforeUnmount, type Ref } from 'vue'

interface CountUpOptions {
  duration?: number // 动画时长 ms
  from?: number // 起始值
}

export function useCountUp(
  target: Ref<number> | (() => number),
  options: CountUpOptions = {},
): Ref<number> {
  const { duration = 900, from = 0 } = options
  const display = ref(from)
  let rafId: number | undefined
  let startTs = 0
  let startVal = from

  const reduceMotion =
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true

  const readTarget = (): number =>
    typeof target === 'function' ? Number(target() || 0) : Number(target.value || 0)

  // easeOutQuart：快起慢收，与图表动画一致
  function ease(t: number): number {
    return 1 - Math.pow(1 - t, 4)
  }

  function stop(): void {
    if (rafId !== undefined) {
      cancelAnimationFrame(rafId)
      rafId = undefined
    }
  }

  function run(to: number): void {
    stop()
    if (reduceMotion || duration <= 0) {
      display.value = to
      return
    }
    startVal = display.value
    startTs = 0
    const step = (ts: number): void => {
      if (!startTs) startTs = ts
      const p = Math.min(1, (ts - startTs) / duration)
      display.value = Math.round(startVal + (to - startVal) * ease(p))
      if (p < 1) {
        rafId = requestAnimationFrame(step)
      } else {
        display.value = to
        rafId = undefined
      }
    }
    rafId = requestAnimationFrame(step)
  }

  watch(
    () => readTarget(),
    (v) => run(v),
    { immediate: true },
  )

  onBeforeUnmount(stop)

  return display
}
