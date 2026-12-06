import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { DirectoryActionError, directoryActions } from '@/api/media/directoryActions'
import { makeJob } from '../../fixtures/media/jobs'

const plan = {
  preview_job_id: 'job_p',
  revision: 2,
  operation: 'mkdir',
  binding_id: 'binding_115',
  actions: [
    {
      before: null,
      after: { binding_id: 'binding_115', parent_id: '0', name: 'Season 1', is_dir: true },
    },
  ],
  source_tree: [],
  digest: 'd'.repeat(64),
  expires_at_ms: 1,
}

function fakeClient(jobs: Array<ReturnType<typeof makeJob>>) {
  const queue = [...jobs]
  return {
    get: vi.fn(async (path: string, _params?: unknown, _opts?: { noCache?: boolean }) => {
      if (path.startsWith('/api/media/jobs/')) return queue.shift()
      if (path === '/api/media/directory-actions/job_p') return plan
      throw new Error(`unexpected GET ${path}`)
    }),
    post: vi.fn(
      async (path: string, _body?: unknown, _opts?: { headers: Record<string, string> }) =>
        path.endsWith('/confirm')
          ? { job_id: 'job_x', state: 'queued', attempt_no: 1, revision: 1, created: true }
          : { job_id: 'job_p', state: 'queued', attempt_no: 1, revision: 1, created: true },
    ),
    put: vi.fn(),
    patch: vi.fn(),
    del: vi.fn(),
  }
}

const noSleep = () => Promise.resolve()

describe('网盘目录动作（先预览再确认）', () => {
  it('预览：带幂等键排预览任务，等它跑完再读冻结的计划', async () => {
    const client = fakeClient([
      makeJob({ job_id: 'job_p', state: 'running' }),
      makeJob({ job_id: 'job_p', state: 'succeeded' }),
    ])
    const actions = directoryActions(client as unknown as ApiClient, { sleep: noSleep })
    const request = {
      operation: 'mkdir' as const,
      binding_id: 'binding_115',
      target_parent_id: '0',
      name: 'Season 1',
    }
    await expect(actions.preview(request, '新建文件夹：Season 1')).resolves.toEqual(plan)
    const [path, body, opts] = client.post.mock.calls[0]
    expect(path).toBe('/api/media/directory-actions/preview')
    expect(body).toEqual(request)
    expect(opts?.headers['Idempotency-Key']).toBeTruthy()
    expect(client.get.mock.calls.map(([p]) => p)).toEqual([
      '/api/media/jobs/job_p',
      '/api/media/jobs/job_p',
      '/api/media/directory-actions/job_p',
    ])
    expect(client.get.mock.calls.every(([, , o]) => o?.noCache === true)).toBe(true)
  })

  it('预览任务失败：报任务上的原因（例如同名），不读计划', async () => {
    const client = fakeClient([
      makeJob({
        job_id: 'job_p',
        state: 'failed',
        error: { code: 'PATH_CONFLICT', message: '目标目录已存在同名条目' },
      }),
    ])
    const actions = directoryActions(client as unknown as ApiClient, { sleep: noSleep })
    const failure = actions.preview(
      { operation: 'mkdir', binding_id: 'binding_115', target_parent_id: '0', name: 'x' },
      'x',
    )
    await expect(failure).rejects.toBeInstanceOf(DirectoryActionError)
    await expect(failure).rejects.toMatchObject({
      code: 'PATH_CONFLICT',
      message: '目标目录已存在同名条目',
    })
    expect(client.get).toHaveBeenCalledTimes(1)
  })

  it('确认：带计划的 digest 和版本排执行任务，等它成功', async () => {
    const client = fakeClient([makeJob({ job_id: 'job_x', state: 'succeeded' })])
    const actions = directoryActions(client as unknown as ApiClient, { sleep: noSleep })
    const job = await actions.confirm(plan as never, '新建文件夹：Season 1')
    expect(job.state).toBe('succeeded')
    const [path, body] = client.post.mock.calls[0]
    expect(path).toBe('/api/media/directory-actions/job_p/confirm')
    expect(body).toEqual({ digest: 'd'.repeat(64), expected_revision: 2 })
  })

  it('等的时候取消就停下，不再轮询', async () => {
    const client = fakeClient([
      makeJob({ job_id: 'job_x', state: 'running' }),
      makeJob({ job_id: 'job_x', state: 'running' }),
    ])
    const controller = new AbortController()
    const sleep = vi.fn(async () => controller.abort('closed'))
    const actions = directoryActions(client as unknown as ApiClient, { sleep })
    await expect(actions.confirm(plan as never, 'x', controller.signal)).rejects.toThrow()
    expect(client.get).toHaveBeenCalledTimes(1)
  })
})
