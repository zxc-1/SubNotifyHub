import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { mediaSystemApi } from '@/api/media/system'

function fakeClient() {
  return {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn().mockResolvedValue({ revision: 8 }),
    del: vi.fn(),
  }
}

describe('原生媒体系统接口', () => {
  it('能力表、健康、配置都不走缓存', async () => {
    const client = fakeClient()
    const api = mediaSystemApi(client as unknown as ApiClient)
    await api.capabilities()
    await api.health()
    await api.config()
    expect(client.get.mock.calls.map(([path, , opts]) => [path, opts.noCache])).toEqual([
      ['/api/media/capabilities', true],
      ['/api/media/health', true],
      ['/api/media/config', true],
    ])
  })

  it('暂停开关和配置补丁的请求体：版本号加改动；配置的改动放在 patch 里', () => {
    const api = mediaSystemApi(fakeClient() as unknown as ApiClient)
    const queue = api.queueIntent(7, { paused: true }, '暂停领取新任务')
    expect(queue).toMatchObject({
      method: 'PATCH',
      path: '/api/media/queue',
      body: { expected_revision: 7, paused: true },
      description: '暂停领取新任务',
      state: 'idle',
    })
    const config = api.configIntent(3, { worker_concurrency: 4 }, '保存任务设置')
    expect(config).toMatchObject({
      method: 'PATCH',
      path: '/api/media/config',
      body: { expected_revision: 3, patch: { worker_concurrency: 4 } },
    })
    expect(config.key).not.toBe(queue.key)
  })

  it('send 带幂等键发出，结果写回意图', async () => {
    const client = fakeClient()
    const api = mediaSystemApi(client as unknown as ApiClient)
    const intent = api.configIntent(3, { worker_concurrency: 4 }, '保存任务设置')
    await expect(api.send(intent)).resolves.toEqual({ revision: 8 })
    const [path, body, opts] = client.patch.mock.calls[0]
    expect(path).toBe('/api/media/config')
    expect(body).toEqual({ expected_revision: 3, patch: { worker_concurrency: 4 } })
    expect(opts.headers['Idempotency-Key']).toBe(intent.key)
    expect(intent.state).toBe('accepted')
  })
})
