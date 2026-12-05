// features/tasks/api.ts —— 任务中心用到的原生媒体接口
// 后端：admin/routes_media_jobs.py、routes_media_task_center.py、routes_media_deliveries.py，
// 都挂在 /api/media。写请求一律走意图对象（幂等键、结果未知），见 api/media/request.ts。
import { useApi } from '@/composables/useApi'
import { MEDIA_API } from '@/api/media/system'
import { createIntent, sendIntent, type WriteIntent } from '@/api/media/request'
import type {
  DeliveryPage,
  DeliveryReceipt,
  DeliveryView,
  EventPage,
  JobPage,
  JobView,
  ReceiptView,
  TaskCenterSummary,
  TaskEngine,
} from '@/types/media'
import type { components } from '@/types/media.generated'

export type JobsView = 'created' | 'queue' | 'delayed' | 'history'
export type ZombieCleanupResult = components['schemas']['ZombieCleanupResult']
/** /task-center/{engine} 按引擎返回的页；引擎不可用时是 available=false 的空页 */
export interface EnginePages {
  media: TaskCenterSummary['media']
  rapid: TaskCenterSummary['rapid']
  dedup: TaskCenterSummary['dedup']
}

export interface JobsQuery {
  view?: JobsView
  state?: string
  kind?: string
  origin?: string
  /** 只配 view=history：任务名里的一段（不分大小写），或完整的任务 ID；翻页游标跟它绑定 */
  q?: string
  limit?: number
  cursor?: string | null
}

export interface EventsQuery {
  after_event_id?: number | null
  limit?: number
  level?: 'INFO' | 'WARNING' | 'ERROR'
}

export interface DeliveriesQuery {
  job_id?: string
  subscription_id?: string
  state?: string
  kind?: 'notify' | 'emby.refresh'
  cursor?: string | null
  limit?: number
}

const enc = encodeURIComponent

export function useTasksApi() {
  const api = useApi()
  const get = <T>(path: string, params?: Record<string, unknown>, signal?: AbortSignal) =>
    api.get<T>(`${MEDIA_API}${path}`, params, { signal, noCache: true })

  return {
    enginePage: <E extends TaskEngine>(
      engine: E,
      query: JobsQuery & { query?: string } = {},
      signal?: AbortSignal,
    ) => get<EnginePages[E]>(`/task-center/${engine}`, { ...query }, signal),
    jobs: (query: JobsQuery, signal?: AbortSignal) => get<JobPage>('/jobs', { ...query }, signal),
    job: (jobId: string, signal?: AbortSignal) =>
      get<JobView>(`/jobs/${enc(jobId)}`, undefined, signal),
    jobEvents: (jobId: string, query: EventsQuery = {}, signal?: AbortSignal) =>
      get<EventPage>(`/jobs/${enc(jobId)}/events`, { ...query }, signal),
    deliveries: (query: DeliveriesQuery, signal?: AbortSignal) =>
      get<DeliveryPage>('/deliveries', { ...query }, signal),
    delivery: (eventId: string, signal?: AbortSignal) =>
      get<DeliveryView>(`/deliveries/${enc(eventId)}`, undefined, signal),
    ...taskIntents,
    send: <T>(intent: WriteIntent<T>) => sendIntent(api, intent),
  }
}

/** 只拼请求、不发请求的部分，单测可以直接用真的 */
export const taskIntents = {
  cancelIntent: (job: JobView, title: string) =>
    jobIntent(job, 'cancel', { expected_revision: job.revision }, `取消任务：${title}`),
  retryIntent: (job: JobView, title: string) =>
    jobIntent(job, 'retry', { expected_revision: job.revision }, `重试任务：${title}`),
  resumeIntent: (
    job: JobView,
    title: string,
    reason: string,
    analysisRef?: { analysis_id: string; revision: number },
  ) =>
    jobIntent(
      job,
      'resume',
      {
        expected_revision: job.revision,
        reason,
        ...(analysisRef ? { analysis_ref: analysisRef } : {}),
      },
      `恢复任务：${title}`,
    ),
  priorityIntent: (job: JobView, title: string, priority: number): WriteIntent<ReceiptView> =>
    createIntent<ReceiptView>({
      method: 'PATCH',
      path: `${MEDIA_API}/jobs/${enc(job.job_id)}/priority`,
      body: { expected_revision: job.revision, priority },
      description: `调整优先级：${title}`,
    }),
  /** 秒传、去重任务的取消 / 重试交给各自引擎执行，版本是引擎给的不透明串 */
  externalIntent: (
    engine: TaskEngine,
    taskId: string,
    action: 'cancel' | 'retry',
    version: string,
    title: string,
  ): WriteIntent<unknown> =>
    createIntent({
      method: 'POST',
      path: `${MEDIA_API}/task-center/${engine}/${enc(taskId)}/${action}`,
      body: { expected_version: version },
      description: `${action === 'cancel' ? '取消' : '重试'}任务：${title}`,
    }),
  deliveryRetryIntent: (delivery: Pick<DeliveryView, 'event_id' | 'revision'>, title: string) =>
    createIntent<DeliveryReceipt>({
      method: 'POST',
      path: `${MEDIA_API}/deliveries/${enc(delivery.event_id)}/retry`,
      body: { expected_revision: delivery.revision },
      description: `重新发送：${title}`,
    }),
  cleanupZombiesIntent: (staleMinutes: number) =>
    createIntent<ZombieCleanupResult>({
      method: 'POST',
      path: `${MEDIA_API}/jobs/cleanup-zombies`,
      body: { stale_minutes: staleMinutes },
      description: `清理超过 ${staleMinutes} 分钟没有心跳的任务`,
    }),
}

function jobIntent(
  job: JobView,
  action: 'cancel' | 'retry' | 'resume',
  body: Record<string, unknown>,
  description: string,
): WriteIntent<ReceiptView> {
  return createIntent<ReceiptView>({
    method: 'POST',
    path: `${MEDIA_API}/jobs/${enc(job.job_id)}/${action}`,
    body,
    description,
  })
}

export type TasksApi = ReturnType<typeof useTasksApi>
