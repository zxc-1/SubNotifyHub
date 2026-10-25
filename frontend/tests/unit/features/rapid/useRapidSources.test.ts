import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useRapidSources } from '@/features/rapid/useRapidSources'

// 原生来源状态的读取、刷新、失败与竞态回归。

const capabilityGet = vi.fn()

vi.mock('@/features/rapid/api', () => ({
  useRapidApi: () => ({ capabilities: { get: capabilityGet } }),
}))

beforeEach(() => {
  capabilityGet.mockReset()
  capabilityGet.mockResolvedValue({ mode: 'native', checked_at: '', providers: [] })
})

describe('useRapidSources', () => {
  it('load(false) 读取缓存 capability 并暴露 providers/configuredCount', async () => {
    capabilityGet.mockResolvedValue({
      mode: 'native',
      checked_at: '2026-07-12T00:00:00Z',
      providers: [
        {
          provider: 'quark_share',
          label: '夸克',
          provider_id: 'quark',
          configured: true,
          fields: ['cookie'],
        },
        {
          provider: 'uc_share',
          label: 'UC',
          provider_id: 'uc',
          configured: false,
          fields: ['cookie'],
        },
      ],
    })
    const cap = useRapidSources()
    await cap.load(false)

    expect(capabilityGet).toHaveBeenCalledWith(false, expect.any(AbortSignal))
    expect(cap.total.value).toBe(2)
    expect(cap.configuredCount.value).toBe(1)
    expect(cap.providers.value[0].provider_id).toBe('quark')
  })

  it('load(true) 强制刷新 capability', async () => {
    const cap = useRapidSources()
    await cap.load(true)
    expect(capabilityGet).toHaveBeenLastCalledWith(true, expect.any(AbortSignal))
  })

  it('请求失败时进入 unreachable 且不缓存结果', async () => {
    capabilityGet.mockRejectedValue(new Error('token=secret https://upstream.invalid'))
    const cap = useRapidSources()
    await cap.load(false)

    expect(cap.unreachable.value).toBe(true)
    expect(cap.result.value).toBeNull()
  })

  it('后发请求作废先发：先发结束不会覆盖后发的 loading', async () => {
    const cap = useRapidSources()
    let resolveFirst!: (value: unknown) => void
    let resolveSecond!: (value: unknown) => void
    capabilityGet
      .mockImplementationOnce(() => new Promise((resolve) => (resolveFirst = resolve)))
      .mockImplementationOnce(() => new Promise((resolve) => (resolveSecond = resolve)))

    const first = cap.load(true)
    const second = cap.load(true)
    resolveFirst({ mode: 'native', checked_at: '', providers: [] })
    await first

    // 先发已被后发 abort，loading 仍为 true（等后发结束才落）。
    expect(cap.loading.value).toBe(true)

    resolveSecond({ mode: 'native', checked_at: '', providers: [] })
    await second
    expect(cap.loading.value).toBe(false)
  })
})
