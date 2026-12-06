// api/media/directoryActions.ts —— 网盘目录的新建、改名、删除（/directory-actions，先预览再确认）
// 后端 application/usecases/media_workflows/directory_actions.py：
// 1. POST /directory-actions/preview 排一个预览任务（202，回执的 job_id 就是 preview_job_id）；
// 2. 任务成功后 GET /directory-actions/{id} 读冻结的计划；没成功前回 409 PLAN_NOT_READY，失败的原因在任务上；
// 3. POST /directory-actions/{id}/confirm 带计划的 digest 和版本排执行任务；计划 15 分钟后过期（PLAN_STALE）。
// 两个任务都等到终态：轮询 /jobs/{id}（目录动作一般几秒就完），取消时停下。
import type { ApiClient } from '@/api/client'
import { AbortError } from '@/api/errors'
import { useApi } from '@/composables/useApi'
import { isTerminal } from '@/features/media/jobPresentation'
import type { DirectoryPlan, DirectoryPreviewRequest, JobView, ReceiptView } from '@/types/media'
import { createIntent, sendIntent } from './request'
import { MEDIA_API } from './system'

const POLL_MS = 1_000
const enc = encodeURIComponent

/** 预览或执行任务没成功：带任务上的错误码和说明（后端的说明是中文） */
export class DirectoryActionError extends Error {
  readonly code: string | null
  constructor(readonly job: JobView) {
    const error = job.error ?? {}
    const code = typeof error.code === 'string' && error.code ? error.code : null
    const message = typeof error.message === 'string' && error.message ? error.message : null
    super(message ?? (job.state === 'cancelled' ? '任务被取消了' : '网盘目录操作没完成'))
    this.name = 'DirectoryActionError'
    this.code = code
  }
}

function waitFor(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new AbortError())
    const timer = setTimeout(resolve, ms)
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new AbortError())
      },
      { once: true },
    )
  })
}

/** 预览请求：recursive 只有删除目录树时要（后端默认 false），生成的类型把它标成了必填 */
export type DirectoryActionRequest = Omit<DirectoryPreviewRequest, 'recursive'> & {
  recursive?: boolean
}

export interface DirectoryActionOptions {
  /** 测试里换掉等待 */
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>
}

export function directoryActions(api: ApiClient, options: DirectoryActionOptions = {}) {
  const sleep = options.sleep ?? waitFor
  const get = <T>(path: string, signal?: AbortSignal) =>
    api.get<T>(`${MEDIA_API}${path}`, undefined, { signal, noCache: true })

  async function finished(jobId: string, signal?: AbortSignal): Promise<JobView> {
    for (;;) {
      if (signal?.aborted) throw new AbortError()
      const job = await get<JobView>(`/jobs/${enc(jobId)}`, signal)
      if (isTerminal(job.state)) {
        if (job.state !== 'succeeded') throw new DirectoryActionError(job)
        return job
      }
      await sleep(POLL_MS, signal)
    }
  }

  return {
    async preview(
      request: DirectoryActionRequest,
      description: string,
      signal?: AbortSignal,
    ): Promise<DirectoryPlan> {
      const receipt = await sendIntent(
        api,
        createIntent<ReceiptView>({
          method: 'POST',
          path: `${MEDIA_API}/directory-actions/preview`,
          body: request,
          description,
        }),
      )
      await finished(receipt.job_id, signal)
      return get<DirectoryPlan>(`/directory-actions/${enc(receipt.job_id)}`, signal)
    },

    async confirm(
      plan: DirectoryPlan,
      description: string,
      signal?: AbortSignal,
    ): Promise<JobView> {
      const receipt = await sendIntent(
        api,
        createIntent<ReceiptView>({
          method: 'POST',
          path: `${MEDIA_API}/directory-actions/${enc(plan.preview_job_id)}/confirm`,
          body: { digest: plan.digest, expected_revision: plan.revision },
          description,
        }),
      )
      return finished(receipt.job_id, signal)
    },
  }
}

export function useDirectoryActions() {
  return directoryActions(useApi())
}
