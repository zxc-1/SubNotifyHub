// utils/debounce.ts —— 防抖

export function debounce<F extends (...args: never[]) => unknown>(
  fn: F,
  ms: number,
): (...args: Parameters<F>) => void {
  let timer: number | undefined
  return (...args: Parameters<F>) => {
    if (timer !== undefined) window.clearTimeout(timer)
    timer = window.setTimeout(() => fn(...args), ms)
  }
}

export function throttle<F extends (...args: never[]) => unknown>(
  fn: F,
  ms: number,
): (...args: Parameters<F>) => void {
  let last = 0
  let timer: number | undefined
  return (...args: Parameters<F>) => {
    const now = Date.now()
    const remain = ms - (now - last)
    if (remain <= 0) {
      last = now
      fn(...args)
    } else if (!timer) {
      timer = window.setTimeout(() => {
        last = Date.now()
        timer = undefined
        fn(...args)
      }, remain)
    }
  }
}
