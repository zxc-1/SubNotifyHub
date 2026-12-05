// features/tasks/writeKeys.ts —— 任务中心写请求的键（「动作:对象」）
// 结果未知时沿用同一个意图、被限流（429）时倒计时，都按这个找：store 发请求和组件查倒计时
// 用的是同一个字符串。单独成文件，组件不用为了拿键去引整个 store。
import type { ExternalEngine, JobAction } from './store'

/** 暂停开关的意图键：intentFor('queue', 'board') */
export const QUEUE_INTENT = 'queue:board'

/** 清理僵尸任务：回收超过这么久没续租的任务（后端允许 1～10080） */
export const ZOMBIE_STALE_MINUTES = 30

export const writeKey = {
  job: (action: JobAction, jobId: string) => `${action}:${jobId}`,
  external: (engine: ExternalEngine, action: 'cancel' | 'retry', taskId: string) =>
    `${engine}:${action}:${taskId}`,
  delivery: (eventId: string) => `delivery:${eventId}`,
  cleanup: (staleMinutes: number) => `cleanup:${staleMinutes}`,
  queue: QUEUE_INTENT,
}
