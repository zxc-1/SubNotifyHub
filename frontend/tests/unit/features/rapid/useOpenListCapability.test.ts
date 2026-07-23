import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useOpenListCapability } from '@/features/rapid/useOpenListCapability'

// 探测逻辑从 RapidCapabilityStatus.vue 抽出后的独立测试：
// 承接原组件测试的自取数 / 强制刷新 / 失败不可达 / 竞态处理断言。

const capabilityGet = vi.fn()

vi.mock('@/features/rapid/api', () => ({
  useRapidApi: () => ({ capabilities: { get: capabilityGet } }),
}))

beforeEach(() => {
  capabilityGet.mockReset()
  capabilityGet.mockResolvedValue({ mode: 'legacy_create_probe', checked_at: '', providers: [] })
})

describe('useOpenListCapability', () => {
  it('load(false) 读取缓存 capability 并暴露 providers/readyCount', async () => {
    capabilityGet.mockResolvedValue({
      mode: 'discovered',
      checked_at: '2026-07-12T00:00:00Z',
      providers: [
        { provider: 'quark_share', label: '夸克', status: 'ready', message: null },
        { provider: 'uc_share', label: 'UC', status: 'not_configured', message: null },
      ],
    })
    const cap = useOpenListCapability()
    await cap.load(false)

    expect(capabilityGet).toHaveBeenCalledWith(false, expect.any(AbortSignal))
    expect(cap.total.value).toBe(2)
    expect(cap.readyCount.value).toBe(1)
    expect(cap.isLegacy.value).toBe(false)
  })

  it('load(true) 强制刷新 capability', async () => {
    const cap = useOpenListCapability()
    await cap.load(true)
    expect(capabilityGet).toHaveBeenLastCalledWith(true, expect.any(AbortSignal))
  })

  it('请求失败时进入 unreachable 且不缓存结果', async () => {
    capabilityGet.mockRejectedValue(new Error('token=secret https://upstream.invalid'))
    const cap = useOpenListCapability()
    await cap.load(false)

    expect(cap.unreachable.value).toBe(true)
    expect(cap.result.value).toBeNull()
  })

  it('后发请求作废先发：先发结束不会覆盖后发的 loading', async () => {
    const cap = useOpenListCapability()
    let resolveFirst!: (value: unknown) => void
    let resolveSecond!: (value: unknown) => void
    capabilityGet
      .mockImplementationOnce(() => new Promise((resolve) => (resolveFirst = resolve)))
      .mockImplementationOnce(() => new Promise((resolve) => (resolveSecond = resolve)))

    const first = cap.load(true)
    const second = cap.load(true)
    resolveFirst({ mode: 'legacy_create_probe', checked_at: '', providers: [] })
    await first

    // 先发已被后发 abort，loading 仍为 true（等后发结束才落）。
    expect(cap.loading.value).toBe(true)

    resolveSecond({ mode: 'legacy_create_probe', checked_at: '', providers: [] })
    await second
    expect(cap.loading.value).toBe(false)
  })
})
