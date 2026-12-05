// api/media/cooldown.ts —— 被限流（429）的动作按 Retry-After 倒计时，到点才能再点（设计 4.3）
// 按「动作:对象」记，和任务中心 store 里结果未知意图的键同一套写法；倒计时期间每秒走一次，
// 没有在倒数的就停掉计时器。
import { reactive, ref } from 'vue'
import { ApiError } from '@/api/errors'
import { describeMediaError } from './errors'

const until = reactive(new Map<string, number>())
const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | null = null

function tick(): void {
  now.value = Date.now()
  for (const [key, at] of until) if (at <= now.value) until.delete(key)
  if (until.size === 0 && timer !== null) {
    clearInterval(timer)
    timer = null
  }
}

export function startCooldown(key: string, seconds: number): void {
  now.value = Date.now()
  until.set(key, now.value + Math.max(1, Math.ceil(seconds)) * 1000)
  if (timer === null) timer = setInterval(tick, 1000)
}

/** 还要等几秒；不在倒数时为 0。读的是响应式状态，模板里直接用会跟着每秒更新 */
export function cooldownLeft(key: string): number {
  const at = until.get(key)
  if (at === undefined) return 0
  return Math.max(0, Math.ceil((at - now.value) / 1000))
}

/** 是 429 就开始倒计时并返回 true；秒数按 Retry-After，其次 details，都没有就 30 秒 */
export function cooldownFromError(key: string, err: unknown): boolean {
  if (!(err instanceof ApiError) || err.status !== 429) return false
  startCooldown(key, describeMediaError(err).retryAfterSeconds ?? 30)
  return true
}

/** 倒数时的说法：「N 秒后可再试」；选择框、开关这类没有按钮字的，放在旁边 */
export function cooldownHint(left: number): string {
  return `${left} 秒后可再试`
}

/** 按钮上的字：倒数时换成 cooldownHint，不倒数时是原来的字 */
export function cooldownText(label: string, left: number): string {
  return left > 0 ? cooldownHint(left) : label
}

export function _resetCooldownsForTest(): void {
  until.clear()
  if (timer !== null) clearInterval(timer)
  timer = null
  now.value = Date.now()
}
