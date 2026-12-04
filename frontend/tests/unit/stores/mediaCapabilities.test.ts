import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError, NetworkError } from '@/api/errors'

const mockApi = { capabilities: vi.fn() }
let injected: typeof mockApi | null = mockApi

vi.mock('@/api/media/system', () => ({
  tryUseMediaSystemApi: () => injected,
}))

const { useMediaCapabilities } = await import('@/stores/mediaCapabilities')

function caps(overrides: Record<string, unknown> = {}) {
  return {
    enabled: true,
    contract_version: '1',
    subscription_backend: 'native',
    backend_instance_id: 'native:x',
    owner_key: 'library:default',
    features: {
      tasks: { available: true, reason: null, actions: ['manage'] },
      acquisition: { rapid: { available: false, reason: 'RAPID_DISABLED', actions: [] } },
    },
    search_sources: {},
    source_providers: [],
    target_bindings: [],
    limits: { max_page_size: 200 },
    ...overrides,
  }
}

describe('mediaCapabilities', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mockApi.capabilities.mockReset()
    injected = mockApi
    vi.useRealTimers()
  })

  it('没有注入 ApiClient（只挂组件的单测）时记为不可用，不报错', async () => {
    injected = null
    const store = useMediaCapabilities()
    await store.load()
    expect(store.status).toBe('unavailable')
    expect(store.reason).toBe('NO_API_CLIENT')
  })

  it('enabled=true 时可用，能按名字（含嵌套）查 feature', async () => {
    mockApi.capabilities.mockResolvedValueOnce(caps())
    const store = useMediaCapabilities()
    await store.load()
    expect(store.status).toBe('available')
    expect(store.available).toBe(true)
    expect(store.feature('tasks')).toEqual({ available: true, reason: null, actions: ['manage'] })
    expect(store.feature('acquisition.rapid').reason).toBe('RAPID_DISABLED')
    expect(store.feature('no_such_feature')).toEqual({
      available: false,
      reason: 'FEATURE_UNKNOWN',
      actions: [],
    })
    expect(store.subscriptionBackend).toBe('native')
  })

  it('enabled=false 记为不可用', async () => {
    mockApi.capabilities.mockResolvedValueOnce(caps({ enabled: false }))
    const store = useMediaCapabilities()
    await store.load()
    expect(store.status).toBe('unavailable')
    expect(store.reason).toBe('MEDIA_WORKFLOWS_DISABLED')
    expect(store.feature('tasks').available).toBe(false)
  })

  it('接口 404（后端没有原生路由）记为未部署', async () => {
    mockApi.capabilities.mockRejectedValueOnce(new ApiError('Not Found', 404, 'NOT_FOUND'))
    const store = useMediaCapabilities()
    await store.load()
    expect(store.status).toBe('unavailable')
    expect(store.reason).toBe('NOT_DEPLOYED')
  })

  it('网络错误和 5xx 也记为不可用', async () => {
    mockApi.capabilities.mockRejectedValueOnce(new NetworkError())
    const store = useMediaCapabilities()
    await store.load()
    expect(store.reason).toBe('NETWORK')
    mockApi.capabilities.mockRejectedValueOnce(new ApiError('bad gateway', 502))
    await store.refresh()
    expect(store.reason).toBe('HTTP_502')
  })

  it('60 秒内不重复请求，并发调用共用一个请求，refresh 强制重读', async () => {
    vi.useFakeTimers()
    mockApi.capabilities.mockResolvedValue(caps())
    const store = useMediaCapabilities()
    await Promise.all([store.load(), store.load()])
    expect(mockApi.capabilities).toHaveBeenCalledTimes(1)
    await store.load()
    expect(mockApi.capabilities).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(60_001)
    await store.load()
    expect(mockApi.capabilities).toHaveBeenCalledTimes(2)
    await store.refresh()
    expect(mockApi.capabilities).toHaveBeenCalledTimes(3)
  })
})
